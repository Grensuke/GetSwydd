"""Candidate job matching and notification preferences endpoints (/api/v1/preferences)."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.security import require_csrf
from app.db.models.user import User
from app.db.repositories.preference_repo import PreferenceRepository
from app.db.session import get_db_session
from app.schemas.preference import PreferencesPublic, PreferencesUpdate
from app.services.preference_service import PreferenceService

router = APIRouter(prefix="/preferences", tags=["preferences"])


def _preference_service(session: AsyncSession) -> PreferenceService:
    return PreferenceService(PreferenceRepository(session))


@router.get("", response_model=PreferencesPublic)
async def get_preferences(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> PreferencesPublic:
    """Fetch user preferences or read-only hydrated defaults without writing to DB."""
    return await _preference_service(session).get_preferences(current_user.id)


@router.put(
    "",
    response_model=PreferencesPublic,
    dependencies=[Depends(require_csrf)],
)
async def update_preferences(
    payload: PreferencesUpdate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> PreferencesPublic:
    """Validate, canonicalize city names, and upsert user preferences."""
    return await _preference_service(session).update_preferences(
        user_id=current_user.id,
        payload=payload,
    )
