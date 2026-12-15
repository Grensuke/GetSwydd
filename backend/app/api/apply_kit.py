"""Authenticated cookie + CSRF API routes for P2-M4b Apply Kit."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import Settings, get_settings
from app.core.security import require_csrf
from app.db.models.user import User
from app.db.repositories.apply_kit_repo import ApplyKitRepository
from app.db.session import get_db_session
from app.schemas.apply_kit import (
    ApplicationAnswersPublic,
    ApplicationAnswersUpdateRequest,
    ApplicationsListResponse,
    ApplicationStatus,
    ApplyKitResponse,
    ApplyKitUpdateRequest,
    MarkAppliedRequest,
    UndoAppliedRequest,
)
from app.services.apply_kit_service import ApplyKitService

router = APIRouter(tags=["apply-kit"])


def _service(session: AsyncSession, settings: Settings) -> ApplyKitService:
    return ApplyKitService(ApplyKitRepository(session), settings)


@router.get("/apply-answers", response_model=ApplicationAnswersPublic)
async def get_apply_answers(
    response: Response,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ApplicationAnswersPublic:
    """Return decrypted user-owned application logistics and custom Q&A templates."""
    response.headers["Cache-Control"] = "no-store"
    return await _service(session, settings).get_answers(user_id=current_user.id)


@router.put(
    "/apply-answers",
    response_model=ApplicationAnswersPublic,
    dependencies=[Depends(require_csrf)],
)
async def put_apply_answers(
    payload: ApplicationAnswersUpdateRequest,
    response: Response,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ApplicationAnswersPublic:
    """Validate consent, encrypt sensitive fields (AES-256-GCM), and save."""
    response.headers["Cache-Control"] = "no-store"
    return await _service(session, settings).upsert_answers(
        user_id=current_user.id,
        payload=payload,
    )


@router.get("/jobs/{job_id}/apply-kit", response_model=ApplyKitResponse)
async def get_job_apply_kit(
    job_id: UUID,
    response: Response,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ApplyKitResponse:
    """Return Apply Kit checklist, existing draft, and append-only approval logs."""
    response.headers["Cache-Control"] = "no-store"
    return await _service(session, settings).get_apply_kit(
        user_id=current_user.id,
        job_id=job_id,
    )


@router.put(
    "/jobs/{job_id}/apply-kit",
    response_model=ApplyKitResponse,
    dependencies=[Depends(require_csrf)],
)
async def put_job_apply_kit(
    job_id: UUID,
    payload: ApplyKitUpdateRequest,
    response: Response,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ApplyKitResponse:
    """Update Apply Kit checklist progress/notes without LLM calls."""
    response.headers["Cache-Control"] = "no-store"
    return await _service(session, settings).update_apply_kit(
        user_id=current_user.id,
        job_id=job_id,
        payload=payload,
    )


@router.post(
    "/jobs/{job_id}/apply-kit/mark-applied",
    response_model=ApplyKitResponse,
    dependencies=[Depends(require_csrf)],
)
async def mark_job_applied(
    job_id: UUID,
    payload: MarkAppliedRequest,
    response: Response,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ApplyKitResponse:
    """Confirm human submission, append HMAC approval log, and sync applied tracker."""
    response.headers["Cache-Control"] = "no-store"
    return await _service(session, settings).mark_applied(
        user_id=current_user.id,
        job_id=job_id,
        payload=payload,
    )


@router.post(
    "/jobs/{job_id}/apply-kit/undo-applied",
    response_model=ApplyKitResponse,
    dependencies=[Depends(require_csrf)],
)
async def undo_job_applied(
    job_id: UUID,
    payload: UndoAppliedRequest,
    response: Response,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ApplyKitResponse:
    """Undo accidental Mark-as-applied by appending a new undo event cleanly."""
    response.headers["Cache-Control"] = "no-store"
    return await _service(session, settings).undo_mark_applied(
        user_id=current_user.id,
        job_id=job_id,
        payload=payload,
    )


@router.get("/applications", response_model=ApplicationsListResponse)
async def list_applications(
    response: Response,
    status_filter: ApplicationStatus | None = Query(default=None, alias="status"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ApplicationsListResponse:
    """List user's Apply Kit records with latest approval/undo log timestamp."""
    response.headers["Cache-Control"] = "no-store"
    return await _service(session, settings).list_applications(
        user_id=current_user.id,
        status_filter=status_filter,
    )
