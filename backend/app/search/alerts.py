"""Daily saved-search evaluation generating idempotent saved_search_match notifications."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.logging import get_logger
from app.db.repositories.notification_repo import NotificationDraft, NotificationRepository
from app.db.repositories.search_repo import SearchRepository
from app.notifications.rules import (
    _effective_channels,
    compute_email_scheduled_for,
    resolve_user_zone,
)
from app.schemas.preference import parse_hhmm_to_time
from app.schemas.search import SearchFilters
from app.search.engine import rank_search_candidates

logger = get_logger(__name__)


@dataclass(slots=True)
class SavedSearchAlertsSummary:
    """Counts recorded during one daily saved-search alerts pass."""

    dry_run: bool = False
    searches_evaluated: int = 0
    queued_total: int = 0
    queued_by_channel: dict[str, int] = field(default_factory=dict)
    skipped_unverified_email: int = 0

    def record(self, channel: str, count: int = 1) -> None:
        """Accumulate queued saved-search notifications by channel without PII."""
        self.queued_by_channel[channel] = self.queued_by_channel.get(channel, 0) + count
        self.queued_total += count


def _email_domain(email: str) -> str:
    _, _, domain = (email or "").strip().lower().partition("@")
    return domain


async def run_saved_search_alerts(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    settings: Settings,
    now_utc: datetime | None = None,
    user_id: UUID | None = None,
    include_test_users: bool = True,
    dry_run: bool = False,
) -> SavedSearchAlertsSummary:
    """Evaluate active saved searches against jobs seen since last_run_at and queue alerts."""
    effective_now = now_utc or datetime.now(UTC)
    summary = SavedSearchAlertsSummary(dry_run=dry_run)
    skip_domains = (
        set()
        if (include_test_users or settings.app_env == "production")
        else settings.match_skip_test_email_domains
    )

    async with session_factory() as db:
        s_repo = SearchRepository(db)
        n_repo = NotificationRepository(db)
        records = await s_repo.list_active_saved_searches_with_users(user_id=user_id)

        user_ctx_cache = {}
        email_remaining_by_user: dict[UUID, int] = {}

        for rec in records:
            ss = rec.saved_search
            user = rec.user
            pref = rec.preference
            if skip_domains and _email_domain(user.email) in skip_domains:
                continue

            summary.searches_evaluated += 1
            since_ts = ss.last_run_at or (effective_now - timedelta(hours=24))
            filters = SearchFilters.model_validate(ss.filters_json or {})

            if user.id not in user_ctx_cache:
                user_ctx_cache[user.id] = await s_repo.load_user_search_context(user.id)
            u_ctx = user_ctx_cache[user.id]

            raw_candidates = await s_repo.list_searchable_jobs(
                user_id=user.id,
                filters=filters,
                profile_embedding=u_ctx.profile_embedding,
                first_seen_after=since_ts,
            )
            if not raw_candidates:
                if not dry_run:
                    await s_repo.mark_saved_search_run(search_id=ss.id, run_at=effective_now)
                continue

            user_tz = resolve_user_zone(user.timezone, default_timezone=settings.default_timezone)
            today_local = effective_now.astimezone(user_tz).date()
            ranked = rank_search_candidates(
                candidates=raw_candidates,
                filters=filters,
                user_ctx=u_ctx,
                settings=settings,
                today_ist=today_local,
                exclude_dismissed=True,
            )[: settings.saved_search_alert_max_per_search_per_run]

            channels = _effective_channels(pref)
            if user.id not in email_remaining_by_user:
                day_start_local = datetime.combine(
                    today_local, parse_hhmm_to_time("00:00") or effective_now.time(), tzinfo=user_tz
                )
                day_end_local = day_start_local + timedelta(days=1)
                used_today, _, _, _ = await n_repo.get_today_email_allocation(
                    user_id=user.id,
                    day_start_utc=day_start_local.astimezone(UTC),
                    day_end_utc=day_end_local.astimezone(UTC),
                )
                email_remaining_by_user[user.id] = max(
                    0, settings.notification_max_emails_per_day - used_today
                )

            email_sched = compute_email_scheduled_for(
                now_utc=effective_now,
                user_tz=user_tz,
                quiet_start=pref.quiet_hours_start if pref else None,
                quiet_end=pref.quiet_hours_end if pref else None,
            )

            drafts: list[NotificationDraft] = []
            for item in ranked:
                job = item.job
                payload = {
                    "saved_search_id": str(ss.id),
                    "search_name": ss.name,
                    "title": job.title,
                    "company": job.company,
                    "location": job.location or job.location_raw or "India",
                    "is_remote": bool(job.is_remote),
                    "apply_url": job.apply_url,
                    "final_score": item.match_score,
                    "reasons": item.reasons[:3],
                    "priority": item.priority,
                }
                if "inapp" in channels:
                    drafts.append(
                        NotificationDraft(
                            user_id=user.id,
                            job_id=job.id,
                            kind="saved_search_match",
                            channel="inapp",
                            dedupe_key=f"saved_search:{ss.id}:job:{job.id}:inapp",
                            payload_json=payload,
                            scheduled_for=effective_now,
                        )
                    )
                if "email" in channels:
                    if not user.email_verified:
                        summary.skipped_unverified_email += 1
                    elif email_remaining_by_user[user.id] > 0:
                        drafts.append(
                            NotificationDraft(
                                user_id=user.id,
                                job_id=job.id,
                                kind="saved_search_match",
                                channel="email",
                                dedupe_key=f"saved_search:{ss.id}:job:{job.id}:email",
                                payload_json=payload,
                                scheduled_for=email_sched,
                            )
                        )
                        email_remaining_by_user[user.id] -= 1

            if dry_run:
                for d in drafts:
                    summary.record(d.channel, 1)
            else:
                inserted = await n_repo.insert_notifications_idempotent(drafts)
                for _kind, ch in inserted:
                    summary.record(ch, 1)
                await s_repo.mark_saved_search_run(search_id=ss.id, run_at=effective_now)

        if not dry_run:
            await db.commit()

    logger.info(
        "Saved search alerts evaluated",
        extra={
            "extra_fields": {
                "dry_run": dry_run,
                "searches_evaluated": summary.searches_evaluated,
                "queued_total": summary.queued_total,
            }
        },
    )
    return summary
