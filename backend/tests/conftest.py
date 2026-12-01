"""Shared pytest fixtures for unit and PostgreSQL integration tests."""

from collections.abc import AsyncIterator

import pytest
from app.core.config import get_settings
from app.core.rate_limit import limiter
from app.db.base import Base
from app.db.session import get_db_session
from app.main import create_app
from app.services.auth_service import resend_email_limiter
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


@pytest.fixture
async def async_client() -> AsyncIterator[AsyncClient]:
    """Provide an AsyncClient wired to a fresh FastAPI app (no DB connection)."""
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


@pytest.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    """Provide a clean PostgreSQL test session backed by TEST_DATABASE_URL."""
    settings = get_settings()
    engine = create_async_engine(settings.test_database_url, echo=False)
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pgcrypto;"))
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector;"))
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with session_factory() as session:
        yield session

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.fixture
async def pg_client(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    """Provide an AsyncClient backed by the isolated test PostgreSQL session."""
    limiter.reset()
    resend_email_limiter.reset()
    app = create_app()

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_db_session] = _override_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
    limiter.reset()
    resend_email_limiter.reset()
