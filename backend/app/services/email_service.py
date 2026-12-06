"""Async SMTP email delivery service (Mailpit in development)."""

from email.message import EmailMessage
from html import escape
from uuid import UUID

import aiosmtplib

from app.core.config import Settings
from app.core.logging import get_logger

logger = get_logger(__name__)


def _render_html_card(
    *,
    title: str,
    greeting: str,
    intro: str,
    cta_label: str,
    cta_url: str,
    footer: str,
) -> str:
    """Render a minimal, mobile-friendly HTML transactional email card."""
    font_stack = "-apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif"
    card_style = (
        "max-width:520px; margin:0 auto; background:#FFFFFF; "
        "border:1px solid #E6E8EF; border-radius:12px; padding:24px;"
    )
    btn_style = (
        "display:inline-block; background:#4F46E5; color:#FFFFFF; text-decoration:none; "
        "padding:10px 18px; border-radius:8px; font-size:14px; font-weight:500;"
    )
    return (
        "<!doctype html><html>"
        f'<body style="font-family:{font_stack}; background:#FAFAFB; color:#0F1222; padding:24px;">'
        f'<div style="{card_style}">'
        f'<p style="font-size:16px; font-weight:600; margin:0 0 12px;">{escape(title)}</p>'
        '<p style="font-size:14px; color:#5B6178; line-height:1.5; margin:0 0 20px;">'
        f"{escape(greeting)}, {escape(intro)}</p>"
        f'<a href="{escape(cta_url)}" style="{btn_style}">{escape(cta_label)}</a>'
        f'<p style="font-size:12px; color:#5B6178; margin:20px 0 0;">{escape(footer)}</p>'
        "</div></body></html>"
    )


class EmailService:
    """Renders and sends transactional auth emails via SMTP."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def send_verification_email(
        self,
        *,
        user_id: UUID,
        to_email: str,
        full_name: str,
        raw_token: str,
    ) -> None:
        """Send an email verification link asynchronously without raising to callers."""
        base_url = self.settings.next_public_app_url.rstrip("/")
        verify_url = f"{base_url}/verify?token={raw_token}"
        subject = "Verify your GetSwydd email"
        first_name = full_name.split()[0] if full_name.strip() else "there"
        hours = self.settings.verify_token_hours
        text_body = (
            f"Hi {full_name},\n\n"
            "Verify your email address to enable deadline reminders and daily digests:\n"
            f"{verify_url}\n\n"
            f"This link expires in {hours} hours.\n"
            "If you didn't sign up for GetSwydd, you can safely ignore this email.\n"
        )
        html_body = _render_html_card(
            title=subject,
            greeting=f"Hi {first_name}",
            intro=(
                "confirm your email address to receive deadline reminders "
                "and daily opportunity digests."
            ),
            cta_label="Verify email address",
            cta_url=verify_url,
            footer=(
                f"This link expires in {hours} hours. "
                "If you did not create a GetSwydd account, ignore this email."
            ),
        )
        await self._send_safe(
            user_id=user_id,
            purpose="verify_email",
            to_email=to_email,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
        )

    async def send_password_reset_email(
        self,
        *,
        user_id: UUID,
        to_email: str,
        full_name: str,
        raw_token: str,
    ) -> None:
        """Send a one-time password reset link asynchronously without raising to callers."""
        base_url = self.settings.next_public_app_url.rstrip("/")
        reset_url = f"{base_url}/reset-password?token={raw_token}"
        subject = "Reset your GetSwydd password"
        first_name = full_name.split()[0] if full_name.strip() else "there"
        minutes = self.settings.reset_token_minutes
        text_body = (
            f"Hi {full_name},\n\n"
            "Use this one-time link to reset your GetSwydd password:\n"
            f"{reset_url}\n\n"
            f"This link expires in {minutes} minutes.\n"
            "If you didn't request a password reset, you can safely ignore this email.\n"
        )
        html_body = _render_html_card(
            title=subject,
            greeting=f"Hi {first_name}",
            intro="click below to choose a new password for your GetSwydd account.",
            cta_label="Reset password",
            cta_url=reset_url,
            footer=f"This link expires in {minutes} minutes.",
        )
        await self._send_safe(
            user_id=user_id,
            purpose="reset_password",
            to_email=to_email,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
        )

    async def send_notification_email(
        self,
        *,
        user_id: UUID,
        notification_id: UUID,
        kind: str,
        to_email: str,
        subject: str,
        text_body: str,
        html_body: str,
        settings_url: str,
        unsubscribe_url: str | None = None,
    ) -> None:
        """Send a notification email and raise on SMTP error so dispatcher can retry."""
        msg = EmailMessage()
        msg["From"] = self.settings.email_from
        msg["To"] = to_email
        msg["Subject"] = subject
        target_unsub = unsubscribe_url or settings_url
        msg["List-Unsubscribe"] = f"<{target_unsub}>"
        if unsubscribe_url:
            msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
        msg.set_content(text_body)
        msg.add_alternative(html_body, subtype="html")

        await aiosmtplib.send(
            msg,
            hostname=self.settings.smtp_host,
            port=self.settings.smtp_port,
            username=self.settings.smtp_user or None,
            password=self.settings.smtp_password.get_secret_value() or None,
            timeout=10.0,
        )
        logger.info(
            "Notification email sent",
            extra={
                "extra_fields": {
                    "user_id": str(user_id),
                    "notification_id": str(notification_id),
                    "kind": kind,
                }
            },
        )

    async def _send_safe(
        self,
        *,
        user_id: UUID,
        purpose: str,
        to_email: str,
        subject: str,
        text_body: str,
        html_body: str,
    ) -> None:
        """Dispatch multipart email via SMTP; log IDs only on failure."""
        msg = EmailMessage()
        msg["From"] = self.settings.email_from
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.set_content(text_body)
        msg.add_alternative(html_body, subtype="html")

        try:
            await aiosmtplib.send(
                msg,
                hostname=self.settings.smtp_host,
                port=self.settings.smtp_port,
                username=self.settings.smtp_user or None,
                password=self.settings.smtp_password.get_secret_value() or None,
                timeout=10.0,
            )
            logger.info(
                "Transactional email sent",
                extra={"extra_fields": {"user_id": str(user_id), "purpose": purpose}},
            )
        except Exception as exc:
            logger.warning(
                "Transactional email failed",
                extra={
                    "extra_fields": {
                        "user_id": str(user_id),
                        "purpose": purpose,
                        "err": type(exc).__name__,
                    }
                },
            )
