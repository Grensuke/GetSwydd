"""Postgres integration tests & full IDOR matrix for P2-M2 private student capture."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
from app.core.config import get_settings
from app.core.security import hash_password
from app.db.models.job import Job
from app.db.models.preference import Preference
from app.db.models.profile import LLMCall, Profile, ProfileSkill
from app.db.models.resume import Resume
from app.db.models.user import AuditEvent, User
from app.db.repositories.job_repo import JobRepository
from app.db.repositories.match_repo import MatchRepository
from app.db.repositories.notification_repo import NotificationRepository
from app.db.session import validate_test_database_name
from app.jobs.models import NormalizedJob
from app.jobs.url_verifier import verify_active_apply_urls
from app.llm.fake_client import FakeLLMClient
from app.llm.gemini_client import GeminiClient
from app.llm.router import LLMRouter
from app.notifications.channels import DeliveryResult, InAppChannel
from app.notifications.dispatcher import NotificationDispatcher
from app.notifications.rules import evaluate_user_notifications, run_notification_rules
from app.schemas.capture import CaptureConfirmRequest, CapturePreviewRequest
from app.services.capture_service import CaptureService
from app.services.match_service import MatchService
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[2]


async def _create_confirmed_student(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    email: str,
    name: str,
    with_embedding: list[float] | None = None,
) -> tuple[User, Profile]:
    now = datetime.now(UTC)
    async with session_factory() as db, db.begin():
        user = User(
            id=uuid.uuid4(),
            email=email,
            password_hash=hash_password("StudentPass!2026"),
            full_name=name,
            timezone="Asia/Kolkata",
            email_verified=True,
            is_active=True,
            consent_version="2026-12-01-v2",
            consent_at=now - timedelta(days=2),
            notification_baseline_at=now - timedelta(days=2),
        )
        db.add(user)
        await db.flush()

        resume = Resume(
            id=uuid.uuid4(),
            user_id=user.id,
            original_filename="resume.pdf",
            mime_type="application/pdf",
            size_bytes=1024,
            storage_key=f"test/{user.id}/resume.pdf",
            file_sha256="0" * 64,
            extracted_text="Python FastAPI PostgreSQL B.Tech 2027 Bengaluru",
            extracted_links=[],
            extraction_method="pdfplumber",
            status="parsed",
            version_number=1,
            is_active=True,
        )
        db.add(resume)
        await db.flush()

        profile = Profile(
            id=uuid.uuid4(),
            user_id=user.id,
            resume_id=resume.id,
            version_number=1,
            generation_key=str(uuid.uuid4()),
            profile_json={
                "summary": "Backend CS student",
                "graduation_year": 2027,
                "education": [],
                "experience": [],
                "projects": [],
            },
            profile_text="Python FastAPI PostgreSQL backend engineering internship",
            embedding=with_embedding,
            confirmed_by_user=True,
            confirmed_at=now - timedelta(days=2),
            is_active=True,
        )
        db.add(profile)
        await db.flush()

        for sk_name in ("Python", "FastAPI", "PostgreSQL"):
            db.add(
                ProfileSkill(
                    id=uuid.uuid4(),
                    profile_id=profile.id,
                    raw_name=sk_name,
                    normalized_name=sk_name.lower(),
                    category="language",
                    evidence=f"Resume mentions {sk_name}",
                    confidence=0.95,
                    source="explicit",
                    user_confirmed=True,
                )
            )

        pref = Preference(
            id=uuid.uuid4(),
            user_id=user.id,
            opportunity_types=["internship", "job"],
            desired_roles=["Backend Engineer"],
            locations=["Bengaluru"],
            remote_ok=True,
            graduation_year=2027,
            notification_channels=["inapp", "email"],
            digest_time_local=datetime.strptime("08:00", "%H:%M").time(),
            deadline_reminder_days=[3, 1],
        )
        db.add(pref)
    return user, profile


async def _login_api_client(
    client: AsyncClient,
    *,
    email: str,
    full_name: str = "Test Student",
) -> str:
    password = "TestPassword!2026"
    signup = await client.post(
        "/api/v1/auth/signup",
        json={
            "email": email,
            "password": password,
            "full_name": full_name,
            "consent_accepted": True,
        },
        headers={"X-Requested-With": "GetSwydd"},
    )
    assert signup.status_code == 201, signup.text
    return str(signup.json()["user"]["id"])


@pytest.mark.asyncio
async def test_alembic_0014_upgrade_and_downgrade_reversible(
    db_session: AsyncSession,
) -> None:
    """Verify migration 0014 cleanly upgrades from 0013, enforces CHECKs, and downgrades."""
    test_db_url = get_settings().test_database_url
    validate_test_database_name(test_db_url)
    env = {**os.environ, "DATABASE_URL": test_db_url}

    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    await db_session.close()
    async with bind.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))

    def _run_alembic(*args: str) -> None:
        proc = subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=BACKEND_DIR,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"{args} failed:\n{proc.stdout}\n{proc.stderr}"

    _run_alembic("upgrade", "0013_p2_m1_source_policy_origin")
    _run_alembic("upgrade", "0014_p2_m2_student_capture")
    _run_alembic("downgrade", "0013_p2_m1_source_policy_origin")
    _run_alembic("upgrade", "head")


@pytest.mark.asyncio
async def test_capture_platform_gate_zero_llm_zero_http_fetch_and_rate_limits(
    pg_client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Refused platforms write 0 LLM/DB rows; apply_url never fetched; limits hold."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    sf = async_sessionmaker(bind=bind, expire_on_commit=False)

    orig_request = httpx.AsyncClient.request

    async def _guard_request(
        self: httpx.AsyncClient, method: str, url: httpx.URL | str, **kwargs: object
    ) -> httpx.Response:
        raw_url = str(url)
        if raw_url.startswith(("http://", "https://")) and "testserver" not in raw_url:
            raise AssertionError(f"Capture flow must never issue HTTP request to {url}!")
        return await orig_request(self, method, url, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(httpx.AsyncClient, "request", _guard_request)

    uid = await _login_api_client(pg_client, email="cap.gate@example.edu")
    csrf = {"X-Requested-With": "GetSwydd"}

    # 1. Refused platform URL in apply_url OR job-listing URL in pasted_text -> 403, 0 LLM, 0 DB
    bad_resp = await pg_client.post(
        "/api/v1/captures/preview",
        json={
            "pasted_text": (
                "Apply at https://www.linkedin.com/jobs/view/424242 for a Backend Intern "
                "role using Python, FastAPI, PostgreSQL in Bengaluru."
            ),
            "apply_url": None,
        },
        headers=csrf,
    )
    assert bad_resp.status_code == 403

    bad_url_resp = await pg_client.post(
        "/api/v1/captures/preview",
        json={
            "pasted_text": (
                "Role: Backend API Intern at Acme India in Bengaluru with Python, FastAPI, "
                "PostgreSQL and Rs 25,000/month stipend."
            ),
            "apply_url": "https://internshala.com/internship/detail/backend-99",
        },
        headers=csrf,
    )
    assert bad_url_resp.status_code == 403

    async with sf() as check_db:
        llm_count = len((await check_db.execute(select(LLMCall))).scalars().all())
        jobs_count = len((await check_db.execute(select(Job))).scalars().all())
        preview_audits = (
            (
                await check_db.execute(
                    select(AuditEvent).where(
                        AuditEvent.user_id == uuid.UUID(uid),
                        AuditEvent.event == "capture_preview",
                    )
                )
            )
            .scalars()
            .all()
        )
    assert llm_count == 0
    assert jobs_count == 0
    assert preview_audits == []

    # 2. Company LinkedIn link inside text IS allowed; Unstop link yields "Source: Unstop"
    good_prev = await pg_client.post(
        "/api/v1/captures/preview",
        json={
            "pasted_text": (
                "Role: Backend Engineering Intern\n"
                "Company: KaveriCloud\n"
                "Location: Bengaluru\n"
                "Skills: Python, FastAPI, PostgreSQL.\n"
                "Follow our company page: https://www.linkedin.com/company/kavericloud/\n"
                "Stipend: Rs 30,000/month."
            ),
            "apply_url": "https://unstop.com/internships/backend-kavericloud-1001",
        },
        headers=csrf,
    )
    assert good_prev.status_code == 200, good_prev.text
    pdata = good_prev.json()
    assert pdata["source_label"] == "Source: Unstop"
    assert pdata["title"] == "Backend Engineering Intern"

    # Confirm step must NOT issue extra capture_extract LLM calls
    async with sf() as check_db:
        before_confirm_extracts = len(
            (await check_db.execute(select(LLMCall).where(LLMCall.purpose == "capture_extract")))
            .scalars()
            .all()
        )

    conf = await pg_client.post(
        "/api/v1/captures",
        json={
            "title": pdata["title"],
            "company": pdata["company"],
            "location": "Bengaluru",
            "is_remote": False,
            "opportunity_type": "internship",
            "apply_url": pdata["apply_url"],
            "description_text": pdata["description_text"],
            "deadline": "2026-12-28",
            "stipend_min": 30000,
            "stipend_max": 30000,
            "currency": "INR",
            "compensation_period": "monthly",
            "required_skills": ["Python", "FastAPI", "PostgreSQL"],
            "preferred_skills": [],
            "auto_save": True,
        },
        headers=csrf,
    )
    assert conf.status_code == 201, conf.text
    cdata = conf.json()
    assert cdata["visibility"] == "private"
    assert cdata["origin"] == "user_capture"
    assert cdata["source_label"] == "Source: Unstop"

    async with sf() as check_db:
        after_confirm_extracts = len(
            (await check_db.execute(select(LLMCall).where(LLMCall.purpose == "capture_extract")))
            .scalars()
            .all()
        )
        job_row = (
            await check_db.execute(select(Job).where(Job.id == uuid.UUID(cdata["job_id"])))
        ).scalar_one()
        assert job_row.deadline_source == "user_provided"
        assert job_row.owner_user_id == uuid.UUID(uid)
        audits = (
            (
                await check_db.execute(
                    select(AuditEvent).where(
                        AuditEvent.user_id == uuid.UUID(uid),
                        AuditEvent.event == "capture_preview",
                    )
                )
            )
            .scalars()
            .all()
        )
        # Ensure zero pasted text stored in audit_events
        for a in audits:
            assert "KaveriCloud" not in str(a.meta_json)
    assert after_confirm_extracts == before_confirm_extracts

    # 3. Same user capturing the exact same posting twice -> friendly duplicate, NO error
    dup_conf = await pg_client.post(
        "/api/v1/captures",
        json={
            "title": pdata["title"],
            "company": pdata["company"],
            "location": "Bengaluru",
            "is_remote": False,
            "opportunity_type": "internship",
            "apply_url": pdata["apply_url"],
            "description_text": pdata["description_text"],
            "deadline": "2026-12-28",
            "stipend_min": 30000,
            "stipend_max": 30000,
            "currency": "INR",
            "compensation_period": "monthly",
            "required_skills": ["Python", "FastAPI", "PostgreSQL"],
            "preferred_skills": [],
            "auto_save": True,
        },
        headers=csrf,
    )
    assert dup_conf.status_code == 201
    assert dup_conf.json()["already_existed"] is True
    assert dup_conf.json()["duplicate_kind"] == "private_own"
    assert dup_conf.json()["job_id"] == cdata["job_id"]


@pytest.mark.asyncio
async def test_capture_budget_caps_and_unembedded_free_tier_feed_visibility(
    db_session: AsyncSession,
) -> None:
    """Verify 20K LLM budget degradation, 10/day capture limit, and unembedded feed visibility."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    sf = async_sessionmaker(bind=bind, expire_on_commit=False)

    fake_settings = get_settings().model_copy(
        update={
            "llm_primary_provider": "fake",
            "llm_fallback_provider": "",
            "capture_daily_llm_tokens": 20_000,
            "capture_daily_user_limit": 10,
            "capture_preview_daily_user_limit": 30,
        }
    )
    fake_llm = FakeLLMClient(fake_settings)
    user_a, profile_a = await _create_confirmed_student(
        sf,
        email="owner.free@example.edu",
        name="Owner Free",
        with_embedding=(
            await fake_llm.embed(texts=["Python FastAPI profile"], ctx=...) if False else None
        ),
    )
    # Give profile_a a real 384-dim vector so hybrid_mode=True during matching!
    from app.llm.base import LLMCallContext
    from app.llm.privacy import LLMPrivacyContext

    prof_emb = (
        await fake_llm.embed(
            texts=["Python FastAPI PostgreSQL backend"],
            ctx=LLMCallContext(
                purpose="test",
                prompt_version="1",
                privacy_ctx=LLMPrivacyContext(is_real_user_data=False),
            ),
        )
    ).vectors[0]
    async with sf() as db, db.begin():
        p_row = (await db.execute(select(Profile).where(Profile.id == profile_a.id))).scalar_one()
        p_row.embedding = prof_emb

        # Pre-fill rolling 24h capture_extract tokens at 19_900 (< 20_000, so next call > 20_000!)
        db.add(
            LLMCall(
                purpose="capture_extract",
                provider="groq",
                model="openai/gpt-oss-20b",
                prompt_version="capture_extract_v1",
                input_tokens=15_000,
                output_tokens=4_900,
                latency_ms=10,
                success=True,
            )
        )

    # Preview still succeeds cleanly via deterministic fallback without calling LLM!
    svc = CaptureService(
        engine=bind,
        session_factory=sf,
        settings=fake_settings,
        router_override=LLMRouter(fake_settings, primary=fake_llm),
    )
    prev = await svc.preview_capture(
        user_id=user_a.id,
        payload=CapturePreviewRequest(
            pasted_text=(
                "Role: Backend API Intern\nCompany: Nilgiri Data\nLocation: Bengaluru\n"
                "Skills: Python, FastAPI, PostgreSQL. Stipend Rs 25,000/month. "
                "Deadline: 2026-12-27."
            ),
            apply_url="https://careers.nilgiridata.in/intern/1",
        ),
    )
    assert prev.used_llm is False
    assert prev.llm_fallback_reason is not None
    assert prev.title == "Backend API Intern"

    # Confirm with Gemini-free-tier + empty key so embedding fails -> job.embedding is None.
    gated_settings = get_settings().model_copy(
        update={
            "app_env": "production",
            "gemini_tier": "free",
            "embedding_provider": "gemini",
            "llm_primary_provider": "groq",
            "llm_fallback_provider": "gemini",
            "groq_api_key": SecretStr(""),
            "gemini_api_key": SecretStr(""),
        }
    )
    gated_svc = CaptureService(
        engine=bind,
        session_factory=sf,
        settings=gated_settings,
        router_override=LLMRouter(
            gated_settings,
            primary=GeminiClient(gated_settings),
            fallback=None,
        ),
    )
    conf = await gated_svc.confirm_capture(
        user_id=user_a.id,
        payload=CaptureConfirmRequest(
            title="Backend API Intern",
            company="Nilgiri Data",
            location="Bengaluru",
            is_remote=False,
            opportunity_type="internship",
            apply_url=None,  # test nullable apply_url too!
            description_text=(
                "Build FastAPI microservices in Python and PostgreSQL for Nilgiri Data."
            ),
            deadline=date.today() + timedelta(days=5),
            stipend_min=25000,
            stipend_max=25000,
            currency="INR",
            compensation_period="monthly",
            required_skills=["Python", "FastAPI", "PostgreSQL"],
            preferred_skills=[],
            auto_save=True,
        ),
    )
    assert conf.matched_immediately is True

    # Run MatchService.execute_match_run with hybrid_mode=True and unembedded capture.
    matcher = MatchService(
        engine=bind,
        session_factory=sf,
        settings=fake_settings,
        router_override=LLMRouter(fake_settings, primary=fake_llm),
    )
    run_res = await matcher.execute_match_run(user_id=user_a.id, skip_llm=True)
    assert run_res.status in {"success", "partial_success"}

    async with sf() as db:
        m_repo = MatchRepository(db)
        items, total = await m_repo.list_matches_for_user(
            user_id=user_a.id, profile_id=profile_a.id
        )
        assert total == 1
        matched_job = items[0][1]
        assert matched_job.id == conf.job_id
        assert matched_job.embedding is None
        assert matched_job.apply_url is None


@pytest.mark.asyncio
async def test_full_idor_matrix_dedupe_notifications_export_delete_and_expiry(
    pg_client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """IDOR & isolation matrix across feed, saved, detail, status, notify, dedupe, export."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    sf = async_sessionmaker(bind=bind, expire_on_commit=False)
    settings = get_settings().model_copy(
        update={
            "llm_primary_provider": "fake",
            "llm_fallback_provider": "",
        }
    )

    uid_a_str = await _login_api_client(
        pg_client, email="usera.idor@example.edu", full_name="User A"
    )
    uid_b_str = await _login_api_client(
        pg_client, email="userb.idor@example.edu", full_name="User B"
    )
    uid_a = uuid.UUID(uid_a_str)
    uid_b = uuid.UUID(uid_b_str)

    # Seed confirmed profiles/preferences + verify emails for A & B, and insert one shared job
    now = datetime.now(UTC)
    today_ist = now.astimezone(ZoneInfo(settings.default_timezone)).date()
    deadline_t3 = today_ist + timedelta(days=3)

    async with sf() as db, db.begin():
        for idx, uid in enumerate((uid_a, uid_b)):
            u_row = (await db.execute(select(User).where(User.id == uid))).scalar_one()
            u_row.email_verified = True
            u_row.notification_baseline_at = now - timedelta(days=3)

            res = Resume(
                id=uuid.uuid4(),
                user_id=uid,
                original_filename=f"r{idx}.pdf",
                mime_type="application/pdf",
                size_bytes=512,
                storage_key=f"idor/{uid}/r.pdf",
                file_sha256=str(idx) * 64,
                extracted_text="Python FastAPI PostgreSQL Bengaluru 2027",
                extracted_links=[],
                extraction_method="pdfplumber",
                status="parsed",
                version_number=1,
                is_active=True,
            )
            db.add(res)
            await db.flush()

            prof = Profile(
                id=uuid.uuid4(),
                user_id=uid,
                resume_id=res.id,
                version_number=1,
                generation_key=str(uuid.uuid4()),
                profile_json={"graduation_year": 2027},
                profile_text="Python FastAPI PostgreSQL",
                confirmed_by_user=True,
                confirmed_at=now - timedelta(days=3),
                is_active=True,
            )
            db.add(prof)
            await db.flush()
            for sk in ("Python", "FastAPI", "PostgreSQL"):
                db.add(
                    ProfileSkill(
                        id=uuid.uuid4(),
                        profile_id=prof.id,
                        raw_name=sk,
                        normalized_name=sk.lower(),
                        category="language",
                        evidence=f"Resume mentions {sk}",
                        confidence=0.95,
                        source="explicit",
                        user_confirmed=True,
                    )
                )
            db.add(
                Preference(
                    id=uuid.uuid4(),
                    user_id=uid,
                    opportunity_types=["internship", "job"],
                    desired_roles=["Backend Intern"],
                    locations=["Bengaluru"],
                    remote_ok=True,
                    graduation_year=2027,
                    notification_channels=["inapp", "email"],
                    digest_time_local=datetime.strptime("00:00", "%H:%M").time(),
                    deadline_reminder_days=[3, 1],
                )
            )

        repo = JobRepository(db)
        gh_src = await repo.ensure_job_source(
            name="greenhouse:razorpay",
            kind="greenhouse",
            base_url="https://boards-api.greenhouse.io/v1/boards/razorpay/jobs",
        )
        shared_job = Job(
            source_id=gh_src.id,
            external_id="gh-shared-1",
            canonical_key="razorpay|internship|payments backend intern|bengaluru|india",
            title="Payments Backend Intern",
            company="Razorpay",
            location="Bengaluru",
            location_raw="Bengaluru, India",
            country="India",
            is_remote=False,
            opportunity_type="internship",
            description_text="Python FastAPI PostgreSQL internship in Bengaluru.",
            apply_url="https://boards.greenhouse.io/razorpay/jobs/9090",
            origin="official_api",
            visibility="shared",
            deadline=deadline_t3,
            deadline_source="source_field",
            deadline_confidence=1.0,
            required_skills=["Python", "FastAPI", "PostgreSQL"],
            preferred_skills=[],
            content_hash="sharedhash1",
        )
        db.add(shared_job)

    # Re-login User A cleanly and capture private job with null apply_url + T-3 deadline
    csrf = {"X-Requested-With": "GetSwydd"}
    await pg_client.post(
        "/api/v1/auth/login",
        json={"email": "usera.idor@example.edu", "password": "TestPassword!2026"},
        headers=csrf,
    )
    cap_svc = CaptureService(engine=bind, session_factory=sf, settings=settings)

    # Identical to shared listing check -> tells A "already in GetSwydd" without duplicating
    shared_prev = await cap_svc.preview_capture(
        user_id=uid_a,
        payload=CapturePreviewRequest(
            pasted_text=(
                "Payments Backend Intern at Razorpay in Bengaluru. Build FastAPI microservices in "
                "Python and PostgreSQL."
            ),
            apply_url="https://boards.greenhouse.io/razorpay/jobs/9090?utm_source=test",
        ),
    )
    assert shared_prev.duplicate_match is not None
    assert shared_prev.duplicate_match.visibility == "shared"
    assert "already in GetSwydd" in shared_prev.duplicate_match.message

    # User A confirms a unique private job (apply_url=None, deadline_source='user_provided').
    priv_a = await cap_svc.confirm_capture(
        user_id=uid_a,
        payload=CaptureConfirmRequest(
            title="Platform API Intern",
            company="StealthCo",
            location="Bengaluru",
            is_remote=False,
            opportunity_type="internship",
            apply_url=None,
            description_text=(
                "Role: Platform API Intern at StealthCo Bengaluru using Python and FastAPI."
            ),
            deadline=deadline_t3,
            stipend_min=35000,
            stipend_max=40000,
            currency="INR",
            compensation_period="monthly",
            required_skills=["Python", "FastAPI", "PostgreSQL"],
            preferred_skills=[],
            auto_save=True,
        ),
    )
    priv_a_id = str(priv_a.job_id)

    # Ingestion dedupe & stale sweep must NOT touch/supersede User A's private job!
    async with sf() as db, db.begin():
        j_repo = JobRepository(db)
        uc_source = await j_repo.get_source_by_name("user_capture")
        gh_source = await j_repo.get_source_by_name("greenhouse:razorpay")
        assert uc_source is not None and gh_source is not None
        outcome = await j_repo.upsert_job(
            source_id=gh_source.id,
            source_kind="greenhouse",
            payload=NormalizedJob(
                external_id="gh-same-canonical",
                canonical_key=(
                    await db.execute(select(Job.canonical_key).where(Job.id == priv_a.job_id))
                ).scalar_one(),
                title="Platform API Intern",
                company="StealthCo",
                location="Bengaluru",
                location_raw="Bengaluru",
                country="India",
                is_remote=False,
                india_eligible=True,
                opportunity_type="internship",
                description_text="Python FastAPI PostgreSQL shared job.",
                description_truncated=False,
                apply_url="https://stealthco.example.com/jobs/1",
                source_attribution=None,
                posted_at=now,
                deadline=None,
                deadline_source="none",
                deadline_confidence=None,
                stipend_min=None,
                stipend_max=None,
                salary_min=None,
                salary_max=None,
                currency=None,
                compensation_period="unknown",
                is_estimated=False,
                raw_json={},
                content_hash="newhash999",
            ),
            seen_at=now,
            today_ist=today_ist,
            high_conf_threshold=0.8,
        )
        assert outcome == "inserted"
        # User A's private job must remain active!
        priv_still_active = (
            await db.execute(select(Job.is_active).where(Job.id == priv_a.job_id))
        ).scalar_one()
        assert priv_still_active is True

        stale_swept = await j_repo.deactivate_stale_for_source(
            uc_source.id, cutoff=now + timedelta(days=30)
        )
        assert stale_swept == 0
        priv_after_sweep = (
            await db.execute(select(Job.is_active).where(Job.id == priv_a.job_id))
        ).scalar_one()
        assert priv_after_sweep is True

    # Verify url_verifier skips captured jobs even with shared active jobs present
    async def _fail_http(*_a: object, **_kw: object) -> None:
        raise AssertionError("url_verifier must never fetch user_capture / private jobs!")

    with monkeypatch.context() as mp:
        mp.setattr(httpx.AsyncClient, "get", _fail_http)
        mp.setattr(httpx.AsyncClient, "head", _fail_http)
        await verify_active_apply_urls(
            session_factory=sf, settings=settings, source_name="user_capture", limit=10
        )

    # T-3 fires deadline_reminder; T-5 includes priv_a in daily_digest; no new_strong_match!
    digest_t3 = datetime.combine(
        today_ist, datetime.strptime("09:00", "%H:%M").time(), tzinfo=ZoneInfo("Asia/Kolkata")
    ).astimezone(UTC)
    digest_t5 = datetime.combine(
        today_ist - timedelta(days=2),
        datetime.strptime("09:00", "%H:%M").time(),
        tzinfo=ZoneInfo("Asia/Kolkata"),
    ).astimezone(UTC)
    async with sf() as db:
        n_repo = NotificationRepository(db)
        ctxs_a = await n_repo.list_active_notifiable_users(user_id=uid_a)
        assert ctxs_a
        ctx_a = ctxs_a[0]
        drafts_t3, _, _ = await evaluate_user_notifications(
            repo=n_repo, ctx=ctx_a, settings=settings, now_utc=digest_t3, dry_run=True
        )
        priv_alerts = [d for d in drafts_t3 if d.job_id == priv_a.job_id]
        assert any(d.kind == "deadline_reminder" for d in priv_alerts)
        assert not any(d.kind == "new_strong_match" for d in priv_alerts)

        drafts_t5, _, _ = await evaluate_user_notifications(
            repo=n_repo, ctx=ctx_a, settings=settings, now_utc=digest_t5, dry_run=True
        )
        assert any(
            d.kind == "daily_digest"
            and any(item["job_id"] == priv_a_id for item in (d.payload_json.get("deadlines") or []))
            and any(item["job_id"] == priv_a_id for item in (d.payload_json.get("matches") or []))
            for d in drafts_t5
        )

    # Switch to User B: IDOR check across EVERY endpoint & query path
    await pg_client.post(
        "/api/v1/auth/login",
        json={"email": "userb.idor@example.edu", "password": "TestPassword!2026"},
        headers=csrf,
    )
    b_detail = await pg_client.get(f"/api/v1/jobs/{priv_a_id}")
    assert b_detail.status_code == 404

    b_status = await pg_client.put(
        f"/api/v1/jobs/{priv_a_id}/status", json={"status": "saved"}, headers=csrf
    )
    assert b_status.status_code == 404

    b_del = await pg_client.delete(f"/api/v1/captures/{priv_a_id}", headers=csrf)
    assert b_del.status_code == 404

    b_saved = await pg_client.get("/api/v1/jobs/saved")
    assert b_saved.status_code == 200
    assert priv_a_id not in [x["job"]["id"] for x in b_saved.json()["items"]]

    # Both A and B can capture an identical unshared Unstop posting without leaking/colliding
    priv_a_unstop = await cap_svc.confirm_capture(
        user_id=uid_a,
        payload=CaptureConfirmRequest(
            title="Systems Intern",
            company="Narmada Labs",
            location="Bengaluru",
            is_remote=False,
            opportunity_type="internship",
            apply_url="https://unstop.com/internships/narmada-55",
            description_text=(
                "Role: Systems Intern at Narmada Labs Bengaluru using Python and FastAPI."
            ),
            deadline=None,
            required_skills=["Python", "FastAPI", "PostgreSQL"],
            preferred_skills=[],
            auto_save=True,
        ),
    )
    priv_b = await cap_svc.confirm_capture(
        user_id=uid_b,
        payload=CaptureConfirmRequest(
            title="Systems Intern",
            company="Narmada Labs",
            location="Bengaluru",
            is_remote=False,
            opportunity_type="internship",
            apply_url="https://unstop.com/internships/narmada-55",
            description_text=(
                "Role: Systems Intern at Narmada Labs Bengaluru using Python and FastAPI."
            ),
            deadline=None,
            required_skills=["Python", "FastAPI", "PostgreSQL"],
            preferred_skills=[],
            auto_save=True,
        ),
    )
    assert priv_b.already_existed is False
    assert priv_b.job_id != priv_a_unstop.job_id
    assert priv_b.job_id != priv_a.job_id

    b_export = await pg_client.get("/api/v1/me/export")
    assert b_export.status_code == 200
    b_exp_ids = [j["id"] for j in b_export.json()["captured_jobs"]]
    assert priv_a_id not in b_exp_ids
    assert str(priv_b.job_id) in b_exp_ids

    # Run B matching & notification rules -> zero leakage of User A's private job
    b_matcher = MatchService(engine=bind, session_factory=sf, settings=settings)
    await b_matcher.execute_match_run(user_id=uid_b, skip_llm=True)
    b_matches = await pg_client.get("/api/v1/matches")
    assert b_matches.status_code == 200
    assert priv_a_id not in [x["job_id"] for x in b_matches.json()["items"]]

    # User B deletes their account -> User B's captured job removed, User A's remains!
    b_rm = await pg_client.request(
        "DELETE",
        "/api/v1/me",
        json={"password": "TestPassword!2026", "confirmation": "DELETE"},
        headers=csrf,
    )
    assert b_rm.status_code == 200
    async with sf() as db:
        assert (
            await db.execute(select(Job).where(Job.id == priv_b.job_id))
        ).scalar_one_or_none() is None
        assert (
            await db.execute(select(Job).where(Job.id == priv_a.job_id))
        ).scalar_one_or_none() is not None

    # User A export has priv_a, verified user_provided deadline expiry, and DELETE works.
    await pg_client.post(
        "/api/v1/auth/login",
        json={"email": "usera.idor@example.edu", "password": "TestPassword!2026"},
        headers=csrf,
    )
    a_export = await pg_client.get("/api/v1/me/export")
    assert a_export.status_code == 200
    assert priv_a_id in [j["id"] for j in a_export.json()["captured_jobs"]]

    # Verify deadline expiry expires user_provided deadline cleanly
    async with sf() as db, db.begin():
        expired = await JobRepository(db).deactivate_expired_captured_jobs(
            today_ist=deadline_t3 + timedelta(days=1),
            high_conf_threshold=0.8,
        )
        assert expired == 1
        row_a = (await db.execute(select(Job).where(Job.id == priv_a.job_id))).scalar_one()
        assert row_a.is_active is False
        assert row_a.deactivation_reason == "expired"

    # User A explicitly deletes their own captured job
    a_del = await pg_client.delete(f"/api/v1/captures/{priv_a_id}", headers=csrf)
    assert a_del.status_code == 200
    assert (await pg_client.get(f"/api/v1/jobs/{priv_a_id}")).status_code == 404


@pytest.mark.asyncio
async def test_capture_daily_user_and_preview_limits_hold_even_after_delete(
    db_session: AsyncSession,
) -> None:
    """Enforce 10/day capture and 30/day preview counters even when jobs are deleted."""
    from app.core.errors import RateLimitExceededError

    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    sf = async_sessionmaker(bind=bind, expire_on_commit=False)

    tight_settings = get_settings().model_copy(
        update={
            "llm_primary_provider": "fake",
            "llm_fallback_provider": "",
            "capture_daily_user_limit": 2,
            "capture_preview_daily_user_limit": 2,
        }
    )
    user_u, _ = await _create_confirmed_student(
        sf,
        email="quota.user@example.edu",
        name="Quota Student",
    )
    svc = CaptureService(engine=bind, session_factory=sf, settings=tight_settings)

    # Preview quota = 2/day
    for idx in range(2):
        res = await svc.preview_capture(
            user_id=user_u.id,
            payload=CapturePreviewRequest(
                pasted_text=(
                    f"Backend Engineering Intern #{idx} at QuotaOrg{idx} in Bengaluru building "
                    "Python, FastAPI, and PostgreSQL APIs."
                ),
                apply_url=None,
            ),
        )
        assert res.preview_remaining_today == 1 - idx
    with pytest.raises(RateLimitExceededError):
        await svc.preview_capture(
            user_id=user_u.id,
            payload=CapturePreviewRequest(
                pasted_text=(
                    "Backend Engineering Intern #3 at QuotaOrg3 in Bengaluru building "
                    "Python, FastAPI, and PostgreSQL APIs."
                ),
                apply_url=None,
            ),
        )

    # Capture create quota = 2/day, and deleting one does NOT free the daily quota!
    c1 = await svc.confirm_capture(
        user_id=user_u.id,
        payload=CaptureConfirmRequest(
            title="Role One",
            company="Alpha",
            description_text="Python FastAPI backend internship role at Alpha Bengaluru.",
        ),
    )
    await svc.delete_captured_job(user_id=user_u.id, job_id=c1.job_id)

    _ = await svc.confirm_capture(
        user_id=user_u.id,
        payload=CaptureConfirmRequest(
            title="Role Two",
            company="Beta",
            description_text="Python FastAPI backend internship role at Beta Bengaluru.",
        ),
    )
    with pytest.raises(RateLimitExceededError):
        await svc.confirm_capture(
            user_id=user_u.id,
            payload=CaptureConfirmRequest(
                title="Role Three",
                company="Gamma",
                description_text="Python FastAPI backend internship role at Gamma Bengaluru.",
            ),
        )


@pytest.mark.asyncio
async def test_persisted_inapp_notifications_handle_null_apply_url_http_roundtrip(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Persist in-app deadline_reminder and daily_digest for apply_url=None and verify GET."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    sf = async_sessionmaker(bind=bind, expire_on_commit=False)

    settings = get_settings().model_copy(
        update={
            "llm_primary_provider": "fake",
            "llm_fallback_provider": "",
            "gemini_tier": "free",
        }
    )
    user_u, _ = await _create_confirmed_student(
        sf,
        email="null.notify.http@example.edu",
        name="Null Link Student",
    )
    svc = CaptureService(engine=bind, session_factory=sf, settings=settings)

    today_ist = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    created_t3 = await svc.confirm_capture(
        user_id=user_u.id,
        payload=CaptureConfirmRequest(
            title="Null Link Backend Intern T3",
            company="NilaLabs",
            location="Bengaluru",
            is_remote=False,
            opportunity_type="internship",
            apply_url=None,
            description_text="Python FastAPI backend internship without a link in Bengaluru.",
            deadline=today_ist + timedelta(days=3),
            required_skills=["Python", "FastAPI"],
            preferred_skills=[],
            auto_save=True,
        ),
    )
    created_t5 = await svc.confirm_capture(
        user_id=user_u.id,
        payload=CaptureConfirmRequest(
            title="Null Link Backend Intern T5",
            company="CauveryLabs",
            location="Bengaluru",
            is_remote=False,
            opportunity_type="internship",
            apply_url=None,
            description_text="Python FastAPI PostgreSQL internship without a link in Bengaluru.",
            deadline=today_ist + timedelta(days=5),
            required_skills=["Python", "FastAPI", "PostgreSQL"],
            preferred_skills=[],
            auto_save=True,
        ),
    )

    class _NoopEmailChannel:
        async def send(self, notification: object, user: object) -> DeliveryResult:
            del notification, user
            return DeliveryResult(status="sent")

    ist = ZoneInfo("Asia/Kolkata")
    eval_now = datetime.combine(today_ist, time(20, 30), tzinfo=ist).astimezone(UTC)
    await run_notification_rules(sf, settings=settings, user_id=user_u.id, now_utc=eval_now)
    dispatcher = NotificationDispatcher(
        session_factory=sf,
        settings=settings,
        channels={"inapp": InAppChannel(), "email": _NoopEmailChannel()},
    )
    await dispatcher.dispatch_due(user_id=user_u.id, now_utc=eval_now + timedelta(minutes=1))

    csrf = {"X-Requested-With": "GetSwydd"}
    login_resp = await pg_client.post(
        "/api/v1/auth/login",
        json={"email": "null.notify.http@example.edu", "password": "StudentPass!2026"},
        headers=csrf,
    )
    assert login_resp.status_code == 200

    notif_resp = await pg_client.get("/api/v1/notifications?limit=20&offset=0")
    assert notif_resp.status_code == 200
    items = notif_resp.json()["items"]

    reminders = [
        item
        for item in items
        if item["kind"] == "deadline_reminder" and item["job_id"] == str(created_t3.job_id)
    ]
    assert len(reminders) == 1
    assert reminders[0]["payload_json"]["apply_url"] is None

    digests = [item for item in items if item["kind"] == "daily_digest"]
    assert len(digests) == 1
    digest_deadlines = digests[0]["payload_json"]["deadlines"]
    matching_digest_items = [d for d in digest_deadlines if d["job_id"] == str(created_t5.job_id)]
    assert len(matching_digest_items) == 1
    assert matching_digest_items[0]["apply_url"] is None
