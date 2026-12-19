"""Role-protected admin moderation & zero-PII audit log endpoints (HW-R4)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api.deps import require_admin
from app.api.resumes import get_resume_session_factory
from app.core.config import Settings, get_settings
from app.core.rate_limit import limiter
from app.core.security import require_csrf
from app.db.models.user import User
from app.db.session import get_engine
from app.schemas.admin import (
    AdminAuditLogListResponse,
    AdminDirectJobFlagRequest,
    AdminFlagItemPublic,
    AdminFlagListResponse,
    AdminFlagResolveRequest,
    AdminOverviewResponse,
)
from app.services.admin_service import AdminService

router = APIRouter(prefix="/admin", tags=["admin"])


def _admin_service(
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_resume_session_factory),
    settings: Settings = Depends(get_settings),
) -> AdminService:
    bound = session_factory.kw.get("bind")
    engine = bound if isinstance(bound, AsyncEngine) else get_engine()
    return AdminService(engine=engine, session_factory=session_factory, settings=settings)


@router.get("/overview", response_model=AdminOverviewResponse)
@limiter.limit("60/minute")
async def get_admin_overview(
    request: Request,
    admin_user: User = Depends(require_admin),
    svc: AdminService = Depends(_admin_service),
) -> AdminOverviewResponse:
    """Return aggregate shared-job counts, moderation totals, and pipeline run statuses."""
    del request, admin_user
    return await svc.get_overview()


@router.get("/flags", response_model=AdminFlagListResponse)
@limiter.limit("60/minute")
async def list_admin_flags(
    request: Request,
    status: str = Query(default="open", pattern="^(open|resolved|dismissed|all)$"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    admin_user: User = Depends(require_admin),
    svc: AdminService = Depends(_admin_service),
) -> AdminFlagListResponse:
    """Return flagged shared job queue with zero student PII."""
    del request, admin_user
    return await svc.list_flags(status_filter=status, limit=limit, offset=offset)


@router.post(
    "/flags/{flag_id}/resolve",
    response_model=AdminFlagItemPublic,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("60/minute")
async def resolve_admin_flag(
    request: Request,
    flag_id: UUID,
    payload: AdminFlagResolveRequest,
    admin_user: User = Depends(require_admin),
    svc: AdminService = Depends(_admin_service),
) -> AdminFlagItemPublic:
    """Resolve or dismiss a moderation flag, optionally deactivating the shared job."""
    del request
    return await svc.resolve_flag(
        flag_id=flag_id,
        admin_user_id=admin_user.id,
        payload=payload,
    )


@router.post(
    "/jobs/{job_id}/flag",
    response_model=AdminFlagItemPublic,
    dependencies=[Depends(require_csrf)],
)
@limiter.limit("60/minute")
async def admin_flag_shared_job(
    request: Request,
    job_id: UUID,
    payload: AdminDirectJobFlagRequest,
    admin_user: User = Depends(require_admin),
    svc: AdminService = Depends(_admin_service),
) -> AdminFlagItemPublic:
    """Directly flag/deactivate a shared job listing from the admin console."""
    del request
    return await svc.admin_flag_job(
        job_id=job_id,
        admin_user_id=admin_user.id,
        payload=payload,
    )


@router.get("/audit-logs", response_model=AdminAuditLogListResponse)
@limiter.limit("60/minute")
async def list_admin_audit_logs(
    request: Request,
    event: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    admin_user: User = Depends(require_admin),
    svc: AdminService = Depends(_admin_service),
) -> AdminAuditLogListResponse:
    """Return read-only zero-PII audit events for admin review."""
    del request, admin_user
    return await svc.list_audit_logs(event_filter=event, limit=limit, offset=offset)
