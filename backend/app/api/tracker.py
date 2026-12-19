"""Authenticated API routes for HW-R3 Kanban tracker, analytics, and interview prep."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api.deps import get_current_user
from app.api.resumes import get_resume_session_factory
from app.core.config import Settings, get_settings
from app.core.rate_limit import limiter
from app.core.security import require_csrf
from app.db.models.user import User
from app.db.session import get_engine
from app.schemas.tracker import (
    InterviewPrepResponse,
    TrackerAnalyticsResponse,
    TrackerBoardResponse,
    TrackerCardPublic,
    TrackerMoveRequest,
)
from app.services.tracker_service import TrackerService

router = APIRouter(tags=["tracker"])


def _tracker_service(
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> TrackerService:
    bound = session_factory.kw.get("bind")
    engine = bound if isinstance(bound, AsyncEngine) else get_engine()
    return TrackerService(engine=engine, session_factory=session_factory, settings=settings)


@router.get("/tracker", response_model=TrackerBoardResponse)
@limiter.limit("60/minute")
async def get_tracker_board(
    request: Request,
    current_user: User = Depends(get_current_user),
    svc: TrackerService = Depends(_tracker_service),
) -> TrackerBoardResponse:
    """Return the authenticated student's 5-column application tracker board."""
    del request
    return await svc.get_board(user_id=current_user.id)


@router.patch(
    "/tracker/{job_id}",
    response_model=TrackerCardPublic,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("60/minute")
async def move_tracker_card(
    request: Request,
    job_id: UUID,
    payload: TrackerMoveRequest,
    current_user: User = Depends(get_current_user),
    svc: TrackerService = Depends(_tracker_service),
) -> TrackerCardPublic:
    """Move a job card between Kanban columns and/or change follow-up reminder cadence."""
    del request
    return await svc.move_card(user_id=current_user.id, job_id=job_id, payload=payload)


@router.get("/tracker/analytics", response_model=TrackerAnalyticsResponse)
@limiter.limit("60/minute")
async def get_tracker_analytics(
    request: Request,
    current_user: User = Depends(get_current_user),
    svc: TrackerService = Depends(_tracker_service),
) -> TrackerAnalyticsResponse:
    """Return per-source application volume and response rate analytics."""
    del request
    return await svc.get_analytics(user_id=current_user.id)


@router.get("/jobs/{job_id}/interview-prep", response_model=InterviewPrepResponse)
@limiter.limit("30/minute")
async def get_job_interview_prep(
    request: Request,
    job_id: UUID,
    refresh: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    svc: TrackerService = Depends(_tracker_service),
) -> InterviewPrepResponse:
    """Return cached or freshly generated 8-10 fact-cited interview questions for job_id."""
    del request
    return await svc.get_or_generate_interview_prep(
        user_id=current_user.id,
        job_id=job_id,
        force_refresh=refresh,
    )
