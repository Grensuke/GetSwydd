"""Create extension_tokens table for scoped Chrome MV3 extension authentication."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0015_p2_m3_extension_tokens"
down_revision: str | None = "0014_p2_m2_student_capture"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create extension_tokens table with SHA-256 hash index and scope check."""
    op.create_table(
        "extension_tokens",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "name",
            sa.String(length=80),
            server_default=sa.text("'Chrome Extension'"),
            nullable=False,
        ),
        sa.Column("token_prefix", sa.String(length=16), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "scopes",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{capture:write}'::text[]"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "cardinality(scopes) >= 1 AND scopes <@ ARRAY['capture:write']::text[]",
            name="ck_extension_tokens_scopes",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("uq_extension_tokens_hash", "extension_tokens", ["token_hash"], unique=True)
    op.create_index(
        "ix_extension_tokens_user_active",
        "extension_tokens",
        ["user_id", "revoked_at", "expires_at"],
    )


def downgrade() -> None:
    """Drop extension_tokens indexes and table."""
    op.drop_index("ix_extension_tokens_user_active", table_name="extension_tokens")
    op.drop_index("uq_extension_tokens_hash", table_name="extension_tokens")
    op.drop_table("extension_tokens")
