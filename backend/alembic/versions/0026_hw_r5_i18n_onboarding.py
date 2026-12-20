"""Add users.ui_language and users.onboarding_completed_at for R5 i18n and onboarding.

Revision ID: 0026_hw_r5_i18n_onboarding
Revises: 0025_r3_r4_tracker_admin
Create Date: 2026-12-20 07:55:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026_hw_r5_i18n_onboarding"
down_revision: str | None = "0025_r3_r4_tracker_admin"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add users.ui_language ('en'|'te'|'hi') and users.onboarding_completed_at."""
    op.add_column(
        "users",
        sa.Column("ui_language", sa.String(8), nullable=False, server_default=sa.text("'en'")),
    )
    op.create_check_constraint(
        "ck_users_ui_language",
        "users",
        "ui_language IN ('en', 'te', 'hi')",
    )
    op.add_column(
        "users",
        sa.Column("onboarding_completed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    """Remove users.onboarding_completed_at and users.ui_language cleanly."""
    op.drop_column("users", "onboarding_completed_at")
    op.drop_constraint("ck_users_ui_language", "users", type_="check")
    op.drop_column("users", "ui_language")
