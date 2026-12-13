from datetime import timedelta
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from .access import allows, capability_hash, new_capability
from .config import CONSENT_VERSION
from .models import InterviewDraft

SEED_ROLE = UUID("9fe4f76b-cfb4-4959-b0f2-d5176b5ebac5")
LEASE_SECONDS = 18
MAX_DISPATCHES = 5
MAX_REVIEW_ATTEMPTS = 3

SESSION_QUERY = """
SELECT i.*, r.title, r.duration_seconds, r.questions, r.competencies, r.version,
       clock_timestamp() AS server_now
FROM interviews AS i JOIN role_versions AS r ON r.id = i.role_version_id
WHERE i.id = %s
"""


class StoreError(Exception):
    def __init__(self, status: int, message: str):
        self.status = status
        self.message = message
        super().__init__(message)


async def _one(conn, query, params=()):
    return await (await conn.execute(query, params)).fetchone()


async def _turns(conn, interview_id):
    cursor = await conn.execute(
        """SELECT id, sequence, speaker, text, question_index, prompt_kind
           FROM turns WHERE interview_id = %s ORDER BY sequence""",
        (interview_id,),
    )
    return await cursor.fetchall()


async def _candidate_row(conn, interview_id, token, *, lock=False):
    suffix = " FOR UPDATE OF i" if lock else ""
    row = await _one(conn, SESSION_QUERY + suffix, (interview_id,))
    if not row or not allows(token, row["candidate_hash"]):
        raise StoreError(404, "This interview link is invalid or expired.")
    if row["state"] == "invited" and row["created_at"] + timedelta(days=7) < row["server_now"]:
        raise StoreError(404, "This interview link is invalid or expired.")
    return row


async def _finish(conn, interview_id, reason):
    await conn.execute(
        """UPDATE interviews SET state = %s, end_reason = %s, ended_at = clock_timestamp(),
                  review_status = 'pending', review_after = clock_timestamp(), worker_ready = false
           WHERE id = %s AND state = 'active'""",
        ("complete" if reason == "covered" else "incomplete", reason, interview_id),
    )


def _deadline_passed(row):
    return row["deadline"] is not None and row["deadline"] <= row["server_now"]


def _owns(row, owner):
    return bool(
        row
        and row["state"] == "active"
        and row["worker_owner"] == owner
        and row["lease_until"]
        and row["lease_until"] > row["server_now"]
        and not _deadline_passed(row)
    )


def _candidate_view(row, turns):
    deadline = row["deadline"]
    worker = "waiting"
    if row["worker_ready"] and row["lease_until"] > row["server_now"]:
        worker = "connected"
    elif row["dispatch_count"] > 1 or row["voice_problem"]:
        worker = "recovering"
    return {
        "id": row["id"],
        "title": row["title"],
        "duration_seconds": row["duration_seconds"],
        "question_number": row["question_index"] + 1,
        "question_count": len(row["questions"]),
        "question": row["prompt"] if row["state"] == "active" else None,
        "question_kind": row["prompt_kind"],
        "consented": row["consent_version"] == CONSENT_VERSION,
        "state": row["state"],
        "end_reason": row["end_reason"],
        "remaining_ms": max(0, round((deadline - row["server_now"]).total_seconds() * 1000))
        if deadline
        else row["duration_seconds"] * 1000,
        "worker": worker,
        "voice_problem": row["voice_problem"],
        "turns": turns,
    }


class Store:
    def __init__(self, pool: AsyncConnectionPool):
        self.pool = pool

    async def check_schema(self):
        async with self.pool.connection() as conn:
            return bool(
                await _one(conn, "SELECT 1 FROM schema_migrations WHERE version = '001_interviews'")
            )

    async def create(self, draft: InterviewDraft | None, *, demo_limit: int = 0):
        interview_id = uuid4()
        token = new_capability()
        review_token = new_capability() if draft is None else None
        async with self.pool.connection() as conn:
            if draft is None:
                if demo_limit < 1 or not await _one(
                    conn,
                    """INSERT INTO demo_usage (hour, created) VALUES (date_trunc('hour', now()), 1)
                       ON CONFLICT (hour) DO UPDATE SET created = demo_usage.created + 1
                       WHERE demo_usage.created < %s RETURNING created""",
                    (demo_limit,),
                ):
                    raise StoreError(429, "The demo has reached its hourly limit. Try again later.")
                role_id = SEED_ROLE
            else:
                role_id = uuid4()
                criteria = [item.model_dump() | {"id": str(uuid4())} for item in draft.competencies]
                await conn.execute(
                    """INSERT INTO role_versions (id, version, title, duration_seconds, questions, competencies)
                       VALUES (%s, 1, %s, %s, %s, %s)""",
                    (
                        role_id,
                        draft.title,
                        draft.duration_minutes * 60,
                        Jsonb(draft.questions),
                        Jsonb(criteria),
                    ),
                )
            await conn.execute(
                """INSERT INTO interviews (id, role_version_id, candidate_hash, demo_review_hash, prompt_id, prompt)
                   SELECT %s, id, %s, %s, %s, questions->>0 FROM role_versions WHERE id = %s""",
                (
                    interview_id,
                    capability_hash(token),
                    capability_hash(review_token) if review_token else None,
                    uuid4(),
                    role_id,
                ),
            )
        return {"id": interview_id, "candidate_token": token, "review_token": review_token}

    async def sessions(self):
        async with self.pool.connection() as conn:
            cursor = await conn.execute(
                """SELECT i.id, r.title, r.duration_seconds, i.state, i.review_status
                   FROM interviews AS i JOIN role_versions AS r ON r.id = i.role_version_id
                   WHERE i.demo_review_hash IS NULL ORDER BY i.created_at DESC LIMIT 50"""
            )
            return await cursor.fetchall()

    async def snapshot(self, interview_id, token):
        async with self.pool.connection() as conn:
            row = await _candidate_row(conn, interview_id, token, lock=True)
            if row["state"] == "active" and _deadline_passed(row):
                await _finish(conn, interview_id, "deadline")
                row = await _candidate_row(conn, interview_id, token)
            return _candidate_view(row, await _turns(conn, interview_id))

    async def consent(self, interview_id, token):
        async with self.pool.connection() as conn:
            row = await _candidate_row(conn, interview_id, token, lock=True)
            if row["state"] in {"complete", "incomplete"}:
                raise StoreError(409, "This interview has ended.")
            await conn.execute(
                """UPDATE interviews SET consent_at = COALESCE(consent_at, clock_timestamp()), consent_version = %s
                   WHERE id = %s""",
                (CONSENT_VERSION, interview_id),
            )

    async def join(self, interview_id, token, *, voice_configured, recover_only=False):
        async with self.pool.connection() as conn:
            row = await _candidate_row(conn, interview_id, token, lock=True)
            if row["consent_version"] != CONSENT_VERSION:
                raise StoreError(403, "I need your consent before connecting the microphone.")
            if row["state"] in {"complete", "incomplete"} or _deadline_passed(row):
                raise StoreError(409, "This interview has ended.")
            if not voice_configured:
                raise StoreError(
                    503, "Voice is unavailable. Try again when the interviewer is back online."
                )
            if row["state"] == "invited":
                if recover_only:
                    raise StoreError(409, "Start the interview before reconnecting.")
                await conn.execute(
                    """UPDATE interviews SET state = 'active', started_at = clock_timestamp(),
                              deadline = clock_timestamp() + make_interval(secs => %s) WHERE id = %s""",
                    (row["duration_seconds"], interview_id),
                )
            if row["lease_until"] and row["lease_until"] > row["server_now"]:
                return None, False
            if row["dispatch_count"] >= MAX_DISPATCHES:
                await _finish(conn, interview_id, "voice")
                return None, True
            lease_id = uuid4()
            await conn.execute(
                """UPDATE interviews SET lease_id = %s, lease_until = clock_timestamp() + make_interval(secs => %s),
                          worker_owner = NULL, worker_ready = false, dispatch_count = dispatch_count + 1
                   WHERE id = %s""",
                (lease_id, LEASE_SECONDS, interview_id),
            )
            return lease_id, False

    async def dispatch_failed(self, interview_id, lease_id):
        async with self.pool.connection() as conn:
            await conn.execute(
                """UPDATE interviews SET lease_until = NULL, voice_problem = 'connection'
                   WHERE id = %s AND lease_id = %s AND worker_owner IS NULL""",
                (interview_id, lease_id),
            )

    async def end(self, interview_id, token):
        async with self.pool.connection() as conn:
            row = await _candidate_row(conn, interview_id, token, lock=True)
            reason = "deadline" if _deadline_passed(row) else "ended"
            await _finish(conn, interview_id, reason)

    async def claim_worker(self, interview_id, lease_id, owner):
        async with self.pool.connection() as conn:
            return bool(
                await _one(
                    conn,
                    """UPDATE interviews SET worker_owner = %s, lease_until = clock_timestamp() + make_interval(secs => %s)
                   WHERE id = %s AND lease_id = %s AND worker_owner IS NULL AND state = 'active'
                     AND deadline > clock_timestamp() AND lease_until > clock_timestamp() RETURNING id""",
                    (owner, LEASE_SECONDS, interview_id, lease_id),
                )
            )

    async def heartbeat(self, interview_id, owner, *, ready):
        async with self.pool.connection() as conn:
            return bool(
                await _one(
                    conn,
                    """UPDATE interviews SET lease_until = clock_timestamp() + make_interval(secs => %s), worker_ready = %s
                   WHERE id = %s AND worker_owner = %s AND state = 'active'
                     AND deadline > clock_timestamp() AND lease_until > clock_timestamp() RETURNING id""",
                    (LEASE_SECONDS, ready, interview_id, owner),
                )
            )

    async def release_worker(self, interview_id, owner):
        async with self.pool.connection() as conn:
            await conn.execute(
                """UPDATE interviews SET worker_ready = false, worker_owner = NULL, lease_until = clock_timestamp()
                   WHERE id = %s AND worker_owner = %s""",
                (interview_id, owner),
            )

    async def set_voice_problem(self, interview_id, owner, problem):
        async with self.pool.connection() as conn:
            await conn.execute(
                """UPDATE interviews SET voice_problem = %s, audio_issues = audio_issues OR (%s::text IS NOT NULL)
                   WHERE id = %s AND worker_owner = %s AND lease_until > clock_timestamp() AND state = 'active'""",
                (problem, problem, interview_id, owner),
            )

    async def worker_state(self, interview_id, owner):
        async with self.pool.connection() as conn:
            state = await _one(conn, SESSION_QUERY, (interview_id,))
            if not _owns(state, owner):
                return None
            cursor = await conn.execute(
                "SELECT speaker, text FROM turns WHERE interview_id = %s AND prompt_id = %s",
                (interview_id, state["prompt_id"]),
            )
            current_turns = {turn["speaker"]: turn["text"] for turn in await cursor.fetchall()}
            state["answer"] = current_turns.get("candidate")
            state["delivered"] = "interviewer" in current_turns
            return state

    async def commit_turn(self, interview_id, owner, prompt_id, source_id, speaker, text):
        text = text.strip()[:8000]
        if not text:
            return False
        async with self.pool.connection() as conn:
            row = await _one(conn, SESSION_QUERY + " FOR UPDATE OF i", (interview_id,))
            if not _owns(row, owner) or row["prompt_id"] != prompt_id:
                return False
            sequence = row["last_sequence"] + 1
            turn = await _one(
                conn,
                """INSERT INTO turns (id, interview_id, sequence, prompt_id, question_index, prompt_kind,
                                      source_id, speaker, text) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT DO NOTHING RETURNING id""",
                (
                    uuid4(),
                    interview_id,
                    sequence,
                    prompt_id,
                    row["question_index"],
                    row["prompt_kind"],
                    source_id,
                    speaker,
                    text,
                ),
            )
            if turn:
                await conn.execute(
                    "UPDATE interviews SET last_sequence = %s WHERE id = %s",
                    (sequence, interview_id),
                )
            return bool(turn)

    async def advance(self, interview_id, owner, prompt_id, follow_up):
        async with self.pool.connection() as conn:
            row = await _one(conn, SESSION_QUERY + " FOR UPDATE OF i", (interview_id,))
            if not _owns(row, owner) or row["prompt_id"] != prompt_id:
                return
            if not await _one(
                conn,
                "SELECT 1 FROM turns WHERE interview_id = %s AND prompt_id = %s AND speaker = 'candidate'",
                (interview_id, prompt_id),
            ):
                return
            question_index = row["question_index"]
            if follow_up and row["prompt_kind"] == "core":
                kind = "follow_up"
                prompt = follow_up
            else:
                question_index += 1
                if question_index >= len(row["questions"]):
                    await _finish(conn, interview_id, "covered")
                    return
                kind = "core"
                prompt = row["questions"][question_index]
            await conn.execute(
                "UPDATE interviews SET question_index = %s, prompt_kind = %s, prompt_id = %s, prompt = %s WHERE id = %s",
                (question_index, kind, uuid4(), prompt, interview_id),
            )

    async def expire(self):
        async with self.pool.connection() as conn:
            await conn.execute(
                """UPDATE interviews SET state = 'incomplete', end_reason = 'deadline', ended_at = clock_timestamp(),
                          review_status = 'pending', review_after = clock_timestamp(), worker_ready = false
                   WHERE state = 'active' AND deadline <= clock_timestamp()"""
            )

    async def claim_review(self):
        async with self.pool.connection() as conn:
            await conn.execute(
                """UPDATE interviews SET review_status = 'unavailable', review_claim = NULL
                   WHERE review_status = 'working' AND review_attempts >= %s AND review_after <= clock_timestamp()""",
                (MAX_REVIEW_ATTEMPTS,),
            )
            row = await _one(
                conn,
                """WITH next AS (
                       SELECT id FROM interviews WHERE review_status IN ('pending', 'working')
                         AND review_after <= clock_timestamp() AND review_attempts < %s
                       ORDER BY review_after LIMIT 1 FOR UPDATE SKIP LOCKED
                   ) UPDATE interviews AS i SET review_status = 'working', review_claim = %s,
                            review_after = clock_timestamp() + interval '60 seconds', review_attempts = review_attempts + 1
                     FROM next WHERE i.id = next.id RETURNING i.id, i.review_claim""",
                (MAX_REVIEW_ATTEMPTS, uuid4()),
            )
            if not row:
                return None
            interview = await _one(conn, SESSION_QUERY, (row["id"],))
            interview["turns"] = await _turns(conn, row["id"])
            return interview

    async def finish_review(self, interview_id, claim, results):
        async with self.pool.connection() as conn:
            if results is not None:
                await conn.execute(
                    """UPDATE interviews SET review_status = 'ready', review_results = %s, review_claim = NULL
                       WHERE id = %s AND review_claim = %s AND review_status = 'working'""",
                    (Jsonb(results), interview_id, claim),
                )
            else:
                await conn.execute(
                    """UPDATE interviews SET review_status = CASE WHEN review_attempts >= %s THEN 'unavailable' ELSE 'pending' END,
                              review_claim = NULL, review_after = clock_timestamp() + interval '5 seconds'
                       WHERE id = %s AND review_claim = %s AND review_status = 'working'""",
                    (MAX_REVIEW_ATTEMPTS, interview_id, claim),
                )

    async def review(self, interview_id, token, *, recruiter=False, retry=False):
        async with self.pool.connection() as conn:
            row = await _one(conn, SESSION_QUERY, (interview_id,))
            if not row or not (
                allows(token, row["demo_review_hash"])
                or (recruiter and row["demo_review_hash"] is None)
            ):
                raise StoreError(404, "This review link is unavailable.")
            if row["state"] not in {"complete", "incomplete"}:
                raise StoreError(409, "The review will be available after the interview ends.")
            if retry and row["review_status"] == "unavailable":
                await conn.execute(
                    """UPDATE interviews SET review_status = 'pending', review_attempts = 0, review_after = clock_timestamp()
                       WHERE id = %s AND review_status = 'unavailable'""",
                    (interview_id,),
                )
                row["review_status"] = "pending"
            return {
                "id": row["id"],
                "title": row["title"],
                "state": row["state"],
                "end_reason": row["end_reason"],
                "status": row["review_status"],
                "rubric_version": row["version"],
                "audio_issues": row["audio_issues"],
                "competencies": row["competencies"],
                "results": row["review_results"],
                "turns": await _turns(conn, interview_id),
            }
