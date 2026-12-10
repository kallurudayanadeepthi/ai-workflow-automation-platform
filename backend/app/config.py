"""Application settings, read from environment variables or backend/.env.

pydantic-settings matches each field to an environment variable with the
same name (case-insensitive), e.g. GROQ_API_KEY -> groq_api_key.
Values are optional for now so the app and tests run without a .env file;
later milestones check for them when they are actually needed.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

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

    # Language model (Groq's OpenAI-compatible API). Only the request text,
    # the allowed tools and example plans are sent; never business records.
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    llm_timeout_seconds: float = 30.0
    llm_max_attempts: int = 3
    # gpt-oss "thinks" before answering; low keeps planning fast and within
    # the free tier's tokens-per-minute limit. Empty = the model's default.
    llm_reasoning_effort: str = "low"
    # "groq" (the real model) or "scripted": fixed answers for the dashboard's demo
    # requests, for browser tests and CI (app/llm/scripted.py). Never the default.
    llm_mode: Literal["groq", "scripted"] = "groq"

    # Browser origins allowed to call the API (comma-separated): the Vite dev server.
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    database_url: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
