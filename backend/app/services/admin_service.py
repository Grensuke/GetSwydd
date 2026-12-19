"""Service layer for HW-R4 admin moderation, zero-PII audit view, and safe admin seeding."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pydantic import EmailStr, TypeAdapter
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import ValidationDomainError
from app.core.security import hash_password
from app.db.models.user import AuditEvent, User
from app.db.repositories.admin_repo import AdminRepository
from app.schemas.admin import (
    AdminAuditEventPublic,
    AdminAuditLogListResponse,
    AdminDirectJobFlagRequest,
    AdminFlagItemPublic,
    AdminFlagListResponse,
    AdminFlagResolveRequest,
    AdminOverviewResponse,
    AdminPipelineRunPublic,
    AdminSourceCountPublic,
    FlagReason,
    FlagStatus,
    JobFlagCreateRequest,
    JobFlagPublic,
)

_EMAIL_ADAPTER = TypeAdapter(EmailStr)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?:\+?\d[\d\-\s]{7,}\d)")
_FORBIDDEN_META_KEYS = frozenset(
    {
        "email",
        "phone",
        "address",
        "mailing_address",
        "full_name",
        "name",
        "resume",
        "resume_text",
        "extracted_text",
        "profile",
        "profile_json",
        "answers",
        "password",
        "token",
        "secret",
        "details",
    }
)
_WEAK_PASSWORDS = frozenset(
    {
        "password",
        "password123",
        "password1234",
        "admin123",
        "admin123456",
        "adminadmin123",
        "changeme",
        "changeme123",
        "getswydd",
        "getswydd123",
        "123456789012",
        "qwerty123456",
    }
)


def _scrub_pii_text(raw: str | None, *, max_len: int = 500) -> str | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    cleaned = _EMAIL_RE.sub("[redacted-email]", cleaned)
    cleaned = _PHONE_RE.sub("[redacted-phone]", cleaned)
    return cleaned[:max_len]


def _sanitize_audit_meta(meta: dict[str, Any] | None) -> dict[str, Any]:
    """Strip any accidental PII-like keys/values from audit_events before returning to admins."""
    if not meta:
        return {}
    out: dict[str, Any] = {}
    for k, v in meta.items():
        low_k = str(k).lower()
        if any(bad in low_k for bad in _FORBIDDEN_META_KEYS):
            continue
        if isinstance(v, str):
            out[k] = _scrub_pii_text(v, max_len=160) or ""
        elif isinstance(v, (int, float, bool)) or v is None:
            out[k] = v
        elif isinstance(v, list):
            out[k] = [
                _scrub_pii_text(str(x), max_len=80) if isinstance(x, str) else x for x in v[:20]
            ]
    return out


def validate_admin_seed_credentials(
    *,
    email: str,
    password: str,
    settings: Settings,
) -> tuple[str, str]:
    """Validate admin email via EmailStr and refuse weak or default passwords."""
    cleaned_email = (email or "").strip().lower()
    if not cleaned_email:
        raise ValidationDomainError(
            "ADMIN_EMAIL is required to seed an admin account.",
            code="ADMIN_EMAIL_REQUIRED",
        )
    try:
        validated_email = str(_EMAIL_ADAPTER.validate_python(cleaned_email)).lower()
    except PydanticValidationError as exc:
        raise ValidationDomainError(
            "ADMIN_EMAIL must be a valid email address with a resolvable-syntax domain.",
            code="INVALID_ADMIN_EMAIL",
        ) from exc

    pw = password or ""
    if not pw:
        raise ValidationDomainError(
            "ADMIN_PASSWORD is required to seed an admin account.",
            code="ADMIN_PASSWORD_REQUIRED",
        )
    min_len = 12 if settings.app_env == "production" else 10
    if len(pw) < min_len:
        raise ValidationDomainError(
            f"Admin password must be at least {min_len} characters long.",
            code="WEAK_ADMIN_PASSWORD",
        )
    if pw.strip().lower() in _WEAK_PASSWORDS or len(set(pw)) < 5:
        raise ValidationDomainError(
            "Refusing default or trivially guessable admin password.",
            code="WEAK_ADMIN_PASSWORD",
        )
    has_letter = any(ch.isalpha() for ch in pw)
    has_digit = any(ch.isdigit() for ch in pw)
    if not (has_letter and has_digit):
        raise ValidationDomainError(
            "Admin password must contain both letters and numbers.",
            code="WEAK_ADMIN_PASSWORD",
        )
    if settings.app_env == "production" and not any(not ch.isalnum() for ch in pw):
        raise ValidationDomainError(
            "Production admin password must include at least one symbol.",
            code="WEAK_ADMIN_PASSWORD",
        )
    return validated_email, pw


async def seed_admin_account(
    session: AsyncSession,
    *,
    email: str,
    password: str,
    settings: Settings,
    full_name: str = "GetSwydd Moderator",
) -> tuple[User, bool]:
    """Idempotently create or update an admin User with Argon2 hash and audit log."""
    validated_email, valid_pw = validate_admin_seed_credentials(
        email=email, password=password, settings=settings
    )
    existing = (
        await session.execute(select(User).where(User.email == validated_email))
    ).scalar_one_or_none()

    now = datetime.now(UTC)
    created = existing is None
    if existing is None:
        user = User(
            email=validated_email,
            password_hash=hash_password(valid_pw),
            full_name=full_name,
            timezone=settings.default_timezone,
            role="admin",
            email_verified=True,
            consent_version="admin-seed-v1",
            consent_at=now,
            is_active=True,
        )
        session.add(user)
        await session.flush()
    else:
        user = existing
        user.password_hash = hash_password(valid_pw)
        user.role = "admin"
        user.email_verified = True
        user.is_active = True
        user.failed_logins = 0
        user.locked_until = None
        await session.flush()

    session.add(
        AuditEvent(
            user_id=user.id,
            event="admin_role_seeded",
            meta_json={
                "target_user_id": str(user.id),
                "created": created,
                "role": "admin",
            },
        )
    )
    await session.flush()
    return user, created


class AdminService:
    """Moderation and zero-PII observability service for candidates (flag) & admins."""

    def __init__(
        self,
        *,
        engine: AsyncEngine,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
    ) -> None:
        self.engine = engine
        self.session_factory = session_factory
        self.settings = settings

    async def flag_job_as_candidate(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        payload: JobFlagCreateRequest,
    ) -> JobFlagPublic:
        """Allow a student to flag a shared job (rejecting private captured jobs cleanly)."""
        async with self.session_factory() as db, db.begin():
            repo = AdminRepository(db)
            job = await repo.get_visible_job(user_id=user_id, job_id=job_id)
            if job is None:
                from app.core.errors import NotFoundError

                raise NotFoundError("Opportunity not found.")
            if job.visibility != "shared":
                raise ValidationDomainError(
                    "Only shared listings can be flagged. Private captured jobs can be deleted "
                    "directly from your library.",
                    code="FLAG_SHARED_ONLY",
                )
            clean_details = _scrub_pii_text(payload.details, max_len=500)
            flag = await repo.create_job_flag(
                job_id=job.id,
                reported_by_user_id=user_id,
                reason=payload.reason,
                details=clean_details,
                audit_event_name="flag_created",
            )
            return JobFlagPublic(
                id=flag.id,
                job_id=flag.job_id,
                reason=payload.reason,
                status="open",
                created_at=flag.created_at,
            )

    async def get_overview(self) -> AdminOverviewResponse:
        """Return non-PII moderation and pipeline overview stats."""
        async with self.session_factory() as db:
            stats = await AdminRepository(db).load_overview_stats()

        grouped: dict[tuple[str, str], list[int]] = {}
        for kind, label, is_active, cnt in stats["src_rows"]:
            key = (str(kind), str(label or kind))
            if key not in grouped:
                grouped[key] = [0, 0]
            if is_active:
                grouped[key][0] += int(cnt or 0)
            else:
                grouped[key][1] += int(cnt or 0)

        jobs_by_source = [
            AdminSourceCountPublic(
                source_kind=k,
                source_label=lbl,
                active_count=vals[0],
                inactive_count=vals[1],
            )
            for (k, lbl), vals in sorted(grouped.items(), key=lambda it: -(it[1][0] + it[1][1]))
        ]
        recent_runs = [
            AdminPipelineRunPublic(
                id=r.id,
                kind=r.kind,
                status=r.status,
                started_at=r.started_at,
                finished_at=r.finished_at,
            )
            for r in stats["pipeline_rows"]
        ]
        return AdminOverviewResponse(
            total_shared_jobs=stats["total_shared_jobs"],
            active_shared_jobs=stats["active_shared_jobs"],
            inactive_shared_jobs=stats["inactive_shared_jobs"],
            open_flags_count=stats["open_flags_count"],
            resolved_flags_count=stats["resolved_flags_count"],
            total_candidates=stats["total_candidates"],
            total_admins=stats["total_admins"],
            jobs_by_source=jobs_by_source,
            recent_pipeline_runs=recent_runs,
        )

    async def list_flags(
        self,
        *,
        status_filter: str = "open",
        limit: int = 50,
        offset: int = 0,
    ) -> AdminFlagListResponse:
        """List moderation flags cleanly with zero student PII."""
        async with self.session_factory() as db:
            rows, total = await AdminRepository(db).list_flags(
                status_filter=status_filter,
                limit=limit,
                offset=offset,
            )
        return AdminFlagListResponse(
            items=[self._to_admin_flag_item(f, j, sk) for f, j, sk in rows],
            total=total,
        )

    async def resolve_flag(
        self,
        *,
        flag_id: UUID,
        admin_user_id: UUID,
        payload: AdminFlagResolveRequest,
    ) -> AdminFlagItemPublic:
        """Apply a moderation decision on flag_id and log audit trail."""
        clean_note = _scrub_pii_text(payload.note, max_len=400)
        async with self.session_factory() as db, db.begin():
            flag, job, sk = await AdminRepository(db).resolve_flag(
                flag_id=flag_id,
                admin_user_id=admin_user_id,
                action=payload.action,
                note=clean_note,
            )
            return self._to_admin_flag_item(flag, job, sk)

    async def admin_flag_job(
        self,
        *,
        job_id: UUID,
        admin_user_id: UUID,
        payload: AdminDirectJobFlagRequest,
    ) -> AdminFlagItemPublic:
        """Directly flag/deactivate a shared job from the admin console."""
        clean_note = _scrub_pii_text(payload.note, max_len=400)
        async with self.session_factory() as db, db.begin():
            flag, job, sk = await AdminRepository(db).direct_flag_shared_job(
                job_id=job_id,
                admin_user_id=admin_user_id,
                reason=payload.reason,
                deactivate=payload.deactivate,
                note=clean_note,
            )
            return self._to_admin_flag_item(flag, job, sk)

    async def list_audit_logs(
        self,
        *,
        event_filter: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> AdminAuditLogListResponse:
        """Read-only zero-PII audit log viewer."""
        async with self.session_factory() as db:
            rows, total = await AdminRepository(db).list_audit_events(
                event_filter=event_filter,
                limit=limit,
                offset=offset,
            )
        return AdminAuditLogListResponse(
            items=[
                AdminAuditEventPublic(
                    id=ev.id,
                    user_id=ev.user_id,
                    event=ev.event,
                    meta_json=_sanitize_audit_meta(ev.meta_json),
                    created_at=ev.created_at,
                )
                for ev in rows
            ],
            total=total,
        )

    def _to_admin_flag_item(self, flag: Any, job: Any, source_kind: str) -> AdminFlagItemPublic:
        reason_val: FlagReason = flag.reason
        status_val: FlagStatus = flag.status
        return AdminFlagItemPublic(
            id=flag.id,
            job_id=job.id,
            job_title=job.title,
            company=job.company,
            source_kind=source_kind,
            source_label=job.source_label or source_kind,
            apply_url=job.apply_url,
            job_is_active=bool(job.is_active),
            reason=reason_val,
            details_sanitized=_scrub_pii_text(flag.details, max_len=500),
            status=status_val,
            resolution_action=flag.resolution_action,
            resolution_note=_scrub_pii_text(flag.resolution_note, max_len=400),
            reviewed_at=flag.reviewed_at,
            created_at=flag.created_at,
        )
