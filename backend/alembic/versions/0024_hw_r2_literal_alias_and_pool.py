"""Add primary literal counts and secondary alias metrics to tailored_documents.

Revision ID: 0024_hw_r2_literal_alias_and_pool
Revises: 0023_hw_r2_tailoring_structured
Create Date: 2026-12-19 10:35:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0024_hw_r2_literal_alias"
down_revision: str | None = "0023_hw_r2_tailoring_structured"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add literal count columns, newly_matched_keywords, and secondary alias metrics."""
    op.add_column(
        "tailored_documents",
        sa.Column("ats_alias_before", sa.Float(), nullable=False, server_default=sa.text("0.0")),
    )
    op.add_column(
        "tailored_documents",
        sa.Column("ats_alias_after", sa.Float(), nullable=False, server_default=sa.text("0.0")),
    )
    op.add_column(
        "tailored_documents",
        sa.Column(
            "matched_count_before", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
    )
    op.add_column(
        "tailored_documents",
        sa.Column("matched_count_after", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column(
        "tailored_documents",
        sa.Column(
            "total_keywords_count", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
    )
    op.add_column(
        "tailored_documents",
        sa.Column(
            "alias_matched_count_before", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
    )
    op.add_column(
        "tailored_documents",
        sa.Column(
            "alias_matched_count_after", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
    )
    op.add_column(
        "tailored_documents",
        sa.Column(
            "newly_matched_keywords",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "tailored_documents",
        sa.Column(
            "alias_matched_before",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "tailored_documents",
        sa.Column(
            "alias_matched_after",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "tailored_documents",
        sa.Column(
            "alias_missing_after",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )


def downgrade() -> None:
    """Drop literal count columns, newly_matched_keywords, and secondary alias metrics."""
    op.drop_column("tailored_documents", "alias_missing_after")
    op.drop_column("tailored_documents", "alias_matched_after")
    op.drop_column("tailored_documents", "alias_matched_before")
    op.drop_column("tailored_documents", "newly_matched_keywords")
    op.drop_column("tailored_documents", "alias_matched_count_after")
    op.drop_column("tailored_documents", "alias_matched_count_before")
    op.drop_column("tailored_documents", "total_keywords_count")
    op.drop_column("tailored_documents", "matched_count_after")
    op.drop_column("tailored_documents", "matched_count_before")
    op.drop_column("tailored_documents", "ats_alias_after")
    op.drop_column("tailored_documents", "ats_alias_before")
