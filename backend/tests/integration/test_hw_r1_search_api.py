"""Postgres integration tests for HW-R1 NL search, saved_searches, rate limits, IDOR & alerts."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime, time, timedelta
from pathlib import Path

import pytest
from app.core.config import get_settings
from app.core.security import hash_password
from app.db.models.job import Job, JobSource
from app.db.models.notification import Notification
from app.db.models.preference import Preference
from app.db.models.profile import Profile, ProfileSkill
from app.db.models.resume import Resume
from app.db.models.search import SavedSearch
from app.db.models.user import User
from app.db.session import validate_test_database_name
from app.notifications.dispatcher import NotificationDispatcher
from app.search.alerts import run_saved_search_alerts
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[2]
CSRF_HEADER = {"X-Requested-With": "GetSwydd"}


def _run_alembic_sync(env: dict[str, str], *args: str) -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"{args} failed:\n{proc.stdout}\n{proc.stderr}"


async def _seed_student_with_profile(
    sf: async_sessionmaker[AsyncSession],
    *,
    email: str,
    name: str,
    skills: list[str],
    pref_cities: list[str],
    email_verified: bool = True,
    quiet_start: time | None = None,
    quiet_end: time | None = None,
) -> User:
    now = datetime.now(UTC)
    async with sf() as db, db.begin():
        user = User(
            id=uuid.uuid4(),
            email=email,
            password_hash=hash_password("SearchPass!2026"),
            full_name=name,
            timezone="Asia/Kolkata",
            email_verified=email_verified,
            is_active=True,
            consent_version="2026-12-15-v3",
            consent_at=now - timedelta(days=1),
            notification_baseline_at=now - timedelta(days=1),
        )
        db.add(user)
        await db.flush()

        res_id = uuid.uuid4()
        db.add(
            Resume(
                id=res_id,
                user_id=user.id,
                original_filename="resume.pdf",
                mime_type="application/pdf",
                size_bytes=1200,
                file_sha256=uuid.uuid4().hex + uuid.uuid4().hex,
                storage_key=f"test/{res_id}.pdf",
                status="confirmed",
                is_active=True,
            )
        )
        await db.flush()

        emb = [0.0] * 384
        emb[0] = 0.8
        emb[1] = 0.6
        prof_id = uuid.uuid4()
        db.add(
            Profile(
                id=prof_id,
                user_id=user.id,
                resume_id=res_id,
                version_number=1,
                generation_key=f"r1-{uuid.uuid4().hex[:12]}",
                is_active=True,
                confirmed_by_user=True,
                confirmed_at=now,
                profile_json={
                    "target_roles_suggested": ["Backend Engineer"],
                    "graduation_year": 2027,
                },
                profile_text=" ".join(skills),
                embedding=emb,
                embedding_model="BAAI/bge-small-en-v1.5",
                embedding_dim=384,
            )
        )
        await db.flush()
        for sk in skills:
            db.add(
                ProfileSkill(
                    id=uuid.uuid4(),
                    profile_id=prof_id,
                    raw_name=sk,
                    normalized_name=sk,
                    category="language",
                    evidence=f"Built projects with {sk}.",
                    confidence=0.95,
                    source="explicit",
                )
            )

        db.add(
            Preference(
                id=uuid.uuid4(),
                user_id=user.id,
                opportunity_types=["internship"],
                desired_roles=["Backend Engineer"],
                locations=pref_cities,
                remote_ok=False,
                min_stipend_inr=40000,
                min_salary_inr=900000,
                graduation_year=2027,
                notification_channels=["inapp", "email"],
                quiet_hours_start=quiet_start,
                quiet_hours_end=quiet_end,
            )
        )
        return user


async def _login(client: AsyncClient, email: str) -> None:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "SearchPass!2026"},
        headers=CSRF_HEADER,
    )
    assert resp.status_code == 200, resp.text


@pytest.mark.asyncio
async def test_alembic_0021_upgrade_downgrade_cycle(db_session: AsyncSession) -> None:
    """Migration 0021 upgrades cleanly from 0020 and downgrades back cleanly."""
    settings = get_settings()
    test_db_url = settings.test_database_url
    validate_test_database_name(test_db_url)
    env = {**os.environ, "DATABASE_URL": test_db_url}

    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    await db_session.close()

    async with bind.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))

    try:
        _run_alembic_sync(env, "upgrade", "0020_p2_m7_extension_pairing")
        _run_alembic_sync(env, "upgrade", "0021_hw_r1_saved_searches")
        async with bind.connect() as conn:
            cols = (
                (
                    await conn.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_name = 'saved_searches'"
                        )
                    )
                )
                .scalars()
                .all()
            )
            expected_cols = {
                "id",
                "user_id",
                "name",
                "query_text",
                "filters_json",
                "is_active",
                "last_run_at",
            }
            assert expected_cols <= set(cols)

        _run_alembic_sync(env, "downgrade", "0020_p2_m7_extension_pairing")
        async with bind.connect() as conn:
            rev = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
            assert rev == "0020_p2_m7_extension_pairing"
    finally:
        await bind.dispose()
        _run_alembic_sync(env, "upgrade", "head")


@pytest.mark.asyncio
async def test_nl_search_parse_execute_preference_override_and_scoping(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Parse NL query, override saved prefs, isolate private jobs, and rank by resume fit."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    sf = async_sessionmaker(bind=bind, expire_on_commit=False)

    await _seed_student_with_profile(
        sf,
        email="r1.search.a@example.edu",
        name="Search A",
        skills=["Python", "FastAPI", "PostgreSQL"],
        pref_cities=["Mumbai"],
    )
    user_b = await _seed_student_with_profile(
        sf,
        email="r1.search.b@example.edu",
        name="Search B",
        skills=["Java"],
        pref_cities=["Chennai"],
    )

    now = datetime.now(UTC)
    async with sf() as db, db.begin():
        src = JobSource(
            id=uuid.uuid4(),
            name="R1 Test Greenhouse",
            kind="greenhouse",
            base_url="https://boards.greenhouse.io/r1test",
            enabled=True,
        )
        priv_src = JobSource(
            id=uuid.uuid4(),
            name="R1 User Capture",
            kind="user_capture",
            base_url="capture://local",
            enabled=True,
        )
        db.add_all([src, priv_src])
        await db.flush()

        # Strong match shared Python internship in Bengaluru (differs from Mumbai/40k prefs)
        job_best = Job(
            id=uuid.uuid4(),
            source_id=src.id,
            external_id="r1-best",
            canonical_key="r1-best",
            content_hash=uuid.uuid4().hex,
            title="Python Backend Intern",
            company="FinStack India",
            location="Bengaluru",
            location_raw="Bangalore, India",
            country="India",
            is_remote=True,
            opportunity_type="internship",
            description_text="Build Python and FastAPI microservices backed by PostgreSQL.",
            apply_url="https://boards.greenhouse.io/r1test/jobs/1",
            source_attribution="Greenhouse",
            origin="official_api",
            visibility="shared",
            stipend_min=20000,
            stipend_max=25000,
            compensation_period="monthly",
            required_skills=["Python", "FastAPI", "PostgreSQL"],
            preferred_skills=[],
            embedding=[0.8] + [0.6] + [0.0] * 382,
            embedding_dim=384,
            first_seen_at=now - timedelta(hours=2),
            last_seen_at=now,
            is_active=True,
        )
        # Weaker match shared Python internship in Bengaluru (lower overlap + lower cosine)
        job_mid = Job(
            id=uuid.uuid4(),
            source_id=src.id,
            external_id="r1-mid",
            canonical_key="r1-mid",
            content_hash=uuid.uuid4().hex,
            title="Data Operations Intern",
            company="MetricsHub",
            location="Bengaluru",
            location_raw="Bengaluru",
            country="India",
            is_remote=False,
            opportunity_type="internship",
            description_text="Python scripting with Docker.",
            apply_url="https://boards.greenhouse.io/r1test/jobs/2",
            source_attribution="Greenhouse",
            origin="official_api",
            visibility="shared",
            stipend_min=16000,
            stipend_max=18000,
            compensation_period="monthly",
            required_skills=["Python", "Docker", "Kubernetes"],
            preferred_skills=[],
            embedding=[0.1, 0.2] + [0.0] * 382,
            embedding_dim=384,
            first_seen_at=now - timedelta(hours=3),
            last_seen_at=now,
            is_active=True,
        )
        # User B's private captured Python Bengaluru internship must NEVER show for User A!
        job_b_priv = Job(
            id=uuid.uuid4(),
            source_id=priv_src.id,
            external_id="r1-b-priv",
            canonical_key="r1-b-priv",
            content_hash=uuid.uuid4().hex,
            title="Secret Python Intern B",
            company="Stealth Co",
            location="Bengaluru",
            location_raw="Bengaluru",
            country="India",
            is_remote=True,
            opportunity_type="internship",
            description_text="Python role captured privately by User B.",
            apply_url=None,
            origin="user_capture",
            source_label="Added by you",
            visibility="private",
            owner_user_id=user_b.id,
            stipend_min=25000,
            compensation_period="monthly",
            required_skills=["Python"],
            preferred_skills=[],
            first_seen_at=now - timedelta(hours=1),
            last_seen_at=now,
            is_active=True,
        )
        db.add_all([job_best, job_mid, job_b_priv])

    await _login(pg_client, "r1.search.a@example.edu")

    # CSRF required on /search/parse
    no_csrf = await pg_client.post(
        "/api/v1/search/parse",
        json={"query": "Python internships in Bengaluru above 15k"},
    )
    assert no_csrf.status_code == 403

    parse_res = await pg_client.post(
        "/api/v1/search/parse",
        json={"query": "Python internships in Bengaluru above 15k"},
        headers=CSRF_HEADER,
    )
    assert parse_res.status_code == 200, parse_res.text
    parsed = parse_res.json()
    assert parsed["filters"]["skills"] == ["Python"]
    assert parsed["filters"]["locations"] == ["Bengaluru"]
    assert parsed["filters"]["opportunity_type"] == "internship"
    assert parsed["filters"]["min_stipend_inr"] == 15000
    assert parsed["used_llm"] is False

    # Execute search: overrides stored Mumbai / 40k prefs and isolates User B's private listing
    search_res = await pg_client.post(
        "/api/v1/search",
        json={"query_text": parsed["raw_query"], "filters": parsed["filters"]},
        headers=CSRF_HEADER,
    )
    assert search_res.status_code == 200, search_res.text
    s_data = search_res.json()
    assert s_data["overrides_preferences"] is True
    assert "overridden" in s_data["override_note"].lower()
    assert s_data["has_confirmed_profile"] is True
    titles = [item["title"] for item in s_data["items"]]
    assert "Secret Python Intern B" not in titles
    assert titles[:2] == ["Python Backend Intern", "Data Operations Intern"]
    assert s_data["items"][0]["match_score"] > s_data["items"][1]["match_score"]
    assert len(s_data["items"][0]["reasons"]) >= 2

    # Edited filter: remote_only=True filters out non-remote Data Operations Intern
    remote_filters = {**parsed["filters"], "remote_only": True}
    remote_res = await pg_client.post(
        "/api/v1/search",
        json={"query_text": parsed["raw_query"], "filters": remote_filters},
        headers=CSRF_HEADER,
    )
    assert remote_res.status_code == 200
    assert [i["title"] for i in remote_res.json()["items"]] == ["Python Backend Intern"]


@pytest.mark.asyncio
async def test_search_rate_limit_saved_searches_idor_cap_export_delete_and_alerts(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Verify 429 rate limit, max-10 saved searches, IDOR 404, export/delete, and deduped alerts."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    sf = async_sessionmaker(bind=bind, expire_on_commit=False)

    user_a = await _seed_student_with_profile(
        sf,
        email="r1.alerts.a@example.edu",
        name="Alerts A",
        skills=["Python", "Docker"],
        pref_cities=["Bengaluru"],
        email_verified=True,
        quiet_start=time(22, 0),
        quiet_end=time(7, 0),
    )
    user_b = await _seed_student_with_profile(
        sf,
        email="r1.alerts.b@example.edu",
        name="Alerts B",
        skills=["React"],
        pref_cities=["Pune"],
    )

    await _login(pg_client, "r1.alerts.a@example.edu")

    # 1. Saved search CRUD + 10 cap
    created_ids: list[str] = []
    for idx in range(10):
        res = await pg_client.post(
            "/api/v1/saved-searches",
            json={
                "name": f"Saved Python {idx}",
                "query_text": "Python internships in Bengaluru",
                "filters": {
                    "skills": ["Python"],
                    "locations": ["Bengaluru"],
                    "opportunity_type": "internship",
                    "min_stipend_inr": None,
                    "remote_only": None,
                    "keywords": [],
                },
            },
            headers=CSRF_HEADER,
        )
        assert res.status_code == 201, res.text
        created_ids.append(res.json()["id"])

    over_cap = await pg_client.post(
        "/api/v1/saved-searches",
        json={
            "name": "Eleventh Search",
            "query_text": "Python jobs",
            "filters": {"skills": ["Python"]},
        },
        headers=CSRF_HEADER,
    )
    assert over_cap.status_code == 422
    assert over_cap.json()["error"]["code"] == "SAVED_SEARCH_LIMIT_REACHED"

    # Toggle one pause/delete so User A keeps 1 active search for alert test
    for extra_id in created_ids[1:]:
        d_res = await pg_client.delete(f"/api/v1/saved-searches/{extra_id}", headers=CSRF_HEADER)
        assert d_res.status_code == 200

    primary_id = created_ids[0]
    patch_res = await pg_client.patch(
        f"/api/v1/saved-searches/{primary_id}",
        json={"name": "Bengaluru Python Internships"},
        headers=CSRF_HEADER,
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["name"] == "Bengaluru Python Internships"

    # Export includes saved_searches
    exp_res = await pg_client.get("/api/v1/me/export")
    assert exp_res.status_code == 200
    assert len(exp_res.json()["saved_searches"]) == 1
    assert exp_res.json()["saved_searches"][0]["name"] == "Bengaluru Python Internships"

    # 2. Cross-user IDOR on saved searches returns 404
    await _login(pg_client, "r1.alerts.b@example.edu")
    idor_patch = await pg_client.patch(
        f"/api/v1/saved-searches/{primary_id}",
        json={"name": "Hacked"},
        headers=CSRF_HEADER,
    )
    assert idor_patch.status_code == 404
    idor_del = await pg_client.delete(
        f"/api/v1/saved-searches/{primary_id}",
        headers=CSRF_HEADER,
    )
    assert idor_del.status_code == 404

    # Verify rate limit returns 429 after 30 /api/v1/search/parse calls in a minute
    hit_429 = False
    for _ in range(32):
        r = await pg_client.post(
            "/api/v1/search/parse",
            json={"query": "Python internships in Pune"},
            headers=CSRF_HEADER,
        )
        if r.status_code == 429:
            hit_429 = True
            break
    assert hit_429 is True

    # 23:00 IST -> inside quiet hours 22:00-07:00
    base_now = datetime(2026, 12, 18, 17, 30, tzinfo=UTC)
    async with sf() as db, db.begin():
        await db.execute(
            text("UPDATE saved_searches SET last_run_at = :old WHERE id = :sid"),
            {"old": base_now - timedelta(days=2), "sid": uuid.UUID(primary_id)},
        )
        src = JobSource(
            id=uuid.uuid4(),
            name="Alert Source",
            kind="lever",
            base_url="https://jobs.lever.co/alertco",
            enabled=True,
        )
        db.add(src)
        await db.flush()
        new_job = Job(
            id=uuid.uuid4(),
            source_id=src.id,
            external_id="alert-job-1",
            canonical_key="alert-job-1",
            content_hash=uuid.uuid4().hex,
            title="Python Platform Intern",
            company="AlertCo",
            location="Bengaluru",
            location_raw="Bengaluru",
            country="India",
            is_remote=False,
            opportunity_type="internship",
            description_text="Python internship in Bengaluru.",
            apply_url="https://jobs.lever.co/alertco/1",
            origin="official_api",
            visibility="shared",
            required_skills=["Python"],
            preferred_skills=[],
            first_seen_at=base_now - timedelta(hours=3),
            last_seen_at=base_now,
            is_active=True,
        )
        db.add(new_job)

    settings = get_settings()
    alert_sum_1 = await run_saved_search_alerts(
        sf,
        settings=settings,
        now_utc=base_now,
        user_id=user_a.id,
        include_test_users=True,
    )
    assert alert_sum_1.queued_total == 2  # 1 inapp + 1 email

    # Repeat run must NOT alert same job twice (both last_run_at and dedupe_key protect it)
    async with sf() as db, db.begin():
        await db.execute(
            text("UPDATE saved_searches SET last_run_at = :old WHERE id = :sid"),
            {"old": base_now - timedelta(days=2), "sid": uuid.UUID(primary_id)},
        )
    alert_sum_2 = await run_saved_search_alerts(
        sf,
        settings=settings,
        now_utc=base_now + timedelta(minutes=5),
        user_id=user_a.id,
        include_test_users=True,
    )
    assert alert_sum_2.queued_total == 0

    async with sf() as db:
        notifs = (
            (
                await db.execute(
                    select(Notification).where(
                        Notification.user_id == user_a.id,
                        Notification.kind == "saved_search_match",
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(notifs) == 2
        email_notif = next(n for n in notifs if n.channel == "email")
        # 23:00 IST deferred to 07:00 IST next day (01:30 UTC)
        assert email_notif.scheduled_for > base_now

    # Dispatch via in-memory / default dev pipeline check (renders template safely without error)
    disp = await NotificationDispatcher(session_factory=sf, settings=settings).dispatch_due(
        now_utc=base_now, user_id=user_a.id
    )
    assert disp.sent >= 1  # inapp dispatches immediately while quiet-hours email stays deferred

    # Delete user_a cascades saved_searches cleanly
    await _login(pg_client, "r1.alerts.a@example.edu")
    del_me = await pg_client.request(
        "DELETE",
        "/api/v1/me",
        json={"password": "SearchPass!2026", "confirmation": "DELETE"},
        headers=CSRF_HEADER,
    )
    assert del_me.status_code == 200
    async with sf() as db:
        remaining = (
            (await db.execute(select(SavedSearch).where(SavedSearch.user_id == user_a.id)))
            .scalars()
            .all()
        )
        assert remaining == []
    assert user_b.id is not None
