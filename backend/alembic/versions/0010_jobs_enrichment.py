"""Add M6 job enrichment state, preferred_skills, attempts, and embedding version columns.

Revision ID: 0010_jobs_enrichment
Revises: 0009_jobs_m5_review_fixes
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010_jobs_enrichment"
down_revision: str | Sequence[str] | None = "0009_jobs_m5_review_fixes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add preferred_skills, enrichment tracking/attempts, and embedding metadata on jobs."""
    op.add_column(
        "jobs",
        sa.Column(
            "preferred_skills",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
    )
    op.add_column(
        "jobs",
        sa.Column("enrichment_content_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "jobs",
        sa.Column("enriched_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "jobs",
        sa.Column("enrichment_model", sa.String(length=96), nullable=True),
    )
    op.add_column(
        "jobs",
        sa.Column("enrichment_prompt_version", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "jobs",
        sa.Column(
            "enrichment_attempts",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.add_column(
        "jobs",
        sa.Column("enrichment_error", sa.Text(), nullable=True),
    )
    op.add_column(
        "jobs",
        sa.Column("embedding_content_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "jobs",
        sa.Column("embedding_dim", sa.Integer(), nullable=True),
    )
    op.create_check_constraint(
        "ck_jobs_enrichment_attempts_nonneg",
        "jobs",
        "enrichment_attempts >= 0",
    )
    op.create_check_constraint(
        "ck_jobs_embedding_dim_pos",
        "jobs",
        "embedding_dim IS NULL OR embedding_dim > 0",
    )
    op.create_index(
        "ix_jobs_active_enrichment",
        "jobs",
        ["is_active", "enrichment_content_hash", "enrichment_attempts"],
        unique=False,
    )


def downgrade() -> None:
    """Revert M6 enrichment and embedding tracking columns cleanly."""
    op.drop_index("ix_jobs_active_enrichment", table_name="jobs")
    op.drop_constraint("ck_jobs_embedding_dim_pos", "jobs", type_="check")
    op.drop_constraint("ck_jobs_enrichment_attempts_nonneg", "jobs", type_="check")
    op.drop_column("jobs", "embedding_dim")
    op.drop_column("jobs", "embedding_content_hash")
    op.drop_column("jobs", "enrichment_error")
    op.drop_column("jobs", "enrichment_attempts")
    op.drop_column("jobs", "enrichment_prompt_version")
    op.drop_column("jobs", "enrichment_model")
    op.drop_column("jobs", "enriched_at")
    op.drop_column("jobs", "enrichment_content_hash")
    op.drop_column("jobs", "preferred_skills")
