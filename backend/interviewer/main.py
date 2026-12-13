import asyncio
import hmac
import json
import logging
import os
from contextlib import asynccontextmanager, suppress
from uuid import UUID

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from livekit import api

from .access import (
    COOKIE_AGE,
    bearer,
    recruiter_session,
    room_name,
    room_token,
    valid_recruiter_session,
)
from .config import AGENT_NAME, Settings
from .db import make_pool
from .intelligence import InterviewModel
from .models import Consent, InterviewDraft, RecruiterLogin
from .store import Store, StoreError

log = logging.getLogger("uvicorn.error")


async def maintenance(store: Store, model: InterviewModel):
    while True:
        try:
            await store.expire()
            job = await store.claim_review()
            if job:
                try:
                    results = await model.evaluate(job)
                except Exception as exc:
                    log.warning(
                        "evaluation_error interview=%s type=%s", job["id"], type(exc).__name__
                    )
                    results = None
                await store.finish_review(job["id"], job["review_claim"], results)
                continue
        except Exception as exc:
            log.warning("maintenance_error type=%s", type(exc).__name__)
        await asyncio.sleep(2)


def create_app(settings: Settings) -> FastAPI:
    pool = make_pool(settings.database_url)
    store = Store(pool)
    cookie_name = (
        "__Host-first_round_recruiter" if settings.secure_cookies else "first_round_recruiter"
    )

    @asynccontextmanager
    async def lifespan(_app):
        logging.getLogger("livekit.agents").setLevel(logging.CRITICAL)
        async with pool:
            if not await store.check_schema():
                raise RuntimeError("Database migration required")
            model = InterviewModel(settings)
            task = asyncio.create_task(maintenance(store, model))
            try:
                yield
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
                await model.aclose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.frontend_origin],
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.middleware("http")
    async def protect_response(request: Request, call_next):
        origin = request.headers.get("origin")
        if request.method == "POST" and origin and origin != settings.frontend_origin:
            return JSONResponse(
                {"detail": "This request came from an unrecognized origin."}, status_code=403
            )
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(StoreError)
    async def handle_store_error(_request: Request, exc: StoreError):
        return JSONResponse({"detail": exc.message}, status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def handle_validation(_request: Request, _exc: RequestValidationError):
        return JSONResponse({"detail": "Check the fields and try again."}, status_code=422)

    def is_recruiter(request: Request):
        return valid_recruiter_session(
            request.cookies.get(cookie_name, ""), settings.session_secret
        )

    def require_recruiter(request: Request):
        if not is_recruiter(request):
            raise StoreError(401, "Sign in to open the recruiter workspace.")

    def token(request: Request):
        return bearer(request.headers.get("authorization"))

    @app.get("/ready")
    async def ready():
        try:
            if await store.check_schema():
                return {"status": "ready"}
        except Exception:
            pass
        return JSONResponse({"status": "unavailable"}, status_code=503)

    @app.post("/api/demo", status_code=201)
    async def create_demo():
        return await store.create(None, demo_limit=settings.demo_hourly_limit)

    @app.post("/api/recruiter/login", status_code=204)
    async def login(body: RecruiterLogin):
        if not hmac.compare_digest(body.password.encode(), settings.recruiter_password.encode()):
            await asyncio.sleep(0.25)
            raise StoreError(401, "The workspace password is incorrect.")
        response = Response(status_code=204)
        response.set_cookie(
            cookie_name,
            recruiter_session(settings.session_secret),
            max_age=COOKIE_AGE,
            httponly=True,
            secure=settings.secure_cookies,
            samesite="strict",
            path="/",
        )
        return response

    @app.post("/api/recruiter/logout", status_code=204)
    async def logout():
        response = Response(status_code=204)
        response.delete_cookie(
            cookie_name, path="/", httponly=True, secure=settings.secure_cookies, samesite="strict"
        )
        return response

    @app.get("/api/recruiter/interviews")
    async def sessions(request: Request):
        require_recruiter(request)
        return await store.sessions()

    @app.post("/api/recruiter/interviews", status_code=201)
    async def create_interview(body: InterviewDraft, request: Request):
        require_recruiter(request)
        return await store.create(body)

    @app.get("/api/interviews/{interview_id}")
    async def snapshot(interview_id: UUID, request: Request):
        return await store.snapshot(interview_id, token(request))

    @app.post("/api/interviews/{interview_id}/consent", status_code=204)
    async def consent(interview_id: UUID, body: Consent, request: Request):
        if not body.accepted:
            raise StoreError(400, "Select the consent checkbox to continue.")
        await store.consent(interview_id, token(request))

    async def dispatch(interview_id, request, *, recover_only=False):
        lease_id, exhausted = await store.join(
            interview_id,
            token(request),
            voice_configured=settings.voice_configured,
            recover_only=recover_only,
        )
        if exhausted:
            log.info("voice_recovery_exhausted interview=%s", interview_id)
            raise StoreError(409, "Voice could not reconnect. The interview is incomplete.")
        if lease_id:
            try:
                async with (
                    asyncio.timeout(6),
                    api.LiveKitAPI(
                        url=settings.livekit_url,
                        api_key=settings.livekit_api_key,
                        api_secret=settings.livekit_api_secret,
                    ) as livekit,
                ):
                    await livekit.agent_dispatch.create_dispatch(
                        api.CreateAgentDispatchRequest(
                            agent_name=AGENT_NAME,
                            room=room_name(interview_id),
                            metadata=json.dumps({"id": str(interview_id), "lease": str(lease_id)}),
                            restart_policy=api.JobRestartPolicy.JRP_NEVER,
                        )
                    )
                log.info("voice_dispatch interview=%s recovery=%s", interview_id, recover_only)
            except Exception as exc:
                await store.dispatch_failed(interview_id, lease_id)
                log.warning("dispatch_error interview=%s type=%s", interview_id, type(exc).__name__)
                raise StoreError(503, "The interviewer could not connect. Try again.") from None

    @app.post("/api/interviews/{interview_id}/join")
    async def join(interview_id: UUID, request: Request):
        await dispatch(interview_id, request)
        return {"url": settings.livekit_url, "token": room_token(settings, interview_id)}

    @app.post("/api/interviews/{interview_id}/recover", status_code=204)
    async def recover(interview_id: UUID, request: Request):
        await dispatch(interview_id, request, recover_only=True)

    @app.post("/api/interviews/{interview_id}/end", status_code=204)
    async def end(interview_id: UUID, request: Request):
        await store.end(interview_id, token(request))

    @app.get("/api/reviews/{interview_id}")
    async def review(interview_id: UUID, request: Request):
        return await store.review(interview_id, token(request), recruiter=is_recruiter(request))

    @app.post("/api/reviews/{interview_id}/retry")
    async def retry_review(interview_id: UUID, request: Request):
        return await store.review(
            interview_id, token(request), recruiter=is_recruiter(request), retry=True
        )

    return app


def app_factory():
    return create_app(Settings.from_env())


if __name__ == "__main__":
    import uvicorn

    config = uvicorn.Config(
        app_factory,
        factory=True,
        host="0.0.0.0",
        port=int(os.getenv("PORT", "8000")),
        access_log=False,
    )
    asyncio.run(uvicorn.Server(config).serve())
