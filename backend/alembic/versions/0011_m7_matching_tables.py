"""Add M7 match_runs, matches, and user_job_status tables.

Revision ID: 0011_m7_matching_tables
Revises: 0010_jobs_enrichment
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011_m7_matching_tables"
down_revision: str | Sequence[str] | None = "0010_jobs_enrichment"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create match_runs, matches, and user_job_status tables with cascading FKs and indexes."""
    op.create_table(
        "match_runs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("trigger", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column(
            "total_candidates",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "passed_filter",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "unembedded_isolated_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "reranked_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "llm_tokens_used",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("llm_unavailable_reason", sa.String(length=160), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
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
            "trigger IN ('manual_refresh', 'profile_confirm', 'daily_cron', 'cli', 'eval')",
            name="ck_match_runs_trigger",
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'success', 'partial_success', "
            "'failed', 'skipped_locked')",
            name="ck_match_runs_status",
        ),
        sa.CheckConstraint("total_candidates >= 0", name="ck_match_runs_total_nonneg"),
        sa.CheckConstraint("passed_filter >= 0", name="ck_match_runs_passed_nonneg"),
        sa.CheckConstraint(
            "unembedded_isolated_count >= 0",
            name="ck_match_runs_unembedded_nonneg",
        ),
        sa.CheckConstraint("reranked_count >= 0", name="ck_match_runs_reranked_nonneg"),
        sa.CheckConstraint("llm_tokens_used >= 0", name="ck_match_runs_tokens_nonneg"),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_match_runs_user_started",
        "match_runs",
        ["user_id", "started_at"],
        unique=False,
    )
    op.create_index(
        "ix_match_runs_status_started",
        "match_runs",
        ["status", "started_at"],
        unique=False,
    )

    op.create_table(
        "matches",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("skill_overlap_score", sa.Float(), nullable=False),
        sa.Column("semantic_score", sa.Float(), nullable=True),
        sa.Column("candidate_score", sa.Float(), nullable=False),
        sa.Column("llm_fit_score", sa.Float(), nullable=True),
        sa.Column("final_score", sa.Float(), nullable=False),
        sa.Column(
            "llm_reranked",
            sa.Boolean(),
            server_default=sa.text("FALSE"),
            nullable=False,
        ),
        sa.Column("llm_unavailable_reason", sa.String(length=160), nullable=True),
        sa.Column(
            "matched_skills",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column(
            "missing_skills",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column(
            "reasons",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column(
            "red_flags",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column("priority", sa.String(length=16), nullable=False),
        sa.Column("rerank_cache_key", sa.String(length=255), nullable=True),
        sa.Column("rerank_provider", sa.String(length=32), nullable=True),
        sa.Column("rerank_model", sa.String(length=96), nullable=True),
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
            "skill_overlap_score >= 0.0 AND skill_overlap_score <= 100.0",
            name="ck_matches_skill_score_bounds",
        ),
        sa.CheckConstraint(
            "semantic_score IS NULL OR (semantic_score >= 0.0 AND semantic_score <= 100.0)",
            name="ck_matches_semantic_score_bounds",
        ),
        sa.CheckConstraint(
            "candidate_score >= 0.0 AND candidate_score <= 100.0",
            name="ck_matches_candidate_score_bounds",
        ),
        sa.CheckConstraint(
            "llm_fit_score IS NULL OR (llm_fit_score >= 0.0 AND llm_fit_score <= 100.0)",
            name="ck_matches_llm_score_bounds",
        ),
        sa.CheckConstraint(
            "final_score >= 0.0 AND final_score <= 100.0",
            name="ck_matches_final_score_bounds",
        ),
        sa.CheckConstraint(
            "priority IN ('apply_soon', 'good_fit', 'ok')",
            name="ck_matches_priority",
        ),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["match_runs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("profile_id", "job_id", name="uq_matches_profile_job"),
    )
    op.create_index(
        "ix_matches_user_profile_rank",
        "matches",
        ["user_id", "profile_id", "llm_reranked", "final_score", "candidate_score"],
        unique=False,
    )
    op.create_index("ix_matches_job_id", "matches", ["job_id"], unique=False)
    op.create_index("ix_matches_cache_key", "matches", ["rerank_cache_key"], unique=False)

    op.create_table(
        "user_job_status",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "status",
            sa.String(length=16),
            server_default=sa.text("'new'"),
            nullable=False,
        ),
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
            "status IN ('new', 'saved', 'dismissed', 'applied')",
            name="ck_user_job_status_state",
        ),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "job_id"),
    )
    op.create_index(
        "ix_user_job_status_user_state_updated",
        "user_job_status",
        ["user_id", "status", "updated_at"],
        unique=False,
    )


def downgrade() -> None:
    """Drop user_job_status, matches, and match_runs cleanly."""
    op.drop_index("ix_user_job_status_user_state_updated", table_name="user_job_status")
    op.drop_table("user_job_status")
    op.drop_index("ix_matches_cache_key", table_name="matches")
    op.drop_index("ix_matches_job_id", table_name="matches")
    op.drop_index("ix_matches_user_profile_rank", table_name="matches")
    op.drop_table("matches")
    op.drop_index("ix_match_runs_status_started", table_name="match_runs")
    op.drop_index("ix_match_runs_user_started", table_name="match_runs")
    op.drop_table("match_runs")
