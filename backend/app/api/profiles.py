"""Structured candidate profile and canonical skill taxonomy endpoints."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import Settings, get_settings
from app.db.models.user import User
from app.db.repositories.profile_repo import ProfileRepository
from app.db.repositories.skill_repo import SkillRepository
from app.db.session import get_db_session
from app.schemas.profile import (
    ProfilePublic,
    ProfileWorkspaceStatePublic,
    SkillTaxonomyItem,
)
from app.services.profile_service import ProfileService

profile_router = APIRouter(prefix="/profile", tags=["profile"])
skills_router = APIRouter(prefix="/skills", tags=["skills"])


def _profile_service(session: AsyncSession, settings: Settings) -> ProfileService:
    return ProfileService(
        profile_repo=ProfileRepository(session),
        skill_repo=SkillRepository(session),
        settings=settings,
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


@skills_router.get("/taxonomy", response_model=list[SkillTaxonomyItem])
async def list_skill_taxonomy(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> list[SkillTaxonomyItem]:
    """List canonical skill taxonomy entries for UI autocomplete and normalization."""
    del current_user
    return await _profile_service(session, settings).list_skill_taxonomy()
