"""User, auth token, and audit event ORM models."""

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
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDMixin


class User(UUIDMixin, TimestampMixin, Base):
    """Registered student user account."""

    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, server_default="Asia/Kolkata")
    role: Mapped[str] = mapped_column(
        String(16), nullable=False, default="candidate", server_default=text("'candidate'")
    )
    ui_language: Mapped[str] = mapped_column(
        String(8), nullable=False, default="en", server_default=text("'en'")
    )
    onboarding_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    email_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    consent_version: Mapped[str] = mapped_column(String(32), nullable=False)
    consent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    failed_logins: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notification_baseline_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    tokens: Mapped[list["AuthToken"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    extension_tokens: Mapped[list["ExtensionToken"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    extension_pairing_codes: Mapped[list["ExtensionPairingCode"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint("role IN ('candidate', 'admin')", name="ck_users_role"),
        CheckConstraint("ui_language IN ('en', 'te', 'hi')", name="ck_users_ui_language"),
        Index("uq_users_email_lower", text("LOWER(email)"), unique=True),
        Index("ix_users_active", "is_active"),
        Index("ix_users_role", "role"),
    )


class AuthToken(UUIDMixin, Base):
    """Hashed single-use email verification, password reset, and rotating refresh tokens."""

    __tablename__ = "auth_tokens"

    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    family_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    user: Mapped[User] = relationship(back_populates="tokens")

    __table_args__ = (
        CheckConstraint(
            "kind IN ('verify_email', 'reset_password', 'refresh')",
            name="ck_auth_tokens_kind",
        ),
        Index("uq_auth_tokens_hash", "token_hash", unique=True),
        Index("ix_auth_tokens_user_kind", "user_id", "kind"),
        Index("ix_auth_tokens_family", "family_id"),
        Index("ix_auth_tokens_expires", "expires_at"),
    )


class AuditEvent(UUIDMixin, Base):
    """Append-only security and lifecycle audit log (IDs/counts only, zero PII)."""

    __tablename__ = "audit_events"

    user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    event: Mapped[str] = mapped_column(String(64), nullable=False)
    meta_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        Index("ix_audit_events_user_created", "user_id", text("created_at DESC")),
        Index("ix_audit_events_event", "event", text("created_at DESC")),
        Index("ix_audit_events_user_event_created", "user_id", "event", "created_at"),
    )


class ExtensionToken(UUIDMixin, Base):
    """Scoped bearer tokens for browser extension capture routes (SHA-256 hash at rest)."""

    __tablename__ = "extension_tokens"

    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False, server_default="Chrome Extension")
    token_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    scopes: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{capture:write}'::text[]")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    user: Mapped[User] = relationship(back_populates="extension_tokens")

    __table_args__ = (
        CheckConstraint(
            "cardinality(scopes) >= 1 AND "
            "scopes <@ ARRAY['capture:write', 'apply:read', 'apply:confirm']::text[]",
            name="ck_extension_tokens_scopes",
        ),
        Index("uq_extension_tokens_hash", "token_hash", unique=True),
        Index("ix_extension_tokens_user_active", "user_id", "revoked_at", "expires_at"),
    )


class ExtensionPairingCode(UUIDMixin, Base):
    """Single-use hashed 8-character pairing code for seamless Chrome extension onboarding."""

    __tablename__ = "extension_pairing_codes"

    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False, server_default="Chrome Extension")
    scopes: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{capture:write}'::text[]")
    )
    expires_days: Mapped[int] = mapped_column(Integer, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    user: Mapped[User] = relationship(back_populates="extension_pairing_codes")

    __table_args__ = (
        CheckConstraint(
            "cardinality(scopes) >= 1 AND "
            "scopes <@ ARRAY['capture:write', 'apply:read', 'apply:confirm']::text[]",
            name="ck_extension_pairing_scopes",
        ),
        CheckConstraint(
            "expires_days >= 1 AND expires_days <= 14",
            name="ck_extension_pairing_days",
        ),
        Index("uq_extension_pairing_hash", "code_hash", unique=True),
        Index("ix_extension_pairing_user_active", "user_id", "used_at", "revoked_at", "expires_at"),
    )
