"""Extension-token-only capture endpoints for the GetSwydd Chrome MV3 extension."""

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api.deps import ExtensionAuthContext, get_extension_capture_auth
from app.api.resumes import get_resume_session_factory
from app.core.config import Settings, get_settings
from app.core.rate_limit import get_user_or_ip_rate_limit_key, limiter
from app.core.security import require_extension_csrf_and_origin
from app.db.session import get_engine
from app.schemas.capture import (
    CaptureConfirmRequest,
    CaptureConfirmResponse,
    CapturePreviewRequest,
    CapturePreviewResponse,
)
from app.schemas.extension import ExtensionStatusResponse
from app.services.capture_service import CaptureService
from app.services.extension_token_service import ExtensionTokenService

router = APIRouter(prefix="/extension/captures", tags=["extension-captures"])


def _capture_service(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> CaptureService:
    bound = session_factory.kw.get("bind")
    engine = bound if isinstance(bound, AsyncEngine) else get_engine()
    return CaptureService(engine=engine, session_factory=session_factory, settings=settings)


def _token_service(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> ExtensionTokenService:
    return ExtensionTokenService(session_factory=session_factory, settings=settings)


@router.get(
    "/status",
    response_model=ExtensionStatusResponse,
    dependencies=[Depends(require_extension_csrf_and_origin)],
)
@limiter.limit("60/minute", key_func=get_user_or_ip_rate_limit_key)
async def extension_capture_status(
    request: Request,
    ext_auth: ExtensionAuthContext = Depends(get_extension_capture_auth),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> ExtensionStatusResponse:
    """Verify extension token and return user label + daily capture quotas."""
    del request
    return await _token_service(session_factory, settings).get_capture_status(
        user_id=ext_auth.user.id,
        user_display_name=ext_auth.user.full_name,
        token=ext_auth.token,
    )


@router.post(
    "/preview",
    response_model=CapturePreviewResponse,
    dependencies=[Depends(require_extension_csrf_and_origin)],
)
@limiter.limit("30/hour", key_func=get_user_or_ip_rate_limit_key)
async def extension_preview_capture(
    request: Request,
    payload: CapturePreviewRequest,
    ext_auth: ExtensionAuthContext = Depends(get_extension_capture_auth),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> CapturePreviewResponse:
    """Extract editable job fields from extension-captured text without DB persistence."""
    del request
    return await _capture_service(session_factory, settings).preview_capture(
        user_id=ext_auth.user.id,
        payload=payload,
    )


@router.post(
    "",
    response_model=CaptureConfirmResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_extension_csrf_and_origin)],
)
@limiter.limit("20/hour", key_func=get_user_or_ip_rate_limit_key)
async def extension_confirm_capture(
    request: Request,
    payload: CaptureConfirmRequest,
    ext_auth: ExtensionAuthContext = Depends(get_extension_capture_auth),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> CaptureConfirmResponse:
    """Persist private captured listing from extension (without separate saved-status call)."""
    del request
    # P2-M3 keeps bookmarking out of extension scope unless invoking saved-status separately.
    scoped_payload = payload.model_copy(update={"auto_save": False})
    return await _capture_service(session_factory, settings).confirm_capture(
        user_id=ext_auth.user.id,
        payload=scoped_payload,
    )
