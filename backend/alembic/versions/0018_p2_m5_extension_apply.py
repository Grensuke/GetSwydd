"""Expand extension_tokens scopes for P2-M5 Apply Kit and add shared token budget counters.

Revision ID: 0018_p2_m5_extension_apply
Revises: 0017_p2_m4b_apply_kit
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018_p2_m5_extension_apply"
down_revision: str | Sequence[str] | None = "0017_p2_m4b_apply_kit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Expand extension token scopes and add shared token reservation columns."""
    op.drop_constraint("ck_extension_tokens_scopes", "extension_tokens", type_="check")
    op.create_check_constraint(
        "ck_extension_tokens_scopes",
        "extension_tokens",
        "cardinality(scopes) >= 1 AND "
        "scopes <@ ARRAY['capture:write', 'apply:read', 'apply:confirm']::text[]",
    )

    op.add_column(
        "llm_daily_budgets",
        sa.Column(
            "reserved_tokens",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.add_column(
        "llm_daily_budgets",
        sa.Column(
            "spent_tokens",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.create_check_constraint(
        "ck_llm_daily_budgets_res_tok_nonneg",
        "llm_daily_budgets",
        "reserved_tokens >= 0",
    )
    op.create_check_constraint(
        "ck_llm_daily_budgets_spent_tok_nonneg",
        "llm_daily_budgets",
        "spent_tokens >= 0",
    )

    op.add_column(
        "llm_budget_reservations",
        sa.Column(
            "reserved_tokens",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.add_column(
        "llm_budget_reservations",
        sa.Column("actual_tokens", sa.Integer(), nullable=True),
    )
    op.create_check_constraint(
        "ck_llm_resv_tokens_nonneg",
        "llm_budget_reservations",
        "reserved_tokens >= 0",
    )
    op.create_check_constraint(
        "ck_llm_resv_actual_tokens_nonneg",
        "llm_budget_reservations",
        "actual_tokens IS NULL OR actual_tokens >= 0",
    )


def downgrade() -> None:
    """Restore capture:write-only scope check and drop token budget reservation columns."""
    op.drop_constraint("ck_llm_resv_actual_tokens_nonneg", "llm_budget_reservations", type_="check")
    op.drop_constraint("ck_llm_resv_tokens_nonneg", "llm_budget_reservations", type_="check")
    op.drop_column("llm_budget_reservations", "actual_tokens")
    op.drop_column("llm_budget_reservations", "reserved_tokens")

    op.drop_constraint("ck_llm_daily_budgets_spent_tok_nonneg", "llm_daily_budgets", type_="check")
    op.drop_constraint("ck_llm_daily_budgets_res_tok_nonneg", "llm_daily_budgets", type_="check")
    op.drop_column("llm_daily_budgets", "spent_tokens")
    op.drop_column("llm_daily_budgets", "reserved_tokens")

    op.execute(
        "UPDATE extension_tokens SET scopes = ARRAY['capture:write']::text[] "
        "WHERE NOT (scopes <@ ARRAY['capture:write']::text[])"
    )
    op.drop_constraint("ck_extension_tokens_scopes", "extension_tokens", type_="check")
    op.create_check_constraint(
        "ck_extension_tokens_scopes",
        "extension_tokens",
        "cardinality(scopes) >= 1 AND scopes <@ ARRAY['capture:write']::text[]",
    )
