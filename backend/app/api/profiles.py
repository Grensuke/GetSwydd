"""Structured candidate profile and canonical skill taxonomy endpoints."""

from uuid import UUID

from fastapi import APIRouter, Body, Depends, Request
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api.deps import get_current_user
from app.api.resumes import get_llm_router_override, get_resume_session_factory
from app.core.config import Settings, get_settings
from app.core.rate_limit import get_user_or_ip_rate_limit_key, limiter
from app.core.security import require_csrf
from app.db.models.user import User
from app.db.repositories.profile_repo import ProfileRepository
from app.db.repositories.resume_repo import ResumeRepository
from app.db.repositories.skill_repo import SkillRepository
from app.db.session import get_db_session, get_engine
from app.llm.router import LLMRouter
from app.schemas.profile import (
    ProfileConfirmRequest,
    ProfileDiscardResponse,
    ProfileMutationPublic,
    ProfilePublic,
    ProfileUpdateRequest,
    ProfileVersionItem,
    ProfileWorkspaceStatePublic,
    SkillTaxonomyItem,
)
from app.services.match_service import MatchService
from app.services.profile_service import ProfileService

profile_router = APIRouter(prefix="/profile", tags=["profile"])
skills_router = APIRouter(prefix="/skills", tags=["skills"])


def _profile_service(session: AsyncSession, settings: Settings) -> ProfileService:
    return ProfileService(
        profile_repo=ProfileRepository(session),
        skill_repo=SkillRepository(session),
        settings=settings,
        resume_repo=ResumeRepository(session),
    )


@profile_router.get("", response_model=ProfilePublic)
async def get_current_profile(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ProfilePublic:
    """Fetch the authenticated student's active or newest draft profile."""
    return await _profile_service(session, settings).get_current_profile(current_user.id)


@profile_router.get("/draft", response_model=ProfilePublic)
async def get_latest_draft_profile(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ProfilePublic:
    """Fetch the student's newest pending unconfirmed draft profile without activating it."""
    return await _profile_service(session, settings).get_latest_draft_profile(current_user.id)


@profile_router.get("/state", response_model=ProfileWorkspaceStatePublic)
async def get_profile_workspace_state(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ProfileWorkspaceStatePublic:
    """Fetch active confirmed profile and pending unconfirmed draft separately for M4."""
    return await _profile_service(session, settings).get_profile_workspace_state(current_user.id)


@profile_router.get("/versions", response_model=list[ProfileVersionItem])
async def list_profile_versions(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> list[ProfileVersionItem]:
    """List all structured profile versions owned by the authenticated student."""
    return await _profile_service(session, settings).list_profile_versions(current_user.id)


@profile_router.put(
    "",
    response_model=ProfileMutationPublic,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("30/minute", key_func=get_user_or_ip_rate_limit_key)
async def update_profile(
    request: Request,
    payload: ProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ProfileMutationPublic:
    """Save edits to a draft profile (or fork a new draft when editing a confirmed profile)."""
    del request
    return await _profile_service(session, settings).update_profile(
        user_id=current_user.id,
        payload=payload,
    )


@profile_router.post(
    "/confirm",
    response_model=ProfileMutationPublic,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("10/minute", key_func=get_user_or_ip_rate_limit_key)
async def confirm_profile(
    request: Request,
    payload: ProfileConfirmRequest | None = Body(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
    llm_router: LLMRouter | None = Depends(get_llm_router_override),
) -> ProfileMutationPublic:
    """Confirm and activate a profile version atomically while syncing active resume state."""
    del request
    effective = payload or ProfileConfirmRequest()
    result = await _profile_service(session, settings).confirm_profile(
        user_id=current_user.id,
        user_email=current_user.email,
        profile_id=effective.profile_id,
        accepted_skill_ids=effective.accepted_skill_ids,
        router=llm_router,
    )
    bound = session_factory.kw.get("bind")
    engine = bound if isinstance(bound, AsyncEngine) else get_engine()
    await MatchService(
        engine=engine,
        session_factory=session_factory,
        settings=settings,
        router_override=llm_router,
    ).enqueue_match_run(user_id=current_user.id, trigger="profile_confirm")
    return result


@profile_router.delete(
    "/{profile_id}",
    response_model=ProfileDiscardResponse,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("20/minute", key_func=get_user_or_ip_rate_limit_key)
async def delete_profile_version(
    request: Request,
    profile_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ProfileDiscardResponse:
    """Delete a non-active profile version (draft or archived); refuses to delete active profile."""
    del request
    return await _profile_service(session, settings).delete_profile_version(
        user_id=current_user.id,
        profile_id=profile_id,
    )


@skills_router.get("/taxonomy", response_model=list[SkillTaxonomyItem])
async def list_skill_taxonomy(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> list[SkillTaxonomyItem]:
    """List canonical skill taxonomy entries for UI autocomplete and normalization."""
    del current_user
    return await _profile_service(session, settings).list_skill_taxonomy()
