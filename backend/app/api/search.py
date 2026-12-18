"""Cookie-authenticated natural-language job search and saved-search CRUD endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_current_user
from app.api.resumes import get_llm_router_override, get_resume_session_factory
from app.core.config import Settings, get_settings
from app.core.rate_limit import get_user_or_ip_rate_limit_key, limiter
from app.core.security import require_csrf
from app.db.models.user import User
from app.llm.router import LLMRouter
from app.schemas.auth import MessageResponse
from app.schemas.search import (
    ParsedQuery,
    SavedSearchCreateRequest,
    SavedSearchListResponse,
    SavedSearchPublic,
    SavedSearchUpdateRequest,
    SearchExecuteRequest,
    SearchExecuteResponse,
    SearchParseRequest,
)
from app.services.search_service import SearchService

router = APIRouter(prefix="/search", tags=["search"])
saved_router = APIRouter(prefix="/saved-searches", tags=["saved-searches"])


def _service(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    llm_router: LLMRouter | None = None,
) -> SearchService:
    return SearchService(
        session_factory=session_factory,
        settings=settings,
        router_override=llm_router,
    )


@router.post(
    "/parse",
    response_model=ParsedQuery,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("30/minute", key_func=get_user_or_ip_rate_limit_key)
async def parse_nl_search_query(
    request: Request,
    payload: SearchParseRequest,
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
    llm_router: LLMRouter | None = Depends(get_llm_router_override),
) -> ParsedQuery:
    """Parse an NL query into editable filter chips with deterministic-first + anon LLM fallback."""
    del request
    return await _service(session_factory, settings, llm_router=llm_router).parse_query(
        user_id=current_user.id,
        query=payload.query,
    )


@router.post(
    "",
    response_model=SearchExecuteResponse,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("60/minute", key_func=get_user_or_ip_rate_limit_key)
async def execute_nl_search(
    request: Request,
    payload: SearchExecuteRequest,
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> SearchExecuteResponse:
    """Execute job search using parsed/edited filters ranked by resume fit score."""
    del request
    return await _service(session_factory, settings).execute_search(
        user_id=current_user.id,
        payload=payload,
    )


@saved_router.get("", response_model=SavedSearchListResponse)
@limiter.limit("60/minute", key_func=get_user_or_ip_rate_limit_key)
async def list_saved_searches(
    request: Request,
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> SavedSearchListResponse:
    """List saved searches owned by the current authenticated student."""
    del request
    return await _service(session_factory, settings).list_saved_searches(user_id=current_user.id)


@saved_router.post(
    "",
    response_model=SavedSearchPublic,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("20/hour", key_func=get_user_or_ip_rate_limit_key)
async def create_saved_search(
    request: Request,
    payload: SavedSearchCreateRequest,
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> SavedSearchPublic:
    """Save a parsed/edited job search (capped at 10 per user) for daily new-job alerts."""
    del request
    return await _service(session_factory, settings).create_saved_search(
        user_id=current_user.id,
        payload=payload,
    )


@saved_router.patch(
    "/{search_id}",
    response_model=SavedSearchPublic,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("30/minute", key_func=get_user_or_ip_rate_limit_key)
async def update_saved_search(
    request: Request,
    search_id: UUID,
    payload: SavedSearchUpdateRequest,
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> SavedSearchPublic:
    """Update one owner-scoped saved search (404 when owned by another user)."""
    del request
    return await _service(session_factory, settings).update_saved_search(
        user_id=current_user.id,
        search_id=search_id,
        payload=payload,
    )


@saved_router.delete(
    "/{search_id}",
    response_model=MessageResponse,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("30/minute", key_func=get_user_or_ip_rate_limit_key)
async def delete_saved_search(
    request: Request,
    search_id: UUID,
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    """Delete one owner-scoped saved search (404 when owned by another user)."""
    del request
    await _service(session_factory, settings).delete_saved_search(
        user_id=current_user.id,
        search_id=search_id,
    )
    return MessageResponse(message="Saved search deleted.")
