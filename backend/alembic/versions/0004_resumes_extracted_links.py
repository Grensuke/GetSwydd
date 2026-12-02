"""Add extracted_links JSONB column to resumes table.

Revision ID: 0004_resumes_extracted_links
Revises: 0003_resumes_table
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_resumes_extracted_links"
down_revision: str | Sequence[str] | None = "0003_resumes_table"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add nullable extracted_links JSONB column to resumes."""
    op.add_column(
        "resumes",
        sa.Column("extracted_links", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    """Remove extracted_links column from resumes."""
    op.drop_column("resumes", "extracted_links")
