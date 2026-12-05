"""Authenticated match listing and asynchronous match refresh endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api.deps import get_current_user
from app.api.resumes import get_llm_router_override, get_resume_session_factory
from app.core.config import Settings, get_settings
from app.core.rate_limit import get_user_or_ip_rate_limit_key, limiter
from app.core.security import require_csrf
from app.db.models.user import User
from app.db.session import get_engine
from app.llm.router import LLMRouter
from app.schemas.match import (
    ApplyPriority,
    MatchListResponse,
    MatchRefreshAcceptedResponse,
    MatchRunPublic,
)
from app.services.match_service import MatchService

router = APIRouter(prefix="/matches", tags=["matches"])


def _match_service(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    router_override: LLMRouter | None = None,
) -> MatchService:
    bound = session_factory.kw.get("bind")
    engine = bound if isinstance(bound, AsyncEngine) else get_engine()
    return MatchService(
        engine=engine,
        session_factory=session_factory,
        settings=settings,
        router_override=router_override,
    )


@router.get("", response_model=MatchListResponse)
async def list_matches(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    priority: ApplyPriority | None = Query(default=None),
    opportunity_type: str | None = Query(default=None, pattern="^(internship|job)$"),
    min_score: float | None = Query(default=None, ge=0.0, le=100.0),
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> MatchListResponse:
    """List paginated matches ordered strictly Tier 1 (LLM-reranked) before Tier 2."""
    return await _match_service(session_factory, settings).list_matches(
        user_id=current_user.id,
        limit=limit,
        offset=offset,
        priority=priority,
        opportunity_type=opportunity_type,
        min_score=min_score,
    )


@router.post(
    "/refresh",
    response_model=MatchRefreshAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("10/minute", key_func=get_user_or_ip_rate_limit_key)
async def refresh_matches(
    request: Request,
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
    llm_router: LLMRouter | None = Depends(get_llm_router_override),
) -> MatchRefreshAcceptedResponse:
    """Queue a background match refresh for the authenticated student and return 202."""
    del request
    svc = _match_service(session_factory, settings, router_override=llm_router)
    return await svc.enqueue_match_run(user_id=current_user.id, trigger="manual_refresh")


@router.get("/status", response_model=MatchRunPublic | None)
async def get_latest_match_status(
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> MatchRunPublic | None:
    """Return latest match_runs status for the authenticated user."""
    return await _match_service(session_factory, settings).get_latest_status(
        user_id=current_user.id
    )


@router.get("/refresh/{run_id}", response_model=MatchRunPublic)
async def get_match_refresh_status(
    run_id: UUID,
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> MatchRunPublic:
    """Poll status of a specific match_runs execution owned by the authenticated user."""
    return await _match_service(session_factory, settings).get_match_run_status(
        user_id=current_user.id,
        run_id=run_id,
    )
