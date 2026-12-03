"""Add job_sources, jobs, and pipeline_runs tables for M5 ingestion.

Revision ID: 0008_jobs_ingestion
Revises: 0007_preferences_table
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0008_jobs_ingestion"
down_revision: str | Sequence[str] | None = "0007_preferences_table"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create job_sources, jobs, and pipeline_runs tables with indexes and constraints."""
    op.create_table(
        "job_sources",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("base_url", sa.String(length=500), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("TRUE"), nullable=False),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "config_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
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
            "kind IN ('adzuna', 'greenhouse', 'lever', 'manual_csv')",
            name="ck_job_sources_kind",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_index("ix_job_sources_kind_enabled", "job_sources", ["kind", "enabled"], unique=False)

    op.create_table(
        "jobs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("source_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=False),
        sa.Column("canonical_key", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("company", sa.String(length=200), nullable=False),
        sa.Column("location", sa.String(length=120), nullable=True),
        sa.Column(
            "location_raw", sa.String(length=255), server_default=sa.text("''"), nullable=False
        ),
        sa.Column("country", sa.String(length=80), nullable=True),
        sa.Column("is_remote", sa.Boolean(), server_default=sa.text("FALSE"), nullable=False),
        sa.Column("opportunity_type", sa.String(length=16), nullable=False),
        sa.Column("description_text", sa.Text(), nullable=False),
        sa.Column("apply_url", sa.String(length=1000), nullable=False),
        sa.Column("source_attribution", sa.String(length=255), nullable=True),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deadline", sa.Date(), nullable=True),
        sa.Column(
            "deadline_source",
            sa.String(length=16),
            server_default=sa.text("'none'"),
            nullable=False,
        ),
        sa.Column("deadline_confidence", sa.Float(), nullable=True),
        sa.Column("stipend_min", sa.Integer(), nullable=True),
        sa.Column("stipend_max", sa.Integer(), nullable=True),
        sa.Column("salary_min", sa.Integer(), nullable=True),
        sa.Column("salary_max", sa.Integer(), nullable=True),
        sa.Column("currency", sa.String(length=8), nullable=True),
        sa.Column(
            "compensation_period",
            sa.String(length=16),
            server_default=sa.text("'unknown'"),
            nullable=False,
        ),
        sa.Column("is_estimated", sa.Boolean(), server_default=sa.text("FALSE"), nullable=False),
        sa.Column(
            "required_skills",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column(
            "eligibility_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "raw_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("embedding", Vector(1536), nullable=True),
        sa.Column("embedding_model", sa.String(length=96), nullable=True),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("TRUE"), nullable=False),
        sa.Column("deactivation_reason", sa.String(length=32), nullable=True),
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
            "opportunity_type IN ('internship', 'job')",
            name="ck_jobs_opportunity_type",
        ),
        sa.CheckConstraint(
            "deadline_source IN ('source_field', 'llm_extracted', 'none')",
            name="ck_jobs_deadline_source",
        ),
        sa.CheckConstraint(
            "deadline_confidence IS NULL OR "
            "(deadline_confidence >= 0.0 AND deadline_confidence <= 1.0)",
            name="ck_jobs_deadline_confidence",
        ),
        sa.CheckConstraint(
            "compensation_period IN ('monthly', 'annual', 'hourly', 'unknown')",
            name="ck_jobs_compensation_period",
        ),
        sa.CheckConstraint(
            "(stipend_min IS NULL OR stipend_min >= 0) AND "
            "(stipend_max IS NULL OR stipend_max >= 0) AND "
            "(salary_min IS NULL OR salary_min >= 0) AND "
            "(salary_max IS NULL OR salary_max >= 0)",
            name="ck_jobs_compensation_nonneg",
        ),
        sa.CheckConstraint(
            "deactivation_reason IS NULL OR "
            "deactivation_reason IN ('stale', 'expired', 'superseded')",
            name="ck_jobs_deactivation_reason",
        ),
        sa.CheckConstraint(
            "NOT is_active OR deactivation_reason IS NULL",
            name="ck_jobs_active_no_deactivation_reason",
        ),
        sa.ForeignKeyConstraint(["source_id"], ["job_sources.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source_id", "external_id", name="uq_jobs_source_external"),
    )
    op.create_index("ix_jobs_canonical_key", "jobs", ["canonical_key"], unique=False)
    op.create_index("ix_jobs_deadline", "jobs", ["deadline"], unique=False)
    op.create_index("ix_jobs_active_last_seen", "jobs", ["is_active", "last_seen_at"], unique=False)
    op.create_index(
        "ix_jobs_embedding_hnsw",
        "jobs",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )

    op.create_table(
        "pipeline_runs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column(
            "stats_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('running', 'success', 'partial_success', 'failed', 'skipped_locked')",
            name="ck_pipeline_runs_status",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_pipeline_runs_kind_started", "pipeline_runs", ["kind", "started_at"])


def downgrade() -> None:
    """Drop pipeline_runs, jobs, and job_sources tables cleanly."""
    op.drop_index("ix_pipeline_runs_kind_started", table_name="pipeline_runs")
    op.drop_table("pipeline_runs")

    op.drop_index("ix_jobs_embedding_hnsw", table_name="jobs")
    op.drop_index("ix_jobs_active_last_seen", table_name="jobs")
    op.drop_index("ix_jobs_deadline", table_name="jobs")
    op.drop_index("ix_jobs_canonical_key", table_name="jobs")
    op.drop_table("jobs")

    op.drop_index("ix_job_sources_kind_enabled", table_name="job_sources")
    op.drop_table("job_sources")
