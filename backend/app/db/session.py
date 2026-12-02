"""Async SQLAlchemy engine and dependency-injected session factory."""

import re
from collections.abc import AsyncIterator
from functools import lru_cache

from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings

_SAFE_TEST_DB_RE = re.compile(r"^[A-Za-z0-9_]+_test$")


def validate_test_database_name(database_url: str) -> str:
    """Validate that a test database URL points strictly to a '*_test' database."""
    db_name = make_url(database_url).database or ""
    if not _SAFE_TEST_DB_RE.match(db_name):
        raise RuntimeError(
            f"Refusing destructive operation against database '{db_name}': "
            "TEST_DATABASE_URL database name must match '[A-Za-z0-9_]+_test'."
        )
    return db_name


@lru_cache
def get_engine() -> AsyncEngine:
    """Create and cache the async SQLAlchemy engine."""
    settings = get_settings()
    return create_async_engine(
        settings.database_url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_pre_ping=True,
    )


@lru_cache
def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Create and cache the async session factory."""
    return async_sessionmaker(
        bind=get_engine(),
        expire_on_commit=False,
        autoflush=False,
    )


async def get_db_session() -> AsyncIterator[AsyncSession]:
    """Yield a scoped async database session for FastAPI endpoints."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        yield session
