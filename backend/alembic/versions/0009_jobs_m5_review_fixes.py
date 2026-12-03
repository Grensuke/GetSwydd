"""Add job_sources purge/drop-tracking columns and jobs.description_truncated.

Revision ID: 0009_jobs_m5_review_fixes
Revises: 0008_jobs_ingestion
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_jobs_m5_review_fixes"
down_revision: str | Sequence[str] | None = "0008_jobs_ingestion"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add purge lock, consecutive drop counter, and description truncation flag."""
    op.add_column("job_sources", sa.Column("purged_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "job_sources",
        sa.Column(
            "consecutive_drop_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_job_sources_drop_count_nonneg",
        "job_sources",
        "consecutive_drop_count >= 0",
    )

    op.add_column(
        "jobs",
        sa.Column(
            "description_truncated",
            sa.Boolean(),
            server_default=sa.text("FALSE"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Revert M5 review columns cleanly."""
    op.drop_column("jobs", "description_truncated")
    op.drop_constraint("ck_job_sources_drop_count_nonneg", "job_sources", type_="check")
    op.drop_column("job_sources", "consecutive_drop_count")
    op.drop_column("job_sources", "purged_at")
