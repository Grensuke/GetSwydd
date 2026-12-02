"""Add shared DB LLM daily budget tables and ensure profile active-requires-confirmed check.

Revision ID: 0006_llm_daily_budgets
Revises: 0005_profiles_skills_llm_calls
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006_llm_daily_budgets"
down_revision: str | Sequence[str] | None = "0005_profiles_skills_llm_calls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create PostgreSQL tables for atomic cross-worker LLM daily budget reservations."""
    # Backstop for environments that upgraded 0005 prior to adding the check inline.
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint
                    WHERE conname = 'ck_profiles_active_requires_confirmed'
                ) THEN
                    ALTER TABLE profiles
                    ADD CONSTRAINT ck_profiles_active_requires_confirmed
                    CHECK (NOT is_active OR confirmed_by_user);
                END IF;
            END $$;
            """
        )
    )

    op.create_table(
        "llm_daily_budgets",
        sa.Column("utc_day", sa.Date(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column(
            "reserved_usd",
            sa.Numeric(precision=12, scale=6),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "spent_usd",
            sa.Numeric(precision=12, scale=6),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("reserved_usd >= 0", name="ck_llm_daily_budgets_reserved_nonneg"),
        sa.CheckConstraint("spent_usd >= 0", name="ck_llm_daily_budgets_spent_nonneg"),
        sa.PrimaryKeyConstraint("utc_day", "provider"),
    )

    op.create_table(
        "llm_budget_reservations",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("utc_day", sa.Date(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("reserved_usd", sa.Numeric(precision=12, scale=6), nullable=False),
        sa.Column("actual_usd", sa.Numeric(precision=12, scale=6), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("reserved_usd >= 0", name="ck_llm_resv_reserved_nonneg"),
        sa.CheckConstraint(
            "actual_usd IS NULL OR actual_usd >= 0",
            name="ck_llm_resv_actual_nonneg",
        ),
        sa.CheckConstraint(
            "status IN ('reserved', 'settled', 'released')",
            name="ck_llm_resv_status",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_llm_budget_reservations_day_prov_status",
        "llm_budget_reservations",
        ["utc_day", "provider", "status", "expires_at"],
        unique=False,
    )


def downgrade() -> None:
    """Drop shared LLM budget ledger tables."""
    op.drop_index("ix_llm_budget_reservations_day_prov_status", table_name="llm_budget_reservations")
    op.drop_table("llm_budget_reservations")
    op.drop_table("llm_daily_budgets")
