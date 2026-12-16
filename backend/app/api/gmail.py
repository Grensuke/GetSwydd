"""Authenticated cookie + CSRF API routes for P2-M6a Gmail drafts & approval (no OAuth yet)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.api.resumes import get_storage_backend
from app.core.config import Settings, get_settings
from app.core.security import require_csrf
from app.db.models.user import User
from app.db.repositories.apply_kit_repo import ApplyKitRepository
from app.db.session import get_db_session
from app.schemas.gmail import (
    GmailDraftApproveRequest,
    GmailDraftPrepareRequest,
    GmailDraftStateResponse,
)
from app.services.gmail_draft_service import GmailDraftService
from app.storage.base import StorageBackend

router = APIRouter(tags=["apply-kit-gmail"])


def _service(
    session: AsyncSession,
    settings: Settings,
    storage: StorageBackend,
) -> GmailDraftService:
    return GmailDraftService(ApplyKitRepository(session), settings, storage)


@router.get("/jobs/{job_id}/gmail", response_model=GmailDraftStateResponse)
async def get_job_gmail_draft(
    job_id: UUID,
    response: Response,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    storage: StorageBackend = Depends(get_storage_backend),
) -> GmailDraftStateResponse:
    """Return prepared draft or deterministic starter email + Open in Gmail compose link."""
    response.headers["Cache-Control"] = "no-store"
    return await _service(session, settings, storage).get_draft_state(
        user_id=current_user.id,
        job_id=job_id,
    )


@router.post(
    "/jobs/{job_id}/gmail/prepare",
    response_model=GmailDraftStateResponse,
    dependencies=[Depends(require_csrf)],
)
async def prepare_job_gmail_draft(
    job_id: UUID,
    payload: GmailDraftPrepareRequest,
    response: Response,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    storage: StorageBackend = Depends(get_storage_backend),
) -> GmailDraftStateResponse:
    """Validate draft, hash optional attachment bytes, run recipient guards & freeze HMAC."""
    response.headers["Cache-Control"] = "no-store"
    return await _service(session, settings, storage).prepare_draft(
        user_id=current_user.id,
        job_id=job_id,
        payload=payload,
    )


@router.post(
    "/jobs/{job_id}/gmail/approve",
    response_model=GmailDraftStateResponse,
    dependencies=[Depends(require_csrf)],
)
async def approve_job_gmail_draft(
    job_id: UUID,
    payload: GmailDraftApproveRequest,
    response: Response,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    storage: StorageBackend = Depends(get_storage_backend),
) -> GmailDraftStateResponse:
    """Verify frozen HMAC (incl. attachment hash) and record gmail_send_approved without sending."""
    response.headers["Cache-Control"] = "no-store"
    return await _service(session, settings, storage).approve_draft(
        user_id=current_user.id,
        job_id=job_id,
        payload=payload,
    )
