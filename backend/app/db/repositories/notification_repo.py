"""PostgreSQL repository for notifications, baselines, dispatch locking, and inbox queries."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.job import Job
from app.db.models.match import Match, UserJobStatus
from app.db.models.notification import Notification
from app.db.models.preference import Preference
from app.db.models.profile import Profile
from app.db.models.tracker import ApplicationStageEvent
from app.db.models.user import AuditEvent, User
from app.db.repositories.job_scope import visible_jobs_filter


@dataclass(frozen=True, slots=True)
class NotifiableUserContext:
    """Active user with confirmed active profile and optional saved preferences."""

    user: User
    profile_id: UUID
    preference: Preference | None


@dataclass(frozen=True, slots=True)
class NotificationDraft:
    """Idempotent notification candidate row queued for persistence."""

    user_id: UUID
    job_id: UUID | None
    kind: str
    channel: str
    dedupe_key: str
    payload_json: dict[str, Any]
    scheduled_for: datetime


@dataclass(frozen=True, slots=True)
class PendingDispatchItem:
    """Locked pending notification paired with its recipient User row."""

    notification: Notification
    user: User


@dataclass(frozen=True, slots=True)
class SavedJobRecord:
    """Saved job + UserJobStatus timestamp used by deadline reminders and optional nudge."""

    job: Job
    saved_updated_at: datetime


@dataclass(frozen=True, slots=True)
class FollowupApplicationRecord:
    """Applied job still in Applied stage paired with latest applied stage event."""

    status_row: UserJobStatus
    job: Job
    applied_event_id: UUID | None
    applied_at: datetime


class NotificationRepository:
    """Data-access layer scoped around notifications and evaluation state."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def list_active_notifiable_users(
        self,
        *,
        user_id: UUID | None = None,
    ) -> list[NotifiableUserContext]:
        """Return active users who hold an active confirmed profile."""
        stmt = (
            select(User, Profile.id, Preference)
            .join(
                Profile,
                (Profile.user_id == User.id)
                & Profile.is_active.is_(True)
                & Profile.confirmed_by_user.is_(True),
            )
            .outerjoin(Preference, Preference.user_id == User.id)
            .where(User.is_active.is_(True))
            .order_by(User.created_at.asc())
        )
        if user_id is not None:
            stmt = stmt.where(User.id == user_id)
        rows = (await self.db.execute(stmt)).all()
        return [
            NotifiableUserContext(user=u, profile_id=pid, preference=pref) for u, pid, pref in rows
        ]

    async def set_notification_baseline(self, user_id: UUID, baseline_at: datetime) -> None:
        """Persist first-run notification baseline timestamp on User row."""
        await self.db.execute(
            update(User).where(User.id == user_id).values(notification_baseline_at=baseline_at)
        )

    async def load_user_matches(
        self,
        *,
        user_id: UUID,
        profile_id: UUID,
    ) -> list[tuple[Match, Job]]:
        """Load active job matches for the user's confirmed profile."""
        stmt = (
            select(Match, Job)
            .join(Job, Job.id == Match.job_id)
            .where(
                Match.user_id == user_id,
                Match.profile_id == profile_id,
                Job.is_active.is_(True),
                visible_jobs_filter(user_id),
            )
            .order_by(
                Match.llm_reranked.desc(),
                Match.final_score.desc(),
                Match.candidate_score.desc(),
            )
        )
        rows = (await self.db.execute(stmt)).all()
        return [(m, j) for m, j in rows]

    async def load_user_statuses(self, user_id: UUID) -> dict[UUID, UserJobStatus]:
        """Return map of job_id -> UserJobStatus for suppression checks."""
        stmt = select(UserJobStatus).where(UserJobStatus.user_id == user_id)
        rows = (await self.db.execute(stmt)).scalars().all()
        return {row.job_id: row for row in rows}

    async def load_saved_active_jobs(self, user_id: UUID) -> list[SavedJobRecord]:
        """Load active jobs explicitly saved by the user regardless of current match rank."""
        stmt = (
            select(Job, UserJobStatus.updated_at)
            .join(UserJobStatus, UserJobStatus.job_id == Job.id)
            .where(
                UserJobStatus.user_id == user_id,
                UserJobStatus.status == "saved",
                Job.is_active.is_(True),
                visible_jobs_filter(user_id),
            )
        )
        rows = (await self.db.execute(stmt)).all()
        return [SavedJobRecord(job=j, saved_updated_at=ts) for j, ts in rows]

    async def get_today_email_allocation(
        self,
        *,
        user_id: UUID,
        day_start_utc: datetime,
        day_end_utc: datetime,
    ) -> tuple[int, int, set[UUID], bool]:
        """Return today's (total_emails, strong_emails, emailed_job_ids, digest_exists)."""
        stmt = select(
            Notification.kind,
            Notification.job_id,
        ).where(
            Notification.user_id == user_id,
            Notification.channel == "email",
            Notification.status.in_(("pending", "sent")),
            Notification.scheduled_for >= day_start_utc,
            Notification.scheduled_for < day_end_utc,
        )
        rows = (await self.db.execute(stmt)).all()
        total = len(rows)
        strong_count = sum(1 for kind, _ in rows if kind == "new_strong_match")
        emailed_jobs = {
            job_id
            for kind, job_id in rows
            if job_id is not None and kind in {"new_strong_match", "deadline_reminder"}
        }
        digest_exists = any(kind == "daily_digest" for kind, _ in rows)
        return total, strong_count, emailed_jobs, digest_exists

    async def load_prior_matched_job_ids(
        self,
        *,
        user_id: UUID,
        baseline_at: datetime,
    ) -> set[UUID]:
        """Return job IDs matched for this user at/before baseline across any profile version."""
        stmt = (
            select(Match.job_id)
            .where(Match.user_id == user_id, Match.created_at <= baseline_at)
            .distinct()
        )
        return set((await self.db.execute(stmt)).scalars().all())

    async def get_today_inapp_alerted_job_ids(
        self,
        *,
        user_id: UUID,
        day_start_utc: datetime,
        day_end_utc: datetime,
    ) -> tuple[set[UUID], int]:
        """Return (alerted_job_ids, strong_match_inapp_count) on local_today."""
        stmt = select(Notification.kind, Notification.job_id).where(
            Notification.user_id == user_id,
            Notification.channel == "inapp",
            Notification.status.in_(("pending", "sent")),
            Notification.kind.in_(("new_strong_match", "deadline_reminder")),
            Notification.created_at >= day_start_utc,
            Notification.created_at < day_end_utc,
        )
        rows = (await self.db.execute(stmt)).all()
        job_ids = {jid for _, jid in rows if jid is not None}
        strong_count = sum(1 for kind, _ in rows if kind == "new_strong_match")
        return job_ids, strong_count

    async def get_latest_digest_at(self, *, user_id: UUID, channel: str) -> datetime | None:
        """Return timestamp of most recent non-failed digest notification on a channel."""
        stmt = (
            select(Notification.created_at)
            .where(
                Notification.user_id == user_id,
                Notification.channel == channel,
                Notification.kind == "daily_digest",
                Notification.status.in_(("pending", "sent")),
            )
            .order_by(Notification.created_at.desc())
            .limit(1)
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def load_due_followup_applications(
        self,
        *,
        user_id: UUID,
    ) -> list[FollowupApplicationRecord]:
        """Load active Applied jobs with reminders enabled, paired with latest Applied event."""
        rows = (
            await self.db.execute(
                select(UserJobStatus, Job)
                .join(Job, Job.id == UserJobStatus.job_id)
                .where(
                    UserJobStatus.user_id == user_id,
                    UserJobStatus.status == "applied",
                    UserJobStatus.tracker_stage == "applied",
                    UserJobStatus.reminder_interval_days.is_not(None),
                    Job.is_active.is_(True),
                    visible_jobs_filter(user_id),
                )
            )
        ).all()
        if not rows:
            return []

        job_ids = [job.id for _, job in rows]
        ev_rows = (
            (
                await self.db.execute(
                    select(ApplicationStageEvent)
                    .where(
                        ApplicationStageEvent.user_id == user_id,
                        ApplicationStageEvent.job_id.in_(job_ids),
                        ApplicationStageEvent.to_stage == "applied",
                    )
                    .order_by(ApplicationStageEvent.at.desc())
                )
            )
            .scalars()
            .all()
        )
        latest_applied_event: dict[UUID, ApplicationStageEvent] = {}
        for ev in ev_rows:
            if ev.job_id not in latest_applied_event:
                latest_applied_event[ev.job_id] = ev

        out: list[FollowupApplicationRecord] = []
        for srow, job in rows:
            matched_ev = latest_applied_event.get(job.id)
            applied_at = (
                matched_ev.at
                if matched_ev is not None
                else (srow.tracker_updated_at or srow.updated_at)
            )
            out.append(
                FollowupApplicationRecord(
                    status_row=srow,
                    job=job,
                    applied_event_id=matched_ev.id if matched_ev is not None else None,
                    applied_at=applied_at,
                )
            )
        return out

    async def insert_notifications_idempotent(
        self, drafts: list[NotificationDraft]
    ) -> list[tuple[str, str]]:
        """Insert candidate notifications idempotently using dedupe_key ON CONFLICT DO NOTHING."""
        if not drafts:
            return []
        values = [
            {
                "user_id": d.user_id,
                "job_id": d.job_id,
                "kind": d.kind,
                "channel": d.channel,
                "dedupe_key": d.dedupe_key,
                "payload_json": d.payload_json,
                "status": "pending",
                "attempts": 0,
                "scheduled_for": d.scheduled_for,
            }
            for d in drafts
        ]
        stmt = (
            pg_insert(Notification)
            .values(values)
            .on_conflict_do_nothing(index_elements=["dedupe_key"])
            .returning(Notification.kind, Notification.channel)
        )
        rows = (await self.db.execute(stmt)).all()
        return [(str(kind), str(channel)) for kind, channel in rows]

    async def claim_due_pending(
        self,
        *,
        now_utc: datetime,
        limit: int,
        user_id: UUID | None = None,
    ) -> list[PendingDispatchItem]:
        """Lock due pending notifications FOR UPDATE SKIP LOCKED alongside their User."""
        stmt = (
            select(Notification, User)
            .join(User, User.id == Notification.user_id)
            .where(
                Notification.status == "pending",
                Notification.scheduled_for <= now_utc,
                (Notification.next_retry_at.is_(None) | (Notification.next_retry_at <= now_utc)),
            )
            .order_by(Notification.scheduled_for.asc(), Notification.created_at.asc())
            .limit(limit)
            .with_for_update(of=Notification, skip_locked=True)
        )
        if user_id is not None:
            stmt = stmt.where(Notification.user_id == user_id)
        rows = (await self.db.execute(stmt)).all()
        return [PendingDispatchItem(notification=n, user=u) for n, u in rows]

    async def list_inapp_notifications(
        self,
        *,
        user_id: UUID,
        limit: int,
        offset: int,
        unread_only: bool = False,
        kind: str | None = None,
    ) -> tuple[list[Notification], int, int]:
        """List paginated in-app sent notifications for user plus total and unread counts."""
        base_filter = [
            Notification.user_id == user_id,
            Notification.channel == "inapp",
            Notification.status == "sent",
        ]
        filtered = list(base_filter)
        if unread_only:
            filtered.append(Notification.read_at.is_(None))
        if kind is not None:
            filtered.append(Notification.kind == kind)

        total_stmt = select(func.count()).select_from(Notification).where(*filtered)
        total = int((await self.db.execute(total_stmt)).scalar_one())

        unread_stmt = (
            select(func.count())
            .select_from(Notification)
            .where(*base_filter, Notification.read_at.is_(None))
        )
        unread_count = int((await self.db.execute(unread_stmt)).scalar_one())

        items_stmt = (
            select(Notification)
            .where(*filtered)
            .order_by(Notification.created_at.desc(), Notification.id.desc())
            .limit(limit)
            .offset(offset)
        )
        items = list((await self.db.execute(items_stmt)).scalars().all())
        return items, total, unread_count

    async def mark_inapp_read(
        self,
        *,
        user_id: UUID,
        notification_id: UUID,
        now_utc: datetime,
    ) -> Notification | None:
        """Mark one user-owned in-app notification read; return None if missing/IDOR."""
        stmt = select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == user_id,
            Notification.channel == "inapp",
            Notification.status == "sent",
        )
        row = (await self.db.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        if row.read_at is None:
            row.read_at = now_utc
            await self.db.flush()
        return row

    async def mark_all_inapp_read(self, *, user_id: UUID, now_utc: datetime) -> int:
        """Mark all unread sent in-app notifications read for user_id."""
        stmt = (
            update(Notification)
            .where(
                Notification.user_id == user_id,
                Notification.channel == "inapp",
                Notification.status == "sent",
                Notification.read_at.is_(None),
            )
            .values(read_at=now_utc)
            .returning(Notification.id)
        )
        rows = (await self.db.execute(stmt)).all()
        return len(rows)

    async def unread_inapp_count(self, *, user_id: UUID) -> int:
        """Count unread sent in-app notifications for user_id."""
        stmt = (
            select(func.count())
            .select_from(Notification)
            .where(
                Notification.user_id == user_id,
                Notification.channel == "inapp",
                Notification.status == "sent",
                Notification.read_at.is_(None),
            )
        )
        return int((await self.db.execute(stmt)).scalar_one())

    async def summarize_window(self, *, since_utc: datetime) -> list[tuple[str, str, str, int]]:
        """Aggregate notification counts by (kind, channel, status) for CLI report."""
        stmt = (
            select(
                Notification.kind,
                Notification.channel,
                Notification.status,
                func.count(Notification.id),
            )
            .where(Notification.created_at >= since_utc)
            .group_by(Notification.kind, Notification.channel, Notification.status)
            .order_by(Notification.kind, Notification.channel, Notification.status)
        )
        rows = (await self.db.execute(stmt)).all()
        return [(str(k), str(c), str(s), int(cnt)) for k, c, s, cnt in rows]

    async def is_active_user(self, user_id: UUID) -> bool:
        """Return True when user_id exists and is active."""
        stmt = select(User.id).where(User.id == user_id, User.is_active.is_(True))
        return (await self.db.execute(stmt)).scalar_one_or_none() is not None

    async def disable_email_channel(self, user_id: UUID) -> bool:
        """Remove 'email' from user preferences cleanly, preserving 'inapp' channel."""
        if not await self.is_active_user(user_id):
            return False

        pref = (
            await self.db.execute(select(Preference).where(Preference.user_id == user_id))
        ).scalar_one_or_none()
        if pref is None:
            pref = Preference(
                user_id=user_id,
                notification_channels=["inapp"],
            )
            self.db.add(pref)
        else:
            pref.notification_channels = [
                ch for ch in (pref.notification_channels or []) if ch != "email"
            ]

        self.db.add(
            AuditEvent(
                user_id=user_id,
                event="email_unsubscribed",
                meta_json={},
            )
        )
        await self.db.flush()
        return True
