"""Application settings, read from environment variables or backend/.env.

pydantic-settings matches each field to an environment variable with the
same name (case-insensitive), e.g. GROQ_API_KEY -> groq_api_key.
Values are optional for now so the app and tests run without a .env file;
later milestones check for them when they are actually needed.
"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Where the tools find the enterprise APIs. The mock APIs run inside this
    # same app, so by default the tools call our own server over HTTP.
    enterprise_api_base_url: str = "http://127.0.0.1:8000"

    # Workflow engine limits.
    step_timeout_seconds: float = 15.0
    max_attempts: int = 3
    retry_base_delay_seconds: float = 0.5

    # How long a paused step waits for a human decision before it expires.
    approval_ttl_hours: float = 24.0

    # Used from later milestones.
    groq_api_key: str = ""
    database_url: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
