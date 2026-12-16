"""P2-M6a Gmail drafts, same-recipient cooldown ledger & widened approval log taxonomy.

Revision ID: 0019_p2_m6a_gmail_drafts
Revises: 0018_p2_m5_extension_apply
Create Date: 2026-12-16 09:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0019_p2_m6a_gmail_drafts"
down_revision = "0018_p2_m5_extension_apply"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add application_email_dispatches and widen application_approval_logs CHECK."""
    op.drop_constraint(
        "ck_app_approval_logs_event_type",
        "application_approval_logs",
        type_="check",
    )
    op.create_check_constraint(
        "ck_app_approval_logs_event_type",
        "application_approval_logs",
        "event_type IN ('manual_applied_confirmation', 'manual_applied_undone', "
        "'extension_autofill_confirmed', 'gmail_send_approved', "
        "'gmail_send_succeeded', 'gmail_send_failed')",
    )

    op.create_table(
        "application_email_dispatches",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("application_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("recipient_email_norm", sa.String(length=320), nullable=False),
        sa.Column("recipient_domain", sa.String(length=255), nullable=False),
        sa.Column("recipient_source", sa.String(length=32), nullable=False),
        sa.Column(
            "recipient_unverified",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column("subject", sa.String(length=250), nullable=False),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column("payload_hmac_sha256", sa.String(length=64), nullable=False),
        sa.Column("attachment_resume_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("attachment_filename", sa.String(length=255), nullable=True),
        sa.Column("attachment_sha256", sa.String(length=64), nullable=True),
        sa.Column("attachment_size_bytes", sa.Integer(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=24),
            server_default=sa.text("'prepared'"),
            nullable=False,
        ),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("provider_message_id", sa.String(length=128), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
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
            "recipient_source IN ('apply_url_mailto', 'manual_typed')",
            name="ck_app_email_dispatches_source",
        ),
        sa.CheckConstraint(
            "attachment_size_bytes IS NULL OR attachment_size_bytes > 0",
            name="ck_app_email_dispatches_att_size",
        ),
        sa.CheckConstraint(
            "status IN ('prepared', 'approved', 'sending', 'sent', 'failed', 'unknown')",
            name="ck_app_email_dispatches_status",
        ),
        sa.ForeignKeyConstraint(["application_id"], ["applications.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["attachment_resume_id"], ["resumes.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "job_id", name="uq_app_email_dispatches_user_job"),
    )
    op.create_index(
        "ix_app_email_dispatches_recipient_cooldown",
        "application_email_dispatches",
        ["user_id", "recipient_email_norm", "created_at"],
    )


def downgrade() -> None:
    """Drop application_email_dispatches and restore P2-M4b approval log event CHECK."""
    op.drop_index(
        "ix_app_email_dispatches_recipient_cooldown",
        table_name="application_email_dispatches",
    )
    op.drop_table("application_email_dispatches")

    # Respect append-only trigger cleanly when rolling back schema in migration tests.
    op.execute(sa.text("SELECT set_config('getswydd.allow_erasure_cascade', 'on', true)"))
    op.execute(
        sa.text(
            "DELETE FROM application_approval_logs "
            "WHERE event_type IN ('gmail_send_succeeded', 'gmail_send_failed')"
        )
    )
    op.drop_constraint(
        "ck_app_approval_logs_event_type",
        "application_approval_logs",
        type_="check",
    )
    op.create_check_constraint(
        "ck_app_approval_logs_event_type",
        "application_approval_logs",
        "event_type IN ('manual_applied_confirmation', 'manual_applied_undone', "
        "'extension_autofill_confirmed', 'gmail_send_approved')",
    )
