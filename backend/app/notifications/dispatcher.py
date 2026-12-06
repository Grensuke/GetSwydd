"""Batched notification dispatcher with retry/backoff and channel routing."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.logging import get_logger
from app.db.repositories.notification_repo import NotificationRepository
from app.notifications.channels import EmailChannel, InAppChannel, NotificationChannel
from app.services.email_service import EmailService

logger = get_logger(__name__)


@dataclass(slots=True)
class DispatchSummary:
    """Execution summary across one dispatcher batch sweep."""

    dry_run: bool = False
    claimed: int = 0
    sent: int = 0
    retried: int = 0
    failed: int = 0
    skipped: int = 0
    sent_by_channel: dict[str, int] = field(default_factory=dict)

    def record_sent(self, channel: str) -> None:
        """Record successful send count per channel."""
        self.sent += 1
        self.sent_by_channel[channel] = self.sent_by_channel.get(channel, 0) + 1


class NotificationDispatcher:
    """Claim due pending notifications and dispatch them through configured channels."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        channels: dict[str, NotificationChannel] | None = None,
        email_service: EmailService | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.channels: dict[str, NotificationChannel] = channels or {
            "inapp": InAppChannel(),
            "email": EmailChannel(settings, email_service=email_service),
        }

    async def dispatch_due(
        self,
        *,
        user_id: UUID | None = None,
        now_utc: datetime | None = None,
        dry_run: bool = False,
        max_batches: int = 20,
    ) -> DispatchSummary:
        """Dispatch all currently due pending notifications without overlapping workers."""
        dispatch_time = now_utc or datetime.now(UTC)
        summary = DispatchSummary(dry_run=dry_run)
        batch_size = max(1, self.settings.notification_dispatch_batch_size)

        for _ in range(max_batches):
            async with self.session_factory() as db:
                repo = NotificationRepository(db)
                items = await repo.claim_due_pending(
                    now_utc=dispatch_time,
                    limit=batch_size,
                    user_id=user_id,
                )
                if not items:
                    await db.rollback()
                    break

                summary.claimed += len(items)
                if dry_run:
                    for item in items:
                        if item.notification.channel == "email" and not item.user.email_verified:
                            summary.skipped += 1
                        else:
                            summary.record_sent(item.notification.channel)
                    await db.rollback()
                    break

                for item in items:
                    notif = item.notification
                    user = item.user
                    channel_impl = self.channels.get(notif.channel)
                    if channel_impl is None:
                        notif.status = "failed"
                        notif.error = "unknown_channel"
                        notif.next_retry_at = None
                        summary.failed += 1
                        continue

                    result = await channel_impl.send(notif, user)
                    if result.status == "sent":
                        notif.status = "sent"
                        notif.sent_at = dispatch_time
                        notif.next_retry_at = None
                        notif.error = None
                        summary.record_sent(notif.channel)
                    elif result.status == "skipped":
                        notif.status = "skipped"
                        notif.error = result.error
                        notif.next_retry_at = None
                        summary.skipped += 1
                    else:
                        notif.attempts += 1
                        notif.error = (result.error or "delivery_error")[:500]
                        if notif.attempts >= self.settings.notification_max_attempts:
                            notif.status = "failed"
                            notif.next_retry_at = None
                            summary.failed += 1
                            logger.warning(
                                "Notification delivery permanently failed",
                                extra={
                                    "extra_fields": {
                                        "notification_id": str(notif.id),
                                        "user_id": str(user.id),
                                        "kind": notif.kind,
                                        "channel": notif.channel,
                                        "attempts": notif.attempts,
                                        "err": notif.error,
                                    }
                                },
                            )
                        else:
                            delay_secs = self.settings.notification_retry_base_seconds * (
                                2 ** max(0, notif.attempts - 1)
                            )
                            notif.status = "pending"
                            notif.next_retry_at = dispatch_time + timedelta(seconds=delay_secs)
                            summary.retried += 1

                await db.commit()
                if len(items) < batch_size:
                    break

        return summary
