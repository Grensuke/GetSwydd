"""Deterministic notification rules engine (zero LLM calls at rule evaluation/dispatch)."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.db.models.job import Job
from app.db.models.match import Match
from app.db.models.preference import Preference
from app.db.models.user import User
from app.db.repositories.notification_repo import (
    NotifiableUserContext,
    NotificationDraft,
    NotificationRepository,
)
from app.matching.scoring import is_sparse_job_listing
from app.schemas.preference import (
    DEFAULT_NOTIFICATION_CHANNELS,
    DEFAULT_REMINDER_DAYS,
    parse_hhmm_to_time,
)

STRONG_PRIORITIES: frozenset[str] = frozenset({"apply_soon", "good_fit"})


@dataclass(slots=True)
class RulesEvaluationSummary:
    """Counts recorded by one deterministic notification rules pass."""

    dry_run: bool = False
    users_evaluated: int = 0
    baselines_initialized: int = 0
    queued_total: int = 0
    queued_by_kind_channel: dict[str, int] = field(default_factory=dict)
    skipped_unverified_users: int = 0
    capped_strong_match_emails: int = 0

    def record_queued(self, kind: str, channel: str, count: int = 1) -> None:
        """Accumulate queued notification metrics without logging PII."""
        key = f"{kind}:{channel}"
        self.queued_by_kind_channel[key] = self.queued_by_kind_channel.get(key, 0) + count
        self.queued_total += count


def resolve_user_zone(tz_name: str | None, *, default_timezone: str) -> ZoneInfo:
    """Resolve IANA ZoneInfo safely, falling back to configured default timezone."""
    for candidate in (tz_name, default_timezone, "Asia/Kolkata", "UTC"):
        if not candidate:
            continue
        try:
            return ZoneInfo(candidate)
        except ZoneInfoNotFoundError:
            continue
    return ZoneInfo("UTC")


def parse_reminder_days(raw: str | None) -> list[int]:
    """Parse configured comma-separated reminder day offsets."""
    if not raw:
        return list(DEFAULT_REMINDER_DAYS)
    parsed: list[int] = []
    for part in raw.split(","):
        stripped = part.strip()
        if stripped.isdigit():
            val = int(stripped)
            if 1 <= val <= 30 and val not in parsed:
                parsed.append(val)
    return parsed or list(DEFAULT_REMINDER_DAYS)


def is_in_quiet_hours(local_t: time, start: time | None, end: time | None) -> bool:
    """Return True when local_t falls inside [start, end), supporting midnight wrap-around."""
    if start is None or end is None or start == end:
        return False
    if start < end:
        return start <= local_t < end
    return local_t >= start or local_t < end


def compute_email_scheduled_for(
    *,
    now_utc: datetime,
    user_tz: ZoneInfo,
    quiet_start: time | None,
    quiet_end: time | None,
) -> datetime:
    """Defer email timestamp until quiet hours end in user's timezone."""
    if quiet_start is None or quiet_end is None or quiet_start == quiet_end:
        return now_utc
    local_now = now_utc.astimezone(user_tz)
    local_t = local_now.time().replace(tzinfo=None)
    if not is_in_quiet_hours(local_t, quiet_start, quiet_end):
        return now_utc

    if quiet_start < quiet_end:
        target_date = local_now.date()
    elif local_t >= quiet_start:
        target_date = local_now.date() + timedelta(days=1)
    else:
        target_date = local_now.date()

    wake_local = datetime.combine(target_date, quiet_end, tzinfo=user_tz)
    return wake_local.astimezone(UTC)


def _effective_channels(pref: Preference | None) -> set[str]:
    if pref is None:
        return set(DEFAULT_NOTIFICATION_CHANNELS)
    return {ch for ch in pref.notification_channels if ch in {"inapp", "email"}}


def _effective_reminder_days(pref: Preference | None, settings: Settings) -> list[int]:
    if pref is not None and pref.deadline_reminder_days:
        return sorted({d for d in pref.deadline_reminder_days if d > 0}, reverse=True)
    return sorted(parse_reminder_days(settings.deadline_reminder_days), reverse=True)


def _effective_digest_time(pref: Preference | None, settings: Settings) -> time:
    if pref is not None and pref.digest_time_local is not None:
        return pref.digest_time_local
    parsed = parse_hhmm_to_time("08:00")
    del settings
    return parsed or time(8, 0)


def _is_high_confidence_deadline(job: Job, settings: Settings) -> bool:
    if job.deadline is None:
        return False
    source = (job.deadline_source or "none").lower()
    if source in {"source_field", "user_provided"}:
        return True
    if source == "llm_extracted":
        return (job.deadline_confidence or 0.0) >= settings.deadline_high_confidence_threshold
    return False


def _job_summary_payload(
    job: Job,
    *,
    match: Match | None = None,
    days_left: int | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "job_id": str(job.id),
        "title": job.title,
        "company": job.company,
        "opportunity_type": job.opportunity_type,
        "location": job.location,
        "is_remote": job.is_remote,
        "apply_url": job.apply_url,
        "deadline": job.deadline.isoformat() if job.deadline is not None else None,
        "deadline_source": job.deadline_source,
    }
    if match is not None:
        payload["final_score"] = round(float(match.final_score), 1)
        payload["priority"] = match.priority
        payload["reasons"] = list(match.reasons[:2])
        payload["matched_skills"] = list(match.matched_skills[:5])
    if days_left is not None:
        payload["days_left"] = days_left
    return payload


def _local_day_bounds_utc(local_dt: datetime, user_tz: ZoneInfo) -> tuple[datetime, datetime]:
    start_local = datetime.combine(local_dt.date(), time(0, 0), tzinfo=user_tz)
    end_local = start_local + timedelta(days=1)
    return start_local.astimezone(UTC), end_local.astimezone(UTC)


async def evaluate_user_notifications(
    *,
    repo: NotificationRepository,
    ctx: NotifiableUserContext,
    settings: Settings,
    now_utc: datetime,
    dry_run: bool = False,
) -> tuple[list[NotificationDraft], bool, int]:
    """Evaluate deterministic rules for one verified/confirmed user without committing."""
    user: User = ctx.user
    pref: Preference | None = ctx.preference
    user_tz = resolve_user_zone(user.timezone, default_timezone=settings.default_timezone)
    local_now = now_utc.astimezone(user_tz)
    local_today = local_now.date()
    day_start_utc, day_end_utc = _local_day_bounds_utc(local_now, user_tz)

    baseline_initialized = False
    effective_baseline = user.notification_baseline_at
    if effective_baseline is None:
        effective_baseline = now_utc
        baseline_initialized = True
        if not dry_run:
            await repo.set_notification_baseline(user.id, effective_baseline)

    channels = _effective_channels(pref)
    inapp_enabled = "inapp" in channels
    # Rule: Never create email rows for unverified users.
    email_enabled = ("email" in channels) and bool(user.email_verified) and bool(user.is_active)

    if not inapp_enabled and not email_enabled:
        return [], baseline_initialized, 0

    quiet_start = pref.quiet_hours_start if pref is not None else None
    quiet_end = pref.quiet_hours_end if pref is not None else None
    email_scheduled_for = compute_email_scheduled_for(
        now_utc=now_utc,
        user_tz=user_tz,
        quiet_start=quiet_start,
        quiet_end=quiet_end,
    )

    statuses = await repo.load_user_statuses(user.id)
    matches = await repo.load_user_matches(user_id=user.id, profile_id=ctx.profile_id)
    saved_jobs = await repo.load_saved_active_jobs(user.id)

    (
        used_total_emails,
        used_strong_emails,
        already_emailed_job_ids,
        digest_email_exists,
    ) = await repo.get_today_email_allocation(
        user_id=user.id,
        day_start_utc=day_start_utc,
        day_end_utc=day_end_utc,
    )
    inapp_alerted_today, used_strong_inapp = await repo.get_today_inapp_alerted_job_ids(
        user_id=user.id,
        day_start_utc=day_start_utc,
        day_end_utc=day_end_utc,
    )
    prior_matched_job_ids = await repo.load_prior_matched_job_ids(
        user_id=user.id,
        baseline_at=effective_baseline,
    )

    max_total_emails = max(0, settings.notification_max_emails_per_day)
    max_strong_emails = max(0, settings.notification_max_strong_match_emails_per_day)
    max_strong_inapp = max(0, settings.notification_max_strong_match_inapp_per_day)
    remaining_total_emails = max(0, max_total_emails - used_total_emails)
    remaining_strong_emails = max(0, max_strong_emails - used_strong_emails)
    remaining_strong_inapp = max(0, max_strong_inapp - used_strong_inapp)

    drafts: list[NotificationDraft] = []
    capped_strong_emails = 0

    def _is_suppressed(job: Job) -> bool:
        st = statuses.get(job.id)
        if st is not None and st.status in {"applied", "dismissed"}:
            return True
        return job.deadline is not None and job.deadline < local_today

    # 1. Deadline reminders (saved jobs + active strong matches)
    reminder_days = set(_effective_reminder_days(pref, settings))
    reminder_candidates: dict[UUID, tuple[Job, Match | None]] = {}
    for srec in saved_jobs:
        if not _is_suppressed(srec.job):
            reminder_candidates[srec.job.id] = (srec.job, None)
    for match, job in matches:
        if _is_suppressed(job):
            continue
        if match.priority in STRONG_PRIORITIES:
            reminder_candidates.setdefault(job.id, (job, match))

    for job_id, (job, rem_match) in reminder_candidates.items():
        if not _is_high_confidence_deadline(job, settings):
            continue
        assert job.deadline is not None
        days_left = (job.deadline - local_today).days
        if days_left not in reminder_days or days_left <= 0:
            continue

        payload = _job_summary_payload(job, match=rem_match, days_left=days_left)
        if inapp_enabled:
            drafts.append(
                NotificationDraft(
                    user_id=user.id,
                    job_id=job_id,
                    kind="deadline_reminder",
                    channel="inapp",
                    dedupe_key=f"{user.id}:{job_id}:deadline_reminder:T-{days_left}:inapp",
                    payload_json=payload,
                    scheduled_for=now_utc,
                )
            )
            inapp_alerted_today.add(job_id)

        if email_enabled and remaining_total_emails > 0:
            drafts.append(
                NotificationDraft(
                    user_id=user.id,
                    job_id=job_id,
                    kind="deadline_reminder",
                    channel="email",
                    dedupe_key=f"{user.id}:{job_id}:deadline_reminder:T-{days_left}:email",
                    payload_json=payload,
                    scheduled_for=email_scheduled_for,
                )
            )
            remaining_total_emails -= 1
            already_emailed_job_ids.add(job_id)

    # 2. New strong matches (priority in apply_soon / good_fit, > baseline, unseen, non-sparse)
    post_verify_cutoff = now_utc - timedelta(hours=settings.notification_post_verify_lookback_hours)
    strong_matches: list[tuple[Match, Job]] = []
    for match, job in matches:
        if _is_suppressed(job):
            continue
        if job.origin == "user_capture" or job.visibility == "private":
            continue
        if is_sparse_job_listing(job, settings):
            continue
        if match.priority not in STRONG_PRIORITIES:
            continue
        if match.created_at <= effective_baseline or job.id in prior_matched_job_ids:
            continue
        strong_matches.append((match, job))

    # Reserve 1 email slot for today's digest if not created yet when total cap > 1
    digest_slot_reserve = (
        1 if (email_enabled and not digest_email_exists and max_total_emails > 1) else 0
    )
    allowed_strong_emails_now = min(
        remaining_strong_emails,
        max(0, remaining_total_emails - digest_slot_reserve),
    )

    for match, job in strong_matches:
        payload = _job_summary_payload(job, match=match)
        if inapp_enabled and remaining_strong_inapp > 0:
            drafts.append(
                NotificationDraft(
                    user_id=user.id,
                    job_id=job.id,
                    kind="new_strong_match",
                    channel="inapp",
                    dedupe_key=f"{user.id}:{job.id}:new_strong_match:inapp",
                    payload_json=payload,
                    scheduled_for=now_utc,
                )
            )
            remaining_strong_inapp -= 1
            inapp_alerted_today.add(job.id)

        if email_enabled and match.created_at >= post_verify_cutoff:
            if allowed_strong_emails_now > 0 and remaining_total_emails > 0:
                drafts.append(
                    NotificationDraft(
                        user_id=user.id,
                        job_id=job.id,
                        kind="new_strong_match",
                        channel="email",
                        dedupe_key=f"{user.id}:{job.id}:new_strong_match:email",
                        payload_json=payload,
                        scheduled_for=email_scheduled_for,
                    )
                )
                allowed_strong_emails_now -= 1
                remaining_total_emails -= 1
                already_emailed_job_ids.add(job.id)
            else:
                capped_strong_emails += 1

    # 3. Optional saved-for-N-days in-app nudge (off by default)
    if settings.notification_enable_saved_nudge and inapp_enabled:
        nudge_cutoff = now_utc - timedelta(days=settings.notification_saved_nudge_days)
        for srec in saved_jobs:
            if _is_suppressed(srec.job):
                continue
            if srec.saved_updated_at <= nudge_cutoff:
                drafts.append(
                    NotificationDraft(
                        user_id=user.id,
                        job_id=srec.job.id,
                        kind="saved_nudge",
                        channel="inapp",
                        dedupe_key=f"{user.id}:{srec.job.id}:saved_nudge:inapp",
                        payload_json=_job_summary_payload(srec.job),
                        scheduled_for=now_utc,
                    )
                )

    # 3b. Application follow-up reminders (default 7d in Applied, only while still in Applied)
    followup_records = await repo.load_due_followup_applications(user_id=user.id)
    for frec in followup_records:
        if frec.job.deadline is not None and frec.job.deadline < local_today:
            continue
        interval = frec.status_row.reminder_interval_days
        if interval is None or interval <= 0:
            continue
        if (now_utc - frec.applied_at) < timedelta(days=int(interval)):
            continue
        if frec.status_row.last_reminded_at is not None and (
            frec.status_row.last_reminded_at >= frec.applied_at
        ):
            continue
        days_since = max(1, (now_utc - frec.applied_at).days)
        event_tag = str(frec.applied_event_id or frec.applied_at.date().isoformat())
        payload = _job_summary_payload(frec.job)
        payload["days_since_applied"] = days_since
        payload["reminder_interval_days"] = int(interval)
        payload["applied_at"] = frec.applied_at.isoformat()
        emitted_any = False
        if inapp_enabled:
            drafts.append(
                NotificationDraft(
                    user_id=user.id,
                    job_id=frec.job.id,
                    kind="application_followup",
                    channel="inapp",
                    dedupe_key=f"{user.id}:{frec.job.id}:followup:{event_tag}:inapp",
                    payload_json=payload,
                    scheduled_for=now_utc,
                )
            )
            emitted_any = True
        if email_enabled and remaining_total_emails > 0:
            drafts.append(
                NotificationDraft(
                    user_id=user.id,
                    job_id=frec.job.id,
                    kind="application_followup",
                    channel="email",
                    dedupe_key=f"{user.id}:{frec.job.id}:followup:{event_tag}:email",
                    payload_json=payload,
                    scheduled_for=email_scheduled_for,
                )
            )
            remaining_total_emails -= 1
            emitted_any = True
        if emitted_any and not dry_run:
            frec.status_row.last_reminded_at = now_utc

    # 4. Daily digest (at/after digest_time_local, excluding individually emailed jobs today)
    digest_time_local = _effective_digest_time(pref, settings)
    local_time_now = local_now.time().replace(tzinfo=None)
    if local_time_now >= digest_time_local:
        recent_cutoff = max(effective_baseline, now_utc - timedelta(hours=24))
        upcoming_cutoff = local_today + timedelta(days=7)

        all_upcoming: list[tuple[int, Job, Match | None]] = []
        for srec in saved_jobs:
            if _is_suppressed(srec.job):
                continue
            if (
                _is_high_confidence_deadline(srec.job, settings)
                and srec.job.deadline is not None
                and local_today <= srec.job.deadline <= upcoming_cutoff
            ):
                days_left = (srec.job.deadline - local_today).days
                if days_left > 0:
                    all_upcoming.append((days_left, srec.job, None))

        seen_dl_jobs = {j.id for _, j, _ in all_upcoming}
        for match, job in matches:
            if job.id in seen_dl_jobs or _is_suppressed(job):
                continue
            if (
                match.priority in STRONG_PRIORITIES
                and _is_high_confidence_deadline(job, settings)
                and job.deadline is not None
                and local_today <= job.deadline <= upcoming_cutoff
            ):
                days_left = (job.deadline - local_today).days
                if days_left > 0:
                    all_upcoming.append((days_left, job, match))
                    seen_dl_jobs.add(job.id)
        all_upcoming.sort(key=lambda item: item[0])

        # Build email digest (excludes jobs individually emailed today; captures overflow)
        if email_enabled and remaining_total_emails > 0 and not digest_email_exists:
            last_email_digest = await repo.get_latest_digest_at(user_id=user.id, channel="email")
            email_since = (
                max(recent_cutoff, last_email_digest) if last_email_digest else recent_cutoff
            )
            digest_matches_email = [
                (m, j)
                for m, j in matches
                if not _is_suppressed(j)
                and not is_sparse_job_listing(j, settings)
                and m.priority in STRONG_PRIORITIES
                and m.created_at > email_since
                and j.id not in prior_matched_job_ids
                and j.id not in already_emailed_job_ids
            ]
            digest_deadlines_email = [
                (d, j, m) for d, j, m in all_upcoming if j.id not in already_emailed_job_ids
            ]
            if digest_matches_email or digest_deadlines_email:
                email_digest_payload: dict[str, Any] = {
                    "digest_date": local_today.isoformat(),
                    "new_matches_count": len(digest_matches_email),
                    "upcoming_deadlines_count": len(digest_deadlines_email),
                    "matches": [
                        _job_summary_payload(j, match=m)
                        for m, j in digest_matches_email[: settings.notification_digest_max_matches]
                    ],
                    "deadlines": [
                        _job_summary_payload(j, match=m, days_left=d)
                        for d, j, m in digest_deadlines_email[
                            : settings.notification_digest_max_deadlines
                        ]
                    ],
                }
                drafts.append(
                    NotificationDraft(
                        user_id=user.id,
                        job_id=None,
                        kind="daily_digest",
                        channel="email",
                        dedupe_key=f"{user.id}:daily_digest:{local_today.isoformat()}:email",
                        payload_json=email_digest_payload,
                        scheduled_for=email_scheduled_for,
                    )
                )

        # Build in-app digest (excludes jobs already alerted individually in-app today)
        if inapp_enabled:
            last_inapp_digest = await repo.get_latest_digest_at(user_id=user.id, channel="inapp")
            inapp_since = (
                max(recent_cutoff, last_inapp_digest) if last_inapp_digest else recent_cutoff
            )
            digest_matches_inapp = [
                (m, j)
                for m, j in matches
                if not _is_suppressed(j)
                and not is_sparse_job_listing(j, settings)
                and m.priority in STRONG_PRIORITIES
                and m.created_at > inapp_since
                and j.id not in prior_matched_job_ids
                and j.id not in inapp_alerted_today
            ]
            digest_deadlines_inapp = [
                (d, j, m) for d, j, m in all_upcoming if j.id not in inapp_alerted_today
            ]
            if digest_matches_inapp or digest_deadlines_inapp:
                inapp_digest_payload: dict[str, Any] = {
                    "digest_date": local_today.isoformat(),
                    "new_matches_count": len(digest_matches_inapp),
                    "upcoming_deadlines_count": len(digest_deadlines_inapp),
                    "matches": [
                        _job_summary_payload(j, match=m)
                        for m, j in digest_matches_inapp[: settings.notification_digest_max_matches]
                    ],
                    "deadlines": [
                        _job_summary_payload(j, match=m, days_left=d)
                        for d, j, m in digest_deadlines_inapp[
                            : settings.notification_digest_max_deadlines
                        ]
                    ],
                }
                drafts.append(
                    NotificationDraft(
                        user_id=user.id,
                        job_id=None,
                        kind="daily_digest",
                        channel="inapp",
                        dedupe_key=f"{user.id}:daily_digest:{local_today.isoformat()}:inapp",
                        payload_json=inapp_digest_payload,
                        scheduled_for=now_utc,
                    )
                )

    return drafts, baseline_initialized, capped_strong_emails


async def run_notification_rules(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    settings: Settings,
    user_id: UUID | None = None,
    now_utc: datetime | None = None,
    dry_run: bool = False,
) -> RulesEvaluationSummary:
    """Evaluate notification rules across active confirmed users idempotently."""
    eval_time = now_utc or datetime.now(UTC)
    summary = RulesEvaluationSummary(dry_run=dry_run)

    async with session_factory() as db:
        repo = NotificationRepository(db)
        contexts = await repo.list_active_notifiable_users(user_id=user_id)
        for ctx in contexts:
            summary.users_evaluated += 1
            if not ctx.user.email_verified:
                summary.skipped_unverified_users += 1
            drafts, baseline_init, capped = await evaluate_user_notifications(
                repo=repo,
                ctx=ctx,
                settings=settings,
                now_utc=eval_time,
                dry_run=dry_run,
            )
            if baseline_init:
                summary.baselines_initialized += 1
            summary.capped_strong_match_emails += capped

            if dry_run:
                for d in drafts:
                    summary.record_queued(d.kind, d.channel, 1)
            else:
                inserted = await repo.insert_notifications_idempotent(drafts)
                for kind, channel in inserted:
                    summary.record_queued(kind, channel, 1)

        if dry_run:
            await db.rollback()
        else:
            await db.commit()

    return summary
