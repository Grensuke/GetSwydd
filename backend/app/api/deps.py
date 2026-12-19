"""FastAPI dependencies for authentication and scoped user resolution."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import ForbiddenError, UnauthorizedError
from app.core.security import (
    ACCESS_COOKIE_NAME,
    EXTENSION_APPLY_CONFIRM_SCOPE,
    EXTENSION_APPLY_READ_SCOPE,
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


async def require_admin(current_user: User = Depends(get_current_user)) -> User:
    """Enforce admin role for protected moderation and audit routes (HTTP 403 otherwise)."""
    if current_user.role != "admin":
        raise ForbiddenError(
            "Administrator privileges required.",
            code="ADMIN_REQUIRED",
        )
    return current_user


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


async def _authenticate_extension_bearer(
    request: Request,
    session: AsyncSession,
    *,
    required_scope: str | None,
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
    if required_scope is not None and required_scope not in (token_row.scopes or []):
        raise ForbiddenError(
            f"Extension token lacks required {required_scope} scope.",
            code="EXTENSION_SCOPE_DENIED",
        )

    token_row.last_used_at = now_utc
    await session.commit()
    return ExtensionAuthContext(user=user, token=token_row)


def require_extension_scope(
    required_scope: str | None,
) -> Callable[..., Awaitable[ExtensionAuthContext]]:
    """Build a FastAPI dependency enforcing a specific Bearer extension scope."""

    async def _dependency(
        request: Request,
        session: AsyncSession = Depends(get_db_session),
    ) -> ExtensionAuthContext:
        return await _authenticate_extension_bearer(
            request,
            session,
            required_scope=required_scope,
        )

    return _dependency


get_extension_any_auth = require_extension_scope(None)
get_extension_capture_auth = require_extension_scope(EXTENSION_CAPTURE_SCOPE)
get_extension_apply_read_auth = require_extension_scope(EXTENSION_APPLY_READ_SCOPE)
get_extension_apply_confirm_auth = require_extension_scope(EXTENSION_APPLY_CONFIRM_SCOPE)
