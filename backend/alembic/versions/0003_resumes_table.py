"""Add resumes table for M2 upload and text extraction.

Revision ID: 0003_resumes_table
Revises: 0002_auth_tables
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_resumes_table"
down_revision: str | Sequence[str] | None = "0002_auth_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create resumes table, constraints, and indexes."""
    op.create_table(
        "resumes",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=False),
        sa.Column("storage_key", sa.String(length=255), nullable=False),
        sa.Column("file_sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("extracted_text", sa.Text(), nullable=True),
        sa.Column("extraction_method", sa.String(length=32), nullable=True),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'uploaded'"),
            nullable=False,
        ),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("version_number", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("FALSE"), nullable=False),
        sa.Column(
            "uploaded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("size_bytes > 0", name="ck_resumes_size_positive"),
        sa.CheckConstraint("version_number >= 1", name="ck_resumes_version_positive"),
        sa.CheckConstraint(
            "extraction_method IS NULL OR extraction_method IN "
            "('pdfplumber', 'docx', 'multimodal')",
            name="ck_resumes_extraction_method",
        ),
        sa.CheckConstraint(
            "status IN ('uploaded', 'parsing', 'parsed', 'needs_review', 'confirmed', 'failed')",
            name="ck_resumes_status",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("storage_key"),
        sa.UniqueConstraint("user_id", "file_sha256", name="uq_resumes_user_sha256"),
        sa.UniqueConstraint("user_id", "version_number", name="uq_resumes_user_version"),
    )
    op.create_index(
        "uq_resumes_one_active_per_user",
        "resumes",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("is_active = TRUE"),
    )
    op.create_index("ix_resumes_user_uploaded", "resumes", ["user_id", "uploaded_at"])


def downgrade() -> None:
    """Drop resumes table and indexes."""
    op.drop_index("ix_resumes_user_uploaded", table_name="resumes")
    op.drop_index(
        "uq_resumes_one_active_per_user",
        table_name="resumes",
        postgresql_where=sa.text("is_active = TRUE"),
    )
    op.drop_table("resumes")
