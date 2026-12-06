"""Settings, read from environment variables or the .env file at the repository root.

One code base, three deployment profiles (docs/PLAN.md section 8):
  local_single  one laptop, one user (default)
  local_multi   one laptop, several accounts sharing one install and one Telegram bot
  server        same as local_multi behind HTTPS, Telegram webhook, secure cookies
Only settings change between them, never code.
"""
from enum import Enum
from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent


class Profile(str, Enum):
    LOCAL_SINGLE = "local_single"
    LOCAL_MULTI = "local_multi"
    SERVER = "server"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", env_prefix="ARIADNE_",
                                      extra="ignore", env_ignore_empty=True)

    profile: Profile = Profile.LOCAL_SINGLE

    # PostgreSQL in Docker. Tests use SQLite.
    database_url: str = "postgresql+psycopg://ariadne:ariadne@localhost:5432/ariadne"

    # Everything the install writes: encrypted documents, portal folders, key file.
    data_dir: Path = REPO_ROOT / "data"

    # Encryption key(s) for documents, OAuth tokens, API keys and bot tokens. Comma separated,
    # newest first (old keys still decrypt, so keys can be rotated). When empty on a local
    # profile, a key file is created in data_dir on first start. The server profile requires it.
    secret_keys: str = ""

    # Web app origin, for CORS and cookies.
    web_origin: str = "http://localhost:3000"

    # Telegram: long polling works on a laptop with no public address; webhook is for servers.
    telegram_bot_token: str = ""
    telegram_mode: str = "polling"          # polling | webhook
    telegram_webhook_url: str = ""

    # Who may create an account: auto (local_single: only the first account; otherwise open),
    # open, or closed (existing accounts only).
    signup: str = "auto"

    # Signed in browser sessions last this many days (sliding: renewed while in use).
    session_days: int = 30

    # Claude models: strong for anything a person reads, cheap for sorting and screening.
    model_strong: str = "claude-opus-5-5"
    model_cheap: str = "claude-haiku-5-5"

    # Uploaded documents: largest file accepted.
    max_upload_mb: int = 15

    log_level: str = "INFO"

    @property
    def multi_user(self) -> bool:
        return self.profile is not Profile.LOCAL_SINGLE

    @property
    def secure_cookies(self) -> bool:
        return self.profile is Profile.SERVER

    @property
    def blobs_dir(self) -> Path:
        return self.data_dir / "blobs"

    @property
    def portals_dir(self) -> Path:
        return self.data_dir / "portals"

    @property
    def key_file(self) -> Path:
        return self.data_dir / "secret.key"

    @model_validator(mode="after")
    def _check_profile(self):
        if self.profile is Profile.SERVER:
            if not self.secret_keys:
                raise ValueError("ARIADNE_SECRET_KEYS is required on the server profile")
            if not self.web_origin.startswith("https://"):
                raise ValueError("ARIADNE_WEB_ORIGIN must be https on the server profile")
        if self.signup not in ("auto", "open", "closed"):
            raise ValueError("ARIADNE_SIGNUP must be auto, open or closed")
        if self.telegram_mode not in ("polling", "webhook"):
            raise ValueError("ARIADNE_TELEGRAM_MODE must be polling or webhook")
        if self.telegram_mode == "webhook" and not self.telegram_webhook_url:
            raise ValueError("ARIADNE_TELEGRAM_WEBHOOK_URL is required when ARIADNE_TELEGRAM_MODE=webhook")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
