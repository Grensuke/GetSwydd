"""User-scoped database repository for P2-M4b Apply Kit tables and erasure cascades."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.application import (
    Application,
    ApplicationAnswer,
    ApplicationApprovalLog,
    ApplicationEmailDispatch,
)
from app.db.models.job import Job
from app.db.models.match import UserJobStatus
from app.db.models.profile import Profile, ProfileSkill
from app.db.models.resume import Resume
from app.db.models.user import AuditEvent, User
from app.db.repositories.job_scope import visible_jobs_filter


class ApplyKitRepository:
    """Repository scoping all Apply Kit queries by user_id and visible_jobs_filter."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_resume_owned(self, user_id: UUID, resume_id: UUID) -> Resume | None:
        """Load Resume strictly owned by user_id."""
        stmt = select(Resume).where(Resume.id == resume_id, Resume.user_id == user_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_active_resume_owned(self, user_id: UUID) -> Resume | None:
        """Load active Resume strictly owned by user_id."""
        stmt = select(Resume).where(Resume.user_id == user_id, Resume.is_active.is_(True))
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_email_dispatch_for_job(
        self, *, user_id: UUID, job_id: UUID
    ) -> ApplicationEmailDispatch | None:
        """Load per-(user, job) frozen email dispatch record."""
        stmt = select(ApplicationEmailDispatch).where(
            ApplicationEmailDispatch.user_id == user_id,
            ApplicationEmailDispatch.job_id == job_id,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def find_recent_dispatches_for_recipient(
        self,
        *,
        user_id: UUID,
        recipient_email_norm: str,
        exclude_job_id: UUID,
        since_utc: datetime,
    ) -> list[tuple[ApplicationEmailDispatch, Job]]:
        """Find dispatches to the same recipient on other jobs within cooldown window."""
        stmt = (
            select(ApplicationEmailDispatch, Job)
            .join(Job, Job.id == ApplicationEmailDispatch.job_id)
            .where(
                ApplicationEmailDispatch.user_id == user_id,
                ApplicationEmailDispatch.recipient_email_norm == recipient_email_norm,
                ApplicationEmailDispatch.job_id != exclude_job_id,
                ApplicationEmailDispatch.created_at >= since_utc,
                visible_jobs_filter(user_id),
            )
            .order_by(ApplicationEmailDispatch.created_at.desc())
            .limit(10)
        )
        return [(row[0], row[1]) for row in (await self.session.execute(stmt)).all()]

    async def get_user_by_id(self, user_id: UUID) -> User | None:
        """Load authenticated User row."""
        stmt = select(User).where(User.id == user_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_application_answers(self, user_id: UUID) -> ApplicationAnswer | None:
        """Fetch reusable application answers for user_id."""
        stmt = select(ApplicationAnswer).where(ApplicationAnswer.user_id == user_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def save_application_answers(self, row: ApplicationAnswer) -> ApplicationAnswer:
        """Persist new or updated ApplicationAnswer row."""
        self.session.add(row)
        await self.session.flush()
        return row

    async def get_visible_job(self, user_id: UUID, job_id: UUID) -> Job | None:
        """Load a job strictly respecting P2-M2 visible_jobs_filter(user_id)."""
        stmt = select(Job).where(Job.id == job_id, visible_jobs_filter(user_id))
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def load_confirmed_profile_context(
        self, user_id: UUID
    ) -> tuple[Profile | None, list[ProfileSkill], Resume | None]:
        """Load active confirmed profile, its skills, and parent resume for user_id."""
        profile = (
            await self.session.execute(
                select(Profile).where(
                    Profile.user_id == user_id,
                    Profile.is_active.is_(True),
                    Profile.confirmed_by_user.is_(True),
                )
            )
        ).scalar_one_or_none()
        if profile is None:
            return None, [], None
        skills = list(
            (
                await self.session.execute(
                    select(ProfileSkill)
                    .where(ProfileSkill.profile_id == profile.id)
                    .order_by(ProfileSkill.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        resume = (
            await self.session.execute(
                select(Resume).where(Resume.id == profile.resume_id, Resume.user_id == user_id)
            )
        ).scalar_one_or_none()
        return profile, skills, resume

    async def get_application_for_job(self, user_id: UUID, job_id: UUID) -> Application | None:
        """Fetch existing Application record for (user_id, job_id)."""
        stmt = select(Application).where(
            Application.user_id == user_id,
            Application.job_id == job_id,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_or_create_application(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        profile_id: UUID | None,
        resume_id: UUID | None,
        target_apply_url: str | None,
    ) -> Application:
        """Load existing (user_id, job_id) Application row or create a draft."""
        existing = await self.get_application_for_job(user_id, job_id)
        if existing is not None:
            return existing
        created = Application(
            user_id=user_id,
            job_id=job_id,
            profile_id=profile_id,
            resume_id=resume_id,
            status="draft",
            provider_kind="guided_form",
            target_apply_url=target_apply_url,
            answers_snapshot_json={},
        )
        self.session.add(created)
        await self.session.flush()
        return created

    async def list_approval_logs(
        self,
        *,
        user_id: UUID,
        application_id: UUID,
    ) -> list[ApplicationApprovalLog]:
        """List append-only approval & undo events ordered newest first."""
        stmt = (
            select(ApplicationApprovalLog)
            .where(
                ApplicationApprovalLog.user_id == user_id,
                ApplicationApprovalLog.application_id == application_id,
            )
            .order_by(ApplicationApprovalLog.approved_at.desc())
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def append_approval_log(self, log_row: ApplicationApprovalLog) -> ApplicationApprovalLog:
        """Append one immutable row to application_approval_logs (never update/delete)."""
        self.session.add(log_row)
        await self.session.flush()
        return log_row

    async def upsert_user_job_status(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        status: str,
        now: datetime,
    ) -> None:
        """Synchronize Phase 1 user_job_status atomically alongside Apply Kit transitions."""
        stmt = (
            pg_insert(UserJobStatus)
            .values(
                user_id=user_id,
                job_id=job_id,
                status=status,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_update(
                index_elements=["user_id", "job_id"],
                set_={"status": status, "updated_at": now},
            )
        )
        await self.session.execute(stmt)
        from app.db.repositories.tracker_repo import sync_tracker_stage_on_status_change

        await sync_tracker_stage_on_status_change(
            self.session,
            user_id=user_id,
            job_id=job_id,
            next_status=status,
            now=now,
            source_action="apply_kit",
        )

    async def list_applications_with_jobs(
        self,
        *,
        user_id: UUID,
        status_filter: str | None = None,
    ) -> list[tuple[Application, Job, ApplicationApprovalLog | None]]:
        """List visible applications with jobs and latest approval log entry."""
        stmt = (
            select(Application, Job)
            .join(Job, Job.id == Application.job_id)
            .where(Application.user_id == user_id, visible_jobs_filter(user_id))
            .order_by(Application.updated_at.desc())
        )
        if status_filter is not None:
            stmt = stmt.where(Application.status == status_filter)
        rows = (await self.session.execute(stmt)).all()
        if not rows:
            return []

        app_ids = [r[0].id for r in rows]
        logs = (
            (
                await self.session.execute(
                    select(ApplicationApprovalLog)
                    .where(
                        ApplicationApprovalLog.user_id == user_id,
                        ApplicationApprovalLog.application_id.in_(app_ids),
                    )
                    .order_by(ApplicationApprovalLog.approved_at.desc())
                )
            )
            .scalars()
            .all()
        )
        latest_by_app: dict[UUID, ApplicationApprovalLog] = {}
        for lg in logs:
            latest_by_app.setdefault(lg.application_id, lg)

        return [(r[0], r[1], latest_by_app.get(r[0].id)) for r in rows]

    async def add_audit_event(
        self,
        *,
        user_id: UUID,
        event: str,
        meta_json: dict[str, Any] | None = None,
    ) -> None:
        """Record a strictly non-PII lifecycle event row."""
        self.session.add(AuditEvent(user_id=user_id, event=event, meta_json=meta_json or {}))
        await self.session.flush()

    async def delete_all_for_erasure(self, user_id: UUID) -> None:
        """Delete user's Apply Kit records inside DELETE /api/v1/me erasure transaction."""
        await self.session.execute(
            text("SELECT set_config('getswydd.allow_erasure_cascade', 'on', true)")
        )
        await self.session.execute(
            delete(ApplicationApprovalLog).where(ApplicationApprovalLog.user_id == user_id)
        )
        await self.session.execute(
            delete(ApplicationEmailDispatch).where(ApplicationEmailDispatch.user_id == user_id)
        )
        await self.session.execute(delete(Application).where(Application.user_id == user_id))
        await self.session.execute(
            delete(ApplicationAnswer).where(ApplicationAnswer.user_id == user_id)
        )
        await self.session.flush()

    async def count_for_user(self, user_id: UUID) -> tuple[int, int, int]:
        """Return (answers_count, applications_count, approval_logs_count) for user_id."""
        c_ans = (
            await self.session.execute(
                select(func.count())
                .select_from(ApplicationAnswer)
                .where(ApplicationAnswer.user_id == user_id)
            )
        ).scalar_one()
        c_app = (
            await self.session.execute(
                select(func.count()).select_from(Application).where(Application.user_id == user_id)
            )
        ).scalar_one()
        c_log = (
            await self.session.execute(
                select(func.count())
                .select_from(ApplicationApprovalLog)
                .where(ApplicationApprovalLog.user_id == user_id)
            )
        ).scalar_one()
        return int(c_ans), int(c_app), int(c_log)
