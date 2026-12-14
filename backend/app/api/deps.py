"""FastAPI dependencies for authentication and scoped user resolution."""

from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import ForbiddenError, UnauthorizedError
from app.core.security import (
    ACCESS_COOKIE_NAME,
    EXTENSION_CAPTURE_SCOPE,
    EXTENSION_TOKEN_PREFIX,
    decode_access_token,
    hash_token,
)
from app.db.models.user import ExtensionToken, User
from app.db.repositories.extension_token_repo import ExtensionTokenRepository
from app.db.repositories.user_repo import UserRepository
from app.db.session import get_db_session


@dataclass(frozen=True, slots=True)
class ExtensionAuthContext:
    """Resolved active User and ExtensionToken authenticated purely via Bearer token."""

    user: User
    token: ExtensionToken


async def get_current_user(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> User:
    """Resolve and return the authenticated active User from the access cookie."""
    token = request.cookies.get(ACCESS_COOKIE_NAME)
    if not token:
        raise UnauthorizedError("Authentication required. Please log in.")

    user_id = decode_access_token(token, settings)
    user = await UserRepository(session).get_by_id(user_id)
    if user is None or not user.is_active:
        raise UnauthorizedError("Session is no longer valid. Please log in again.")
    return user


async def get_optional_user(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> User | None:
    """Return the authenticated User if access cookie is valid, otherwise None."""
    token = request.cookies.get(ACCESS_COOKIE_NAME)
    if not token:
        return None
    try:
        user_id = decode_access_token(token, settings)
    except UnauthorizedError:
        return None
    user = await UserRepository(session).get_by_id(user_id)
    if user is None or not user.is_active:
        return None
    return user


async def get_extension_capture_auth(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> ExtensionAuthContext:
    """Authenticate an extension caller strictly by scoped Bearer token (never cookies)."""
    auth_header = request.headers.get("Authorization") or ""
    if not auth_header.startswith("Bearer "):
        raise UnauthorizedError(
            "Valid extension bearer token required.",
            code="EXTENSION_AUTH_REQUIRED",
        )
    raw_token = auth_header.removeprefix("Bearer ").strip()
    if not raw_token or not raw_token.startswith(EXTENSION_TOKEN_PREFIX):
        raise UnauthorizedError(
            "Invalid or malformed extension token.",
            code="EXTENSION_TOKEN_INVALID",
        )

    token_hash = hash_token(raw_token)
    repo = ExtensionTokenRepository(session)
    found = await repo.get_active_token_and_user_by_hash(token_hash=token_hash)
    if found is None:
        raise UnauthorizedError(
            "Invalid or expired extension token.",
            code="EXTENSION_TOKEN_INVALID",
        )

    token_row, user = found
    now_utc = datetime.now(UTC)
    if token_row.revoked_at is not None:
        raise UnauthorizedError(
            "This extension token has been revoked.",
            code="EXTENSION_TOKEN_REVOKED",
        )
    if token_row.expires_at <= now_utc:
        raise UnauthorizedError(
            "This extension token has expired.",
            code="EXTENSION_TOKEN_EXPIRED",
        )
    if not user.is_active:
        raise UnauthorizedError(
            "Account is no longer active.",
            code="EXTENSION_TOKEN_INVALID",
        )
    if EXTENSION_CAPTURE_SCOPE not in (token_row.scopes or []):
        raise ForbiddenError(
            "Extension token lacks required capture:write scope.",
            code="EXTENSION_SCOPE_DENIED",
        )

    token_row.last_used_at = now_utc
    await session.commit()
    return ExtensionAuthContext(user=user, token=token_row)
