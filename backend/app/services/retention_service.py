"""Automated data-retention cleanup for expired unconfirmed resumes and stale matches."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, delete, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.logging import get_logger
from app.db.models.match import Match, MatchRun, UserJobStatus
from app.db.models.notification import Notification
from app.db.models.profile import Profile, ProfileSkill
from app.db.models.resume import Resume
from app.storage.base import StorageBackend
from app.storage.local import LocalDiskStorage

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class RetentionCleanupSummary:
    """Counts recorded by a retention purge sweep (non-PII)."""

    dry_run: bool
    unconfirmed_resumes_deleted: int
    unconfirmed_files_removed: int
    old_matches_deleted: int
    old_notifications_deleted: int


class RetentionService:
    """Purges stale unconfirmed resumes (30d) and old matches/notifications (90d)."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        storage: StorageBackend | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.storage: StorageBackend = storage or LocalDiskStorage(settings.storage_path)

    async def cleanup_retention(
        self,
        *,
        dry_run: bool = False,
        now_utc: datetime | None = None,
    ) -> RetentionCleanupSummary:
        """Delete expired unconfirmed resumes and aged unsaved matches within FK rules."""
        ref_now = now_utc or datetime.now(UTC)
        resume_cutoff = ref_now - timedelta(
            days=max(1, self.settings.unconfirmed_resume_retention_days)
        )
        match_cutoff = ref_now - timedelta(days=max(1, self.settings.old_match_retention_days))

        preserved_profile_exists = exists(
            select(Profile.id).where(
                Profile.resume_id == Resume.id,
                or_(Profile.is_active.is_(True), Profile.confirmed_by_user.is_(True)),
            )
        )
        stale_resume_filter = and_(
            Resume.is_active.is_(False),
            Resume.status != "confirmed",
            Resume.updated_at < resume_cutoff,
            ~preserved_profile_exists,
        )

        saved_or_applied_exists = exists(
            select(UserJobStatus.user_id).where(
                UserJobStatus.user_id == Match.user_id,
                UserJobStatus.job_id == Match.job_id,
                UserJobStatus.status.in_(("saved", "applied")),
            )
        )
        old_match_filter = and_(
            Match.updated_at < match_cutoff,
            ~saved_or_applied_exists,
        )

        old_notif_filter = and_(
            Notification.created_at < match_cutoff,
            Notification.status.in_(("sent", "skipped", "failed")),
            or_(
                Notification.channel != "inapp",
                Notification.read_at.is_not(None),
                Notification.status.in_(("skipped", "failed")),
            ),
        )

        if dry_run:
            async with self.session_factory() as db:
                res_cnt = int(
                    (
                        await db.execute(select(func.count(Resume.id)).where(stale_resume_filter))
                    ).scalar_one()
                    or 0
                )
                match_cnt = int(
                    (
                        await db.execute(select(func.count(Match.id)).where(old_match_filter))
                    ).scalar_one()
                    or 0
                )
                notif_cnt = int(
                    (
                        await db.execute(
                            select(func.count(Notification.id)).where(old_notif_filter)
                        )
                    ).scalar_one()
                    or 0
                )
            return RetentionCleanupSummary(
                dry_run=True,
                unconfirmed_resumes_deleted=res_cnt,
                unconfirmed_files_removed=res_cnt,
                old_matches_deleted=match_cnt,
                old_notifications_deleted=notif_cnt,
            )

        deleted_keys: list[str] = []
        async with self.session_factory() as db, db.begin():
            stale_resumes = (
                await db.execute(select(Resume.id, Resume.storage_key).where(stale_resume_filter))
            ).all()
            stale_resume_ids = [r[0] for r in stale_resumes]
            deleted_keys = [str(r[1]) for r in stale_resumes if r[1]]

            if stale_resume_ids:
                draft_profile_ids = list(
                    (
                        await db.execute(
                            select(Profile.id).where(
                                Profile.resume_id.in_(stale_resume_ids),
                                Profile.is_active.is_(False),
                                Profile.confirmed_by_user.is_(False),
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                if draft_profile_ids:
                    await db.execute(delete(Match).where(Match.profile_id.in_(draft_profile_ids)))
                    await db.execute(
                        delete(MatchRun).where(MatchRun.profile_id.in_(draft_profile_ids))
                    )
                    await db.execute(
                        delete(ProfileSkill).where(ProfileSkill.profile_id.in_(draft_profile_ids))
                    )
                    await db.execute(delete(Profile).where(Profile.id.in_(draft_profile_ids)))
                await db.execute(delete(Resume).where(Resume.id.in_(stale_resume_ids)))

            deleted_matches = (
                await db.execute(delete(Match).where(old_match_filter).returning(Match.id))
            ).all()
            deleted_notifs = (
                await db.execute(
                    delete(Notification).where(old_notif_filter).returning(Notification.id)
                )
            ).all()

        files_removed = 0
        for key in deleted_keys:
            try:
                await self.storage.delete(key)
                files_removed += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Failed unlinking expired resume binary",
                    extra={"extra_fields": {"storage_key": key, "err": type(exc).__name__}},
                )

        summary = RetentionCleanupSummary(
            dry_run=False,
            unconfirmed_resumes_deleted=len(deleted_keys),
            unconfirmed_files_removed=files_removed,
            old_matches_deleted=len(deleted_matches),
            old_notifications_deleted=len(deleted_notifs),
        )
        logger.info(
            "Retention cleanup completed",
            extra={
                "extra_fields": {
                    "resumes_deleted": summary.unconfirmed_resumes_deleted,
                    "matches_deleted": summary.old_matches_deleted,
                    "notifications_deleted": summary.old_notifications_deleted,
                }
            },
        )
        return summary
