"""SQLAlchemy ORM model for cached grounded tailored resumes & cover letters (HW-R2)."""

from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDMixin


class TailoredDocument(UUIDMixin, TimestampMixin, Base):
    """Verified tailored resume & cover letter cached per (user, job, profile_hash, job_hash)."""

    __tablename__ = "tailored_documents"
    __table_args__ = (
        CheckConstraint(
            "ats_before >= 0.0 AND ats_before <= 100.0 AND ats_after >= 0.0 AND ats_after <= 100.0",
            name="ck_tailored_docs_ats_bounds",
        ),
        UniqueConstraint(
            "user_id",
            "job_id",
            "profile_hash",
            "job_hash",
            "prompt_version",
            name="uq_tailored_docs_cache_key",
        ),
        Index("ix_tailored_docs_user_job_updated", "user_id", "job_id", "updated_at"),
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

    resume_lines_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    cover_letter_lines_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    blocked_lines_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    facts_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    cover_letter_greeting: Mapped[str] = mapped_column(Text, nullable=False)
    cover_letter_closing: Mapped[str] = mapped_column(Text, nullable=False)

    ats_before: Mapped[float] = mapped_column(Float, nullable=False)
    ats_after: Mapped[float] = mapped_column(Float, nullable=False)
    matched_keywords_before: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    missing_keywords_before: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    matched_keywords_after: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    missing_keywords_after: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    missing_required_after: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    missing_preferred_after: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )

    input_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    output_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    used_fallback: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("FALSE")
    )
    fallback_reason: Mapped[str | None] = mapped_column(String(120), nullable=True)

    structured_resume_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    no_improvement_possible: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("FALSE")
    )
    status_message: Mapped[str | None] = mapped_column(String(255), nullable=True)
    first_pass_failure_rate: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default=text("0.0")
    )
    ats_alias_before: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default=text("0.0")
    )
    ats_alias_after: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default=text("0.0")
    )
    matched_count_before: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    matched_count_after: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    total_keywords_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    alias_matched_count_before: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    alias_matched_count_after: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    newly_matched_keywords: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    alias_matched_before: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    alias_matched_after: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    alias_missing_after: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
