"""Current authenticated user endpoints (/api/v1/me)."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import Settings, get_settings
from app.core.security import require_csrf
from app.db.models.user import User
from app.db.repositories.user_repo import UserRepository
from app.db.session import get_db_session
from app.schemas.auth import UpdateMeRequest, UserPublic
from app.services.auth_service import AuthService, _to_public

router = APIRouter(prefix="/me", tags=["me"])


@router.get("", response_model=UserPublic)
async def get_me(current_user: User = Depends(get_current_user)) -> UserPublic:
    """Return the authenticated user's public profile."""
    return _to_public(current_user)


@router.patch(
    "",
    response_model=UserPublic,
    dependencies=[Depends(require_csrf)],
)
async def update_me(
    payload: UpdateMeRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> UserPublic:
    """Update authenticated user's name or timezone."""
    svc = AuthService(UserRepository(session), settings)
    return await svc.update_me(current_user, payload)
