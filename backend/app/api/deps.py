"""FastAPI dependencies for authentication and scoped user resolution."""

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import UnauthorizedError
from app.core.security import ACCESS_COOKIE_NAME, decode_access_token
from app.db.models.user import User
from app.db.repositories.user_repo import UserRepository
from app.db.session import get_db_session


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
