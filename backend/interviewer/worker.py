import asyncio
import json
import logging
import os
import time
from contextlib import suppress
from importlib.metadata import version
from uuid import UUID, uuid4

from livekit import rtc
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    JobContext,
    JobProcess,
    StopResponse,
    cli,
    inference,
    room_io,
)
from livekit.plugins import gnani, silero

from .access import candidate_identity, room_name
from .config import AGENT_NAME, DEFAULT_MODEL, Settings
from .db import make_pool
from .intelligence import InterviewModel
from .store import Store

log = logging.getLogger("interviewer.voice")
server = AgentServer(num_idle_processes=1, initialize_process_timeout=25, drain_timeout=12)
STT_PROVIDER = os.getenv("VOICE_STT_PROVIDER", "gnani")
TTS_PROVIDER = os.getenv("VOICE_TTS_PROVIDER", "gnani")


class ProviderLogFilter(logging.Filter):
    def filter(self, record):
        if not record.name.startswith(("livekit", "openai", "httpx", "aiohttp", "websockets")):
            return True
        if isinstance(record.msg, str) and record.msg in {
            "registered worker",
            "registered agent server",
        }:
            return logging.LogRecord(
                record.name, logging.INFO, "", 0, "LiveKit worker registered", (), None
            )
        if record.levelno < logging.WARNING:
            return False
        return logging.LogRecord(
            record.name, record.levelno, "", 0, "SDK warning or error", (), None
        )


def sanitize_sdk_logs():
    for handler in logging.getLogger().handlers:
        handler.addFilter(ProviderLogFilter())


def prewarm(process: JobProcess):
    sanitize_sdk_logs()
    process.userdata["vad"] = silero.VAD.load(min_silence_duration=0.48)


server.setup_fnc = prewarm


class InterviewAgent(Agent):
    def __init__(self, store, interview_id, owner):
        super().__init__(instructions="Conduct the server-selected technical interview questions.")
        self.store = store
        self.interview_id = interview_id
        self.owner = owner
        self.armed_prompt = None
        self.changed = asyncio.Event()
        self.accepted_at: float | None = None
        self.delivered_samples = 0

    async def on_user_turn_completed(self, turn_ctx, new_message):
        if self.armed_prompt and new_message.text_content:
            received_at = time.monotonic()
            if await self.store.commit_turn(
                self.interview_id,
                self.owner,
                self.armed_prompt,
                f"speech:{new_message.id}",
                "candidate",
                new_message.text_content,
            ):
                self.accepted_at = received_at
                self.changed.set()
                await self.store.set_voice_problem(self.interview_id, self.owner, None)
                log.info("candidate_turn_finalized interview=%s", self.interview_id)
        raise StopResponse()

    async def pause(self, seconds=0.65):
        with suppress(TimeoutError):
            await asyncio.wait_for(self.changed.wait(), seconds)
        self.changed.clear()


def ready_participant(room, interview_id):
    participant = room.remote_participants.get(candidate_identity(interview_id))
    if (
        participant
        and participant.attributes.get("interview.ready") == "yes"
        and any(
            publication.source == rtc.TrackSource.SOURCE_MICROPHONE
            for publication in participant.track_publications.values()
        )
    ):
        return participant
    return None


async def keep_lease(store, interview_id, owner, ready):
    while await store.heartbeat(interview_id, owner, ready=ready.is_set()):
        await asyncio.sleep(2)


async def play_prompt(session, room, interview_id, listener_sid, prompt):
    handle = session.say(prompt, allow_interruptions=True, add_to_chat_ctx=False)
    playback = asyncio.create_task(handle.wait_for_playout())
    listener_lost = False
    try:
        while not playback.done():
            done, _ = await asyncio.wait([playback], timeout=0.25)
            if done:
                break
            listener = ready_participant(room, interview_id)
            if not listener or listener.sid != listener_sid:
                listener_lost = True
                handle.interrupt()
                break
        await playback
        return handle, listener_lost
    finally:
        if not playback.done():
            playback.cancel()
            with suppress(asyncio.CancelledError):
                await playback


async def run_questions(ctx, session, agent, model, started):
    last_played = None
    last_participant = None
    speaking = asyncio.Event()
    stt_failures = 0
    problem_write: asyncio.Task | None = None

    async def record_problem(problem):
        try:
            await agent.store.set_voice_problem(agent.interview_id, agent.owner, problem)
        except Exception as exc:
            log.warning("voice_status_error type=%s", type(exc).__name__)

    def set_problem(problem):
        nonlocal problem_write
        if problem_write is None or problem_write.done():
            problem_write = asyncio.create_task(record_problem(problem))

    @session.on("agent_state_changed")
    def on_state(event):
        if event.new_state == "speaking":
            speaking.set()
            if agent.accepted_at is not None:
                agent.delivered_samples += 1
                log.info(
                    "worker_speaking_latency interview=%s elapsed_ms=%d samples=%d",
                    agent.interview_id,
                    (time.monotonic() - agent.accepted_at) * 1000,
                    agent.delivered_samples,
                )
                agent.accepted_at = None

    @session.on("user_transcription_timeout")
    def on_transcription_timeout(_event):
        nonlocal stt_failures
        stt_failures += 1
        log.warning("provider_timeout interview=%s component=stt", agent.interview_id)
        set_problem("transcription")

    @session.on("error")
    def on_error(event):
        component = "stt" if event.source is session.stt else "tts"
        error = event.error.error
        log.warning(
            "provider_error interview=%s component=%s type=%s",
            agent.interview_id,
            component,
            type(error).__name__,
        )
        if not event.error.recoverable:
            set_problem("transcription" if component == "stt" else "synthesis")

    async def start_session():
        options = room_io.RoomOptions(
            participant_identity=candidate_identity(agent.interview_id),
            close_on_disconnect=False,
            delete_room_on_close=False,
            text_input=False,
            text_output=False,
        )
        await session.start(
            agent, room=ctx.room, room_options=options, record=False, session_host=False
        )
        started.set()
        log.info("voice_job_ready interview=%s", agent.interview_id)

    try:
        await start_session()
        while state := await agent.store.worker_state(agent.interview_id, agent.owner):
            participant = ready_participant(ctx.room, agent.interview_id)
            if not participant:
                agent.armed_prompt = None
                await agent.pause()
                continue
            if participant.sid != last_participant:
                if last_participant is not None:
                    log.info("candidate_reconnected interview=%s", agent.interview_id)
                last_participant = participant.sid
            if stt_failures >= 3:
                return
            prompt_id = state["prompt_id"]
            if state["answer"]:
                agent.armed_prompt = None
                stt_failures = 0
                follow_up = None
                remaining = (state["deadline"] - state["server_now"]).total_seconds()
                if state["prompt_kind"] == "core" and remaining > 12:
                    try:
                        follow_up = await model.follow_up(state)
                    except Exception as exc:
                        log.warning(
                            "follow_up_error interview=%s type=%s",
                            agent.interview_id,
                            type(exc).__name__,
                        )
                await agent.store.advance(agent.interview_id, agent.owner, prompt_id, follow_up)
                continue
            if last_played == (prompt_id, participant.sid) or session.user_state == "speaking":
                await agent.pause()
                continue
            speaking.clear()
            agent.armed_prompt = prompt_id
            handle, listener_lost = await play_prompt(
                session,
                ctx.room,
                agent.interview_id,
                participant.sid,
                state["prompt"],
            )
            listener = ready_participant(ctx.room, agent.interview_id)
            if listener_lost:
                log.info("playout_listener_lost interview=%s", agent.interview_id)
            elif handle.interrupted:
                log.info("agent_interrupted interview=%s", agent.interview_id)
                await agent.pause(1.0)
            elif handle.exception() is not None or not speaking.is_set():
                await record_problem("synthesis")
                return
            elif listener and listener.sid == participant.sid:
                if not state["delivered"]:
                    await agent.store.commit_turn(
                        agent.interview_id,
                        agent.owner,
                        prompt_id,
                        f"prompt:{prompt_id}",
                        "interviewer",
                        state["prompt"],
                    )
                last_played = (prompt_id, participant.sid)
    finally:
        if problem_write is not None:
            await problem_write


def voice_settings():
    return Settings(
        database_url=os.environ["DATABASE_URL"],
        frontend_origin="",
        recruiter_password="",
        session_secret="",
        livekit_url=os.environ["LIVEKIT_URL"],
        livekit_api_key=os.environ["LIVEKIT_API_KEY"],
        livekit_api_secret=os.environ["LIVEKIT_API_SECRET"],
        llm_model=os.getenv("LLM_MODEL", DEFAULT_MODEL),
    )


@server.rtc_session(agent_name=AGENT_NAME)
async def interview_job(ctx: JobContext):
    sanitize_sdk_logs()
    try:
        metadata = json.loads(ctx.job.metadata)
        interview_id, lease_id = UUID(metadata["id"]), UUID(metadata["lease"])
    except (KeyError, TypeError, ValueError):
        ctx.shutdown(reason="invalid dispatch")
        return
    if room_name(interview_id) != ctx.job.room.name:
        ctx.shutdown(reason="wrong room")
        return

    settings = voice_settings()
    owner = uuid4()
    async with make_pool(settings.database_url, max_size=2) as pool:
        store = Store(pool)
        if not await store.claim_worker(interview_id, lease_id, owner):
            ctx.shutdown(reason="stale dispatch")
            return
        try:
            await serve_voice(ctx, store, settings, interview_id, owner)
        except Exception as exc:
            log.warning("voice_job_error interview=%s type=%s", interview_id, type(exc).__name__)
            await store.set_voice_problem(interview_id, owner, "connection")
        finally:
            await store.release_worker(interview_id, owner)
            ctx.shutdown(reason="voice job finished")


async def serve_voice(ctx, store, settings, interview_id, owner):
    model = InterviewModel(settings)
    stt = (
        inference.STT(model="deepgram/nova-3", language="en-IN")
        if STT_PROVIDER == "livekit"
        else gnani.STT(model="prisma-v2.5", language="en-IN", use_streaming=True)
    )
    tts = (
        inference.TTS(
            model="cartesia/sonic-3", voice="9626c31c-bec5-4cca-baa8-f8ba9e84c8bc", language="en"
        )
        if TTS_PROVIDER == "livekit"
        else gnani.TTS(
            model="timbre-v2.5", voice="Nalini", language="en-IN", synthesize_method="websocket"
        )
    )
    session = AgentSession(
        stt=stt,
        tts=tts,
        llm=model.client,
        vad=ctx.proc.userdata["vad"],
        turn_detection="vad",
        min_endpointing_delay=0.48,
        min_interruption_duration=0.25,
        transcription_timeout=3.5,
        preemptive_generation=False,
    )
    closed = asyncio.Event()

    @session.on("close")
    def on_close(_event):
        closed.set()

    agent = InterviewAgent(store, interview_id, owner)
    started = asyncio.Event()
    tasks = {
        asyncio.create_task(keep_lease(store, interview_id, owner, started)),
        asyncio.create_task(run_questions(ctx, session, agent, model, started)),
        asyncio.create_task(closed.wait()),
    }
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await session.aclose()
        await model.aclose()


if __name__ == "__main__":
    if {STT_PROVIDER, TTS_PROVIDER} - {"gnani", "livekit"}:
        raise SystemExit("VOICE_STT_PROVIDER and VOICE_TTS_PROVIDER must be gnani or livekit")
    required = [
        "DATABASE_URL",
        "LIVEKIT_URL",
        "LIVEKIT_API_KEY",
        "LIVEKIT_API_SECRET",
    ]
    if "gnani" in (STT_PROVIDER, TTS_PROVIDER):
        required.append("GNANI_API_KEY")
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        raise SystemExit("Missing worker configuration: " + ", ".join(missing))
    print(
        f"voice_worker_start stt={STT_PROVIDER} tts={TTS_PROVIDER} "
        f"gnani_plugin={version('livekit-plugins-gnani')}",
        flush=True,
    )
    cli.run_app(server)
