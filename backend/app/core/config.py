"""Application configuration loaded exclusively from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed application settings validated at startup."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # App
    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    default_timezone: str = "Asia/Kolkata"
    enable_styleguide: bool = True

    # Database
    database_url: str = "postgresql+psycopg://getswydd:getswydd@localhost:5432/getswydd"
    db_pool_size: int = 5
    db_max_overflow: int = 10

    # Auth & Cookies
    jwt_secret: SecretStr = SecretStr("change-me-in-local-env-at-least-32-chars")
    cookie_secure: bool = False
    access_token_minutes: int = 15
    refresh_token_days: int = 7
    allowed_origins_raw: str = Field(default="http://localhost:3000", alias="ALLOWED_ORIGINS")

    # LLM Providers (Groq primary, Gemini fallback & embeddings)
    groq_api_key: SecretStr = SecretStr("")
    gemini_api_key: SecretStr = SecretStr("")
    gemini_tier: Literal["free", "paid"] = "free"

    llm_primary_provider: Literal["groq", "gemini", "fake"] = "groq"
    llm_fallback_provider: Literal["gemini", "groq", ""] = "gemini"

    llm_primary_model_fast: str = "openai/gpt-oss-20b"
    llm_primary_model_strong: str = "openai/gpt-oss-120b"
    llm_primary_reasoning_effort: Literal["low", "medium", "high"] = "low"

    llm_fallback_model_fast: str = "gemini-3.5-flash-lite"
    llm_fallback_model_strong: str = "gemini-3.8-flash"
    gemini_thinking_level: Literal["minimal", "low", "medium", "high"] = "low"

    embedding_model: str = "gemini-embedding-001"
    embedding_dim: int = 1536

    # Per-provider Rate Limits & Budget Caps
    groq_rpm_limit: int = 30
    groq_tpm_limit: int = 8000
    groq_max_calls_per_run: int = 100
    groq_daily_budget_usd: float = 1.00

    gemini_rpm_limit: int = 100
    gemini_tpm_limit: int = 30000
    gemini_max_calls_per_run: int = 200
    gemini_daily_budget_usd: float = 1.00

    # Storage & Uploads
    storage_path: str = "./storage"
    max_upload_mb: int = 5

    # Email / SMTP
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_user: str = ""
    smtp_password: SecretStr = SecretStr("")
    email_from: str = "noreply@getswydd.local"

    # Job Sources & Matching
    adzuna_app_id: str = ""
    adzuna_app_key: SecretStr = SecretStr("")
    daily_run_cron: str = "0 6 * * *"
    strong_match_threshold: int = 75
    match_rerank_top_n: int = 10
    deadline_reminder_days: str = "3,1"

    # Frontend Internal
    next_public_app_url: str = "http://localhost:3000"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def allowed_origins(self) -> list[str]:
        """Parse comma-separated CORS/Origin allowlist."""
        return [o.strip() for o in self.allowed_origins_raw.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
