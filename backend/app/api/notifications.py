"""Authenticated REST API endpoints for user in-app notifications."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_current_user
from app.api.resumes import get_resume_session_factory
from app.core.security import require_csrf
from app.db.models.user import User
from app.schemas.notification import (
    NotificationKind,
    NotificationListResponse,
    NotificationReadAllResponse,
    NotificationReadResponse,
)
from app.services.notification_service import NotificationService

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=NotificationListResponse)
async def list_notifications(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    unread_only: bool = Query(default=False),
    kind: NotificationKind | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
) -> NotificationListResponse:
    """List paginated in-app notifications for the authenticated user."""
    return await NotificationService(session_factory).list_notifications(
        user_id=current_user.id,
        limit=limit,
        offset=offset,
        unread_only=unread_only,
        kind=kind,
    )


@router.post(
    "/read-all",
    response_model=NotificationReadAllResponse,
    dependencies=[Depends(require_csrf)],
)
async def mark_all_notifications_read(
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
) -> NotificationReadAllResponse:
    """Mark every unread in-app notification read for the authenticated user."""
    return await NotificationService(session_factory).mark_all_read(user_id=current_user.id)


@router.post(
    "/{notification_id}/read",
    response_model=NotificationReadResponse,
    dependencies=[Depends(require_csrf)],
)
async def mark_notification_read(
    notification_id: UUID,
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
) -> NotificationReadResponse:
    """Mark one user-owned in-app notification as read."""
    return await NotificationService(session_factory).mark_read(
        user_id=current_user.id,
        notification_id=notification_id,
    )
