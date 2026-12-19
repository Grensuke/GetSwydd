"""Add structured_resume_json, status_message, and first_pass_failure_rate to tailored_documents.

Revision ID: 0023_hw_r2_tailoring_structured
Revises: 0022_hw_r2_tailored_documents
Create Date: 2026-12-19 08:45:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0023_hw_r2_tailoring_structured"
down_revision: str | None = "0022_hw_r2_tailored_documents"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add structured ATS resume payload and score-invariant metadata columns."""
    op.add_column(
        "tailored_documents",
        sa.Column("structured_resume_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "tailored_documents",
        sa.Column(
            "no_improvement_possible",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
    )
    op.add_column(
        "tailored_documents",
        sa.Column("status_message", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "tailored_documents",
        sa.Column(
            "first_pass_failure_rate",
            sa.Float(),
            nullable=False,
            server_default=sa.text("0.0"),
        ),
    )


def downgrade() -> None:
    """Drop structured ATS resume payload and score-invariant metadata columns."""
    op.drop_column("tailored_documents", "first_pass_failure_rate")
    op.drop_column("tailored_documents", "status_message")
    op.drop_column("tailored_documents", "no_improvement_possible")
    op.drop_column("tailored_documents", "structured_resume_json")
