"""Authenticated REST API endpoints for user in-app notifications & email unsubscribe."""

from html import escape
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_current_user
from app.api.resumes import get_resume_session_factory
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.rate_limit import limiter
from app.core.security import require_csrf
from app.db.models.user import User
from app.schemas.auth import MessageResponse
from app.schemas.notification import (
    NotificationKind,
    NotificationListResponse,
    NotificationReadAllResponse,
    NotificationReadResponse,
)
from app.services.notification_service import NotificationService

router = APIRouter(prefix="/notifications", tags=["notifications"])


class UnsubscribeBody(BaseModel):
    """Optional JSON body containing signed unsubscribe token."""

    token: str | None = None


def _render_unsubscribe_html(
    *,
    title: str,
    body_html: str,
    settings_url: str,
) -> str:
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{escape(title)} — GetSwydd</title>"
        "<style>"
        "body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;"
        "background:#FAFAFB;color:#0F1222;margin:0;padding:32px 16px;}"
        ".card{max-width:460px;margin:40px auto;background:#FFFFFF;border:1px solid #E6E8EF;"
        "border-radius:12px;padding:24px;}"
        ".btn{display:inline-block;background:#4F46E5;color:#FFFFFF;border:none;border-radius:8px;"
        "padding:10px 18px;font-size:14px;font-weight:500;cursor:pointer;min-height:44px;}"
        ".muted{font-size:13px;color:#5B6178;line-height:1.5;}"
        "</style></head><body><div class='card'>"
        "<p style='font-size:12px;font-weight:600;color:#4F46E5;letter-spacing:0.04em;"
        "text-transform:uppercase;margin:0 0 8px;'>GetSwydd</p>"
        f"<h1 style='font-size:20px;margin:0 0 12px;'>{escape(title)}</h1>"
        f"{body_html}"
        "<p class='muted' style='margin-top:20px;'>"
        f"<a href='{escape(settings_url, quote=True)}' style='color:#4F46E5;'>"
        "Manage notification settings</a></p>"
        "</div></body></html>"
    )


@router.get(
    "/unsubscribe",
    response_class=HTMLResponse,
)
@limiter.limit("30/minute")
async def unsubscribe_confirmation_page(
    request: Request,
    token: str | None = Query(default=None),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    """Render confirmation button without changing preferences (scanner/prefetch safe)."""
    del request
    settings_url = f"{settings.next_public_app_url.rstrip('/')}/settings"
    if not token:
        return HTMLResponse(
            content=_render_unsubscribe_html(
                title="Invalid unsubscribe link",
                body_html="<p class='muted'>Missing unsubscribe token.</p>",
                settings_url=settings_url,
            ),
            status_code=400,
        )

    try:
        await NotificationService(session_factory).validate_unsubscribe_token(
            token=token,
            settings=settings,
        )
    except AppError:
        return HTMLResponse(
            content=_render_unsubscribe_html(
                title="Link expired or invalid",
                body_html=(
                    "<p class='muted'>This unsubscribe link is invalid or has expired. "
                    "You can turn off email alerts anytime from Settings.</p>"
                ),
                settings_url=settings_url,
            ),
            status_code=400,
        )

    action_url = f"/api/v1/notifications/unsubscribe?token={escape(token, quote=True)}"
    body_html = (
        "<p class='muted'>Click below to turn off GetSwydd notification emails. "
        "Your in-app inbox alerts will remain enabled.</p>"
        f"<form method='post' action='{action_url}' style='margin-top:16px;'>"
        "<button type='submit' class='btn'>Unsubscribe from emails</button></form>"
    )
    return HTMLResponse(
        content=_render_unsubscribe_html(
            title="Turn off email alerts?",
            body_html=body_html,
            settings_url=settings_url,
        ),
        status_code=200,
    )


@router.post(
    "/unsubscribe",
    response_model=MessageResponse,
)
@limiter.limit("20/minute")
async def unsubscribe_email_one_click(
    request: Request,
    token: str | None = Query(default=None),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Process RFC 8058 one-click POST or confirmation button to disable email alerts."""
    resolved_token = token
    if not resolved_token:
        ctype = (request.headers.get("content-type") or "").lower()
        if "application/json" in ctype:
            raw_json = await request.json()
            if isinstance(raw_json, dict) and isinstance(raw_json.get("token"), str):
                resolved_token = raw_json["token"]

    if not resolved_token:
        raise AppError(
            code="INVALID_UNSUBSCRIBE_TOKEN",
            message="Missing unsubscribe token.",
            status_code=400,
        )

    await NotificationService(session_factory).unsubscribe_email(
        token=resolved_token,
        settings=settings,
    )

    accept = (request.headers.get("accept") or "").lower()
    if "text/html" in accept and "application/json" not in accept:
        settings_url = f"{settings.next_public_app_url.rstrip('/')}/settings"
        return HTMLResponse(
            content=_render_unsubscribe_html(
                title="Unsubscribed",
                body_html=(
                    "<p class='muted'>Email notifications have been turned off. "
                    "You can re-enable them anytime from Settings.</p>"
                ),
                settings_url=settings_url,
            ),
            status_code=200,
        )

    return JSONResponse(
        status_code=200,
        content={"message": "Email notifications have been turned off."},
    )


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
