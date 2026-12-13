import asyncio
import os
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from livekit import api
from psycopg import sql
from psycopg.conninfo import make_conninfo

from interviewer.access import candidate_identity, room_name
from interviewer.config import Settings
from interviewer.db import make_pool
from interviewer.main import create_app
from interviewer.migrate import migrate
from interviewer.store import Store, StoreError


@pytest.fixture
async def isolated_db():
    test_url = os.getenv("TEST_DATABASE_URL")
    if not test_url:
        pytest.skip("Set TEST_DATABASE_URL to a disposable PostgreSQL server")
    schema = f"test_{uuid4().hex}"
    db_url = make_conninfo(test_url, options=f"-c search_path={schema}")
    async with await psycopg.AsyncConnection.connect(test_url, autocommit=True) as conn:
        await conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            await migrate(db_url)
            await migrate(db_url)
            yield db_url
        finally:
            await conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.fixture
async def store(isolated_db):
    async with make_pool(isolated_db) as pool:
        yield Store(pool)


def test_consent_auth_room_grants_and_isolation(isolated_db, monkeypatch):
    requests = []

    class DispatchStub:
        def __init__(self, **_kwargs):
            self.agent_dispatch = self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            pass

        async def create_dispatch(self, request):
            requests.append(request)

    monkeypatch.setattr(api, "LiveKitAPI", DispatchStub)
    settings = Settings(
        isolated_db,
        "http://localhost:3000",
        "test-only-recruiter-password",
        "test-only-secret-" * 3,
        "wss://test.livekit.cloud",
        "devkey",
        "secret-key-" * 4,
    )
    with TestClient(create_app(settings)) as client:
        assert client.get("/ready").status_code == 200
        assert client.get("/api/recruiter/interviews").status_code == 401
        assert (
            client.post("/api/demo", headers={"Origin": "https://unrelated.example"}).status_code
            == 403
        )
        demo = client.post("/api/demo").json()
        other = client.post("/api/demo").json()
        interview_id = UUID(demo["id"])
        path = f"/api/interviews/{interview_id}"
        headers = {"Authorization": f"Bearer {demo['candidate_token']}"}
        assert client.get(path).status_code == 404
        assert client.get(f"/api/interviews/{other['id']}", headers=headers).status_code == 404
        assert client.get(f"/api/reviews/{interview_id}", headers=headers).status_code == 404
        assert client.post(f"{path}/join", headers=headers).status_code == 403
        assert (
            client.post(f"{path}/consent", headers=headers, json={"accepted": False}).status_code
            == 400
        )
        assert requests == []
        assert (
            client.post(f"{path}/consent", headers=headers, json={"accepted": True}).status_code
            == 204
        )
        result = client.post(f"{path}/join", headers=headers)
        assert result.status_code == 200
        jwt = api.TokenVerifier(settings.livekit_api_key, settings.livekit_api_secret).verify(
            result.json()["token"]
        )
        assert jwt.identity == candidate_identity(interview_id)
        assert jwt.video.room == room_name(interview_id)
        assert jwt.video.can_publish_sources == ["microphone"]
        assert not jwt.video.can_publish_data
        assert client.post(f"{path}/join", headers=headers).status_code == 200
        assert len(requests) == 1
        assert requests[0].restart_policy == api.JobRestartPolicy.JRP_NEVER
        assert (
            client.post(
                "/api/recruiter/login", json={"password": settings.recruiter_password}
            ).status_code
            == 204
        )
        assert client.get("/api/recruiter/interviews").json() == []
        assert client.get(f"/api/reviews/{interview_id}").status_code == 404


async def test_worker_replacement_fences_stale_jobs_and_prevents_duplicate_turns(store):
    invite = await store.create(None, demo_limit=12)
    interview_id, token = invite["id"], invite["candidate_token"]
    await store.consent(interview_id, token)
    lease, _ = await store.join(interview_id, token, voice_configured=True)
    owner = uuid4()
    assert await store.claim_worker(interview_id, lease, owner)
    assert not await store.claim_worker(interview_id, lease, uuid4())
    state = await store.worker_state(interview_id, owner)
    prompt_id = state["prompt_id"]

    async def submit():
        return await store.commit_turn(
            interview_id, owner, prompt_id, "event-1", "candidate", "Use a stable idempotency key."
        )

    assert sorted(await asyncio.gather(submit(), submit())) == [False, True]
    async with store.pool.connection() as conn:
        await conn.execute(
            "UPDATE interviews SET lease_until = now() - interval '1 second' WHERE id = %s",
            (interview_id,),
        )
    replacement, _ = await store.join(interview_id, token, voice_configured=True, recover_only=True)
    second = uuid4()
    assert replacement != lease
    assert await store.claim_worker(interview_id, replacement, second)
    assert not await store.commit_turn(
        interview_id, owner, prompt_id, "stale", "interviewer", "Unheard speech."
    )
    restored = await store.worker_state(interview_id, second)
    assert restored["deadline"] == state["deadline"]
    assert restored["answer"] == "Use a stable idempotency key."
    await store.advance(interview_id, second, prompt_id, "Where would you store that key?")
    follow_up = await store.worker_state(interview_id, second)
    assert follow_up["question_index"] == state["question_index"]
    assert follow_up["prompt_kind"] == "follow_up"
    assert not await store.commit_turn(
        interview_id, second, follow_up["prompt_id"], "event-1", "candidate", "Duplicate."
    )
    assert await store.commit_turn(
        interview_id, second, follow_up["prompt_id"], "event-2", "candidate", "In the database."
    )
    await store.advance(
        interview_id, second, follow_up["prompt_id"], "This second follow-up must be ignored?"
    )
    next_prompt = await store.worker_state(interview_id, second)
    assert next_prompt["question_index"] == 1
    assert next_prompt["prompt_kind"] == "core"
    assert [turn["sequence"] for turn in (await store.snapshot(interview_id, token))["turns"]] == [
        1,
        2,
    ]


async def test_deadline_finishes_once_and_review_claim_is_exclusive(store):
    invite = await store.create(None, demo_limit=12)
    interview_id, token = invite["id"], invite["candidate_token"]
    await store.consent(interview_id, token)
    await store.join(interview_id, token, voice_configured=True)
    async with store.pool.connection() as conn:
        await conn.execute(
            "UPDATE interviews SET deadline = now() - interval '1 second' WHERE id = %s",
            (interview_id,),
        )
    await asyncio.gather(store.expire(), store.expire())
    state = await store.snapshot(interview_id, token)
    assert (state["state"], state["end_reason"], state["remaining_ms"]) == (
        "incomplete",
        "deadline",
        0,
    )
    claims = await asyncio.gather(store.claim_review(), store.claim_review())
    assert sum(claim is not None for claim in claims) == 1
    claim = next(claim for claim in claims if claim is not None)
    await store.finish_review(interview_id, claim["review_claim"], [])
    await store.finish_review(interview_id, claim["review_claim"], [{"unexpected": True}])
    assert await store.claim_review() is None
    review = await store.review(interview_id, invite["review_token"])
    assert review["results"] == []
    with pytest.raises(StoreError, match="unavailable"):
        await store.review(interview_id, token)


async def test_demo_cap_is_atomic(store):
    outcomes = await asyncio.gather(
        *(store.create(None, demo_limit=1) for _ in range(4)), return_exceptions=True
    )
    assert sum(isinstance(outcome, dict) for outcome in outcomes) == 1
    assert [outcome.status for outcome in outcomes if isinstance(outcome, StoreError)] == [
        429,
        429,
        429,
    ]
