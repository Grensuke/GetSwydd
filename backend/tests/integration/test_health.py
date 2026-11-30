"""Integration tests for health, readiness, and error handling."""

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock

from app.api.health import _get_alembic_head
from app.core.errors import NotFoundError
from app.db.session import get_db_session
from app.main import create_app
from httpx import ASGITransport, AsyncClient


async def test_health_endpoint_returns_ok_and_request_id(async_client: AsyncClient) -> None:
    """GET /api/v1/health returns 200 and propagates X-Request-ID."""
    res = await async_client.get("/api/v1/health", headers={"X-Request-ID": "req-health-1"})
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}
    assert res.headers["X-Request-ID"] == "req-health-1"


async def test_ready_endpoint_returns_ready_when_db_and_head_match() -> None:
    """GET /api/v1/ready returns 200 when DB is reachable and at Alembic head."""
    head = _get_alembic_head() or "0001_baseline_extensions"
    fake_session = AsyncMock()
    rev_result = MagicMock()
    rev_result.scalar_one_or_none.return_value = head
    fake_session.execute.side_effect = [MagicMock(), rev_result]

    async def _override_db() -> AsyncIterator[AsyncMock]:
        yield fake_session

    app = create_app()
    app.dependency_overrides[get_db_session] = _override_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        res = await client.get("/api/v1/ready")
    assert res.status_code == 200
    assert res.json() == {"status": "ready", "database": "ok", "alembic_revision": head}


async def test_ready_endpoint_returns_503_when_db_unreachable() -> None:
    """GET /api/v1/ready returns 503 with standard error envelope if DB raises."""
    fake_session = AsyncMock()
    fake_session.execute.side_effect = RuntimeError("connection refused")

    async def _override_db() -> AsyncIterator[AsyncMock]:
        yield fake_session

    app = create_app()
    app.dependency_overrides[get_db_session] = _override_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        res = await client.get("/api/v1/ready")
    assert res.status_code == 503
    body = res.json()
    assert body["error"]["code"] == "NOT_READY"


async def test_app_error_handler_serializes_domain_error() -> None:
    """Unhandled AppError subclasses render using {error: {code, message, details}}."""
    app = create_app()

    @app.get("/api/v1/_test-not-found")
    async def _boom() -> None:
        raise NotFoundError("Item missing", details={"id": "x"})

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        res = await client.get("/api/v1/_test-not-found")
    assert res.status_code == 404
    assert res.json() == {
        "error": {"code": "NOT_FOUND", "message": "Item missing", "details": {"id": "x"}}
    }
