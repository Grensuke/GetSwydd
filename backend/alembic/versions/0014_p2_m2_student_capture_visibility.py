"""Add visibility, owner_user_id, nullable apply_url, and user_provided deadline_source."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0014_p2_m2_student_capture"
down_revision: str | None = "0013_p2_m1_source_policy_origin"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_DEADLINE_CHECK = "deadline_source IN ('source_field', 'llm_extracted', 'none')"
_NEW_DEADLINE_CHECK = (
    "deadline_source IN ('source_field', 'llm_extracted', 'user_provided', 'none')"
)
_VISIBILITY_CHECK = "visibility IN ('shared', 'private')"
_PRIVATE_OWNER_CHECK = "(visibility <> 'private' OR owner_user_id IS NOT NULL)"


def upgrade() -> None:
    """Add private job visibility/ownership columns, nullable apply_url, and audit index."""
    op.add_column(
        "jobs",
        sa.Column(
            "visibility",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'shared'"),
        ),
    )
    op.add_column(
        "jobs",
        sa.Column(
            "owner_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    op.alter_column(
        "jobs",
        "apply_url",
        existing_type=sa.String(length=1000),
        nullable=True,
    )

    op.create_check_constraint("ck_jobs_visibility", "jobs", _VISIBILITY_CHECK)
    op.create_check_constraint("ck_jobs_private_owner", "jobs", _PRIVATE_OWNER_CHECK)

    op.drop_constraint("ck_jobs_deadline_source", "jobs", type_="check")
    op.create_check_constraint("ck_jobs_deadline_source", "jobs", _NEW_DEADLINE_CHECK)

    op.create_index("ix_jobs_visibility_active", "jobs", ["visibility", "is_active"])
    op.create_index(
        "ix_jobs_owner_active",
        "jobs",
        ["owner_user_id", "is_active"],
        postgresql_where=sa.text("owner_user_id IS NOT NULL"),
    )
    op.create_index(
        "ix_audit_events_user_event_created",
        "audit_events",
        ["user_id", "event", "created_at"],
    )


def downgrade() -> None:
    """Remove private capture columns/indexes and restore pre-0014 jobs schema."""
    op.drop_index("ix_audit_events_user_event_created", table_name="audit_events")
    op.drop_index("ix_jobs_owner_active", table_name="jobs")
    op.drop_index("ix_jobs_visibility_active", table_name="jobs")

    op.execute(sa.text("DELETE FROM jobs WHERE visibility = 'private'"))
    op.execute(sa.text("UPDATE jobs SET deadline_source = 'none' WHERE deadline_source = 'user_provided'"))
    op.execute(sa.text("UPDATE jobs SET apply_url = '' WHERE apply_url IS NULL"))

    op.drop_constraint("ck_jobs_deadline_source", "jobs", type_="check")
    op.create_check_constraint("ck_jobs_deadline_source", "jobs", _OLD_DEADLINE_CHECK)

    op.drop_constraint("ck_jobs_private_owner", "jobs", type_="check")
    op.drop_constraint("ck_jobs_visibility", "jobs", type_="check")

    op.alter_column(
        "jobs",
        "apply_url",
        existing_type=sa.String(length=1000),
        nullable=False,
    )
    op.drop_column("jobs", "owner_user_id")
    op.drop_column("jobs", "visibility")
