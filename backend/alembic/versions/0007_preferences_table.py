"""Add per-user preferences table with constraints.

Revision ID: 0007_preferences_table
Revises: 0006_llm_daily_budgets
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007_preferences_table"
down_revision: str | Sequence[str] | None = "0006_llm_daily_budgets"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create preferences table."""
    op.create_table(
        "preferences",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "opportunity_types",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{internship,job}'::text[]"),
            nullable=False,
        ),
        sa.Column(
            "desired_roles",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column(
            "locations",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column("remote_ok", sa.Boolean(), server_default=sa.text("TRUE"), nullable=False),
        sa.Column("min_stipend_inr", sa.Integer(), nullable=True),
        sa.Column("min_salary_inr", sa.Integer(), nullable=True),
        sa.Column("graduation_year", sa.Integer(), nullable=True),
        sa.Column(
            "notification_channels",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{inapp,email}'::text[]"),
            nullable=False,
        ),
        sa.Column(
            "digest_time_local",
            sa.Time(),
            server_default=sa.text("'08:00:00'::time"),
            nullable=False,
        ),
        sa.Column(
            "deadline_reminder_days",
            postgresql.ARRAY(sa.Integer()),
            server_default=sa.text("'{3,1}'::integer[]"),
            nullable=False,
        ),
        sa.Column("quiet_hours_start", sa.Time(), nullable=True),
        sa.Column("quiet_hours_end", sa.Time(), nullable=True),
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
        sa.CheckConstraint(
            "cardinality(opportunity_types) >= 1 AND "
            "opportunity_types <@ ARRAY['internship', 'job']::text[]",
            name="ck_preferences_opportunity_types",
        ),
        sa.CheckConstraint(
            "notification_channels <@ ARRAY['inapp', 'email']::text[]",
            name="ck_preferences_notification_channels",
        ),
        sa.CheckConstraint(
            "min_stipend_inr IS NULL OR min_stipend_inr >= 0",
            name="ck_preferences_min_stipend",
        ),
        sa.CheckConstraint(
            "min_salary_inr IS NULL OR min_salary_inr >= 0",
            name="ck_preferences_min_salary",
        ),
        sa.CheckConstraint(
            "graduation_year IS NULL OR (graduation_year >= 2000 AND graduation_year <= 2045)",
            name="ck_preferences_grad_year",
        ),
        sa.CheckConstraint(
            "deadline_reminder_days <@ ARRAY[1, 2, 3, 5, 7]::integer[]",
            name="ck_preferences_reminder_days",
        ),
        sa.CheckConstraint(
            "(quiet_hours_start IS NULL) = (quiet_hours_end IS NULL)",
            name="ck_preferences_quiet_hours_pair",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", name="uq_preferences_user_id"),
    )


def downgrade() -> None:
    """Drop preferences table cleanly."""
    op.drop_table("preferences")
