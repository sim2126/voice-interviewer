import hashlib
import hmac
import secrets
import time
from datetime import timedelta
from uuid import UUID

from livekit import api

from .config import Settings

COOKIE_AGE = 8 * 3600


def new_capability() -> str:
    return secrets.token_urlsafe(32)


def capability_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def allows(token: str, stored_hash: str | None) -> bool:
    return bool(stored_hash and token and hmac.compare_digest(capability_hash(token), stored_hash))


def bearer(authorization: str | None) -> str:
    scheme, _, token = (authorization or "").partition(" ")
    return token if scheme.lower() == "bearer" and len(token) <= 128 else ""


def _signature(payload: str, secret: str) -> str:
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def recruiter_session(secret: str) -> str:
    payload = f"{int(time.time()) + COOKIE_AGE}.{new_capability()}"
    return f"{payload}.{_signature(payload, secret)}"


def valid_recruiter_session(token: str, secret: str) -> bool:
    try:
        expiry, nonce, signature = token.split(".")
        return int(expiry) > time.time() and hmac.compare_digest(
            signature.encode(), _signature(f"{expiry}.{nonce}", secret).encode()
        )
    except ValueError:
        return False


def room_name(interview_id: UUID) -> str:
    return f"interview-{interview_id}"


def candidate_identity(interview_id: UUID) -> str:
    return f"candidate-{interview_id}"


def room_token(settings: Settings, interview_id: UUID) -> str:
    grants = api.VideoGrants(
        room_join=True,
        room=room_name(interview_id),
        can_publish=True,
        can_publish_sources=["microphone"],
        can_subscribe=True,
        can_publish_data=False,
        can_update_own_metadata=True,
    )
    return (
        api.AccessToken(settings.livekit_api_key, settings.livekit_api_secret)
        .with_identity(candidate_identity(interview_id))
        .with_ttl(timedelta(minutes=5))
        .with_grants(grants)
        .to_jwt()
    )
