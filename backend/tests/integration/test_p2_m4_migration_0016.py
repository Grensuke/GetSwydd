"""Integration tests verifying lossless 0016 vector-dim migration (1536 <-> 384)."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from app.core.config import get_settings
from app.db.session import validate_test_database_name
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

BACKEND_DIR = Path(__file__).resolve().parents[2]


@pytest.mark.asyncio
async def test_alembic_0016_lossless_downgrade_preserves_legacy_1536_vectors(
    db_session: AsyncSession,
) -> None:
    """Downgrading 0016 -> 0015 restores archived 1536-d Gemini vectors without data loss."""
    settings = get_settings()
    test_db_url = settings.test_database_url
    validate_test_database_name(test_db_url)
    env = {**os.environ, "DATABASE_URL": test_db_url}

    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    await db_session.close()
    await bind.dispose()

    def _run_alembic(*args: str) -> None:
        proc = subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=str(BACKEND_DIR),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"{args} failed:\n{proc.stdout}\n{proc.stderr}"

    async with bind.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))

    try:
        _run_alembic("upgrade", "0015_p2_m3_extension_tokens")
        now = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
        vec_1536_literal = "[" + ",".join(["0.025"] * 1536) + "]"
        async with bind.begin() as conn:
            src_id = (
                await conn.execute(
                    text(
                        """
                        INSERT INTO job_sources (name, kind, base_url, enabled)
                        VALUES ('greenhouse:mig16', 'greenhouse', 'https://example.com', TRUE)
                        RETURNING id
                        """
                    )
                )
            ).scalar_one()
            job_id = (
                await conn.execute(
                    text(
                        """
                        INSERT INTO jobs (
                            source_id, external_id, canonical_key, title, company,
                            opportunity_type, description_text, apply_url, content_hash,
                            embedding, embedding_model, embedding_content_hash, embedding_dim,
                            first_seen_at, last_seen_at, is_active
                        )
                        VALUES (
                            :src_id, 'm16-ext-1', 'ck-m16-1', 'Backend Intern', 'TestCo',
                            'internship', 'Python FastAPI', 'https://example.com/1', 'ch-m16',
                            CAST(:vec AS vector(1536)), 'gemini-embedding-001', 'ch-m16', 1536,
                            :now_ts, :now_ts, TRUE
                        )
                        RETURNING id
                        """
                    ),
                    {"src_id": src_id, "vec": vec_1536_literal, "now_ts": now},
                )
            ).scalar_one()

        _run_alembic("upgrade", "0016_p2_m4_local_embedding_dim")
        async with bind.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT embedding IS NULL, embedding_model, embedding_dim,
                               embedding_legacy_1536 IS NOT NULL, embedding_legacy_model,
                               embedding_legacy_dim, embedding_legacy_content_hash
                        FROM jobs WHERE id = :jid
                        """
                    ),
                    {"jid": job_id},
                )
            ).one()
            assert row[0] is True
            assert row[1] is None and row[2] is None
            assert row[3] is True and row[4] == "gemini-embedding-001"
            assert row[5] == 1536 and row[6] == "ch-m16"

        # Rollback restores 1536-d vector and metadata cleanly
        _run_alembic("downgrade", "0015_p2_m3_extension_tokens")
        async with bind.connect() as conn:
            restored = (
                await conn.execute(
                    text(
                        """
                        SELECT vector_dims(embedding), embedding_model,
                               embedding_dim, embedding_content_hash
                        FROM jobs WHERE id = :jid
                        """
                    ),
                    {"jid": job_id},
                )
            ).one()
            assert restored[0] == 1536
            assert restored[1] == "gemini-embedding-001"
            assert restored[2] == 1536
            assert restored[3] == "ch-m16"
    finally:
        _run_alembic("upgrade", "head")
