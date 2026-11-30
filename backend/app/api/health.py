"""Liveness and readiness probe endpoints."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import error_envelope
from app.core.logging import get_logger
from app.db.session import get_db_session

logger = get_logger(__name__)

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """Liveness response schema."""

    status: str


class ReadyResponse(BaseModel):
    """Readiness response schema."""

    status: str
    database: str
    alembic_revision: str


def _get_alembic_head() -> str | None:
    """Resolve expected Alembic head revision from backend/alembic.ini."""
    ini_path = Path(__file__).resolve().parents[2] / "alembic.ini"
    if not ini_path.exists():
        return None
    cfg = Config(str(ini_path))
    cfg.set_main_option("script_location", str(ini_path.parent / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    return script.get_current_head()


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """Liveness probe confirming the API process is running."""
    return HealthResponse(status="ok")


@router.get("/ready", response_model=ReadyResponse)
async def ready(session: AsyncSession = Depends(get_db_session)) -> ReadyResponse | JSONResponse:
    """Readiness probe verifying PostgreSQL reachability and Alembic migration head."""
    try:
        await session.execute(text("SELECT 1"))
        rev_result = await session.execute(text("SELECT version_num FROM alembic_version LIMIT 1"))
        current_rev = rev_result.scalar_one_or_none()
    except Exception as exc:
        logger.warning(
            "Readiness check failed",
            extra={"extra_fields": {"err": type(exc).__name__}},
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=error_envelope("NOT_READY", "Database is unreachable or not migrated."),
        )

    expected_head = _get_alembic_head()
    if expected_head is not None and current_rev != expected_head:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=error_envelope(
                "MIGRATIONS_PENDING",
                "Database schema is not at the expected migration head.",
                {"current": current_rev, "expected": expected_head},
            ),
        )

    return ReadyResponse(
        status="ready",
        database="ok",
        alembic_revision=current_rev or "unknown",
    )
