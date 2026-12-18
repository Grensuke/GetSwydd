"""Add saved_searches table and saved_search_match notification kind (HW-R1).

Revision ID: 0021_hw_r1_saved_searches
Revises: 0020_p2_m7_extension_pairing
Create Date: 2026-12-18 18:10:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0021_hw_r1_saved_searches"
down_revision: str | None = "0020_p2_m7_extension_pairing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_KIND_CHECK = "kind IN ('new_strong_match', 'deadline_reminder', 'daily_digest', 'saved_nudge')"
_NEW_KIND_CHECK = (
    "kind IN ('new_strong_match', 'deadline_reminder', 'daily_digest', "
    "'saved_nudge', 'saved_search_match')"
)


def upgrade() -> None:
    """Create saved_searches table and widen notifications.ck_notifications_kind."""
    op.create_table(
        "saved_searches",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("query_text", sa.String(length=400), nullable=False),
        sa.Column(
            "filters_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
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
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_saved_searches_user_created",
        "saved_searches",
        ["user_id", sa.text("created_at DESC")],
        unique=False,
    )
    op.create_index(
        "ix_saved_searches_active",
        "saved_searches",
        ["is_active"],
        unique=False,
        postgresql_where=sa.text("is_active = true"),
    )

    op.drop_constraint("ck_notifications_kind", "notifications", type_="check")
    op.create_check_constraint("ck_notifications_kind", "notifications", _NEW_KIND_CHECK)


def downgrade() -> None:
    """Remove saved_search_match notifications, restore CHECK, and drop saved_searches."""
    op.execute(sa.text("DELETE FROM notifications WHERE kind = 'saved_search_match'"))
    op.drop_constraint("ck_notifications_kind", "notifications", type_="check")
    op.create_check_constraint("ck_notifications_kind", "notifications", _OLD_KIND_CHECK)

    op.drop_index("ix_saved_searches_active", table_name="saved_searches")
    op.drop_index("ix_saved_searches_user_created", table_name="saved_searches")
    op.drop_table("saved_searches")
