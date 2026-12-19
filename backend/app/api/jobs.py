"""Authenticated job detail, saved/applied queries, and action status endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api.deps import get_current_user
from app.api.resumes import get_resume_session_factory
from app.core.config import Settings, get_settings
from app.core.rate_limit import get_user_or_ip_rate_limit_key, limiter
from app.core.security import require_csrf
from app.db.models.user import User
from app.db.session import get_engine
from app.schemas.admin import JobFlagCreateRequest, JobFlagPublic
from app.schemas.match import (
    JobStatusUpdateRequest,
    JobStatusUpdateResponse,
    MatchDetailPublic,
    SavedJobsListResponse,
)
from app.services.admin_service import AdminService
from app.services.match_service import MatchService

router = APIRouter(prefix="/jobs", tags=["jobs"])


def _match_service(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> MatchService:
    bound = session_factory.kw.get("bind")
    engine = bound if isinstance(bound, AsyncEngine) else get_engine()
    return MatchService(engine=engine, session_factory=session_factory, settings=settings)


@router.get("/saved", response_model=SavedJobsListResponse)
async def list_saved_jobs(
    status_filter: str | None = Query(
        default=None, alias="status", pattern="^(saved|applied|dismissed)$"
    ),
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> SavedJobsListResponse:
    """List saved/applied jobs backed by user_job_status JOIN jobs independent of matches."""
    return await _match_service(session_factory, settings).list_saved_jobs(
        user_id=current_user.id,
        status_filter=status_filter,
    )


@router.get("/{job_id}", response_model=MatchDetailPublic)
async def get_job_detail(
    job_id: UUID,
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> MatchDetailPublic:
    """Fetch full job details alongside the user's current status and active match analysis."""
    return await _match_service(session_factory, settings).get_job_detail(
        user_id=current_user.id,
        job_id=job_id,
    )


@router.put(
    "/{job_id}/status",
    response_model=JobStatusUpdateResponse,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("60/minute", key_func=get_user_or_ip_rate_limit_key)
async def update_job_status(
    request: Request,
    job_id: UUID,
    payload: JobStatusUpdateRequest,
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> JobStatusUpdateResponse:
    """Update saved/dismissed/applied/new state for the authenticated user cleanly."""
    del request
    return await _match_service(session_factory, settings).update_job_status(
        user_id=current_user.id,
        job_id=job_id,
        status=payload.status,
    )


@router.post(
    "/{job_id}/flag",
    response_model=JobFlagPublic,
    dependencies=[Depends(require_csrf)],
)
@limiter.shared_limit("5/minute", scope="jobs_flag", key_func=get_user_or_ip_rate_limit_key)
async def flag_shared_job(
    request: Request,
    job_id: UUID,
    payload: JobFlagCreateRequest,
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> JobFlagPublic:
    """Allow an authenticated student to report a shared job posting (one open flag per job)."""
    del request
    bound = session_factory.kw.get("bind")
    engine = bound if isinstance(bound, AsyncEngine) else get_engine()
    return await AdminService(
        engine=engine, session_factory=session_factory, settings=settings
    ).flag_job_as_candidate(user_id=current_user.id, job_id=job_id, payload=payload)
