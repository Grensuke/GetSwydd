"""Current authenticated user endpoints (/api/v1/me)."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.api.resumes import get_storage_backend
from app.core.config import Settings, get_settings
from app.core.rate_limit import get_user_or_ip_rate_limit_key, limiter
from app.core.security import clear_auth_cookies, require_csrf
from app.db.models.user import User
from app.db.repositories.account_repo import AccountRepository
from app.db.repositories.user_repo import UserRepository
from app.db.session import get_db_session
from app.schemas.auth import (
    AccountExportResponse,
    DeleteMeRequest,
    MessageResponse,
    UpdateMeRequest,
    UserPublic,
)
from app.services.account_service import AccountService
from app.services.auth_service import AuthService, _to_public
from app.storage.local import LocalDiskStorage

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


@router.get("/export", response_model=AccountExportResponse)
@limiter.limit("10/hour", key_func=get_user_or_ip_rate_limit_key)
async def export_me(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AccountExportResponse:
    """Return all user-owned data as a downloadable JSON portability bundle."""
    del request
    today_iso = datetime.now(UTC).date().isoformat()
    response.headers["Content-Disposition"] = (
        f'attachment; filename="getswydd-export-{today_iso}.json"'
    )
    response.headers["Cache-Control"] = "no-store"
    return await AccountService(AccountRepository(session), settings).export_user_data(
        current_user.id
    )


@router.delete(
    "",
    response_model=MessageResponse,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("5/15 minutes", key_func=get_user_or_ip_rate_limit_key)
async def delete_me(
    request: Request,
    response: Response,
    payload: DeleteMeRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    storage: LocalDiskStorage = Depends(get_storage_backend),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    """Permanently delete user data and uploaded resumes after password re-authentication."""
    del request
    await AccountService(AccountRepository(session)).delete_account(
        user_id=current_user.id,
        password=payload.password,
        confirmation=payload.confirmation,
        storage=storage,
    )
    clear_auth_cookies(response, settings=settings)
    return MessageResponse(message="Your account and personal data have been permanently deleted.")
