"""PostgreSQL session-level advisory locks held safely on dedicated connections."""

import hashlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.logging import get_logger

logger = get_logger(__name__)


def advisory_lock_id(lock_name: str) -> int:
    """Derive a deterministic signed 64-bit PostgreSQL advisory lock integer from a name."""
    digest = hashlib.blake2b(lock_name.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, byteorder="big", signed=True)


@asynccontextmanager
async def acquire_pipeline_advisory_lock(
    engine: AsyncEngine,
    lock_name: str,
) -> AsyncIterator[bool]:
    """Acquire a session-level pg_try_advisory_lock on a dedicated connection for the run."""
    lock_id = advisory_lock_id(lock_name)
    raw_conn = await engine.connect()
    conn = await raw_conn.execution_options(isolation_level="AUTOCOMMIT")
    acquired = False
    try:
        res = await conn.execute(text("SELECT pg_try_advisory_lock(:id)"), {"id": lock_id})
        acquired = bool(res.scalar_one())
        yield acquired
    finally:
        try:
            if acquired:
                try:
                    await conn.execute(text("SELECT pg_advisory_unlock(:id)"), {"id": lock_id})
                except SQLAlchemyError as exc:
                    logger.warning(
                        "Failed releasing session advisory lock",
                        extra={
                            "extra_fields": {
                                "lock_name": lock_name,
                                "error": type(exc).__name__,
                            }
                        },
                    )
        finally:
            await raw_conn.close()
