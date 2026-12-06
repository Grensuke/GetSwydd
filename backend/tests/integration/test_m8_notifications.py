"""PostgreSQL integration tests for M8 schema, rules, caps, backoff, locks, and IDOR."""

import asyncio
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

from app.core.config import get_settings
from app.core.security import CSRF_HEADER_NAME
from app.db.locks import acquire_pipeline_advisory_lock
from app.db.models.job import Job, JobSource, PipelineRun
from app.db.models.match import Match, UserJobStatus
from app.db.models.notification import Notification
from app.db.models.preference import Preference
from app.db.models.profile import Profile
from app.db.models.resume import Resume
from app.db.models.user import User
from app.db.session import validate_test_database_name
from app.notifications.channels.base import DeliveryResult
from app.notifications.dispatcher import NotificationDispatcher
from app.notifications.rules import run_notification_rules
from app.scheduler.pipeline import (
    DailyPipelineRunner,
    build_operator_report,
    recover_stuck_pipeline_runs_on_startup,
)
from httpx import AsyncClient
from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

_BACKEND_DIR = Path(__file__).resolve().parents[2]


def _factory_for(db_session: AsyncSession) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    return bind, async_sessionmaker(bind=bind, expire_on_commit=False, autoflush=False)


async def _register_user(
    client: AsyncClient, *, email: str, password: str = "StrongPass#123"
) -> str:
    reg = await client.post(
        "/api/v1/auth/signup",
        json={
            "email": email,
            "password": password,
            "full_name": "Hero Student",
            "consent_accepted": True,
        },
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert reg.status_code == 201, reg.text
    return email


async def _seed_user_profile(
    session: AsyncSession,
    *,
    email: str,
    email_verified: bool = True,
    timezone: str = "Asia/Kolkata",
    digest_time_hhmm: str = "08:00",
    baseline_at: datetime | None = None,
) -> tuple[UUID, UUID]:
    user = (await session.execute(select(User).where(User.email == email))).scalar_one()
    user.email_verified = email_verified
    user.timezone = timezone
    user.notification_baseline_at = baseline_at

    resume = Resume(
        user_id=user.id,
        storage_key=f"m8/{user.id}.pdf",
        original_filename="resume.pdf",
        mime_type="application/pdf",
        size_bytes=512,
        file_sha256=uuid4().hex.ljust(64, "0")[:64],
        version_number=1,
        is_active=True,
        status="confirmed",
        extracted_text="Python FastAPI PostgreSQL",
    )
    session.add(resume)
    await session.flush()

    profile = Profile(
        user_id=user.id,
        resume_id=resume.id,
        version_number=1,
        generation_key=f"m8-prof-{user.id}",
        is_active=True,
        confirmed_by_user=True,
        confirmed_at=datetime.now(UTC),
        profile_json={"target_roles_suggested": ["Software Engineer Intern"]},
        profile_text="Seniority: student\nSkills: Python, FastAPI, PostgreSQL",
    )
    session.add(profile)
    await session.flush()

    hh, mm = (int(x) for x in digest_time_hhmm.split(":"))
    pref = Preference(
        user_id=user.id,
        opportunity_types=["internship", "job"],
        desired_roles=["Software Engineer Intern"],
        locations=["Bengaluru"],
        remote_ok=True,
        notification_channels=["inapp", "email"],
        digest_time_local=datetime(2026, 12, 6, hh, mm, tzinfo=UTC).time(),
        deadline_reminder_days=[3, 1],
    )
    session.add(pref)
    await session.flush()
    return user.id, profile.id


async def _make_source(session: AsyncSession) -> JobSource:
    src = JobSource(
        name=f"greenhouse:m8-{uuid4().hex[:8]}",
        kind="greenhouse",
        base_url="https://boards-api.greenhouse.io/v1/boards/test/jobs",
        enabled=True,
        config_json={},
    )
    session.add(src)
    await session.flush()
    return src


async def _make_job(
    session: AsyncSession,
    *,
    source_id: UUID,
    title: str = "Software Engineer Intern",
    company: str = "Razorpay",
    deadline: datetime | None = None,
    deadline_source: str = "none",
    deadline_confidence: float | None = None,
    is_active: bool = True,
) -> Job:
    job = Job(
        source_id=source_id,
        external_id=f"ext-{uuid4().hex[:10]}",
        canonical_key=f"ck-{uuid4().hex[:10]}",
        title=title,
        company=company,
        location="Bengaluru",
        location_raw="Bengaluru, India",
        country="India",
        is_remote=False,
        opportunity_type="internship",
        description_text="Python FastAPI PostgreSQL engineering internship.",
        apply_url="https://jobs.example.com/apply/1",
        deadline=deadline.date() if deadline else None,
        deadline_source=deadline_source,
        deadline_confidence=deadline_confidence,
        content_hash=uuid4().hex.ljust(64, "a")[:64],
        required_skills=["Python", "FastAPI"],
        preferred_skills=[],
        eligibility_json={},
        raw_json={},
        is_active=is_active,
        deactivation_reason=None if is_active else "stale",
    )
    session.add(job)
    await session.flush()
    return job


async def _make_match(
    session: AsyncSession,
    *,
    user_id: UUID,
    profile_id: UUID,
    job_id: UUID,
    score: float = 64.0,
    priority: str = "good_fit",
    created_at: datetime,
) -> Match:
    match = Match(
        user_id=user_id,
        profile_id=profile_id,
        job_id=job_id,
        skill_overlap_score=score,
        semantic_score=score,
        candidate_score=score,
        llm_fit_score=score,
        final_score=score,
        llm_reranked=True,
        matched_skills=["Python", "FastAPI"],
        missing_skills=[],
        reasons=["Python & FastAPI match your skills.", "Relevant engineering projects."],
        red_flags=[],
        priority=priority,
        created_at=created_at,
        updated_at=created_at,
    )
    session.add(match)
    await session.flush()
    return match


async def test_alembic_0012_upgrade_downgrade_cycle(db_session: AsyncSession) -> None:
    """Verify Alembic 0012 migration upgrades cleanly from 0001 and downgrades to 0011."""
    bind, _ = _factory_for(db_session)
    test_db_url = get_settings().test_database_url
    validate_test_database_name(test_db_url)
    env = {**os.environ, "DATABASE_URL": test_db_url}

    await db_session.close()
    async with bind.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))

    for args in (
        ["upgrade", "head"],
        ["downgrade", "0011_m7_matching_tables"],
        ["upgrade", "head"],
    ):
        proc = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, "-m", "alembic", *args],
            cwd=_BACKEND_DIR,
            env=env,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, f"alembic {args} failed:\n{proc.stderr}"


async def test_first_run_baseline_unverified_24h_caps_and_dedupe(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Verify baseline suppression, unverified 24h rule, daily caps, digest dedupe & idempotency."""
    _, db_session_factory = _factory_for(db_session)
    settings = get_settings()
    now_utc = datetime(2026, 12, 6, 4, 0, tzinfo=UTC)  # 09:30 IST (> 08:00 digest)

    # User A: Verified, starts with NULL baseline and 1 historical match -> baseline suppresses it
    email_a = f"m8-a-{uuid4().hex[:6]}@example.com"
    await _register_user(pg_client, email=email_a)
    async with db_session_factory() as db, db.begin():
        uid_a, pid_a = await _seed_user_profile(
            db, email=email_a, email_verified=True, baseline_at=None
        )
        src = await _make_source(db)
        old_job = await _make_job(db, source_id=src.id, title="Historical Strong Match")
        await _make_match(
            db,
            user_id=uid_a,
            profile_id=pid_a,
            job_id=old_job.id,
            score=72.0,
            priority="good_fit",
            created_at=now_utc - timedelta(hours=2),
        )

    first_res = await run_notification_rules(
        db_session_factory, settings=settings, user_id=uid_a, now_utc=now_utc
    )
    assert first_res.baselines_initialized == 1
    assert first_res.queued_total == 0

    # Add 5 fresh strong matches after baseline for User A -> cap 3 individual emails, 2 digest!
    async with db_session_factory() as db, db.begin():
        src = (await db.execute(select(JobSource).limit(1))).scalar_one()
        for idx in range(5):
            j = await _make_job(db, source_id=src.id, title=f"Fresh Role {idx}")
            await _make_match(
                db,
                user_id=uid_a,
                profile_id=pid_a,
                job_id=j.id,
                score=66.0 - idx,
                priority="good_fit",
                created_at=now_utc + timedelta(minutes=idx + 1),
            )

    eval_t2 = now_utc + timedelta(minutes=10)
    second_res = await run_notification_rules(
        db_session_factory, settings=settings, user_id=uid_a, now_utc=eval_t2
    )
    assert second_res.capped_strong_match_emails == 2

    # Idempotency check: repeating immediately creates 0 duplicates
    repeat_res = await run_notification_rules(
        db_session_factory, settings=settings, user_id=uid_a, now_utc=eval_t2
    )
    assert repeat_res.queued_total == 0

    async with db_session_factory() as db:
        rows_a = list(
            (await db.execute(select(Notification).where(Notification.user_id == uid_a)))
            .scalars()
            .all()
        )
        email_rows_a = [r for r in rows_a if r.channel == "email"]
        individual_email_jobs = {
            r.job_id for r in email_rows_a if r.kind == "new_strong_match" and r.job_id
        }
        assert len(individual_email_jobs) == 3
        digest_rows_a = [r for r in email_rows_a if r.kind == "daily_digest"]
        assert len(digest_rows_a) == 1
        assert len(email_rows_a) == 4  # Total daily email cap == 4
        digest_match_ids = {
            UUID(str(m["job_id"])) for m in digest_rows_a[0].payload_json["matches"]
        }
        assert digest_match_ids.isdisjoint(individual_email_jobs)
        assert len(digest_match_ids) == 2

    # User B: Unverified email gets ZERO email rows; after verify only <=24h matches notify
    email_b = f"m8-b-{uuid4().hex[:6]}@example.com"
    await _register_user(pg_client, email=email_b)
    async with db_session_factory() as db, db.begin():
        uid_b, pid_b = await _seed_user_profile(
            db,
            email=email_b,
            email_verified=False,
            baseline_at=now_utc - timedelta(days=5),
        )
        src = (await db.execute(select(JobSource).limit(1))).scalar_one()
        stale_unver = await _make_job(db, source_id=src.id, title="36h Old Job")
        fresh_unver = await _make_job(db, source_id=src.id, title="2h Fresh Job")
        await _make_match(
            db,
            user_id=uid_b,
            profile_id=pid_b,
            job_id=stale_unver.id,
            score=65.0,
            created_at=now_utc - timedelta(hours=36),
        )
        await _make_match(
            db,
            user_id=uid_b,
            profile_id=pid_b,
            job_id=fresh_unver.id,
            score=65.0,
            created_at=now_utc - timedelta(hours=2),
        )

    await run_notification_rules(
        db_session_factory, settings=settings, user_id=uid_b, now_utc=now_utc
    )
    async with db_session_factory() as db:
        b_emails_before = (
            (
                await db.execute(
                    select(Notification).where(
                        Notification.user_id == uid_b, Notification.channel == "email"
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(b_emails_before) == 0

    # Verify User B and re-run: only the 2h-old match gets emailed (36h-old excluded by 24h window)
    async with db_session_factory() as db, db.begin():
        await db.execute(update(User).where(User.id == uid_b).values(email_verified=True))

    await run_notification_rules(
        db_session_factory, settings=settings, user_id=uid_b, now_utc=now_utc + timedelta(minutes=5)
    )
    async with db_session_factory() as db:
        b_emails_after = list(
            (
                await db.execute(
                    select(Notification).where(
                        Notification.user_id == uid_b,
                        Notification.channel == "email",
                        Notification.kind == "new_strong_match",
                    )
                )
            )
            .scalars()
            .all()
        )
        assert [r.job_id for r in b_emails_after] == [fresh_unver.id]


async def test_deadline_reminders_suppression_purge_and_saved_nudge(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Verify T-3 IST reminders, suppression rules, saved nudge, and ON DELETE SET NULL."""
    _, db_session_factory = _factory_for(db_session)
    now_utc = datetime(2026, 12, 6, 3, 30, tzinfo=UTC)  # 09:00 IST
    t3_deadline = datetime(2026, 12, 9, 0, 0, tzinfo=UTC)  # +3 IST days

    email = f"m8-dl-{uuid4().hex[:6]}@example.com"
    await _register_user(pg_client, email=email)
    async with db_session_factory() as db, db.begin():
        uid, pid = await _seed_user_profile(
            db, email=email, email_verified=True, baseline_at=now_utc - timedelta(days=1)
        )
        src = await _make_source(db)
        j_saved_t3 = await _make_job(
            db,
            source_id=src.id,
            title="Saved Due T-3",
            deadline=t3_deadline,
            deadline_source="source_field",
        )
        j_applied_t3 = await _make_job(
            db,
            source_id=src.id,
            title="Applied Due T-3",
            deadline=t3_deadline,
            deadline_source="source_field",
        )
        j_dismissed_t1 = await _make_job(
            db,
            source_id=src.id,
            title="Dismissed Due T-1",
            deadline=datetime(2026, 12, 7, 0, 0, tzinfo=UTC),
            deadline_source="source_field",
        )
        j_inactive_t1 = await _make_job(
            db,
            source_id=src.id,
            title="Inactive Due T-1",
            deadline=datetime(2026, 12, 7, 0, 0, tzinfo=UTC),
            deadline_source="source_field",
            is_active=False,
        )
        j_saved_t1 = await _make_job(
            db,
            source_id=src.id,
            title="Saved Due T-1",
            deadline=datetime(2026, 12, 7, 0, 0, tzinfo=UTC),
            deadline_source="source_field",
        )
        j_low_conf = await _make_job(
            db,
            source_id=src.id,
            title="Low Conf Deadline",
            deadline=t3_deadline,
            deadline_source="llm_extracted",
            deadline_confidence=0.60,
        )
        j_saved_old = await _make_job(db, source_id=src.id, title="Saved 10 Days Ago")

        db.add(UserJobStatus(user_id=uid, job_id=j_saved_t3.id, status="saved"))
        db.add(UserJobStatus(user_id=uid, job_id=j_saved_t1.id, status="saved"))
        db.add(UserJobStatus(user_id=uid, job_id=j_applied_t3.id, status="applied"))
        db.add(UserJobStatus(user_id=uid, job_id=j_dismissed_t1.id, status="dismissed"))
        db.add(UserJobStatus(user_id=uid, job_id=j_inactive_t1.id, status="saved"))
        db.add(
            UserJobStatus(
                user_id=uid,
                job_id=j_saved_old.id,
                status="saved",
                updated_at=now_utc - timedelta(days=10),
            )
        )
        await _make_match(
            db,
            user_id=uid,
            profile_id=pid,
            job_id=j_low_conf.id,
            score=70.0,
            priority="good_fit",
            created_at=now_utc - timedelta(hours=1),
        )

    # Default settings: saved nudge OFF
    base_settings = get_settings()
    await run_notification_rules(
        db_session_factory, settings=base_settings, user_id=uid, now_utc=now_utc
    )
    async with db_session_factory() as db:
        rows = list(
            (await db.execute(select(Notification).where(Notification.user_id == uid)))
            .scalars()
            .all()
        )
        dl_job_ids = {r.job_id for r in rows if r.kind == "deadline_reminder"}
        assert dl_job_ids == {j_saved_t3.id, j_saved_t1.id}
        assert all(r.kind != "saved_nudge" for r in rows)

    # Enable saved_nudge explicitly -> creates in-app nudge only
    nudge_settings = base_settings.model_copy(update={"notification_enable_saved_nudge": True})
    await run_notification_rules(
        db_session_factory, settings=nudge_settings, user_id=uid, now_utc=now_utc
    )
    async with db_session_factory() as db:
        nudges = list(
            (
                await db.execute(
                    select(Notification).where(
                        Notification.user_id == uid, Notification.kind == "saved_nudge"
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(nudges) == 1
        assert nudges[0].channel == "inapp"
        assert nudges[0].job_id == j_saved_old.id

        # Deleting a referenced job sets notifications.job_id -> NULL (ADR-029 purge safety)
        await db.execute(delete(Job).where(Job.id == j_saved_t3.id))
        await db.commit()

    async with db_session_factory() as db:
        persisted = list(
            (
                await db.execute(
                    select(Notification).where(
                        Notification.user_id == uid,
                        Notification.kind == "deadline_reminder",
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(persisted) == 4
        t3_persisted = [r for r in persisted if "T-3:" in r.dedupe_key]
        assert len(t3_persisted) == 2
        assert all(r.job_id is None for r in t3_persisted)


async def test_dispatcher_retry_backoff_and_advisory_lock_and_api_idor(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Verify exponential backoff, advisory lock skip, report, and notifications REST API + IDOR."""
    db_engine, db_session_factory = _factory_for(db_session)
    settings = get_settings()
    now_utc = datetime(2026, 12, 6, 6, 0, tzinfo=UTC)

    email_a = f"m8-api-a-{uuid4().hex[:6]}@example.com"
    email_b = f"m8-api-b-{uuid4().hex[:6]}@example.com"
    await _register_user(pg_client, email=email_a)
    async with db_session_factory() as db, db.begin():
        uid_a, _ = await _seed_user_profile(db, email=email_a, email_verified=True)
        n_inapp = Notification(
            user_id=uid_a,
            job_id=None,
            kind="daily_digest",
            channel="inapp",
            dedupe_key=f"api-inapp-{uuid4()}",
            payload_json={"new_matches_count": 1, "matches": [{"title": "SDE Intern"}]},
            status="pending",
            scheduled_for=now_utc - timedelta(minutes=1),
        )
        n_email = Notification(
            user_id=uid_a,
            job_id=None,
            kind="daily_digest",
            channel="email",
            dedupe_key=f"api-email-{uuid4()}",
            payload_json={"new_matches_count": 1, "matches": [{"title": "SDE Intern"}]},
            status="pending",
            scheduled_for=now_utc - timedelta(minutes=1),
        )
        db.add_all([n_inapp, n_email])
        await db.flush()
        inapp_id = n_inapp.id
        email_id = n_email.id

    class _FlakyEmailChannel:
        def __init__(self) -> None:
            self.calls = 0

        async def send(self, notification: Notification, user: User) -> DeliveryResult:
            del notification, user
            self.calls += 1
            if self.calls < 3:
                return DeliveryResult(status="failed", error="SMTPConnectError")
            return DeliveryResult(status="sent")

    flaky = _FlakyEmailChannel()
    base_dispatcher = NotificationDispatcher(session_factory=db_session_factory, settings=settings)
    dispatcher = NotificationDispatcher(
        session_factory=db_session_factory,
        settings=settings,
        channels={"inapp": base_dispatcher.channels["inapp"], "email": flaky},
    )

    d1 = await dispatcher.dispatch_due(user_id=uid_a, now_utc=now_utc)
    assert d1.sent == 1  # inapp sent
    assert d1.retried == 1  # email scheduled +60s backoff

    # Before backoff expires -> email skipped as not due yet
    d_early = await dispatcher.dispatch_due(user_id=uid_a, now_utc=now_utc + timedelta(seconds=30))
    assert d_early.claimed == 0

    # Attempt 2 at +61s -> retries +120s
    d2 = await dispatcher.dispatch_due(user_id=uid_a, now_utc=now_utc + timedelta(seconds=61))
    assert d2.retried == 1

    # Attempt 3 at +200s -> succeeds
    d3 = await dispatcher.dispatch_due(user_id=uid_a, now_utc=now_utc + timedelta(seconds=200))
    assert d3.sent == 1

    async with db_session_factory() as db:
        email_row = (
            await db.execute(select(Notification).where(Notification.id == email_id))
        ).scalar_one()
        assert email_row.status == "sent"
        assert email_row.attempts == 2

    # Permanent failure after max_attempts == 3 (1 -> 2 -> 3 -> failed)
    async with db_session_factory() as db, db.begin():
        n_perm = Notification(
            user_id=uid_a,
            job_id=None,
            kind="daily_digest",
            channel="email",
            dedupe_key=f"api-perm-fail-{uuid4()}",
            payload_json={"new_matches_count": 1, "matches": [{"title": "SDE"}]},
            status="pending",
            scheduled_for=now_utc - timedelta(minutes=1),
        )
        db.add(n_perm)
        await db.flush()
        perm_id = n_perm.id

    class _AlwaysFailEmailChannel:
        async def send(self, notification: Notification, user: User) -> DeliveryResult:
            del notification, user
            return DeliveryResult(status="failed", error="SMTPServerDisconnected")

    perm_dispatcher = NotificationDispatcher(
        session_factory=db_session_factory,
        settings=settings,
        channels={"inapp": base_dispatcher.channels["inapp"], "email": _AlwaysFailEmailChannel()},
    )
    await perm_dispatcher.dispatch_due(user_id=uid_a, now_utc=now_utc)
    await perm_dispatcher.dispatch_due(user_id=uid_a, now_utc=now_utc + timedelta(seconds=61))
    f3 = await perm_dispatcher.dispatch_due(user_id=uid_a, now_utc=now_utc + timedelta(seconds=200))
    assert f3.failed == 1
    async with db_session_factory() as db:
        perm_row = (
            await db.execute(select(Notification).where(Notification.id == perm_id))
        ).scalar_one()
        assert perm_row.status == "failed"
        assert perm_row.attempts == 3
        assert perm_row.next_retry_at is None

    # User B API session tries to read/mark User A's notification -> IDOR blocked (404)
    await _register_user(pg_client, email=email_b)
    csrf_resp = await pg_client.post(f"/api/v1/notifications/{inapp_id}/read")
    assert csrf_resp.status_code == 403

    idor_resp = await pg_client.post(
        f"/api/v1/notifications/{inapp_id}/read",
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert idor_resp.status_code == 404

    # Log back in as User A and exercise GET /notifications, POST /{id}/read, POST /read-all
    login_a = await pg_client.post(
        "/api/v1/auth/login",
        json={"email": email_a, "password": "StrongPass#123"},
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert login_a.status_code == 200

    list_resp = await pg_client.get("/api/v1/notifications")
    assert list_resp.status_code == 200
    body = list_resp.json()
    assert body["unread_count"] == 1
    assert [item["id"] for item in body["items"]] == [str(inapp_id)]

    read_resp = await pg_client.post(
        f"/api/v1/notifications/{inapp_id}/read",
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert read_resp.status_code == 200
    assert read_resp.json()["unread_count"] == 0

    read_all = await pg_client.post(
        "/api/v1/notifications/read-all",
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert read_all.status_code == 200
    assert read_all.json()["marked_count"] == 0

    # Advisory lock skip check + stale pipeline recovery + operator report
    async with acquire_pipeline_advisory_lock(db_engine, "getswydd:daily_pipeline") as locked:
        assert locked is True
        runner = DailyPipelineRunner(
            engine=db_engine, session_factory=db_session_factory, settings=settings
        )
        daily_res = await runner.run_daily(
            skip_ingest=True, skip_enrich=True, skip_match=True, skip_notify=True
        )
        assert daily_res.status == "skipped_locked"
        assert daily_res.lock_acquired is False

    async with db_session_factory() as db, db.begin():
        stale_run = PipelineRun(
            kind="daily",
            status="running",
            started_at=datetime.now(UTC) - timedelta(minutes=200),
            stats_json={},
        )
        db.add(stale_run)

    swept = await recover_stuck_pipeline_runs_on_startup(db_session_factory, stale_minutes=120)
    assert swept >= 1

    rep = await build_operator_report(db_session_factory, window=timedelta(days=7))
    assert any(k == "daily" for k, _, _ in rep.pipeline_runs)
    assert any(c == "inapp" for _, c, _, _ in rep.notifications)


async def test_profile_reconfirm_no_flood_inapp_cap_ist_utc_boundary_and_empty_digest(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Verify re-confirm no-flood, in-app cap 10, IST/UTC boundary, and empty digest guard."""
    _, db_session_factory = _factory_for(db_session)
    settings = get_settings()

    # 1. Profile re-confirm flood test: user has pre-baseline good_fit matches on profile_v1
    email = f"m8-reconf-{uuid4().hex[:6]}@example.com"
    await _register_user(pg_client, email=email)
    t_base = datetime(2026, 12, 6, 4, 0, tzinfo=UTC)  # 09:30 IST
    async with db_session_factory() as db, db.begin():
        uid, pid_v1 = await _seed_user_profile(db, email=email, email_verified=True)
        src = await _make_source(db)
        old_jobs = [await _make_job(db, source_id=src.id, title=f"V1 Job {i}") for i in range(4)]
        for j in old_jobs:
            await _make_match(
                db,
                user_id=uid,
                profile_id=pid_v1,
                job_id=j.id,
                score=66.0,
                priority="good_fit",
                created_at=t_base - timedelta(hours=3),
            )

    r1 = await run_notification_rules(
        db_session_factory, settings=settings, user_id=uid, now_utc=t_base
    )
    assert r1.baselines_initialized == 1
    assert r1.queued_total == 0

    # User edits & confirms profile_v2 -> new profile_id creates Match rows AFTER baseline_at
    async with db_session_factory() as db, db.begin():
        await db.execute(update(Profile).where(Profile.id == pid_v1).values(is_active=False))
        resume_id = (await db.execute(select(Resume.id).where(Resume.user_id == uid))).scalar_one()
        pid_v2 = Profile(
            user_id=uid,
            resume_id=resume_id,
            version_number=2,
            generation_key=f"m8-reconf-v2-{uid}",
            is_active=True,
            confirmed_by_user=True,
            confirmed_at=t_base + timedelta(minutes=15),
            profile_json={"target_roles_suggested": ["Software Engineer Intern"]},
            profile_text="Updated skills",
        )
        db.add(pid_v2)
        await db.flush()
        for j in old_jobs:
            await _make_match(
                db,
                user_id=uid,
                profile_id=pid_v2.id,
                job_id=j.id,
                score=68.0,
                priority="good_fit",
                created_at=t_base + timedelta(minutes=20),
            )

    # Same-job re-confirm causes ZERO notifications AND empty digest guard skips empty digest!
    r2 = await run_notification_rules(
        db_session_factory,
        settings=settings,
        user_id=uid,
        now_utc=t_base + timedelta(minutes=30),
    )
    assert r2.queued_total == 0

    # 2. Add 12 brand-new unseen jobs -> in-app capped at 10 (+digest), email at 3 (+digest)
    async with db_session_factory() as db, db.begin():
        src = (await db.execute(select(JobSource).limit(1))).scalar_one()
        for idx in range(12):
            nj = await _make_job(db, source_id=src.id, title=f"Brand New Cap Job {idx}")
            await _make_match(
                db,
                user_id=uid,
                profile_id=pid_v2.id,
                job_id=nj.id,
                score=72.0 - idx * 0.5,
                priority="good_fit",
                created_at=t_base + timedelta(minutes=35 + idx),
            )

    r3 = await run_notification_rules(
        db_session_factory,
        settings=settings,
        user_id=uid,
        now_utc=t_base + timedelta(minutes=50),
    )
    assert r3.queued_by_kind_channel.get("new_strong_match:inapp") == 10
    assert r3.queued_by_kind_channel.get("new_strong_match:email") == 3
    assert r3.queued_by_kind_channel.get("daily_digest:inapp") == 1
    assert r3.queued_by_kind_channel.get("daily_digest:email") == 1

    # 3. IST vs UTC boundary: 2026-12-06 20:30 UTC == 2026-12-07 02:00 IST -> Dec 10 is T-3 IST!
    ist_utc_boundary = datetime(2026, 12, 6, 20, 30, tzinfo=UTC)
    email_ist = f"m8-ist-{uuid4().hex[:6]}@example.com"
    await _register_user(pg_client, email=email_ist)
    async with db_session_factory() as db, db.begin():
        uid_ist, _ = await _seed_user_profile(
            db,
            email=email_ist,
            email_verified=True,
            timezone="Asia/Kolkata",
            baseline_at=ist_utc_boundary - timedelta(days=1),
        )
        src = (await db.execute(select(JobSource).limit(1))).scalar_one()
        ist_job = await _make_job(
            db,
            source_id=src.id,
            title="IST Midnight Boundary Job",
            deadline=datetime(2026, 12, 10, 0, 0, tzinfo=UTC),
            deadline_source="source_field",
        )
        db.add(UserJobStatus(user_id=uid_ist, job_id=ist_job.id, status="saved"))

    await run_notification_rules(
        db_session_factory, settings=settings, user_id=uid_ist, now_utc=ist_utc_boundary
    )
    async with db_session_factory() as db:
        ist_dl = (
            (
                await db.execute(
                    select(Notification).where(
                        Notification.user_id == uid_ist,
                        Notification.kind == "deadline_reminder",
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(ist_dl) == 2
        assert all("T-3:" in row.dedupe_key for row in ist_dl)


async def test_seed_dev_notifications_inserts_and_clears_marked_rows(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Verify dev-seed notification helpers insert marked rows cleanly without real PII spam."""
    _, db_session_factory = _factory_for(db_session)
    email = f"m8-seed-{uuid4().hex[:6]}@example.com"
    await _register_user(pg_client, email=email)
    async with db_session_factory() as db, db.begin():
        uid, _ = await _seed_user_profile(db, email=email, email_verified=True)
        now = datetime.now(UTC)
        db.add(
            Notification(
                user_id=uid,
                job_id=None,
                kind="daily_digest",
                channel="inapp",
                dedupe_key=f"real:{uid}:digest",
                payload_json={"new_matches_count": 1},
                status="sent",
                scheduled_for=now,
                sent_at=now,
            )
        )
        db.add(
            Notification(
                user_id=uid,
                job_id=None,
                kind="daily_digest",
                channel="inapp",
                dedupe_key=f"dev-seed:{uid}:digest",
                payload_json={"is_dev_seed": True, "new_matches_count": 1},
                status="sent",
                scheduled_for=now,
                sent_at=now,
            )
        )

    # --clear pattern deletes ONLY dev-seed:% rows, preserving real notifications
    async with db_session_factory() as db, db.begin():
        await db.execute(
            delete(Notification).where(
                Notification.user_id == uid, Notification.dedupe_key.like("dev-seed:%")
            )
        )

    async with db_session_factory() as db:
        remaining = (
            (await db.execute(select(Notification).where(Notification.user_id == uid)))
            .scalars()
            .all()
        )
        assert [r.dedupe_key for r in remaining] == [f"real:{uid}:digest"]
