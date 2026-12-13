"""Add source policy origin/source_label fields on jobs and user_capture source kind."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013_p2_m1_source_policy_origin"
down_revision: str | None = "0012_m8_notifications_table"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_KIND_CHECK = "kind IN ('adzuna', 'greenhouse', 'lever', 'manual_csv')"
_NEW_KIND_CHECK = "kind IN ('adzuna', 'greenhouse', 'lever', 'manual_csv', 'user_capture')"
_ORIGIN_CHECK = "origin IN ('official_api', 'user_capture', 'manual_csv')"


def upgrade() -> None:
    """Extend job_sources.kind and add backfilled origin and source_label columns to jobs."""
    op.drop_constraint("ck_job_sources_kind", "job_sources", type_="check")
    op.create_check_constraint("ck_job_sources_kind", "job_sources", _NEW_KIND_CHECK)

    op.add_column("jobs", sa.Column("origin", sa.String(length=32), nullable=True))
    op.add_column("jobs", sa.Column("source_label", sa.String(length=120), nullable=True))

    op.execute(
        sa.text(
            """
            UPDATE jobs AS j
            SET
                origin = CASE
                    WHEN js.kind = 'manual_csv' THEN 'manual_csv'
                    WHEN js.kind = 'user_capture' THEN 'user_capture'
                    ELSE 'official_api'
                END,
                source_label = CASE
                    WHEN js.kind = 'adzuna'
                        THEN COALESCE(NULLIF(j.source_attribution, ''), 'Jobs by Adzuna')
                    WHEN js.kind = 'user_capture' THEN 'Added by you'
                    ELSE NULL
                END
            FROM job_sources AS js
            WHERE j.source_id = js.id
            """
        )
    )
    op.execute(sa.text("UPDATE jobs SET origin = 'official_api' WHERE origin IS NULL"))

    op.alter_column(
        "jobs",
        "origin",
        existing_type=sa.String(length=32),
        nullable=False,
        server_default=sa.text("'official_api'"),
    )
    op.create_check_constraint("ck_jobs_origin", "jobs", _ORIGIN_CHECK)


def downgrade() -> None:
    """Remove origin/source_label columns and revert job_sources.kind CHECK constraint."""
    op.drop_constraint("ck_jobs_origin", "jobs", type_="check")
    op.drop_column("jobs", "source_label")
    op.drop_column("jobs", "origin")

    op.drop_constraint("ck_job_sources_kind", "job_sources", type_="check")
    op.create_check_constraint("ck_job_sources_kind", "job_sources", _OLD_KIND_CHECK)
