"""Cookie-authenticated endpoints for managing scoped Chrome extension bearer tokens."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_current_user
from app.api.resumes import get_resume_session_factory
from app.core.config import Settings, get_settings
from app.core.rate_limit import get_user_or_ip_rate_limit_key, limiter
from app.core.security import require_csrf
from app.db.models.user import User
from app.schemas.extension import (
    ExtensionTokenCreateRequest,
    ExtensionTokenCreateResponse,
    ExtensionTokenListResponse,
    ExtensionTokenPublic,
)
from app.services.extension_token_service import ExtensionTokenService

router = APIRouter(prefix="/extension-tokens", tags=["extension-tokens"])


def _service(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> ExtensionTokenService:
    return ExtensionTokenService(session_factory=session_factory, settings=settings)


@router.get("", response_model=ExtensionTokenListResponse)
@limiter.limit("60/minute", key_func=get_user_or_ip_rate_limit_key)
async def list_extension_tokens(
    request: Request,
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> ExtensionTokenListResponse:
    """List the current user's browser extension tokens (prefixes & metadata only)."""
    del request
    return await _service(session_factory, settings).list_tokens(user_id=current_user.id)


@router.post(
    "",
    response_model=ExtensionTokenCreateResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("10/hour", key_func=get_user_or_ip_rate_limit_key)
async def create_extension_token(
    request: Request,
    payload: ExtensionTokenCreateRequest,
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> ExtensionTokenCreateResponse:
    """Create a scoped capture:write extension token; plaintext raw_token returned once."""
    del request
    return await _service(session_factory, settings).create_token(
        user_id=current_user.id,
        name=payload.name,
        scopes=list(payload.scopes),
        expires_days=payload.expires_days,
    )


@router.delete(
    "/{token_id}",
    response_model=ExtensionTokenPublic,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("30/minute", key_func=get_user_or_ip_rate_limit_key)
async def revoke_extension_token(
    request: Request,
    token_id: UUID,
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> ExtensionTokenPublic:
    """Revoke one owner extension token immediately (404 for unknown/other-user IDs)."""
    del request
    return await _service(session_factory, settings).revoke_token(
        user_id=current_user.id,
        token_id=token_id,
    )
