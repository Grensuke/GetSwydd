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
from app.core.i18n import NOTIFICATION_EMAIL_STRINGS, UiLang, normalize_ui_lang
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


def _resolve_unsubscribe_lang(request: Request, query_lang: str | None = None) -> UiLang:
    if query_lang in ("en", "te", "hi"):
        return normalize_ui_lang(query_lang)
    cookie_lang = request.cookies.get("NEXT_LOCALE")
    return normalize_ui_lang(cookie_lang)


def _render_unsubscribe_html(
    *,
    lang: UiLang = "en",
    title: str,
    body_html: str,
    settings_url: str,
) -> str:
    copy = NOTIFICATION_EMAIL_STRINGS[lang]
    return (
        f"<!doctype html><html lang='{lang}'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{escape(title)} — GetSwydd</title>"
        "<style>"
        "body{font-family:'Noto Sans Telugu','Noto Sans Devanagari',-apple-system,"
        "BlinkMacSystemFont,'Segoe UI',sans-serif;"
        "background:#FAFAFB;color:#0F1222;margin:0;padding:32px 16px;line-height:1.55;}"
        ".card{max-width:460px;margin:40px auto;background:#FFFFFF;border:1px solid #E6E8EF;"
        "border-radius:12px;padding:24px;}"
        ".btn{display:inline-block;background:#183F60;color:#FFFFFF;border:none;border-radius:8px;"
        "padding:10px 18px;font-size:14px;font-weight:500;cursor:pointer;min-height:44px;}"
        ".muted{font-size:13px;color:#5B6178;line-height:1.6;}"
        "</style></head><body><div class='card'>"
        "<p style='font-size:12px;font-weight:600;color:#183F60;letter-spacing:0.04em;"
        "text-transform:uppercase;margin:0 0 8px;'>GetSwydd</p>"
        f"<h1 style='font-size:20px;margin:0 0 12px;'>{escape(title)}</h1>"
        f"{body_html}"
        "<p class='muted' style='margin-top:20px;'>"
        f"<a href='{escape(settings_url, quote=True)}' style='color:#183F60;'>"
        f"{escape(copy['manage_settings'])}</a></p>"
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
    lang: str | None = Query(default=None),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    """Render confirmation button without changing preferences (scanner/prefetch safe)."""
    ui_lang = _resolve_unsubscribe_lang(request, lang)
    copy = NOTIFICATION_EMAIL_STRINGS[ui_lang]
    settings_url = f"{settings.next_public_app_url.rstrip('/')}/settings"
    if not token:
        return HTMLResponse(
            content=_render_unsubscribe_html(
                lang=ui_lang,
                title=copy["unsub_invalid_title"],
                body_html=f"<p class='muted'>{escape(copy['unsub_missing_token'])}</p>",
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
                lang=ui_lang,
                title=copy["unsub_expired_title"],
                body_html=f"<p class='muted'>{escape(copy['unsub_expired_body'])}</p>",
                settings_url=settings_url,
            ),
            status_code=400,
        )

    action_url = (
        f"/api/v1/notifications/unsubscribe?token={escape(token, quote=True)}&lang={ui_lang}"
    )
    body_html = (
        f"<p class='muted'>{escape(copy['unsub_confirm_body'])}</p>"
        f"<form method='post' action='{action_url}' style='margin-top:16px;'>"
        f"<button type='submit' class='btn'>{escape(copy['unsub_btn'])}</button></form>"
    )
    return HTMLResponse(
        content=_render_unsubscribe_html(
            lang=ui_lang,
            title=copy["unsub_confirm_title"],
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
    lang: str | None = Query(default=None),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Process RFC 8058 one-click POST or confirmation button to disable email alerts."""
    ui_lang = _resolve_unsubscribe_lang(request, lang)
    copy = NOTIFICATION_EMAIL_STRINGS[ui_lang]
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
                lang=ui_lang,
                title=copy["unsub_done_title"],
                body_html=f"<p class='muted'>{escape(copy['unsub_done_body'])}</p>",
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
