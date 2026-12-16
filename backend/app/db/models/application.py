"""SQLAlchemy ORM models for P2-M4b Apply Kit answers, applications, and approval logs."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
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

WORK_AUTHORIZATION_CHECK = (
    "work_authorization IS NULL OR work_authorization IN "
    "('india_authorized', 'requires_sponsorship', 'other_note')"
)
APPLICATION_STATUS_CHECK = (
    "status IN ('draft', 'awaiting_approval', 'approved', "
    "'submitted', 'confirmed', 'failed', 'cancelled')"
)
APPLICATION_PROVIDER_CHECK = "provider_kind IN ('guided_form', 'automated_ats')"
APPROVAL_EVENT_TYPE_CHECK = (
    "event_type IN ('manual_applied_confirmation', 'manual_applied_undone', "
    "'extension_autofill_confirmed', 'gmail_send_approved', "
    "'gmail_send_succeeded', 'gmail_send_failed')"
)
EMAIL_DISPATCH_SOURCE_CHECK = "recipient_source IN ('apply_url_mailto', 'manual_typed')"
EMAIL_DISPATCH_STATUS_CHECK = (
    "status IN ('prepared', 'approved', 'sending', 'sent', 'failed', 'unknown')"
)


class ApplicationAnswer(UUIDMixin, TimestampMixin, Base):
    """Per-user reusable application facts and AES-256-GCM encrypted sensitive fields."""

    __tablename__ = "application_answers"
    __table_args__ = (
        CheckConstraint(WORK_AUTHORIZATION_CHECK, name="ck_application_answers_work_auth"),
        CheckConstraint(
            "notice_period_days IS NULL OR (notice_period_days >= 0 AND notice_period_days <= 365)",
            name="ck_application_answers_notice_bounds",
        ),
        CheckConstraint(
            "cgpa_scale_10 IS NULL OR (cgpa_scale_10 >= 0 AND cgpa_scale_10 <= 10)",
            name="ck_application_answers_cgpa_bounds",
        ),
        UniqueConstraint("user_id", name="uq_application_answers_user"),
    )

    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    phone_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    mailing_address_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    custom_answers_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)

    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    postal_code: Mapped[str | None] = mapped_column(String(16), nullable=True)
    work_authorization: Mapped[str | None] = mapped_column(String(64), nullable=True)
    work_authorization_note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    notice_period_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    earliest_join_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    willing_to_relocate: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    cgpa_scale_10: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)
    linkedin_url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    github_url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    portfolio_url: Mapped[str | None] = mapped_column(String(300), nullable=True)

    consent_version: Mapped[str] = mapped_column(String(64), nullable=False)
    consent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Application(UUIDMixin, TimestampMixin, Base):
    """Per-(user, job) Apply Kit preparation state machine without storing raw PII."""

    __tablename__ = "applications"
    __table_args__ = (
        CheckConstraint(APPLICATION_STATUS_CHECK, name="ck_applications_status"),
        CheckConstraint(APPLICATION_PROVIDER_CHECK, name="ck_applications_provider_kind"),
        UniqueConstraint("user_id", "job_id", name="uq_applications_user_job"),
        Index("ix_applications_user_status", "user_id", "status", "updated_at"),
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
    profile_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("profiles.id", ondelete="SET NULL"),
        nullable=True,
    )
    resume_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("resumes.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="draft", server_default=text("'draft'")
    )
    provider_kind: Mapped[str] = mapped_column(
        String(32), nullable=False, default="guided_form", server_default=text("'guided_form'")
    )
    target_apply_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    answers_snapshot_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ApplicationApprovalLog(UUIDMixin, Base):
    """Append-only human approval & undo ledger guarded by DB trigger + HMAC digest."""

    __tablename__ = "application_approval_logs"
    __table_args__ = (
        CheckConstraint(APPROVAL_EVENT_TYPE_CHECK, name="ck_app_approval_logs_event_type"),
        Index("ix_app_approval_logs_app_time", "application_id", "approved_at"),
        Index("ix_app_approval_logs_user_time", "user_id", "approved_at"),
    )

    application_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("applications.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    profile_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("profiles.id", ondelete="SET NULL"),
        nullable=True,
    )
    resume_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("resumes.id", ondelete="SET NULL"),
        nullable=True,
    )
    target_apply_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload_hmac_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    explicit_consent_version: Mapped[str] = mapped_column(String(64), nullable=False)
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    approved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ApplicationEmailDispatch(UUIDMixin, TimestampMixin, Base):
    """Per-(user, job) frozen email draft & anti-spam/duplicate-send ledger."""

    __tablename__ = "application_email_dispatches"
    __table_args__ = (
        CheckConstraint(EMAIL_DISPATCH_SOURCE_CHECK, name="ck_app_email_dispatches_source"),
        CheckConstraint(
            "attachment_size_bytes IS NULL OR attachment_size_bytes > 0",
            name="ck_app_email_dispatches_att_size",
        ),
        CheckConstraint(EMAIL_DISPATCH_STATUS_CHECK, name="ck_app_email_dispatches_status"),
        UniqueConstraint("user_id", "job_id", name="uq_app_email_dispatches_user_job"),
        Index(
            "ix_app_email_dispatches_recipient_cooldown",
            "user_id",
            "recipient_email_norm",
            "created_at",
        ),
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
    application_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("applications.id", ondelete="CASCADE"),
        nullable=False,
    )
    recipient_email_norm: Mapped[str] = mapped_column(String(320), nullable=False)
    recipient_domain: Mapped[str] = mapped_column(String(255), nullable=False)
    recipient_source: Mapped[str] = mapped_column(String(32), nullable=False)
    recipient_unverified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    subject: Mapped[str] = mapped_column(String(250), nullable=False)
    body_text: Mapped[str] = mapped_column(Text, nullable=False)
    payload_hmac_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    attachment_resume_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("resumes.id", ondelete="SET NULL"),
        nullable=True,
    )
    attachment_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attachment_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    attachment_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="prepared", server_default=text("'prepared'")
    )
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    provider_message_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
