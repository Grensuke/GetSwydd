"""SQLAlchemy ORM models for HW-R3 (stage history & interview prep) and HW-R4 (shared job flags)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDMixin

TRACKER_STAGES = ("saved", "applied", "interview", "offer", "rejected")
TRACKER_STAGE_SQL = "('saved', 'applied', 'interview', 'offer', 'rejected')"
JOB_FLAG_REASONS = ("expired", "broken_link", "spam_or_scam", "wrong_location", "other")
JOB_FLAG_REASON_SQL = "('expired', 'broken_link', 'spam_or_scam', 'wrong_location', 'other')"
JOB_FLAG_STATUSES = ("open", "resolved", "dismissed")
JOB_FLAG_STATUS_SQL = "('open', 'resolved', 'dismissed')"


class ApplicationStageEvent(UUIDMixin, Base):
    """Append-only stage transition log powering Kanban history, reminders, and analytics."""

    __tablename__ = "application_stage_events"
    __table_args__ = (
        CheckConstraint(
            f"from_stage IS NULL OR from_stage IN {TRACKER_STAGE_SQL}",
            name="ck_stage_events_from_stage",
        ),
        CheckConstraint(
            f"to_stage IN {TRACKER_STAGE_SQL}",
            name="ck_stage_events_to_stage",
        ),
        Index("ix_stage_events_user_job_at", "user_id", "job_id", text("at DESC")),
        Index("ix_stage_events_user_to_stage", "user_id", "to_stage", text("at DESC")),
    )

    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    job_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        nullable=False,
    )
    from_stage: Mapped[str | None] = mapped_column(String(16), nullable=True)
    to_stage: Mapped[str] = mapped_column(String(16), nullable=False)
    at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class InterviewPrep(UUIDMixin, TimestampMixin, Base):
    """Cached fact-grounded interview prep keyed by (user, job, profile_hash, job_hash)."""

    __tablename__ = "interview_preps"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "job_id",
            "profile_hash",
            "job_hash",
            "prompt_version",
            name="uq_interview_preps_cache_key",
        ),
        Index("ix_interview_preps_user_job", "user_id", "job_id", text("updated_at DESC")),
    )

    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    job_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        nullable=False,
    )
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    profile_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    job_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(96), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    used_fallback: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    fallback_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    questions_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    facts_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    input_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    output_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )


class JobFlag(UUIDMixin, TimestampMixin, Base):
    """Moderation report on shared jobs (one open report per user per shared job)."""

    __tablename__ = "job_flags"
    __table_args__ = (
        CheckConstraint(f"reason IN {JOB_FLAG_REASON_SQL}", name="ck_job_flags_reason"),
        CheckConstraint(f"status IN {JOB_FLAG_STATUS_SQL}", name="ck_job_flags_status"),
        Index(
            "uq_job_flags_open_user_job",
            "job_id",
            "reported_by_user_id",
            unique=True,
            postgresql_where=text("status = 'open' AND reported_by_user_id IS NOT NULL"),
        ),
        Index("ix_job_flags_status_created", "status", text("created_at DESC")),
        Index("ix_job_flags_job_id", "job_id"),
    )

    job_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        nullable=False,
    )
    reported_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="open", server_default=text("'open'")
    )
    resolution_action: Mapped[str | None] = mapped_column(String(32), nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
