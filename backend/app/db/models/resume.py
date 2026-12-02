"""SQLAlchemy ORM model for uploaded resumes and extracted text."""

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

from app.db.base import Base


class Resume(Base):
    """Uploaded student resume version with extracted text and processing state."""

    __tablename__ = "resumes"
    __table_args__ = (
        CheckConstraint("size_bytes > 0", name="ck_resumes_size_positive"),
        CheckConstraint("version_number >= 1", name="ck_resumes_version_positive"),
        CheckConstraint(
            "extraction_method IS NULL OR extraction_method IN "
            "('pdfplumber', 'docx', 'multimodal')",
            name="ck_resumes_extraction_method",
        ),
        CheckConstraint(
            "status IN ('uploaded', 'parsing', 'parsed', 'needs_review', 'confirmed', 'failed')",
            name="ck_resumes_status",
        ),
        UniqueConstraint("user_id", "file_sha256", name="uq_resumes_user_sha256"),
        UniqueConstraint("user_id", "version_number", name="uq_resumes_user_version"),
        Index(
            "uq_resumes_one_active_per_user",
            "user_id",
            unique=True,
            postgresql_where=text("is_active = TRUE"),
        ),
        Index("ix_resumes_user_uploaded", "user_id", "uploaded_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    extracted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    extracted_links: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    extraction_method: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="uploaded",
        server_default=text("'uploaded'"),
    )
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    parse_generation_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    version_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("FALSE"),
    )
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
