"""Authenticated service layer for listing and acknowledging user notifications."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import AppError, UnauthorizedError
from app.core.logging import get_logger
from app.core.security import decode_unsubscribe_token
from app.db.models.notification import Notification
from app.db.repositories.notification_repo import NotificationRepository
from app.schemas.notification import (
    NotificationChannelName,
    NotificationKind,
    NotificationListResponse,
    NotificationPublic,
    NotificationReadAllResponse,
    NotificationReadResponse,
    NotificationStatusName,
)

logger = get_logger(__name__)


def _to_public(row: Notification) -> NotificationPublic:
    kind: NotificationKind = row.kind  # type: ignore[assignment]
    channel: NotificationChannelName = row.channel  # type: ignore[assignment]
    status: NotificationStatusName = row.status  # type: ignore[assignment]
    return NotificationPublic(
        id=row.id,
        job_id=row.job_id,
        kind=kind,
        channel=channel,
        status=status,
        payload_json=dict(row.payload_json or {}),
        scheduled_for=row.scheduled_for,
        sent_at=row.sent_at,
        read_at=row.read_at,
        created_at=row.created_at,
    )


class NotificationService:
    """User-scoped notifications inbox operations (strict IDOR isolation)."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self.session_factory = session_factory

    async def list_notifications(
        self,
        *,
        user_id: UUID,
        limit: int = 20,
        offset: int = 0,
        unread_only: bool = False,
        kind: NotificationKind | None = None,
    ) -> NotificationListResponse:
        """List paginated sent in-app notifications scoped strictly to user_id."""
        async with self.session_factory() as db:
            repo = NotificationRepository(db)
            rows, total, unread_count = await repo.list_inapp_notifications(
                user_id=user_id,
                limit=limit,
                offset=offset,
                unread_only=unread_only,
                kind=kind,
            )
            return NotificationListResponse(
                items=[_to_public(r) for r in rows],
                total=total,
                unread_count=unread_count,
                limit=limit,
                offset=offset,
                has_more=(offset + len(rows)) < total,
            )

    async def mark_read(
        self,
        *,
        user_id: UUID,
        notification_id: UUID,
    ) -> NotificationReadResponse:
        """Mark one user-owned in-app notification read; raise 404 on missing or IDOR."""
        now_utc = datetime.now(UTC)
        async with self.session_factory() as db:
            repo = NotificationRepository(db)
            updated = await repo.mark_inapp_read(
                user_id=user_id,
                notification_id=notification_id,
                now_utc=now_utc,
            )
            if updated is None:
                raise AppError(
                    code="NOTIFICATION_NOT_FOUND",
                    message="Notification not found.",
                    status_code=404,
                )
            unread_count = await repo.unread_inapp_count(user_id=user_id)
            await db.commit()
            return NotificationReadResponse(
                notification=_to_public(updated),
                unread_count=unread_count,
            )

    async def mark_all_read(self, *, user_id: UUID) -> NotificationReadAllResponse:
        """Mark all unread sent in-app notifications read for user_id."""
        now_utc = datetime.now(UTC)
        async with self.session_factory() as db:
            repo = NotificationRepository(db)
            marked_count = await repo.mark_all_inapp_read(user_id=user_id, now_utc=now_utc)
            await db.commit()
            return NotificationReadAllResponse(
                marked_count=marked_count,
                unread_count=0,
            )

    async def validate_unsubscribe_token(
        self,
        *,
        token: str,
        settings: Settings,
    ) -> UUID:
        """Read-only verification of an unsubscribe token without mutating any state."""
        user_id = decode_unsubscribe_token(token, settings)
        async with self.session_factory() as db:
            repo = NotificationRepository(db)
            if not await repo.is_active_user(user_id):
                raise UnauthorizedError(
                    "This unsubscribe link is invalid or expired.",
                    code="INVALID_UNSUBSCRIBE_TOKEN",
                )
        return user_id

    async def unsubscribe_email(
        self,
        *,
        token: str,
        settings: Settings,
    ) -> UUID:
        """Verify signed token and disable email notifications (in-app stays intact)."""
        user_id = decode_unsubscribe_token(token, settings)
        async with self.session_factory() as db:
            repo = NotificationRepository(db)
            ok = await repo.disable_email_channel(user_id)
            if not ok:
                raise UnauthorizedError(
                    "This unsubscribe link is invalid or expired.",
                    code="INVALID_UNSUBSCRIBE_TOKEN",
                )
            await db.commit()
        logger.info(
            "User unsubscribed from email notifications",
            extra={"extra_fields": {"user_id": str(user_id)}},
        )
        return user_id
