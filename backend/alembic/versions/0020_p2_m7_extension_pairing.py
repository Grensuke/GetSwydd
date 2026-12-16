"""Add extension_pairing_codes for single-use 8-char extension pairing with lockout.

Revision ID: 0020_p2_m7_extension_pairing
Revises: 0019_p2_m6a_gmail_drafts
Create Date: 2026-12-16 15:10:00+05:30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0020_p2_m7_extension_pairing"
down_revision: str | None = "0019_p2_m6a_gmail_drafts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create extension_pairing_codes table (hashed 8-char single-use pairing codes)."""
    op.create_table(
        "extension_pairing_codes",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "name",
            sa.String(length=80),
            server_default="Chrome Extension",
            nullable=False,
        ),
        sa.Column(
            "scopes",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{capture:write}'::text[]"),
            nullable=False,
        ),
        sa.Column("expires_days", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "cardinality(scopes) >= 1 AND "
            "scopes <@ ARRAY['capture:write', 'apply:read', 'apply:confirm']::text[]",
            name="ck_extension_pairing_scopes",
        ),
        sa.CheckConstraint(
            "expires_days >= 1 AND expires_days <= 14",
            name="ck_extension_pairing_days",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_extension_pairing_hash",
        "extension_pairing_codes",
        ["code_hash"],
        unique=True,
    )
    op.create_index(
        "ix_extension_pairing_user_active",
        "extension_pairing_codes",
        ["user_id", "used_at", "revoked_at", "expires_at"],
        unique=False,
    )


def downgrade() -> None:
    """Drop extension_pairing_codes cleanly."""
    op.drop_index("ix_extension_pairing_user_active", table_name="extension_pairing_codes")
    op.drop_index("uq_extension_pairing_hash", table_name="extension_pairing_codes")
    op.drop_table("extension_pairing_codes")
