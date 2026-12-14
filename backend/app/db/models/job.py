"""SQLAlchemy ORM models for job sources, global jobs, and pipeline run logs."""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDMixin

JOB_SOURCE_KIND_CHECK = "kind IN ('adzuna', 'greenhouse', 'lever', 'manual_csv', 'user_capture')"
JOB_ORIGIN_CHECK = "origin IN ('official_api', 'user_capture', 'manual_csv')"
JOB_VISIBILITY_CHECK = "visibility IN ('shared', 'private')"
JOB_PRIVATE_OWNER_CHECK = "(visibility <> 'private' OR owner_user_id IS NOT NULL)"
OPPORTUNITY_TYPE_CHECK = "opportunity_type IN ('internship', 'job')"
DEADLINE_SOURCE_CHECK = (
    "deadline_source IN ('source_field', 'llm_extracted', 'user_provided', 'none')"
)
COMPENSATION_PERIOD_CHECK = "compensation_period IN ('monthly', 'annual', 'hourly', 'unknown')"
DEACTIVATION_REASON_CHECK = (
    "deactivation_reason IS NULL OR deactivation_reason IN ('stale', 'expired', 'superseded')"
)
PIPELINE_RUN_STATUS_CHECK = (
    "status IN ('running', 'success', 'partial_success', 'failed', 'skipped_locked')"
)


class JobSource(UUIDMixin, TimestampMixin, Base):
    """Per-board or per-feed ingestion source registry row."""

    __tablename__ = "job_sources"
    __table_args__ = (
        CheckConstraint(JOB_SOURCE_KIND_CHECK, name="ck_job_sources_kind"),
        CheckConstraint("consecutive_drop_count >= 0", name="ck_job_sources_drop_count_nonneg"),
        Index("ix_job_sources_kind_enabled", "kind", "enabled"),
    )

    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    base_url: Mapped[str] = mapped_column(String(500), nullable=False)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("TRUE")
    )
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    consecutive_drop_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    config_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )


class Job(UUIDMixin, TimestampMixin, Base):
    """Global ingested opportunity shared across users."""

    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("source_id", "external_id", name="uq_jobs_source_external"),
        CheckConstraint(JOB_ORIGIN_CHECK, name="ck_jobs_origin"),
        CheckConstraint(JOB_VISIBILITY_CHECK, name="ck_jobs_visibility"),
        CheckConstraint(JOB_PRIVATE_OWNER_CHECK, name="ck_jobs_private_owner"),
        CheckConstraint(OPPORTUNITY_TYPE_CHECK, name="ck_jobs_opportunity_type"),
        CheckConstraint(DEADLINE_SOURCE_CHECK, name="ck_jobs_deadline_source"),
        CheckConstraint(
            "deadline_confidence IS NULL OR "
            "(deadline_confidence >= 0.0 AND deadline_confidence <= 1.0)",
            name="ck_jobs_deadline_confidence",
        ),
        CheckConstraint(COMPENSATION_PERIOD_CHECK, name="ck_jobs_compensation_period"),
        CheckConstraint(
            "(stipend_min IS NULL OR stipend_min >= 0) AND "
            "(stipend_max IS NULL OR stipend_max >= 0) AND "
            "(salary_min IS NULL OR salary_min >= 0) AND "
            "(salary_max IS NULL OR salary_max >= 0)",
            name="ck_jobs_compensation_nonneg",
        ),
        CheckConstraint(DEACTIVATION_REASON_CHECK, name="ck_jobs_deactivation_reason"),
        CheckConstraint(
            "NOT is_active OR deactivation_reason IS NULL",
            name="ck_jobs_active_no_deactivation_reason",
        ),
        CheckConstraint(
            "enrichment_attempts >= 0",
            name="ck_jobs_enrichment_attempts_nonneg",
        ),
        CheckConstraint(
            "embedding_dim IS NULL OR embedding_dim > 0",
            name="ck_jobs_embedding_dim_pos",
        ),
        Index("ix_jobs_canonical_key", "canonical_key"),
        Index("ix_jobs_deadline", "deadline"),
        Index("ix_jobs_active_last_seen", "is_active", "last_seen_at"),
        Index("ix_jobs_visibility_active", "visibility", "is_active"),
        Index(
            "ix_jobs_owner_active",
            "owner_user_id",
            "is_active",
            postgresql_where=text("owner_user_id IS NOT NULL"),
        ),
        Index(
            "ix_jobs_active_enrichment",
            "is_active",
            "enrichment_content_hash",
            "enrichment_attempts",
        ),
        Index(
            "ix_jobs_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    source_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("job_sources.id", ondelete="RESTRICT"),
        nullable=False,
    )
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    canonical_key: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    company: Mapped[str] = mapped_column(String(200), nullable=False)
    location: Mapped[str | None] = mapped_column(String(120), nullable=True)
    location_raw: Mapped[str] = mapped_column(
        String(255), nullable=False, default="", server_default=text("''")
    )
    country: Mapped[str | None] = mapped_column(String(80), nullable=True)
    is_remote: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("FALSE")
    )
    opportunity_type: Mapped[str] = mapped_column(String(16), nullable=False)
    description_text: Mapped[str] = mapped_column(Text, nullable=False)
    description_truncated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("FALSE")
    )
    apply_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    source_attribution: Mapped[str | None] = mapped_column(String(255), nullable=True)
    origin: Mapped[str] = mapped_column(
        String(32), nullable=False, default="official_api", server_default=text("'official_api'")
    )
    visibility: Mapped[str] = mapped_column(
        String(16), nullable=False, default="shared", server_default=text("'shared'")
    )
    owner_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
    )
    source_label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deadline: Mapped[date | None] = mapped_column(Date, nullable=True)
    deadline_source: Mapped[str] = mapped_column(
        String(16), nullable=False, default="none", server_default=text("'none'")
    )
    deadline_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    stipend_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stipend_max: Mapped[int | None] = mapped_column(Integer, nullable=True)
    salary_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    salary_max: Mapped[int | None] = mapped_column(Integer, nullable=True)
    currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    compensation_period: Mapped[str] = mapped_column(
        String(16), nullable=False, default="unknown", server_default=text("'unknown'")
    )
    is_estimated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("FALSE")
    )
    required_skills: Mapped[list[str]] = mapped_column(
        ARRAY(Text()), nullable=False, default=list, server_default=text("'{}'::text[]")
    )
    preferred_skills: Mapped[list[str]] = mapped_column(
        ARRAY(Text()), nullable=False, default=list, server_default=text("'{}'::text[]")
    )
    eligibility_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    raw_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    enrichment_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    enriched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    enrichment_model: Mapped[str | None] = mapped_column(String(96), nullable=True)
    enrichment_prompt_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    enrichment_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    enrichment_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1536), nullable=True)
    embedding_model: Mapped[str | None] = mapped_column(String(96), nullable=True)
    embedding_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    embedding_dim: Mapped[int | None] = mapped_column(Integer, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("TRUE")
    )
    deactivation_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)


class PipelineRun(UUIDMixin, Base):
    """Execution audit row per pipeline stage run."""

    __tablename__ = "pipeline_runs"
    __table_args__ = (
        CheckConstraint(PIPELINE_RUN_STATUS_CHECK, name="ck_pipeline_runs_status"),
        Index("ix_pipeline_runs_kind_started", "kind", "started_at"),
    )

    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    stats_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
