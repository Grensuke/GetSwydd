"""Shared pytest fixtures for unit and PostgreSQL integration tests."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from app.api.resumes import (
    get_llm_router_override,
    get_resume_session_factory,
    get_storage_backend,
)
from app.core.config import get_settings
from app.core.rate_limit import limiter
from app.db.base import Base
from app.db.session import get_db_session, validate_test_database_name
from app.llm.fake_client import FakeLLMClient
from app.llm.rate_limit import (
    reset_provider_rate_limiters,
    set_budget_session_factory_override,
)
from app.llm.router import LLMRouter
from app.main import create_app
from app.services.auth_service import forgot_password_limiter, resend_email_limiter
from app.services.extension_token_service import pairing_exchange_limiter
from app.services.match_service import wait_for_pending_match_tasks
from app.storage.local import LocalDiskStorage
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


async def _ensure_safe_test_database(test_db_url: str) -> None:
    """Refuse destructive test setup unless DB ends in '_test' and create it if missing."""
    db_name = validate_test_database_name(test_db_url)
    parsed = make_url(test_db_url)

    admin_url = parsed.set(database="postgres")
    admin_engine = create_async_engine(admin_url, isolation_level="AUTOCOMMIT", echo=False)
    try:
        async with admin_engine.connect() as conn:
            exists = await conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": db_name},
            )
            if exists.scalar_one_or_none() is None:
                await conn.execute(text(f'CREATE DATABASE "{db_name}"'))
    finally:
        await admin_engine.dispose()


@pytest.fixture(autouse=True)
def _stub_smtp_delivery(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Stub aiosmtplib.send across all tests so pytest never fills dev Mailpit."""
    sent_messages: list[dict[str, Any]] = []

    async def _fake_send(message: Any, **kwargs: Any) -> tuple[dict[str, str], str]:
        sent_messages.append({"message": message, "kwargs": kwargs})
        return ({}, "250 OK (stub)")

    monkeypatch.setattr("aiosmtplib.send", _fake_send)
    return sent_messages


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
    await _ensure_safe_test_database(settings.test_database_url)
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
async def pg_client(db_session: AsyncSession, tmp_path: Path) -> AsyncIterator[AsyncClient]:
    """Provide an AsyncClient backed by isolated test Postgres, temp storage, and Fake LLM."""
    limiter.reset()
    resend_email_limiter.reset()
    forgot_password_limiter.reset()
    pairing_exchange_limiter.reset()
    reset_provider_rate_limiters()
    test_settings = get_settings().model_copy(
        update={
            "llm_primary_provider": "fake",
            "llm_fallback_provider": "",
            "groq_api_key": SecretStr(""),
            "gemini_api_key": SecretStr(""),
        }
    )
    fake_router = LLMRouter(test_settings, primary=FakeLLMClient(test_settings))
    app = create_app()
    test_storage = LocalDiskStorage(tmp_path / "storage")
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    test_session_factory = async_sessionmaker(bind=bind, expire_on_commit=False, autoflush=False)
    set_budget_session_factory_override(test_session_factory)

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with test_session_factory() as session:
            yield session

    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_resume_session_factory] = lambda: test_session_factory
    app.dependency_overrides[get_storage_backend] = lambda: test_storage
    app.dependency_overrides[get_llm_router_override] = lambda: fake_router

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
    await wait_for_pending_match_tasks()
    set_budget_session_factory_override(None)
    limiter.reset()
    resend_email_limiter.reset()
    forgot_password_limiter.reset()
    pairing_exchange_limiter.reset()
    reset_provider_rate_limiters()
