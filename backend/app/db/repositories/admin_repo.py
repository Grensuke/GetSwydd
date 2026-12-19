"""Repository for HW-R4 moderation flags, aggregate overview, and read-only audit logs."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.db.models.job import Job, JobSource, PipelineRun
from app.db.models.tracker import JobFlag
from app.db.models.user import AuditEvent, User
from app.db.repositories.job_scope import visible_jobs_filter


class AdminRepository:
    """Data access for moderation queues, shared-job flagging, and zero-PII audit logs."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_visible_job(self, *, user_id: UUID, job_id: UUID) -> Job | None:
        """Fetch Job visible to user_id via shared visible_jobs_filter."""
        return (
            await self.session.execute(
                select(Job).where(Job.id == job_id, visible_jobs_filter(user_id))
            )
        ).scalar_one_or_none()

    async def get_shared_job(self, *, job_id: UUID) -> Job | None:
        """Fetch a shared Job only (never private captured student listings)."""
        return (
            await self.session.execute(
                select(Job).where(Job.id == job_id, Job.visibility == "shared")
            )
        ).scalar_one_or_none()

    async def create_job_flag(
        self,
        *,
        job_id: UUID,
        reported_by_user_id: UUID | None,
        reason: str,
        details: str | None,
        audit_event_name: str = "flag_created",
    ) -> JobFlag:
        """Insert a JobFlag row respecting one-open-flag-per-user-per-job constraint."""
        row = JobFlag(
            job_id=job_id,
            reported_by_user_id=reported_by_user_id,
            reason=reason,
            details=details,
            status="open",
        )
        self.session.add(row)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            await self.session.rollback()
            raise ConflictError(
                "You already have an open flag on this listing.",
                code="JOB_FLAG_ALREADY_OPEN",
            ) from exc

        self.session.add(
            AuditEvent(
                user_id=reported_by_user_id,
                event=audit_event_name,
                meta_json={"job_id": str(job_id), "flag_id": str(row.id), "reason": reason},
            )
        )
        await self.session.flush()
        return row

    async def get_flag_with_job(self, flag_id: UUID) -> tuple[JobFlag, Job, str] | None:
        """Fetch JobFlag paired with its shared Job and source kind."""
        row = (
            await self.session.execute(
                select(JobFlag, Job, JobSource.kind)
                .join(Job, Job.id == JobFlag.job_id)
                .join(JobSource, JobSource.id == Job.source_id)
                .where(JobFlag.id == flag_id, Job.visibility == "shared")
            )
        ).first()
        if row is None:
            return None
        return row[0], row[1], str(row[2])

    async def list_flags(
        self,
        *,
        status_filter: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[tuple[JobFlag, Job, str]], int]:
        """List shared job flags cleanly without any reporter PII or email joins."""
        base = (
            select(JobFlag, Job, JobSource.kind)
            .join(Job, Job.id == JobFlag.job_id)
            .join(JobSource, JobSource.id == Job.source_id)
            .where(Job.visibility == "shared")
        )
        count_stmt = (
            select(func.count(JobFlag.id))
            .join(Job, Job.id == JobFlag.job_id)
            .where(Job.visibility == "shared")
        )
        if status_filter and status_filter != "all":
            base = base.where(JobFlag.status == status_filter)
            count_stmt = count_stmt.where(JobFlag.status == status_filter)

        total = int((await self.session.execute(count_stmt)).scalar_one() or 0)
        rows = (
            await self.session.execute(
                base.order_by(JobFlag.created_at.desc()).limit(limit).offset(offset)
            )
        ).all()
        return [(r[0], r[1], str(r[2])) for r in rows], total

    async def resolve_flag(
        self,
        *,
        flag_id: UUID,
        admin_user_id: UUID,
        action: str,
        note: str | None,
    ) -> tuple[JobFlag, Job, str]:
        """Apply moderation action on a shared job flag and append non-PII audit events."""
        found = await self.get_flag_with_job(flag_id)
        if found is None:
            raise NotFoundError("Flag report not found.")
        flag, job, src_kind = found
        now = datetime.now(UTC)

        flag.status = "dismissed" if action == "dismiss_flag" else "resolved"
        flag.resolution_action = action
        flag.resolution_note = note
        flag.reviewed_by_user_id = admin_user_id
        flag.reviewed_at = now
        flag.updated_at = now

        if action == "deactivate_job":
            job.is_active = False
            job.deactivation_reason = "expired" if flag.reason == "expired" else "stale"
            self.session.add(
                AuditEvent(
                    user_id=admin_user_id,
                    event="admin_job_deactivated",
                    meta_json={
                        "job_id": str(job.id),
                        "flag_id": str(flag.id),
                        "deactivation_reason": job.deactivation_reason,
                    },
                )
            )
        elif action == "flag_bad_link":
            # Mark apply_url stale/deactivated when broken link is confirmed by moderator.
            job.is_active = False
            job.deactivation_reason = "stale"
            self.session.add(
                AuditEvent(
                    user_id=admin_user_id,
                    event="admin_job_deactivated",
                    meta_json={
                        "job_id": str(job.id),
                        "flag_id": str(flag.id),
                        "deactivation_reason": "broken_link",
                    },
                )
            )

        self.session.add(
            AuditEvent(
                user_id=admin_user_id,
                event="admin_flag_resolved",
                meta_json={
                    "flag_id": str(flag.id),
                    "job_id": str(job.id),
                    "action": action,
                },
            )
        )
        await self.session.flush()
        return flag, job, src_kind

    async def direct_flag_shared_job(
        self,
        *,
        job_id: UUID,
        admin_user_id: UUID,
        reason: str,
        deactivate: bool,
        note: str | None,
    ) -> tuple[JobFlag, Job, str]:
        """Directly flag and optionally deactivate a shared job from the admin console."""
        row = (
            await self.session.execute(
                select(Job, JobSource.kind)
                .join(JobSource, JobSource.id == Job.source_id)
                .where(Job.id == job_id, Job.visibility == "shared")
            )
        ).first()
        if row is None:
            raise NotFoundError("Shared opportunity not found.")
        job, src_kind = row[0], str(row[1])
        now = datetime.now(UTC)
        flag = JobFlag(
            job_id=job.id,
            reported_by_user_id=admin_user_id,
            reason=reason,
            details=note,
            status="resolved" if deactivate else "open",
            resolution_action="deactivate_job" if deactivate else None,
            resolution_note=note if deactivate else None,
            reviewed_by_user_id=admin_user_id if deactivate else None,
            reviewed_at=now if deactivate else None,
        )
        self.session.add(flag)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            await self.session.rollback()
            raise ConflictError(
                "An open admin flag already exists on this listing.",
                code="JOB_FLAG_ALREADY_OPEN",
            ) from exc

        self.session.add(
            AuditEvent(
                user_id=admin_user_id,
                event="admin_job_flagged",
                meta_json={"job_id": str(job.id), "flag_id": str(flag.id), "reason": reason},
            )
        )
        if deactivate:
            job.is_active = False
            job.deactivation_reason = "expired" if reason == "expired" else "stale"
            self.session.add(
                AuditEvent(
                    user_id=admin_user_id,
                    event="admin_job_deactivated",
                    meta_json={
                        "job_id": str(job.id),
                        "flag_id": str(flag.id),
                        "deactivation_reason": job.deactivation_reason,
                    },
                )
            )
        await self.session.flush()
        return flag, job, src_kind

    async def load_overview_stats(self) -> dict[str, Any]:
        """Aggregate counts only — never loads user emails, resumes, profiles, or answers."""
        total_shared = int(
            (
                await self.session.execute(
                    select(func.count(Job.id)).where(Job.visibility == "shared")
                )
            ).scalar_one()
            or 0
        )
        active_shared = int(
            (
                await self.session.execute(
                    select(func.count(Job.id)).where(
                        Job.visibility == "shared", Job.is_active.is_(True)
                    )
                )
            ).scalar_one()
            or 0
        )
        open_flags = int(
            (
                await self.session.execute(
                    select(func.count(JobFlag.id)).where(JobFlag.status == "open")
                )
            ).scalar_one()
            or 0
        )
        resolved_flags = int(
            (
                await self.session.execute(
                    select(func.count(JobFlag.id)).where(
                        JobFlag.status.in_(("resolved", "dismissed"))
                    )
                )
            ).scalar_one()
            or 0
        )
        candidates = int(
            (
                await self.session.execute(
                    select(func.count(User.id)).where(User.role == "candidate")
                )
            ).scalar_one()
            or 0
        )
        admins = int(
            (
                await self.session.execute(select(func.count(User.id)).where(User.role == "admin"))
            ).scalar_one()
            or 0
        )

        src_rows = (
            await self.session.execute(
                select(JobSource.kind, Job.source_label, Job.is_active, func.count(Job.id))
                .join(JobSource, JobSource.id == Job.source_id)
                .where(Job.visibility == "shared")
                .group_by(JobSource.kind, Job.source_label, Job.is_active)
            )
        ).all()

        pipeline_rows = (
            (
                await self.session.execute(
                    select(PipelineRun).order_by(PipelineRun.started_at.desc()).limit(10)
                )
            )
            .scalars()
            .all()
        )

        return {
            "total_shared_jobs": total_shared,
            "active_shared_jobs": active_shared,
            "inactive_shared_jobs": max(0, total_shared - active_shared),
            "open_flags_count": open_flags,
            "resolved_flags_count": resolved_flags,
            "total_candidates": candidates,
            "total_admins": admins,
            "src_rows": src_rows,
            "pipeline_rows": pipeline_rows,
        }

    async def list_audit_events(
        self,
        *,
        event_filter: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[AuditEvent], int]:
        """Read-only paginated AuditEvent list."""
        stmt = select(AuditEvent)
        count_stmt = select(func.count(AuditEvent.id))
        if event_filter and event_filter.strip():
            ev = event_filter.strip()
            stmt = stmt.where(AuditEvent.event == ev)
            count_stmt = count_stmt.where(AuditEvent.event == ev)

        total = int((await self.session.execute(count_stmt)).scalar_one() or 0)
        rows = list(
            (
                await self.session.execute(
                    stmt.order_by(AuditEvent.created_at.desc()).limit(limit).offset(offset)
                )
            )
            .scalars()
            .all()
        )
        return rows, total
