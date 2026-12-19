"""Repository for HW-R3 Kanban tracker, stage events, reminders, analytics, and interview prep."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.db.models.job import Job, JobSource
from app.db.models.match import Match, UserJobStatus
from app.db.models.tracker import ApplicationStageEvent, InterviewPrep
from app.db.models.user import AuditEvent
from app.db.repositories.job_scope import visible_jobs_filter

VALID_TRACKER_STAGES = frozenset({"saved", "applied", "interview", "offer", "rejected"})
VALID_REMINDER_DAYS = frozenset({3, 7, 14})


async def sync_tracker_stage_on_status_change(
    session: AsyncSession,
    *,
    user_id: UUID,
    job_id: UUID,
    next_status: str,
    now: datetime,
    default_reminder_days: int = 7,
    source_action: str = "status_update",
) -> None:
    """Keep UserJobStatus.tracker_stage, reminder cadence, and ApplicationStageEvent aligned."""
    row = (
        await session.execute(
            select(UserJobStatus).where(
                UserJobStatus.user_id == user_id,
                UserJobStatus.job_id == job_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return

    prev_stage = row.tracker_stage
    if next_status == "saved":
        if prev_stage == "saved":
            return
        row.tracker_stage = "saved"
        row.tracker_updated_at = now
        row.reminder_interval_days = None
        session.add(
            ApplicationStageEvent(
                user_id=user_id,
                job_id=job_id,
                from_stage=prev_stage,
                to_stage="saved",
                at=now,
            )
        )
        session.add(
            AuditEvent(
                user_id=user_id,
                event="tracker_stage_changed",
                meta_json={
                    "job_id": str(job_id),
                    "from_stage": prev_stage,
                    "to_stage": "saved",
                    "via": source_action,
                },
            )
        )
    elif next_status == "applied":
        # Preserve interview/offer/rejected if Apply Kit / status sync hits an advanced stage.
        if prev_stage in {"applied", "interview", "offer", "rejected"}:
            return
        row.tracker_stage = "applied"
        row.tracker_updated_at = now
        if row.reminder_interval_days is None:
            row.reminder_interval_days = default_reminder_days
        session.add(
            ApplicationStageEvent(
                user_id=user_id,
                job_id=job_id,
                from_stage=prev_stage,
                to_stage="applied",
                at=now,
            )
        )
        session.add(
            AuditEvent(
                user_id=user_id,
                event="tracker_stage_changed",
                meta_json={
                    "job_id": str(job_id),
                    "from_stage": prev_stage,
                    "to_stage": "applied",
                    "via": source_action,
                },
            )
        )
        if source_action == "status_update":
            session.add(
                AuditEvent(
                    user_id=user_id,
                    event="application_marked_applied",
                    meta_json={"job_id": str(job_id), "via": "status_update"},
                )
            )
    elif next_status in {"new", "dismissed"}:
        row.tracker_stage = None
        row.tracker_updated_at = now
        row.reminder_interval_days = None

    await session.flush()


@dataclass(frozen=True, slots=True)
class TrackerCardRow:
    """Joined tracker row paired with Job and JobSource metadata."""

    status_row: UserJobStatus
    job: Job
    source_kind: str


class TrackerRepository:
    """Scoped data access for R3 Kanban tracker, analytics, and interview prep."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_visible_job_with_source(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
    ) -> tuple[Job, str] | None:
        """Return (Job, source_kind) strictly within visible_jobs_filter(user_id)."""
        row = (
            await self.session.execute(
                select(Job, JobSource.kind)
                .join(JobSource, JobSource.id == Job.source_id)
                .where(Job.id == job_id, visible_jobs_filter(user_id))
            )
        ).first()
        if row is None:
            return None
        return row[0], str(row[1])

    async def list_tracker_cards(self, *, user_id: UUID) -> list[TrackerCardRow]:
        """Return all Saved/Applied/Interview/Offer/Rejected cards owned by user_id."""
        stmt = (
            select(UserJobStatus, Job, JobSource.kind)
            .join(Job, Job.id == UserJobStatus.job_id)
            .join(JobSource, JobSource.id == Job.source_id)
            .where(
                UserJobStatus.user_id == user_id,
                visible_jobs_filter(user_id),
                (
                    UserJobStatus.tracker_stage.in_(tuple(VALID_TRACKER_STAGES))
                    | UserJobStatus.status.in_(("saved", "applied"))
                ),
                UserJobStatus.status != "dismissed",
                UserJobStatus.status != "new",
            )
            .order_by(UserJobStatus.updated_at.desc())
        )
        rows = (await self.session.execute(stmt)).all()
        return [TrackerCardRow(status_row=r[0], job=r[1], source_kind=str(r[2])) for r in rows]

    async def list_stage_events_map(
        self,
        *,
        user_id: UUID,
    ) -> dict[UUID, list[ApplicationStageEvent]]:
        """Return chronological stage events grouped by job_id for user_id."""
        rows = (
            (
                await self.session.execute(
                    select(ApplicationStageEvent)
                    .join(Job, Job.id == ApplicationStageEvent.job_id)
                    .where(
                        ApplicationStageEvent.user_id == user_id,
                        visible_jobs_filter(user_id),
                    )
                    .order_by(ApplicationStageEvent.at.asc())
                )
            )
            .scalars()
            .all()
        )
        grouped: dict[UUID, list[ApplicationStageEvent]] = defaultdict(list)
        for ev in rows:
            grouped[ev.job_id].append(ev)
        return grouped

    async def list_cached_prep_job_ids(self, *, user_id: UUID) -> set[UUID]:
        """Return job IDs that already have a cached interview prep for user_id."""
        rows = (
            (
                await self.session.execute(
                    select(InterviewPrep.job_id).where(InterviewPrep.user_id == user_id)
                )
            )
            .scalars()
            .all()
        )
        return set(rows)

    async def move_card(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        to_stage: str | None = None,
        reminder_interval_days: int | None = None,
        update_reminder: bool = False,
        default_reminder_days: int = 7,
    ) -> UserJobStatus:
        """Move a visible job card cleanly across the 5 Kanban columns and log history."""
        job_src = await self.get_visible_job_with_source(user_id=user_id, job_id=job_id)
        if job_src is None:
            raise NotFoundError("Opportunity not found.")

        now = datetime.now(UTC)
        row = (
            await self.session.execute(
                select(UserJobStatus).where(
                    UserJobStatus.user_id == user_id,
                    UserJobStatus.job_id == job_id,
                )
            )
        ).scalar_one_or_none()

        if row is None:
            target = to_stage or "saved"
            init_status = "saved" if target == "saved" else "applied"
            init_reminder = (
                reminder_interval_days
                if (update_reminder and target == "applied")
                else (default_reminder_days if target == "applied" else None)
            )
            row = UserJobStatus(
                user_id=user_id,
                job_id=job_id,
                status=init_status,
                tracker_stage=target,
                tracker_updated_at=now,
                reminder_interval_days=init_reminder,
                created_at=now,
                updated_at=now,
            )
            self.session.add(row)
            self.session.add(
                ApplicationStageEvent(
                    user_id=user_id,
                    job_id=job_id,
                    from_stage=None,
                    to_stage=target,
                    at=now,
                )
            )
            self.session.add(
                AuditEvent(
                    user_id=user_id,
                    event="tracker_stage_changed",
                    meta_json={
                        "job_id": str(job_id),
                        "from_stage": None,
                        "to_stage": target,
                        "via": "tracker_board",
                    },
                )
            )
            if target == "applied":
                self.session.add(
                    AuditEvent(
                        user_id=user_id,
                        event="application_marked_applied",
                        meta_json={"job_id": str(job_id), "via": "tracker_board"},
                    )
                )
                await self.session.execute(
                    delete(Match).where(Match.user_id == user_id, Match.job_id == job_id)
                )
            await self.session.flush()
            return row

        prev_stage = row.tracker_stage or (
            row.status if row.status in VALID_TRACKER_STAGES else None
        )
        if to_stage is not None and to_stage != prev_stage:
            row.tracker_stage = to_stage
            row.tracker_updated_at = now
            row.status = "saved" if to_stage == "saved" else "applied"
            row.updated_at = now
            if to_stage == "applied":
                if not update_reminder and row.reminder_interval_days is None:
                    row.reminder_interval_days = default_reminder_days
            elif to_stage in {"saved", "interview", "offer", "rejected"} and not update_reminder:
                row.reminder_interval_days = None

            self.session.add(
                ApplicationStageEvent(
                    user_id=user_id,
                    job_id=job_id,
                    from_stage=prev_stage,
                    to_stage=to_stage,
                    at=now,
                )
            )
            self.session.add(
                AuditEvent(
                    user_id=user_id,
                    event="tracker_stage_changed",
                    meta_json={
                        "job_id": str(job_id),
                        "from_stage": prev_stage,
                        "to_stage": to_stage,
                        "via": "tracker_board",
                    },
                )
            )
            if to_stage == "applied":
                self.session.add(
                    AuditEvent(
                        user_id=user_id,
                        event="application_marked_applied",
                        meta_json={"job_id": str(job_id), "via": "tracker_board"},
                    )
                )
            if to_stage in {"applied", "interview", "offer", "rejected"}:
                await self.session.execute(
                    delete(Match).where(Match.user_id == user_id, Match.job_id == job_id)
                )

        if update_reminder:
            row.reminder_interval_days = reminder_interval_days
            row.updated_at = now
            self.session.add(
                AuditEvent(
                    user_id=user_id,
                    event="tracker_reminder_updated",
                    meta_json={
                        "job_id": str(job_id),
                        "reminder_interval_days": reminder_interval_days,
                    },
                )
            )

        await self.session.flush()
        return row

    async def get_cached_prep(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        profile_hash: str,
        job_hash: str,
        prompt_version: str,
    ) -> InterviewPrep | None:
        """Return cached InterviewPrep matching profile_hash + job_hash."""
        return (
            await self.session.execute(
                select(InterviewPrep).where(
                    InterviewPrep.user_id == user_id,
                    InterviewPrep.job_id == job_id,
                    InterviewPrep.profile_hash == profile_hash,
                    InterviewPrep.job_hash == job_hash,
                    InterviewPrep.prompt_version == prompt_version,
                )
            )
        ).scalar_one_or_none()

    async def upsert_prep(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        profile_id: UUID,
        profile_hash: str,
        job_hash: str,
        prompt_version: str,
        model: str,
        provider: str,
        used_fallback: bool,
        fallback_reason: str | None,
        questions_json: list[dict[str, object]],
        facts_json: list[dict[str, object]],
        input_tokens: int,
        output_tokens: int,
    ) -> InterviewPrep:
        """Insert or refresh cached InterviewPrep cleanly."""
        now = datetime.now(UTC)
        stmt = (
            pg_insert(InterviewPrep)
            .values(
                user_id=user_id,
                job_id=job_id,
                profile_id=profile_id,
                profile_hash=profile_hash,
                job_hash=job_hash,
                prompt_version=prompt_version,
                model=model,
                provider=provider,
                used_fallback=used_fallback,
                fallback_reason=fallback_reason,
                questions_json=questions_json,
                facts_json=facts_json,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                updated_at=now,
            )
            .on_conflict_do_update(
                constraint="uq_interview_preps_cache_key",
                set_={
                    "profile_id": profile_id,
                    "model": model,
                    "provider": provider,
                    "used_fallback": used_fallback,
                    "fallback_reason": fallback_reason,
                    "questions_json": questions_json,
                    "facts_json": facts_json,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "updated_at": now,
                },
            )
            .returning(InterviewPrep)
        )
        row = (
            await self.session.execute(
                stmt,
                execution_options={"populate_existing": True},
            )
        ).scalar_one()
        self.session.add(
            AuditEvent(
                user_id=user_id,
                event="interview_prep_generated",
                meta_json={
                    "job_id": str(job_id),
                    "used_fallback": used_fallback,
                    "question_count": len(questions_json),
                },
            )
        )
        await self.session.flush()
        return row
