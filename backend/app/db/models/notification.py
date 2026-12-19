"""SQLAlchemy ORM model for persistent in-app and email notifications."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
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

NOTIFICATION_KIND_CHECK = (
    "kind IN ('new_strong_match', 'deadline_reminder', 'daily_digest', "
    "'saved_nudge', 'saved_search_match', 'application_followup')"
)
NOTIFICATION_CHANNEL_CHECK = "channel IN ('inapp', 'email')"
NOTIFICATION_STATUS_CHECK = "status IN ('pending', 'sent', 'failed', 'skipped')"


class Notification(UUIDMixin, TimestampMixin, Base):
    """Idempotent per-user notification record across in-app and email channels."""

    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint(NOTIFICATION_KIND_CHECK, name="ck_notifications_kind"),
        CheckConstraint(NOTIFICATION_CHANNEL_CHECK, name="ck_notifications_channel"),
        CheckConstraint(NOTIFICATION_STATUS_CHECK, name="ck_notifications_status"),
        CheckConstraint("attempts >= 0", name="ck_notifications_attempts_nonneg"),
        UniqueConstraint("dedupe_key", name="uq_notifications_dedupe_key"),
        Index(
            "ix_notifications_user_inapp",
            "user_id",
            "channel",
            text("created_at DESC"),
        ),
        Index(
            "ix_notifications_user_unread",
            "user_id",
            "read_at",
            postgresql_where=text("channel = 'inapp' AND status = 'sent'"),
        ),
        Index(
            "ix_notifications_pending_due",
            "status",
            "scheduled_for",
            "next_retry_at",
            postgresql_where=text("status = 'pending'"),
        ),
    )

    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    job_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="SET NULL"),
        nullable=True,
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    channel: Mapped[str] = mapped_column(String(16), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(255), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default="pending"
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    scheduled_for: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
