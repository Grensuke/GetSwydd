"""In-app notification channel (immediate inbox availability)."""

from app.db.models.notification import Notification
from app.db.models.user import User
from app.notifications.channels.base import DeliveryResult


class InAppChannel:
    """Deliver notifications to the persistent in-app notification inbox."""

    async def send(self, notification: Notification, user: User) -> DeliveryResult:
        """Accept in-app notification for active users without external transport."""
        del notification
        if not user.is_active:
            return DeliveryResult(status="skipped", error="user_inactive")
        return DeliveryResult(status="sent")
