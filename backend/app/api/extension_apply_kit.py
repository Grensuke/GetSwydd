"""Scoped Chrome extension Apply Kit autofill, semantic match, and confirmation routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import (
    ExtensionAuthContext,
    get_extension_any_auth,
    get_extension_apply_confirm_auth,
    get_extension_apply_read_auth,
)
from app.api.resumes import get_resume_session_factory
from app.core.config import Settings, get_settings
from app.core.rate_limit import get_user_or_ip_rate_limit_key, limiter
from app.core.security import require_extension_csrf_and_origin
from app.schemas.apply_kit_extension import (
    ExtensionApplyPayloadRequest,
    ExtensionApplyPayloadResponse,
    ExtensionApplyResolveResponse,
    ExtensionConfirmSubmittedRequest,
    ExtensionConfirmSubmittedResponse,
    SemanticFieldMatchRequest,
    SemanticFieldMatchResponse,
)
from app.schemas.extension import ExtensionStatusResponse
from app.services.extension_apply_service import ExtensionApplyService
from app.services.extension_token_service import ExtensionTokenService

router = APIRouter(prefix="/extension", tags=["extension-apply-kit"])


def _service(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> ExtensionApplyService:
    return ExtensionApplyService(session_factory=session_factory, settings=settings)


@router.get(
    "/status",
    response_model=ExtensionStatusResponse,
    dependencies=[Depends(require_extension_csrf_and_origin)],
)
@limiter.limit("60/minute", key_func=get_user_or_ip_rate_limit_key)
async def extension_token_status(
    request: Request,
    response: Response,
    ext_auth: ExtensionAuthContext = Depends(get_extension_any_auth),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> ExtensionStatusResponse:
    """Verify any active extension token and return granted scopes cleanly."""
    del request
    response.headers["Cache-Control"] = "no-store"
    return await ExtensionTokenService(
        session_factory=session_factory, settings=settings
    ).get_capture_status(
        user_id=ext_auth.user.id,
        user_display_name=ext_auth.user.full_name,
        token=ext_auth.token,
    )


@router.get(
    "/apply-kit/resolve",
    response_model=ExtensionApplyResolveResponse,
    dependencies=[Depends(require_extension_csrf_and_origin)],
)
@limiter.limit("60/minute", key_func=get_user_or_ip_rate_limit_key)
async def extension_resolve_tab(
    request: Request,
    response: Response,
    tab_url: str = Query(min_length=1, max_length=1000),
    frame_origins: list[str] = Query(default_factory=list),
    ext_auth: ExtensionAuthContext = Depends(get_extension_apply_read_auth),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> ExtensionApplyResolveResponse:
    """Check site eligibility & saved job status cleanly without returning decrypted PII."""
    del request
    response.headers["Cache-Control"] = "no-store"
    return await _service(session_factory, settings).resolve_tab(
        user_id=ext_auth.user.id,
        tab_url=tab_url,
        frame_origins=frame_origins,
    )


@router.post(
    "/apply-kit/payload",
    response_model=ExtensionApplyPayloadResponse,
    dependencies=[Depends(require_extension_csrf_and_origin)],
)
@limiter.limit("60/hour", key_func=get_user_or_ip_rate_limit_key)
async def extension_apply_payload(
    request: Request,
    response: Response,
    payload: ExtensionApplyPayloadRequest,
    ext_auth: ExtensionAuthContext = Depends(get_extension_apply_read_auth),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> ExtensionApplyPayloadResponse:
    """Return allowlisted Apply Kit answers strictly into volatile popup RAM."""
    del request
    response.headers["Cache-Control"] = "no-store"
    return await _service(session_factory, settings).get_autofill_payload(
        user_id=ext_auth.user.id,
        payload=payload,
    )


@router.post(
    "/apply-kit/semantic-match",
    response_model=SemanticFieldMatchResponse,
    dependencies=[Depends(require_extension_csrf_and_origin)],
)
@limiter.limit("20/hour", key_func=get_user_or_ip_rate_limit_key)
async def extension_semantic_match(
    request: Request,
    response: Response,
    payload: SemanticFieldMatchRequest,
    ext_auth: ExtensionAuthContext = Depends(get_extension_apply_read_auth),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> SemanticFieldMatchResponse:
    """Classify unmatched form labels cleanly without sending student PII values to any AI."""
    del request
    response.headers["Cache-Control"] = "no-store"
    return await _service(session_factory, settings).semantic_match_fields(
        user_id=ext_auth.user.id,
        payload=payload,
    )


@router.post(
    "/apply-kit/confirm-submitted",
    response_model=ExtensionConfirmSubmittedResponse,
    dependencies=[Depends(require_extension_csrf_and_origin)],
)
@limiter.limit("30/hour", key_func=get_user_or_ip_rate_limit_key)
async def extension_confirm_submitted(
    request: Request,
    response: Response,
    payload: ExtensionConfirmSubmittedRequest,
    ext_auth: ExtensionAuthContext = Depends(get_extension_apply_confirm_auth),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> ExtensionConfirmSubmittedResponse:
    """Append extension_autofill_confirmed HMAC approval log for an already-saved job."""
    del request
    response.headers["Cache-Control"] = "no-store"
    return await _service(session_factory, settings).confirm_submitted(
        user_id=ext_auth.user.id,
        payload=payload,
    )
