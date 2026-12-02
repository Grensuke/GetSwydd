"""Database repository for user-scoped Resume persistence and recovery."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import CursorResult, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.resume import Resume
from app.db.models.user import AuditEvent


class ResumeRepository:
    """Encapsulate all Resume queries strictly scoped by authenticated user_id."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id_for_user(self, resume_id: UUID, user_id: UUID) -> Resume | None:
        """Fetch a resume owned by user_id, or None (IDOR-safe)."""
        stmt = select(Resume).where(Resume.id == resume_id, Resume.user_id == user_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_by_id_internal(self, resume_id: UUID) -> Resume | None:
        """Fetch a resume by primary key for internal background extraction workers."""
        stmt = select(Resume).where(Resume.id == resume_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_by_sha256_for_user(self, user_id: UUID, file_sha256: str) -> Resume | None:
        """Find any prior resume uploaded by user_id with the same SHA-256 digest."""
        stmt = select(Resume).where(
            Resume.user_id == user_id,
            Resume.file_sha256 == file_sha256,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_for_user(self, user_id: UUID) -> list[Resume]:
        """List all resume versions owned by user_id ordered newest first."""
        stmt = (
            select(Resume)
            .where(Resume.user_id == user_id)
            .order_by(Resume.uploaded_at.desc(), Resume.version_number.desc())
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def acquire_user_upload_lock(self, user_id: UUID) -> None:
        """Serialize per-user resume uploads with a transaction-scoped advisory lock."""
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:uid))"),
            {"uid": str(user_id)},
        )

    async def acquire_user_active_lock(self, user_id: UUID) -> None:
        """Serialize per-user active-resume transitions across concurrent workers."""
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
            {"lock_key": f"active_resume:{user_id}"},
        )

    async def count_for_user(self, user_id: UUID) -> int:
        """Count stored resumes owned by user_id."""
        stmt = select(func.count(Resume.id)).where(Resume.user_id == user_id)
        return int((await self.session.execute(stmt)).scalar_one())

    async def next_version_number(self, user_id: UUID) -> int:
        """Return next sequential version number for user_id."""
        stmt = select(func.coalesce(func.max(Resume.version_number), 0)).where(
            Resume.user_id == user_id
        )
        current_max = int((await self.session.execute(stmt)).scalar_one())
        return current_max + 1

    async def create(self, resume: Resume) -> Resume:
        """Persist a new Resume row."""
        self.session.add(resume)
        await self.session.flush()
        return resume

    async def atomic_queue_reparse(
        self,
        *,
        resume_id: UUID,
        user_id: UUID,
        now: datetime,
    ) -> Resume | None:
        """Atomically transition a non-processing owned resume to uploaded for reparse."""
        stmt = (
            update(Resume)
            .where(
                Resume.id == resume_id,
                Resume.user_id == user_id,
                Resume.status.notin_(("uploaded", "parsing")),
            )
            .values(
                status="uploaded",
                error_code=None,
                error_message=None,
                parse_generation_id=uuid4(),
                updated_at=now,
            )
            .returning(Resume)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def activate_if_none_active(self, user_id: UUID, resume_id: UUID) -> None:
        """Activate resume_id only when the user currently has no active resume."""
        await self.acquire_user_active_lock(user_id)
        active_stmt = select(Resume.id).where(
            Resume.user_id == user_id,
            Resume.is_active.is_(True),
        )
        if (await self.session.execute(active_stmt)).scalar_one_or_none() is not None:
            return
        target = await self.get_by_id_for_user(resume_id, user_id)
        if target is not None:
            target.is_active = True
            await self.session.flush()

    async def activate_resume(self, user_id: UUID, resume_id: UUID) -> Resume | None:
        """Atomically deactivate other active resumes for user_id and activate resume_id."""
        await self.acquire_user_active_lock(user_id)
        await self.session.execute(
            update(Resume)
            .where(
                Resume.user_id == user_id,
                Resume.id != resume_id,
                Resume.is_active.is_(True),
            )
            .values(is_active=False)
        )
        await self.session.flush()
        target = await self.get_by_id_for_user(resume_id, user_id)
        if target is not None:
            target.is_active = True
            await self.session.flush()
        return target

    async def promote_latest_parsed_if_none_active(self, user_id: UUID) -> None:
        """After deleting an active resume, activate the newest parsed/confirmed version."""
        await self.acquire_user_active_lock(user_id)
        active_stmt = select(Resume.id).where(
            Resume.user_id == user_id, Resume.is_active.is_(True)
        )
        if (await self.session.execute(active_stmt)).scalar_one_or_none() is not None:
            return
        candidate_stmt = (
            select(Resume)
            .where(
                Resume.user_id == user_id,
                Resume.status.in_(("parsed", "needs_review", "confirmed")),
            )
            .order_by(Resume.uploaded_at.desc(), Resume.version_number.desc())
            .limit(1)
        )
        candidate = (await self.session.execute(candidate_stmt)).scalar_one_or_none()
        if candidate is not None:
            candidate.is_active = True
            await self.session.flush()

    async def delete(self, resume: Resume) -> None:
        """Delete a resume row."""
        await self.session.delete(resume)
        await self.session.flush()

    async def recover_stuck_resumes(self, *, now: datetime) -> int:
        """Fail all orphaned uploaded/parsing rows after restart with RESUME_INTERRUPTED."""
        stmt = (
            update(Resume)
            .where(Resume.status.in_(("uploaded", "parsing")))
            .values(
                status="failed",
                error_code="RESUME_INTERRUPTED",
                error_message=(
                    "Resume processing was interrupted when the server restarted. "
                    "Click Re-parse to try again."
                ),
                updated_at=now,
            )
        )
        result: CursorResult[Any] = await self.session.execute(stmt)  # type: ignore[assignment]
        return int(result.rowcount or 0)

    async def add_audit_event(
        self,
        *,
        user_id: UUID | None,
        event: str,
        meta_json: dict[str, Any] | None = None,
    ) -> None:
        """Record a non-PII operational audit event."""
        self.session.add(AuditEvent(user_id=user_id, event=event, meta_json=meta_json or {}))
        await self.session.flush()
