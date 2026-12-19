"""Authenticated cookie + CSRF API endpoints for HW-R2 grounded tailoring."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api.deps import get_current_user
from app.api.resumes import get_resume_session_factory
from app.core.config import Settings, get_settings
from app.core.rate_limit import get_user_or_ip_rate_limit_key, limiter
from app.core.security import require_csrf
from app.db.models.user import User
from app.db.session import get_engine
from app.schemas.tailoring import TailoredDocumentPublic, TailorGetResponse, TailorJobRequest
from app.services.tailoring_service import TailoringService

router = APIRouter(tags=["tailoring"])


def _service(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> TailoringService:
    bound = session_factory.kw.get("bind")
    engine = bound if isinstance(bound, AsyncEngine) else get_engine()
    return TailoringService(engine=engine, session_factory=session_factory, settings=settings)


@router.get("/jobs/{job_id}/tailor", response_model=TailorGetResponse)
@limiter.limit("60/minute", key_func=get_user_or_ip_rate_limit_key)
async def get_job_tailoring(
    request: Request,
    job_id: UUID,
    response: Response,
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> TailorGetResponse:
    """Fetch cached tailored resume & cover letter alongside daily quota counts."""
    del request
    response.headers["Cache-Control"] = "no-store"
    return await _service(session_factory, settings).get_tailored_state(
        user_id=current_user.id,
        job_id=job_id,
    )


@router.post(
    "/jobs/{job_id}/tailor",
    response_model=TailoredDocumentPublic,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("20/minute", key_func=get_user_or_ip_rate_limit_key)
async def tailor_job_application(
    request: Request,
    job_id: UUID,
    response: Response,
    payload: TailorJobRequest = Body(default_factory=TailorJobRequest),
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> TailoredDocumentPublic:
    """Generate or return cached fact-cited tailored resume & cover letter."""
    del request
    response.headers["Cache-Control"] = "no-store"
    return await _service(session_factory, settings).generate_for_job(
        user_id=current_user.id,
        job_id=job_id,
        force_refresh=payload.force_refresh,
    )


@router.get("/jobs/{job_id}/tailor/export")
@limiter.limit("30/minute", key_func=get_user_or_ip_rate_limit_key)
async def export_tailored_document(
    request: Request,
    job_id: UUID,
    format: Literal["docx", "pdf"] = Query(..., description="Export file format"),
    doc: Literal["resume", "cover_letter"] = Query("resume", description="Document to export"),
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Download verified tailored resume or cover letter as ATS-friendly DOCX or PDF."""
    del request
    payload, media_type, filename = await _service(session_factory, settings).export_for_job(
        user_id=current_user.id,
        job_id=job_id,
        fmt=format,
        doc_kind=doc,
    )
    return Response(
        content=payload,
        media_type=media_type,
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
