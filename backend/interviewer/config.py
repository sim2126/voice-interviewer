import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
load_dotenv()

AGENT_NAME = "first-round-interviewer"
CONSENT_VERSION = "voice-v1"
DEFAULT_MODEL = "openai/gpt-4.1-mini"


@dataclass(frozen=True)
class Settings:
    database_url: str
    frontend_origin: str
    recruiter_password: str
    session_secret: str
    livekit_url: str
    livekit_api_key: str
    livekit_api_secret: str
    llm_model: str = DEFAULT_MODEL
    demo_hourly_limit: int = 12

    @classmethod
    def from_env(cls) -> "Settings":
        settings = cls(
            database_url=os.environ["DATABASE_URL"],
            frontend_origin=os.getenv("FRONTEND_ORIGIN", "http://localhost:3000").rstrip("/"),
            recruiter_password=os.environ["RECRUITER_PASSWORD"],
            session_secret=os.environ["SESSION_SECRET"],
            livekit_url=os.getenv("LIVEKIT_URL", ""),
            livekit_api_key=os.getenv("LIVEKIT_API_KEY", ""),
            livekit_api_secret=os.getenv("LIVEKIT_API_SECRET", ""),
            llm_model=os.getenv("LLM_MODEL", DEFAULT_MODEL),
            demo_hourly_limit=int(os.getenv("DEMO_HOURLY_LIMIT", "12")),
        )
        if len(settings.session_secret) < 32 or len(settings.recruiter_password) < 16:
            raise ValueError("Configure a 32-character session secret and a 16-character password")
        return settings

    @property
    def voice_configured(self) -> bool:
        return bool(self.livekit_url and self.livekit_api_key and self.livekit_api_secret)

    @property
    def secure_cookies(self) -> bool:
        return self.frontend_origin.startswith("https://")
