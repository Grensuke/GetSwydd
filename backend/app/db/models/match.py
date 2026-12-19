"""SQLAlchemy ORM models for M7 match runs, matches, and user job status tracking."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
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
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDMixin

MATCH_RUN_TRIGGER_CHECK = (
    "trigger IN ('manual_refresh', 'profile_confirm', 'daily_cron', 'cli', 'eval')"
)
MATCH_RUN_STATUS_CHECK = (
    "status IN ('queued', 'running', 'success', 'partial_success', 'failed', 'skipped_locked')"
)
MATCH_PRIORITY_CHECK = "priority IN ('apply_soon', 'good_fit', 'ok')"
USER_JOB_STATUS_CHECK = "status IN ('new', 'saved', 'dismissed', 'applied')"


class MatchRun(UUIDMixin, TimestampMixin, Base):
    """Per-user asynchronous matching & re-ranking execution ledger."""

    __tablename__ = "match_runs"
    __table_args__ = (
        CheckConstraint(MATCH_RUN_TRIGGER_CHECK, name="ck_match_runs_trigger"),
        CheckConstraint(MATCH_RUN_STATUS_CHECK, name="ck_match_runs_status"),
        CheckConstraint("total_candidates >= 0", name="ck_match_runs_total_nonneg"),
        CheckConstraint("passed_filter >= 0", name="ck_match_runs_passed_nonneg"),
        CheckConstraint("unembedded_isolated_count >= 0", name="ck_match_runs_unembedded_nonneg"),
        CheckConstraint("reranked_count >= 0", name="ck_match_runs_reranked_nonneg"),
        CheckConstraint("llm_tokens_used >= 0", name="ck_match_runs_tokens_nonneg"),
        Index("ix_match_runs_user_started", "user_id", "started_at"),
        Index("ix_match_runs_status_started", "status", "started_at"),
    )

    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    profile_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("profiles.id", ondelete="CASCADE"),
        nullable=True,
    )
    trigger: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    total_candidates: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    passed_filter: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    unembedded_isolated_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    reranked_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    llm_tokens_used: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    llm_unavailable_reason: Mapped[str | None] = mapped_column(String(160), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Match(UUIDMixin, TimestampMixin, Base):
    """Per-profile ranked job match with deterministic score breakdown and optional LLM fit."""

    __tablename__ = "matches"
    __table_args__ = (
        CheckConstraint(
            "skill_overlap_score >= 0.0 AND skill_overlap_score <= 100.0",
            name="ck_matches_skill_score_bounds",
        ),
        CheckConstraint(
            "semantic_score IS NULL OR (semantic_score >= 0.0 AND semantic_score <= 100.0)",
            name="ck_matches_semantic_score_bounds",
        ),
        CheckConstraint(
            "candidate_score >= 0.0 AND candidate_score <= 100.0",
            name="ck_matches_candidate_score_bounds",
        ),
        CheckConstraint(
            "llm_fit_score IS NULL OR (llm_fit_score >= 0.0 AND llm_fit_score <= 100.0)",
            name="ck_matches_llm_score_bounds",
        ),
        CheckConstraint(
            "final_score >= 0.0 AND final_score <= 100.0",
            name="ck_matches_final_score_bounds",
        ),
        CheckConstraint(MATCH_PRIORITY_CHECK, name="ck_matches_priority"),
        UniqueConstraint("profile_id", "job_id", name="uq_matches_profile_job"),
        Index(
            "ix_matches_user_profile_rank",
            "user_id",
            "profile_id",
            "llm_reranked",
            "final_score",
            "candidate_score",
        ),
        Index("ix_matches_job_id", "job_id"),
        Index("ix_matches_cache_key", "rerank_cache_key"),
    )

    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    job_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        nullable=False,
    )
    run_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("match_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    skill_overlap_score: Mapped[float] = mapped_column(Float, nullable=False)
    semantic_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    candidate_score: Mapped[float] = mapped_column(Float, nullable=False)
    llm_fit_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    final_score: Mapped[float] = mapped_column(Float, nullable=False)
    llm_reranked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("FALSE")
    )
    llm_unavailable_reason: Mapped[str | None] = mapped_column(String(160), nullable=True)
    matched_skills: Mapped[list[str]] = mapped_column(
        ARRAY(Text()), nullable=False, default=list, server_default=text("'{}'::text[]")
    )
    missing_skills: Mapped[list[str]] = mapped_column(
        ARRAY(Text()), nullable=False, default=list, server_default=text("'{}'::text[]")
    )
    reasons: Mapped[list[str]] = mapped_column(
        ARRAY(Text()), nullable=False, default=list, server_default=text("'{}'::text[]")
    )
    red_flags: Mapped[list[str]] = mapped_column(
        ARRAY(Text()), nullable=False, default=list, server_default=text("'{}'::text[]")
    )
    priority: Mapped[str] = mapped_column(String(16), nullable=False)
    rerank_cache_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    rerank_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    rerank_model: Mapped[str | None] = mapped_column(String(96), nullable=True)


class UserJobStatus(TimestampMixin, Base):
    """Persistent per-user action state (saved/dismissed/applied) and Kanban tracker state."""

    __tablename__ = "user_job_status"
    __table_args__ = (
        CheckConstraint(USER_JOB_STATUS_CHECK, name="ck_user_job_status_state"),
        CheckConstraint(
            "tracker_stage IS NULL OR tracker_stage IN "
            "('saved', 'applied', 'interview', 'offer', 'rejected')",
            name="ck_user_job_status_tracker_stage",
        ),
        CheckConstraint(
            "reminder_interval_days IS NULL OR reminder_interval_days IN (3, 7, 14)",
            name="ck_user_job_status_reminder_days",
        ),
        Index("ix_user_job_status_user_state_updated", "user_id", "status", "updated_at"),
    )

    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    job_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        primary_key=True,
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="new", server_default=text("'new'")
    )
    tracker_stage: Mapped[str | None] = mapped_column(String(16), nullable=True)
    tracker_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reminder_interval_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_reminded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
