"""Add skills, profiles, profile_skills, llm_calls tables and resumes.parse_generation_id.

Revision ID: 0005_profiles_skills_llm_calls
Revises: 0004_resumes_extracted_links
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0005_profiles_skills_llm_calls"
down_revision: str | Sequence[str] | None = "0004_resumes_extracted_links"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SKILL_CATEGORIES = (
    "category IN ('language', 'framework', 'database', 'tool', 'cloud', "
    "'concept', 'soft_skill', 'other')"
)


def upgrade() -> None:
    """Create M3 tables and add parse_generation_id to resumes."""
    op.add_column(
        "resumes",
        sa.Column("parse_generation_id", postgresql.UUID(as_uuid=True), nullable=True),
    )

    op.create_table(
        "skills",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("canonical_name", sa.String(length=128), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column(
            "aliases",
            postgresql.ARRAY(sa.String()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(_SKILL_CATEGORIES, name="ck_skills_category"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("canonical_name"),
    )
    op.create_index(
        "ix_skills_aliases_gin",
        "skills",
        ["aliases"],
        unique=False,
        postgresql_using="gin",
    )

    op.create_table(
        "profiles",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("resume_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("generation_key", sa.String(length=128), nullable=False),
        sa.Column("profile_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("profile_text", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(1536), nullable=True),
        sa.Column("embedding_model", sa.String(length=64), nullable=True),
        sa.Column("embedding_dim", sa.Integer(), nullable=True),
        sa.Column(
            "confirmed_by_user",
            sa.Boolean(),
            server_default=sa.text("FALSE"),
            nullable=False,
        ),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("FALSE"), nullable=False),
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
        sa.CheckConstraint("version_number >= 1", name="ck_profiles_version_positive"),
        sa.CheckConstraint(
            "NOT is_active OR confirmed_by_user",
            name="ck_profiles_active_requires_confirmed",
        ),
        sa.CheckConstraint(
            "embedding_dim IS NULL OR embedding_dim > 0",
            name="ck_profiles_embedding_dim_positive",
        ),
        sa.ForeignKeyConstraint(["resume_id"], ["resumes.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "version_number", name="uq_profiles_user_version"),
        sa.UniqueConstraint("user_id", "generation_key", name="uq_profiles_user_generation_key"),
    )
    op.create_index(
        "uq_profiles_one_active_per_user",
        "profiles",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("is_active = TRUE"),
    )
    op.create_index("ix_profiles_user_created", "profiles", ["user_id", "created_at"], unique=False)
    op.create_index("ix_profiles_resume_id", "profiles", ["resume_id"], unique=False)
    op.create_index(
        "ix_profiles_embedding_hnsw",
        "profiles",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )

    op.create_table(
        "profile_skills",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("skill_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("raw_name", sa.String(length=128), nullable=False),
        sa.Column("normalized_name", sa.String(length=128), nullable=True),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("evidence", sa.String(length=200), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("user_confirmed", sa.Boolean(), server_default=sa.text("FALSE"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(_SKILL_CATEGORIES, name="ck_profile_skills_category"),
        sa.CheckConstraint("source IN ('explicit', 'inferred')", name="ck_profile_skills_source"),
        sa.CheckConstraint(
            "confidence >= 0.0 AND confidence <= 1.0",
            name="ck_profile_skills_confidence_range",
        ),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["skill_id"], ["skills.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_profile_skills_profile", "profile_skills", ["profile_id"], unique=False)
    op.create_index("ix_profile_skills_skill", "profile_skills", ["skill_id"], unique=False)

    op.create_table(
        "llm_calls",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("purpose", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=96), nullable=False),
        sa.Column("prompt_version", sa.String(length=32), nullable=False),
        sa.Column("input_tokens", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("output_tokens", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("latency_ms", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "estimated_cost_usd",
            sa.Numeric(precision=10, scale=6),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("success", sa.Boolean(), nullable=False),
        sa.Column("error_type", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_llm_calls_created", "llm_calls", ["created_at"], unique=False)
    op.create_index(
        "ix_llm_calls_purpose_created",
        "llm_calls",
        ["purpose", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_llm_calls_provider_created",
        "llm_calls",
        ["provider", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    """Drop M3 tables and parse_generation_id."""
    op.drop_index("ix_llm_calls_provider_created", table_name="llm_calls")
    op.drop_index("ix_llm_calls_purpose_created", table_name="llm_calls")
    op.drop_index("ix_llm_calls_created", table_name="llm_calls")
    op.drop_table("llm_calls")

    op.drop_index("ix_profile_skills_skill", table_name="profile_skills")
    op.drop_index("ix_profile_skills_profile", table_name="profile_skills")
    op.drop_table("profile_skills")

    op.drop_index("ix_profiles_embedding_hnsw", table_name="profiles")
    op.drop_index("ix_profiles_resume_id", table_name="profiles")
    op.drop_index("ix_profiles_user_created", table_name="profiles")
    op.drop_index("uq_profiles_one_active_per_user", table_name="profiles")
    op.drop_table("profiles")

    op.drop_index("ix_skills_aliases_gin", table_name="skills")
    op.drop_table("skills")

    op.drop_column("resumes", "parse_generation_id")
