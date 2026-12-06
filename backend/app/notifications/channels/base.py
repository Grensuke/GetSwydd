"""Notification delivery channel protocol and result type."""

from dataclasses import dataclass
from typing import Literal, Protocol

from app.db.models.notification import Notification
from app.db.models.user import User

DeliveryStatus = Literal["sent", "failed", "skipped"]


@dataclass(frozen=True, slots=True)
class DeliveryResult:
    """Outcome from attempting to deliver a single notification over a channel."""

    status: DeliveryStatus
    error: str | None = None


class NotificationChannel(Protocol):
    """Transport contract implemented by InApp, Email, and future Telegram channels."""

    async def send(self, notification: Notification, user: User) -> DeliveryResult:
        """Deliver one pending notification to its recipient."""
        ...
