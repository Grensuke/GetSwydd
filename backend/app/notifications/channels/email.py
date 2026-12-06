"""Email notification channel with verification defense-in-depth and safe escaping."""

from app.core.config import Settings
from app.db.models.notification import Notification
from app.db.models.user import User
from app.notifications.channels.base import DeliveryResult
from app.notifications.templates import render_notification_email
from app.services.email_service import EmailService


class EmailChannel:
    """Deliver email notifications via EmailService + SMTP."""

    def __init__(self, settings: Settings, email_service: EmailService | None = None) -> None:
        self.settings = settings
        self.email_service = email_service or EmailService(settings)

    async def send(self, notification: Notification, user: User) -> DeliveryResult:
        """Render escaped email and send via SMTP; never send to unverified users."""
        if not user.is_active:
            return DeliveryResult(status="skipped", error="user_inactive")
        if not user.email_verified:
            return DeliveryResult(status="skipped", error="email_unverified")

        subject, text_body, html_body = render_notification_email(
            notification,
            user,
            settings=self.settings,
        )
        settings_url = f"{self.settings.next_public_app_url.rstrip('/')}/settings"
        try:
            await self.email_service.send_notification_email(
                user_id=user.id,
                notification_id=notification.id,
                kind=notification.kind,
                to_email=user.email,
                subject=subject,
                text_body=text_body,
                html_body=html_body,
                settings_url=settings_url,
            )
        except Exception as exc:
            return DeliveryResult(status="failed", error=type(exc).__name__)
        return DeliveryResult(status="sent")
