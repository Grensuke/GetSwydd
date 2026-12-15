"""Create application_answers, applications, and append-only application_approval_logs.

Revision ID: 0017_p2_m4b_apply_kit
Revises: 0016_p2_m4_local_embedding_dim
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0017_p2_m4b_apply_kit"
down_revision: str | Sequence[str] | None = "0016_p2_m4_local_embedding_dim"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create Apply Kit tables and DB-level append-only trigger allowing erasure cascades."""
    op.create_table(
        "application_answers",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("phone_encrypted", sa.Text(), nullable=True),
        sa.Column("mailing_address_encrypted", sa.Text(), nullable=True),
        sa.Column("custom_answers_encrypted", sa.Text(), nullable=True),
        sa.Column("city", sa.String(length=120), nullable=True),
        sa.Column("postal_code", sa.String(length=16), nullable=True),
        sa.Column("work_authorization", sa.String(length=64), nullable=True),
        sa.Column("work_authorization_note", sa.String(length=200), nullable=True),
        sa.Column("notice_period_days", sa.Integer(), nullable=True),
        sa.Column("earliest_join_date", sa.Date(), nullable=True),
        sa.Column("willing_to_relocate", sa.Boolean(), nullable=True),
        sa.Column("cgpa_scale_10", sa.Numeric(precision=4, scale=2), nullable=True),
        sa.Column("linkedin_url", sa.String(length=300), nullable=True),
        sa.Column("github_url", sa.String(length=300), nullable=True),
        sa.Column("portfolio_url", sa.String(length=300), nullable=True),
        sa.Column("consent_version", sa.String(length=64), nullable=False),
        sa.Column("consent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "work_authorization IS NULL OR work_authorization IN "
            "('india_authorized', 'requires_sponsorship', 'other_note')",
            name="ck_application_answers_work_auth",
        ),
        sa.CheckConstraint(
            "notice_period_days IS NULL OR (notice_period_days >= 0 AND notice_period_days <= 365)",
            name="ck_application_answers_notice_bounds",
        ),
        sa.CheckConstraint(
            "cgpa_scale_10 IS NULL OR (cgpa_scale_10 >= 0 AND cgpa_scale_10 <= 10)",
            name="ck_application_answers_cgpa_bounds",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", name="uq_application_answers_user"),
    )

    op.create_table(
        "applications",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("resume_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'draft'"),
            nullable=False,
        ),
        sa.Column(
            "provider_kind",
            sa.String(length=32),
            server_default=sa.text("'guided_form'"),
            nullable=False,
        ),
        sa.Column("target_apply_url", sa.Text(), nullable=True),
        sa.Column(
            "answers_snapshot_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'awaiting_approval', 'approved', "
            "'submitted', 'confirmed', 'failed', 'cancelled')",
            name="ck_applications_status",
        ),
        sa.CheckConstraint(
            "provider_kind IN ('guided_form', 'automated_ats')",
            name="ck_applications_provider_kind",
        ),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["resume_id"], ["resumes.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "job_id", name="uq_applications_user_job"),
    )
    op.create_index(
        "ix_applications_user_status",
        "applications",
        ["user_id", "status", "updated_at"],
    )

    op.create_table(
        "application_approval_logs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("application_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(length=48), nullable=False),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("resume_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("target_apply_url", sa.Text(), nullable=True),
        sa.Column("payload_hmac_sha256", sa.String(length=64), nullable=False),
        sa.Column("explicit_consent_version", sa.String(length=64), nullable=False),
        sa.Column("note", sa.String(length=300), nullable=True),
        sa.Column(
            "approved_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "event_type IN ('manual_applied_confirmation', 'manual_applied_undone', "
            "'extension_autofill_confirmed', 'gmail_send_approved')",
            name="ck_app_approval_logs_event_type",
        ),
        sa.ForeignKeyConstraint(["application_id"], ["applications.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["resume_id"], ["resumes.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_app_approval_logs_app_time",
        "application_approval_logs",
        ["application_id", "approved_at"],
    )
    op.create_index(
        "ix_app_approval_logs_user_time",
        "application_approval_logs",
        ["user_id", "approved_at"],
    )

    # DB-level append-only guard on application_approval_logs: forbids UPDATE always and forbids
    # DELETE except during parent user erasure (raw DELETE FROM users OR AccountRepository cascade).
    op.execute(
        """
        CREATE OR REPLACE FUNCTION mark_user_erasure_cascade()
        RETURNS trigger AS $$
        BEGIN
            PERFORM set_config('getswydd.erasure_user_id', OLD.id::text, true);
            RETURN OLD;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_users_erasure_cascade
        BEFORE DELETE ON users
        FOR EACH ROW EXECUTE FUNCTION mark_user_erasure_cascade();
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION enforce_application_approval_logs_append_only()
        RETURNS trigger AS $$
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                RAISE EXCEPTION 'application_approval_logs is append-only (UPDATE forbidden)';
            END IF;
            IF TG_OP = 'DELETE' THEN
                IF current_setting('getswydd.allow_erasure_cascade', true) = 'on'
                   OR current_setting('getswydd.erasure_user_id', true) = OLD.user_id::text THEN
                    RETURN OLD;
                END IF;
                RAISE EXCEPTION
                    'application_approval_logs is append-only (DELETE forbidden outside erasure)';
            END IF;
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_application_approval_logs_append_only
        BEFORE UPDATE OR DELETE ON application_approval_logs
        FOR EACH ROW EXECUTE FUNCTION enforce_application_approval_logs_append_only();
        """
    )


def downgrade() -> None:
    """Drop append-only triggers/functions and Apply Kit tables cleanly."""
    op.execute(
        "DROP TRIGGER IF EXISTS trg_application_approval_logs_append_only "
        "ON application_approval_logs;"
    )
    op.execute("DROP FUNCTION IF EXISTS enforce_application_approval_logs_append_only();")
    op.execute("DROP TRIGGER IF EXISTS trg_users_erasure_cascade ON users;")
    op.execute("DROP FUNCTION IF EXISTS mark_user_erasure_cascade();")

    op.drop_index("ix_app_approval_logs_user_time", table_name="application_approval_logs")
    op.drop_index("ix_app_approval_logs_app_time", table_name="application_approval_logs")
    op.drop_table("application_approval_logs")

    op.drop_index("ix_applications_user_status", table_name="applications")
    op.drop_table("applications")
    op.drop_table("application_answers")
