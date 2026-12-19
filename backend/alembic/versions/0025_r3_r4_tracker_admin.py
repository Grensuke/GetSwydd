"""Add R3 tracker stages/reminders/interview_preps and R4 user roles/job_flags.

Revision ID: 0025_r3_r4_tracker_admin
Revises: 0024_hw_r2_literal_alias
Create Date: 2026-12-19 13:05:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0025_r3_r4_tracker_admin"
down_revision: str | None = "0024_hw_r2_literal_alias"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_NOTIF_KIND_CHECK = (
    "kind IN ('new_strong_match', 'deadline_reminder', 'daily_digest', "
    "'saved_nudge', 'saved_search_match')"
)
_NEW_NOTIF_KIND_CHECK = (
    "kind IN ('new_strong_match', 'deadline_reminder', 'daily_digest', "
    "'saved_nudge', 'saved_search_match', 'application_followup')"
)


def upgrade() -> None:
    """Create R3 tracker/prep tables, widen notifications, and add R4 roles & job_flags."""
    op.add_column(
        "users",
        sa.Column("role", sa.String(16), nullable=False, server_default=sa.text("'candidate'")),
    )
    op.create_check_constraint("ck_users_role", "users", "role IN ('candidate', 'admin')")
    op.create_index("ix_users_role", "users", ["role"])

    op.add_column(
        "user_job_status",
        sa.Column("tracker_stage", sa.String(16), nullable=True),
    )
    op.add_column(
        "user_job_status",
        sa.Column("tracker_updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "user_job_status",
        sa.Column("reminder_interval_days", sa.Integer(), nullable=True),
    )
    op.add_column(
        "user_job_status",
        sa.Column("last_reminded_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        "ck_user_job_status_tracker_stage",
        "user_job_status",
        (
            "tracker_stage IS NULL OR tracker_stage IN "
            "('saved', 'applied', 'interview', 'offer', 'rejected')"
        ),
    )
    op.create_check_constraint(
        "ck_user_job_status_reminder_days",
        "user_job_status",
        "reminder_interval_days IS NULL OR reminder_interval_days IN (3, 7, 14)",
    )

    op.create_table(
        "application_stage_events",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("jobs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("from_stage", sa.String(16), nullable=True),
        sa.Column("to_stage", sa.String(16), nullable=False),
        sa.Column(
            "at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            (
                "from_stage IS NULL OR from_stage IN "
                "('saved', 'applied', 'interview', 'offer', 'rejected')"
            ),
            name="ck_stage_events_from_stage",
        ),
        sa.CheckConstraint(
            "to_stage IN ('saved', 'applied', 'interview', 'offer', 'rejected')",
            name="ck_stage_events_to_stage",
        ),
    )
    op.create_index(
        "ix_stage_events_user_job_at",
        "application_stage_events",
        ["user_id", "job_id", sa.text("at DESC")],
    )
    op.create_index(
        "ix_stage_events_user_to_stage",
        "application_stage_events",
        ["user_id", "to_stage", sa.text("at DESC")],
    )

    op.execute(
        """
        UPDATE user_job_status
        SET tracker_stage = status,
            tracker_updated_at = updated_at,
            reminder_interval_days = CASE WHEN status = 'applied' THEN 7 ELSE NULL END
        WHERE status IN ('saved', 'applied')
        """
    )
    op.execute(
        """
        INSERT INTO application_stage_events (user_id, job_id, from_stage, to_stage, at)
        SELECT user_id, job_id, NULL, status, updated_at
        FROM user_job_status
        WHERE status IN ('saved', 'applied')
        """
    )

    op.create_table(
        "interview_preps",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("jobs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "profile_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("profile_hash", sa.String(64), nullable=False),
        sa.Column("job_hash", sa.String(64), nullable=False),
        sa.Column("prompt_version", sa.String(32), nullable=False),
        sa.Column("model", sa.String(96), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("used_fallback", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("fallback_reason", sa.String(255), nullable=True),
        sa.Column(
            "questions_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "facts_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "user_id",
            "job_id",
            "profile_hash",
            "job_hash",
            "prompt_version",
            name="uq_interview_preps_cache_key",
        ),
    )
    op.create_index(
        "ix_interview_preps_user_job",
        "interview_preps",
        ["user_id", "job_id", sa.text("updated_at DESC")],
    )

    op.create_table(
        "job_flags",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("jobs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "reported_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reason", sa.String(32), nullable=False),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default=sa.text("'open'")),
        sa.Column("resolution_action", sa.String(32), nullable=True),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column(
            "reviewed_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "reason IN ('expired', 'broken_link', 'spam_or_scam', 'wrong_location', 'other')",
            name="ck_job_flags_reason",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'resolved', 'dismissed')",
            name="ck_job_flags_status",
        ),
    )
    op.create_index(
        "uq_job_flags_open_user_job",
        "job_flags",
        ["job_id", "reported_by_user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open' AND reported_by_user_id IS NOT NULL"),
    )
    op.create_index(
        "ix_job_flags_status_created",
        "job_flags",
        ["status", sa.text("created_at DESC")],
    )
    op.create_index("ix_job_flags_job_id", "job_flags", ["job_id"])

    op.drop_constraint("ck_notifications_kind", "notifications", type_="check")
    op.create_check_constraint("ck_notifications_kind", "notifications", _NEW_NOTIF_KIND_CHECK)


def downgrade() -> None:
    """Revert R3/R4 schema additions cleanly."""
    op.execute("DELETE FROM notifications WHERE kind = 'application_followup'")
    op.drop_constraint("ck_notifications_kind", "notifications", type_="check")
    op.create_check_constraint("ck_notifications_kind", "notifications", _OLD_NOTIF_KIND_CHECK)

    op.drop_index("ix_job_flags_job_id", table_name="job_flags")
    op.drop_index("ix_job_flags_status_created", table_name="job_flags")
    op.drop_index("uq_job_flags_open_user_job", table_name="job_flags")
    op.drop_table("job_flags")

    op.drop_index("ix_interview_preps_user_job", table_name="interview_preps")
    op.drop_table("interview_preps")

    op.drop_index("ix_stage_events_user_to_stage", table_name="application_stage_events")
    op.drop_index("ix_stage_events_user_job_at", table_name="application_stage_events")
    op.drop_table("application_stage_events")

    op.drop_constraint("ck_user_job_status_reminder_days", "user_job_status", type_="check")
    op.drop_constraint("ck_user_job_status_tracker_stage", "user_job_status", type_="check")
    op.drop_column("user_job_status", "last_reminded_at")
    op.drop_column("user_job_status", "reminder_interval_days")
    op.drop_column("user_job_status", "tracker_updated_at")
    op.drop_column("user_job_status", "tracker_stage")

    op.drop_index("ix_users_role", table_name="users")
    op.drop_constraint("ck_users_role", "users", type_="check")
    op.drop_column("users", "role")
