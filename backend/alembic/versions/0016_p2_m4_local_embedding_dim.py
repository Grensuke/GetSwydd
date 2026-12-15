"""Switch jobs and profiles embeddings from Gemini 1536-d to local BGE-small 384-d losslessly.

Revision ID: 0016_p2_m4_local_embedding_dim
Revises: 0015_p2_m3_extension_tokens
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0016_p2_m4_local_embedding_dim"
down_revision: str | Sequence[str] | None = "0015_p2_m3_extension_tokens"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Archive existing 1536-d Gemini vectors for lossless rollback and create 384-d columns."""
    op.drop_index("ix_jobs_embedding_hnsw", table_name="jobs")
    op.drop_index("ix_profiles_embedding_hnsw", table_name="profiles")

    # Preserve 1536-d Gemini vectors & metadata in non-indexed columns so downgrade restores them.
    op.alter_column("jobs", "embedding", new_column_name="embedding_legacy_1536")
    op.add_column("jobs", sa.Column("embedding_legacy_model", sa.String(length=96), nullable=True))
    op.add_column(
        "jobs", sa.Column("embedding_legacy_content_hash", sa.String(length=64), nullable=True)
    )
    op.add_column("jobs", sa.Column("embedding_legacy_dim", sa.Integer(), nullable=True))
    op.execute(
        """
        UPDATE jobs
        SET embedding_legacy_model = embedding_model,
            embedding_legacy_content_hash = embedding_content_hash,
            embedding_legacy_dim = embedding_dim
        WHERE embedding_legacy_1536 IS NOT NULL
        """
    )
    op.execute(
        """
        UPDATE jobs
        SET embedding_model = NULL,
            embedding_content_hash = NULL,
            embedding_dim = NULL
        """
    )
    op.add_column("jobs", sa.Column("embedding", Vector(384), nullable=True))
    op.create_index(
        "ix_jobs_embedding_hnsw",
        "jobs",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )

    op.alter_column("profiles", "embedding", new_column_name="embedding_legacy_1536")
    op.add_column(
        "profiles", sa.Column("embedding_legacy_model", sa.String(length=64), nullable=True)
    )
    op.add_column("profiles", sa.Column("embedding_legacy_dim", sa.Integer(), nullable=True))
    op.execute(
        """
        UPDATE profiles
        SET embedding_legacy_model = embedding_model,
            embedding_legacy_dim = embedding_dim
        WHERE embedding_legacy_1536 IS NOT NULL
        """
    )
    op.execute(
        """
        UPDATE profiles
        SET embedding_model = NULL,
            embedding_dim = NULL
        """
    )
    op.add_column("profiles", sa.Column("embedding", Vector(384), nullable=True))
    op.create_index(
        "ix_profiles_embedding_hnsw",
        "profiles",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    """Restore archived 1536-d Gemini vectors and indexes losslessly."""
    op.drop_index("ix_profiles_embedding_hnsw", table_name="profiles")
    op.drop_column("profiles", "embedding")
    op.alter_column("profiles", "embedding_legacy_1536", new_column_name="embedding")
    op.execute(
        """
        UPDATE profiles
        SET embedding_model = embedding_legacy_model,
            embedding_dim = embedding_legacy_dim
        """
    )
    op.drop_column("profiles", "embedding_legacy_dim")
    op.drop_column("profiles", "embedding_legacy_model")
    op.create_index(
        "ix_profiles_embedding_hnsw",
        "profiles",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )

    op.drop_index("ix_jobs_embedding_hnsw", table_name="jobs")
    op.drop_column("jobs", "embedding")
    op.alter_column("jobs", "embedding_legacy_1536", new_column_name="embedding")
    op.execute(
        """
        UPDATE jobs
        SET embedding_model = embedding_legacy_model,
            embedding_content_hash = embedding_legacy_content_hash,
            embedding_dim = embedding_legacy_dim
        """
    )
    op.drop_column("jobs", "embedding_legacy_dim")
    op.drop_column("jobs", "embedding_legacy_content_hash")
    op.drop_column("jobs", "embedding_legacy_model")
    op.create_index(
        "ix_jobs_embedding_hnsw",
        "jobs",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
