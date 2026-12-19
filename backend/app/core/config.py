"""Application configuration loaded exclusively from environment variables."""

import re
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, computed_field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_INSECURE_JWT_SECRET = "change-me-in-local-env-at-least-32-chars"
DEV_EXTENSION_ID = "lihlbakgodeimfinabijgafiidaiafgl"
DEV_EXTENSION_ORIGIN = f"chrome-extension://{DEV_EXTENSION_ID}"
_CHROME_EXTENSION_ORIGIN_RE = re.compile(r"^chrome-extension://[a-p]{32}$")


class Settings(BaseSettings):
    """Typed application settings validated at startup."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    # App
    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    default_timezone: str = "Asia/Kolkata"
    enable_styleguide: bool = True

    # Database
    database_url: str = "postgresql+psycopg://getswydd:getswydd@localhost:5432/getswydd"
    test_database_url: str = "postgresql+psycopg://getswydd:getswydd@localhost:5432/getswydd_test"
    db_pool_size: int = 5
    db_max_overflow: int = 10

    # Auth, Cookies & Security
    jwt_secret: SecretStr = SecretStr(DEFAULT_INSECURE_JWT_SECRET)
    cookie_secure: bool = False
    access_token_minutes: int = 15
    refresh_token_days: int = 7
    refresh_grace_seconds: int = 15
    unsubscribe_token_days: int = 90
    login_max_failures: int = 5
    login_lockout_minutes: int = 15
    verify_token_hours: int = 24
    reset_token_minutes: int = 60
    resend_cooldown_seconds: int = 60
    resend_window_minutes: int = 15
    resend_max_per_window: int = 3
    consent_version: str = "2026-12-15-v3"
    apply_kit_consent_version: str = "2026-12-15-v3"
    application_data_encryption_key: SecretStr = SecretStr("")
    application_data_encryption_previous_keys_raw: str = Field(
        default="", alias="APPLICATION_DATA_ENCRYPTION_PREVIOUS_KEYS"
    )
    application_approval_hmac_key: SecretStr = SecretStr("")
    allowed_origins_raw: str = Field(default="http://localhost:3000", alias="ALLOWED_ORIGINS")
    trusted_proxy_ips_raw: str = Field(default="", alias="TRUSTED_PROXY_IPS")

    # Data Retention
    unconfirmed_resume_retention_days: int = 30
    old_match_retention_days: int = 90
    enable_daily_retention_cleanup: bool = False

    # LLM Providers (Groq primary, Gemini fallback & embeddings)
    groq_api_key: SecretStr = SecretStr("")
    gemini_api_key: SecretStr = SecretStr("")
    gemini_tier: Literal["free", "paid"] = "free"
    owner_user_emails_raw: str = Field(default="", alias="OWNER_USER_EMAILS")

    llm_primary_provider: Literal["groq", "gemini", "fake"] = "groq"
    llm_fallback_provider: Literal["gemini", "groq", ""] = "gemini"

    llm_primary_model_fast: str = "openai/gpt-oss-20b"
    llm_primary_model_strong: str = "openai/gpt-oss-120b"
    llm_primary_reasoning_effort: Literal["low", "medium", "high"] = "low"

    llm_fallback_model_fast: str = "gemini-3.5-flash-lite"
    llm_fallback_model_strong: str = "gemini-3.8-flash"
    gemini_thinking_level: Literal["minimal", "low", "medium", "high"] = "low"

    embedding_provider: Literal["gemini", "local", "fake"] = "local"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384
    local_embedding_model: str = "BAAI/bge-small-en-v1.5"
    local_embedding_revision: str = "aa8f8b060edb00e03bfdd08813a2949946c8ba55"
    local_embedding_cache_dir: str = "./model_cache/embeddings"
    local_embedding_local_files_only: bool = True
    local_embedding_threads: int = 4
    local_embedding_batch_size: int = 32

    # Per-provider Rate Limits & Budget Caps
    groq_rpm_limit: int = 30
    groq_tpm_limit: int = 8000
    groq_tpd_limit: int = 200_000
    groq_max_calls_per_run: int = 100
    groq_daily_budget_usd: float = 1.00

    gemini_rpm_limit: int = 100
    gemini_tpm_limit: int = 30000
    gemini_max_calls_per_run: int = 200
    gemini_daily_budget_usd: float = 1.00

    # Storage & Uploads
    storage_path: str = "./storage"
    max_upload_mb: int = 5
    max_profile_update_bytes: int = 262_144
    upload_multipart_overhead_bytes: int = 262_144
    max_pdf_pages: int = 10
    max_extracted_chars: int = 50_000
    max_extracted_links: int = 30
    max_extracted_link_chars: int = 300
    extraction_max_workers: int = 2
    resume_local_extract_timeout_seconds: float = 15.0
    resume_multimodal_timeout_seconds: float = 25.0
    llm_parse_timeout_seconds: float = 30.0
    embedding_timeout_seconds: float = 15.0
    llm_chars_per_token_estimate: float = 3.5
    llm_max_input_tokens_resume_parse: int = 4500
    llm_max_output_tokens_resume_parse: int = 2000
    llm_max_reasoning_tokens_estimate: int = 1000
    skill_fuzzy_threshold: float = 90.0
    max_resumes_per_user: int = 10
    min_extracted_chars: int = 200
    min_extracted_alpha_ratio: float = 0.65

    # Email / SMTP
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_user: str = ""
    smtp_password: SecretStr = SecretStr("")
    email_from: str = "noreply@getswydd.local"

    # Job Sources & Matching
    adzuna_app_id: str = ""
    adzuna_app_key: SecretStr = SecretStr("")
    adzuna_country: str = "in"
    adzuna_results_per_page: int = 50
    adzuna_max_pages_per_query: int = 2
    adzuna_max_days_old: int = 14
    adzuna_max_calls_per_run: int = 15
    adzuna_stale_days: int | None = 14
    job_boards_config_path: str = "config/job_boards.json"
    source_policy_config_path: str = "config/source_policy.json"
    source_policy_disabled_sources: str = ""
    job_fetch_user_agent: str = "GetSwydd/0.1 (+https://github.com/Grensuke/GetSwydd)"
    job_fetch_timeout_seconds: float = 15.0
    job_fetch_max_retries: int = 3
    job_source_circuit_breaker_failures: int = 3
    job_stale_days: int = 3
    job_stale_drop_ratio_threshold: float = 0.50
    job_stale_consecutive_drop_confirmations: int = 2
    job_source_retire_max_ratio: float = 0.50
    job_max_description_chars: int = 30_000
    greenhouse_max_detail_fetches_per_board: int = 15
    job_raw_json_max_bytes: int = 16_384
    deadline_high_confidence_threshold: float = 0.80
    capture_daily_user_limit: int = 10
    capture_preview_daily_user_limit: int = 30
    capture_min_text_chars: int = 80
    capture_max_text_chars: int = 15_000
    capture_daily_llm_tokens: int = 20_000
    job_enrich_model_tier: Literal["fast", "strong"] = "fast"
    job_enrich_max_input_chars: int = 3_600
    job_enrich_max_output_tokens: int = 900
    job_enrich_max_reasoning_tokens: int = 500
    job_enrich_max_jobs_per_run: int = 50
    job_enrich_max_llm_tokens_per_run: int = 50_000
    job_enrich_max_attempts: int = 3
    job_enrich_concurrency: int = 1
    job_enrich_timeout_seconds: float = 30.0
    job_enrich_rate_limit_wait_seconds: float = 180.0
    job_enrich_enable_skill_llm_fallback: bool = False
    job_embed_batch_size: int = 20
    job_embed_batch_max_tokens: int = 10_000
    job_embed_max_jobs_per_run: int = 800
    job_embed_text_max_chars: int = 1_800
    job_embed_rate_limit_wait_seconds: float = 180.0
    daily_run_cron: str = "0 6 * * *"
    strong_match_threshold: int = 55
    match_rerank_top_n: int = 10
    match_skill_weight: float = 0.65
    match_semantic_weight: float = 0.35
    match_semantic_floor: float = 0.45
    match_semantic_ceil: float = 0.80
    match_candidate_weight: float = 0.40
    match_llm_weight: float = 0.60
    match_exp_1_to_2yr_penalty: float = 15.0
    match_exp_preferred_penalty: float = 8.0
    match_seniority_manager_penalty: float = 15.0
    match_seniority_associate_penalty: float = 8.0
    match_cohort_year_mismatch_penalty: float = 20.0
    match_apply_soon_threshold: int = 78
    match_apply_soon_deadline_days: int = 7
    match_min_candidate_score: float = 30.0
    match_min_tier1_candidate_score: float = 35.0
    match_sparse_job_min_chars: int = 550
    match_sparse_job_min_skills: int = 3
    match_sparse_job_max_score: float = 50.0
    match_skip_test_email_domains_raw: str = Field(
        default="example.edu,example.com",
        alias="MATCH_SKIP_TEST_EMAIL_DOMAINS",
    )
    match_max_rerank_calls_per_user_per_day: int = 10
    match_max_llm_tokens_per_user_per_day: int = 15_000
    match_tpd_shared_reserve_tokens: int = 75_000
    match_rerank_max_input_chars: int = 2_800
    match_rerank_max_output_tokens: int = 700
    match_rerank_max_reasoning_tokens: int = 400
    match_rerank_timeout_seconds: float = 25.0
    match_rerank_rate_limit_wait_seconds: float = 90.0
    deadline_reminder_days: str = "3,1"

    # Notifications & Worker Scheduler (M8)
    notification_max_attempts: int = 3
    notification_retry_base_seconds: int = 60
    notification_dispatch_batch_size: int = 50
    notification_max_strong_match_emails_per_day: int = 3
    notification_max_strong_match_inapp_per_day: int = 10
    notification_max_emails_per_day: int = 4
    notification_post_verify_lookback_hours: int = 24
    notification_digest_max_matches: int = 5
    notification_digest_max_deadlines: int = 5
    notification_enable_saved_nudge: bool = False
    notification_saved_nudge_days: int = 7
    scheduler_daily_misfire_grace_seconds: int = 3600
    scheduler_hourly_misfire_grace_seconds: int = 300
    pipeline_stale_running_minutes: int = 120

    # Frontend / Public URLs & Chrome Extension (P2-M3+)
    next_public_app_url: str = "http://localhost:3000"
    api_public_url: str = "http://localhost:8000"
    extension_token_days: int = 14
    extension_apply_token_days: int = 7
    extension_max_active_tokens: int = 5
    extension_pairing_code_ttl_seconds: int = 300
    extension_pairing_max_attempts: int = 5
    extension_allowed_origins_raw: str = Field(default="", alias="EXTENSION_ALLOWED_ORIGINS")

    # Apply Kit Extension Autofill & Zero-PII Semantic Field Matching (P2-M5)
    apply_semantic_match_provider: Literal["groq", "local", "disabled"] = "groq"
    apply_semantic_daily_llm_tokens: int = 15_000
    apply_semantic_user_daily_limit: int = 25
    apply_semantic_max_fields_per_call: int = 25
    apply_semantic_review_threshold: float = 0.85
    apply_semantic_min_confidence: float = 0.55

    # Gmail Drafts & Optional gmail.send (P2-M6a / P2-M6b)
    enable_gmail_send: bool = False
    gmail_daily_send_limit: int = 5
    gmail_same_recipient_cooldown_days: int = 14
    gmail_same_recipient_policy: Literal["warn", "block"] = "warn"
    gmail_compose_max_url_chars: int = 1800

    # Natural-Language Job Search & Saved Searches (HW-R1)
    search_parse_daily_llm_tokens: int = 20_000
    search_parse_cache_ttl_seconds: int = 86_400
    search_parse_max_query_chars: int = 400
    search_parse_timeout_seconds: float = 8.0
    saved_search_max_per_user: int = 10
    saved_search_alert_max_per_search_per_run: int = 5

    # Grounded Tailored Resumes & Cover Letters (HW-R2)
    tailoring_daily_llm_tokens: int = 20_000
    tailoring_user_daily_limit: int = 10
    tailoring_max_output_tokens: int = 1_400
    tailoring_max_reasoning_tokens: int = 500
    tailoring_timeout_seconds: float = 30.0
    tailor_use_fake_in_dev: bool = Field(default=True, alias="TAILOR_USE_FAKE_IN_DEV")

    # Application Tracker, Interview Prep & RBAC Admin (HW-R3 / HW-R4)
    tracker_default_reminder_days: int = 7
    tracker_no_reply_days: int = 14
    interview_prep_daily_llm_tokens: int = 15_000
    interview_prep_max_output_tokens: int = 1_200
    interview_prep_timeout_seconds: float = 25.0
    interview_prep_use_fake_in_dev: bool = Field(
        default=True, alias="INTERVIEW_PREP_USE_FAKE_IN_DEV"
    )
    admin_email: str = Field(default="", alias="ADMIN_EMAIL")
    admin_password: SecretStr = Field(default=SecretStr(""), alias="ADMIN_PASSWORD")

    @computed_field  # type: ignore[prop-decorator]
    @property
    def allowed_origins(self) -> list[str]:
        """Parse comma-separated CORS/Origin allowlist."""
        return [o.strip() for o in self.allowed_origins_raw.split(",") if o.strip()]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def trusted_proxy_ips(self) -> set[str]:
        """Parse comma-separated trusted reverse-proxy IPs."""
        return {ip.strip() for ip in self.trusted_proxy_ips_raw.split(",") if ip.strip()}

    @computed_field  # type: ignore[prop-decorator]
    @property
    def owner_user_emails(self) -> set[str]:
        """Parse comma-separated owner email addresses (used only in non-production)."""
        return {
            email.strip().lower()
            for email in self.owner_user_emails_raw.split(",")
            if email.strip()
        }

    @computed_field  # type: ignore[prop-decorator]
    @property
    def match_skip_test_email_domains(self) -> set[str]:
        """Parse synthetic email domains skipped in non-production batch matching."""
        return {
            dom.strip().lstrip("@").lower()
            for dom in self.match_skip_test_email_domains_raw.split(",")
            if dom.strip()
        }

    @computed_field  # type: ignore[prop-decorator]
    @property
    def extension_allowed_origins(self) -> list[str]:
        """Return exact allowed Chrome extension origins without wildcards."""
        configured = [
            o.strip().rstrip("/")
            for o in self.extension_allowed_origins_raw.split(",")
            if o.strip() and _CHROME_EXTENSION_ORIGIN_RE.match(o.strip().rstrip("/"))
        ]
        if configured:
            return configured
        if self.app_env != "production":
            return [DEV_EXTENSION_ORIGIN]
        return []

    def assert_production_security(self) -> None:
        """Refuse to boot in production with insecure JWT, cookie, or extension settings."""
        if self.extension_allowed_origins_raw.strip():
            for raw_entry in self.extension_allowed_origins_raw.split(","):
                entry = raw_entry.strip().rstrip("/")
                if entry and not _CHROME_EXTENSION_ORIGIN_RE.match(entry):
                    raise ValueError(
                        "Invalid EXTENSION_ALLOWED_ORIGINS entry: expected exact "
                        "chrome-extension://<32-char-[a-p]-id> with no wildcards."
                    )
        if self.app_env == "production":
            secret = self.jwt_secret.get_secret_value()
            if secret == DEFAULT_INSECURE_JWT_SECRET or len(secret) < 32:
                raise ValueError(
                    "Production startup blocked: JWT_SECRET must be at least 32 characters "
                    "and not the default placeholder."
                )
            if not self.cookie_secure:
                raise ValueError(
                    "Production startup blocked: COOKIE_SECURE must be true in production."
                )

    @model_validator(mode="after")
    def validate_production_security(self) -> "Settings":
        """Run production security checks during Settings validation."""
        self.assert_production_security()
        return self


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
