"""Authenticated endpoints for private student job capture preview, confirm, and deletion."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api.deps import get_current_user
from app.api.resumes import get_resume_session_factory
from app.core.config import Settings, get_settings
from app.core.rate_limit import get_user_or_ip_rate_limit_key, limiter
from app.core.security import require_csrf
from app.db.models.user import User
from app.db.session import get_engine
from app.schemas.capture import (
    CaptureConfirmRequest,
    CaptureConfirmResponse,
    CaptureDeleteResponse,
    CapturePreviewRequest,
    CapturePreviewResponse,
)
from app.services.capture_service import CaptureService

router = APIRouter(prefix="/captures", tags=["captures"])


def _capture_service(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> CaptureService:
    bound = session_factory.kw.get("bind")
    engine = bound if isinstance(bound, AsyncEngine) else get_engine()
    return CaptureService(engine=engine, session_factory=session_factory, settings=settings)


@router.post(
    "/preview",
    response_model=CapturePreviewResponse,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("30/hour", key_func=get_user_or_ip_rate_limit_key)
async def preview_captured_job(
    request: Request,
    payload: CapturePreviewRequest,
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> CapturePreviewResponse:
    """Extract editable job fields from pasted posting text without persisting to the DB."""
    del request
    return await _capture_service(session_factory, settings).preview_capture(
        user_id=current_user.id,
        payload=payload,
    )


@router.post(
    "",
    response_model=CaptureConfirmResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("20/hour", key_func=get_user_or_ip_rate_limit_key)
async def confirm_captured_job(
    request: Request,
    payload: CaptureConfirmRequest,
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> CaptureConfirmResponse:
    """Persist student-confirmed private job listing without extra LLM calls and score for owner."""
    del request
    return await _capture_service(session_factory, settings).confirm_capture(
        user_id=current_user.id,
        payload=payload,
    )


@router.delete(
    "/{job_id}",
    response_model=CaptureDeleteResponse,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("30/minute", key_func=get_user_or_ip_rate_limit_key)
async def delete_captured_job(
    request: Request,
    job_id: UUID,
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> CaptureDeleteResponse:
    """Delete an owner's private captured listing (404 for shared or other users' jobs)."""
    del request
    return await _capture_service(session_factory, settings).delete_captured_job(
        user_id=current_user.id,
        job_id=job_id,
    )
