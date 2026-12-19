"""Postgres integration tests for P2-M6a Gmail drafts, attachments, cooldown, IDOR & erasure."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from app.core.config import get_settings
from app.core.security import hash_password
from app.db.models.application import (
    Application,
    ApplicationEmailDispatch,
)
from app.db.models.job import Job, JobSource
from app.db.models.match import UserJobStatus
from app.db.models.profile import Profile, ProfileSkill
from app.db.models.resume import Resume
from app.db.models.user import User
from app.db.session import validate_test_database_name
from app.storage.local import LocalDiskStorage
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


async def _seed_student(
    sf: async_sessionmaker[AsyncSession],
    *,
    email: str,
    name: str,
    storage: LocalDiskStorage | None = None,
    resume_bytes: bytes = b"%PDF-1.4 sample resume content for attachment",
    original_filename: str = '../../Hero "CV"\r\n.pdf',
) -> tuple[User, Resume]:
    now = datetime.now(UTC)
    uid = uuid.uuid4()
    storage_key = f"test/{uid}/cv.pdf"
    if storage is not None:
        await storage.save(storage_key, resume_bytes)

    async with sf() as db, db.begin():
        user = User(
            id=uid,
            email=email,
            password_hash=hash_password("StudentPass!2026"),
            full_name=name,
            timezone="Asia/Kolkata",
            email_verified=True,
            is_active=True,
            consent_version="2026-12-15-v3",
            consent_at=now - timedelta(days=1),
            notification_baseline_at=now - timedelta(days=1),
        )
        db.add(user)
        await db.flush()

        resume = Resume(
            id=uuid.uuid4(),
            user_id=user.id,
            original_filename=original_filename,
            mime_type="application/pdf",
            size_bytes=len(resume_bytes),
            storage_key=storage_key,
            file_sha256=hashlib.sha256(resume_bytes).hexdigest(),
            extracted_text="Python FastAPI PostgreSQL React B.Tech 2027 Bengaluru",
            extracted_links=["https://github.com/hero-dev"],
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
                "education": [
                    {
                        "degree": "B.Tech",
                        "field_of_study": "Computer Science",
                        "institution": "NIT Bengaluru",
                        "graduation_year": 2027,
                    }
                ],
                "experience": [],
                "projects": [],
                "skills": ["Python", "FastAPI"],
                "contact": {
                    "links": {
                        "github": "https://github.com/hero-dev",
                        "linkedin": "https://linkedin.com/in/hero-dev",
                    }
                },
            },
            profile_text="B.Tech CSE 2027 student with Python FastAPI PostgreSQL",
            confirmed_by_user=True,
            confirmed_at=now - timedelta(hours=12),
            is_active=True,
        )
        db.add(profile)
        await db.flush()
        db.add(
            ProfileSkill(
                id=uuid.uuid4(),
                profile_id=profile.id,
                raw_name="Python",
                normalized_name="Python",
                category="language",
                evidence="Python FastAPI",
                source="explicit",
                confidence=0.95,
                user_confirmed=True,
            )
        )
        return user, resume


async def _seed_jobs(
    sf: async_sessionmaker[AsyncSession],
    *,
    owner_a: User,
) -> tuple[Job, Job, Job]:
    """Create 2 official shared jobs (HTTP + mailto:) and 1 private captured job for A."""
    now = datetime.now(UTC)
    async with sf() as db, db.begin():
        shared_src = (
            await db.execute(select(JobSource).where(JobSource.kind == "greenhouse"))
        ).scalar_one_or_none()
        if shared_src is None:
            shared_src = JobSource(
                id=uuid.uuid4(),
                name="greenhouse:gmail-test",
                kind="greenhouse",
                base_url="https://boards.greenhouse.io/test",
                enabled=True,
            )
            db.add(shared_src)

        capture_src = (
            await db.execute(select(JobSource).where(JobSource.kind == "user_capture"))
        ).scalar_one_or_none()
        if capture_src is None:
            capture_src = JobSource(
                id=uuid.uuid4(),
                name="user_capture",
                kind="user_capture",
                base_url="https://app.getswydd.local/capture",
                enabled=True,
            )
            db.add(capture_src)
        await db.flush()

        job_http = Job(
            id=uuid.uuid4(),
            source_id=shared_src.id,
            external_id=f"http-{uuid.uuid4().hex[:8]}",
            canonical_key=f"ck-http-{uuid.uuid4().hex[:8]}",
            title="Backend Engineering Intern",
            company="Razorpay",
            opportunity_type="internship",
            location="Bengaluru",
            eligibility_json={"india_eligible": True},
            description_text="Python FastAPI PostgreSQL microservices.",
            apply_url="https://boards.greenhouse.io/razorpay/jobs/12345",
            origin="official_api",
            source_label="Greenhouse",
            visibility="shared",
            owner_user_id=None,
            content_hash=uuid.uuid4().hex,
            first_seen_at=now,
            last_seen_at=now,
            is_active=True,
        )
        job_mailto = Job(
            id=uuid.uuid4(),
            source_id=shared_src.id,
            external_id=f"mailto-{uuid.uuid4().hex[:8]}",
            canonical_key=f"ck-mailto-{uuid.uuid4().hex[:8]}",
            title="Founding Software Intern",
            company="Acme Labs",
            opportunity_type="internship",
            location="Remote India",
            eligibility_json={"india_eligible": True},
            description_text="Apply by email to join our founding engineers.",
            apply_url="mailto:careers@acme-labs.example",
            origin="official_api",
            source_label="Greenhouse",
            visibility="shared",
            owner_user_id=None,
            content_hash=uuid.uuid4().hex,
            first_seen_at=now,
            last_seen_at=now,
            is_active=True,
        )
        job_private = Job(
            id=uuid.uuid4(),
            source_id=capture_src.id,
            external_id=f"priv-{uuid.uuid4().hex[:8]}",
            canonical_key=f"ck-priv-{uuid.uuid4().hex[:8]}",
            title="Private Campus Role",
            company="Campus Startup",
            opportunity_type="internship",
            location="Bengaluru",
            eligibility_json={"india_eligible": True},
            description_text="Internal campus notice.",
            apply_url=None,
            origin="user_capture",
            source_label="Added by you",
            visibility="private",
            owner_user_id=owner_a.id,
            content_hash=uuid.uuid4().hex,
            first_seen_at=now,
            last_seen_at=now,
            is_active=True,
        )
        db.add_all([job_http, job_mailto, job_private])
        return job_http, job_mailto, job_private


async def _login(client: AsyncClient, email: str) -> None:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StudentPass!2026"},
        headers=CSRF_HEADER,
    )
    assert resp.status_code == 200, resp.text


@pytest.mark.asyncio
async def test_alembic_0019_upgrade_and_downgrade_reversible(
    db_session: AsyncSession,
) -> None:
    """Migration 0019 upgrades, supports all gmail_* log event types, and downgrades cleanly."""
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
        _run_alembic_sync(env, "upgrade", "0018_p2_m5_extension_apply")
        _run_alembic_sync(env, "upgrade", "0019_p2_m6a_gmail_drafts")

        async with bind.connect() as conn:
            table_exists = (
                await conn.execute(
                    text(
                        "SELECT EXISTS (SELECT 1 FROM information_schema.tables "
                        "WHERE table_schema = 'public' "
                        "AND table_name = 'application_email_dispatches')"
                    )
                )
            ).scalar_one()
            assert table_exists is True

            check_def = (
                await conn.execute(
                    text(
                        "SELECT pg_get_constraintdef(c.oid) "
                        "FROM pg_constraint c "
                        "JOIN pg_class t ON c.conrelid = t.oid "
                        "WHERE t.relname = 'application_approval_logs' "
                        "AND c.conname = 'ck_app_approval_logs_event_type'"
                    )
                )
            ).scalar_one()
            assert "gmail_send_approved" in check_def
            assert "gmail_send_succeeded" in check_def
            assert "gmail_send_failed" in check_def

        uid = uuid.uuid4()
        sid = uuid.uuid4()
        jid = uuid.uuid4()
        app_id = uuid.uuid4()
        now = datetime.now(UTC)

        async with bind.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO users (id, email, password_hash, full_name, timezone, "
                    "email_verified, is_active, consent_version, consent_at) "
                    "VALUES (:id, :email, :pw, :fn, 'Asia/Kolkata', true, true, "
                    "'2026-12-15-v3', :now)"
                ),
                {
                    "id": uid,
                    "email": "mig19.a@example.edu",
                    "pw": hash_password("StudentPass!2026"),
                    "fn": "Mig Student",
                    "now": now,
                },
            )
            await conn.execute(
                text(
                    "INSERT INTO job_sources (id, name, kind, base_url, enabled) "
                    "VALUES (:id, 'greenhouse:mig19', 'greenhouse', "
                    "'https://boards.greenhouse.io/mig19', true)"
                ),
                {"id": sid},
            )
            await conn.execute(
                text(
                    "INSERT INTO jobs (id, source_id, external_id, canonical_key, title, company, "
                    "location, country, is_remote, opportunity_type, description_text, "
                    "apply_url, origin, visibility, content_hash, is_active) "
                    "VALUES (:id, :sid, 'mig19-ext', 'ck-mig19', 'Backend Intern', 'Acme', "
                    "'Bengaluru', 'India', false, 'internship', 'Python FastAPI', "
                    "'https://boards.greenhouse.io/acme/1', 'official_api', 'shared', "
                    "'hash-mig19', true)"
                ),
                {"id": jid, "sid": sid},
            )
            await conn.execute(
                text(
                    "INSERT INTO applications (id, user_id, job_id, status, provider_kind, "
                    "target_apply_url) VALUES (:id, :uid, :jid, 'approved', 'guided_form', "
                    "'mailto:talent@razorpay.com')"
                ),
                {"id": app_id, "uid": uid, "jid": jid},
            )
            for ev in ("gmail_send_approved", "gmail_send_succeeded", "gmail_send_failed"):
                await conn.execute(
                    text(
                        "INSERT INTO application_approval_logs (id, application_id, user_id, "
                        "event_type, payload_hmac_sha256, explicit_consent_version) "
                        "VALUES (:id, :app_id, :uid, :ev, :hm, '2026-12-15-v3')"
                    ),
                    {"id": uuid.uuid4(), "app_id": app_id, "uid": uid, "ev": ev, "hm": "b" * 64},
                )
            await conn.execute(
                text(
                    "INSERT INTO application_email_dispatches (id, application_id, user_id, "
                    "job_id, recipient_email_norm, recipient_domain, recipient_source, "
                    "recipient_unverified, subject, body_text, payload_hmac_sha256, status) "
                    "VALUES (:id, :app_id, :uid, :jid, 'talent@razorpay.com', 'razorpay.com', "
                    "'manual_typed', true, 'Application', 'Hello hiring team.', :hm, 'approved')"
                ),
                {"id": uuid.uuid4(), "app_id": app_id, "uid": uid, "jid": jid, "hm": "c" * 64},
            )

        _run_alembic_sync(env, "downgrade", "0018_p2_m5_extension_apply")
        async with bind.connect() as conn:
            rev = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
            assert rev == "0018_p2_m5_extension_apply"
            table_after = (
                await conn.execute(
                    text(
                        "SELECT EXISTS (SELECT 1 FROM information_schema.tables "
                        "WHERE table_schema = 'public' "
                        "AND table_name = 'application_email_dispatches')"
                    )
                )
            ).scalar_one()
            assert table_after is False
    finally:
        await bind.dispose()
        _run_alembic_sync(env, "upgrade", "head")


@pytest.mark.asyncio
async def test_gmail_draft_lifecycle_attachment_hash_and_drift_detection(
    pg_client: AsyncClient,
    db_session: AsyncSession,
    tmp_path: Path,
) -> None:
    """Draft default attach=False, verified attachment hashing, drift block, approved!=sent."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    sf = async_sessionmaker(bind=bind, expire_on_commit=False)
    storage = LocalDiskStorage(tmp_path / "storage")

    original_pdf = b"%PDF-1.4 Hero original resume payload"
    user_a, resume_a = await _seed_student(
        sf,
        email="gmail.a@example.edu",
        name="Hero Candidate",
        storage=storage,
        resume_bytes=original_pdf,
    )
    job_http, job_mailto, _ = await _seed_jobs(sf, owner_a=user_a)
    await _login(pg_client, "gmail.a@example.edu")

    # 1. GET starter draft on HTTP job: attach_resume=False, enable_gmail_send=False, no-store
    get_res = await pg_client.get(f"/api/v1/jobs/{job_http.id}/gmail")
    assert get_res.status_code == 200, get_res.text
    assert get_res.headers.get("cache-control") == "no-store"
    init = get_res.json()
    assert init["attach_resume"] is False
    assert init["enable_gmail_send"] is False
    assert init["attachment"] is None
    assert init["available_resume"]["resume_id"] == str(resume_a.id)
    assert init["available_resume"]["size_bytes"] == len(original_pdf)
    assert "/" not in init["available_resume"]["filename"]
    assert "\r" not in init["available_resume"]["filename"]
    assert init["recipient_unverified"] is True
    assert init["open_in_gmail_url"].startswith("https://mail.google.com/mail/?")

    # GET starter draft on mailto: job extracts verified recipient with zero warnings
    mailto_get = await pg_client.get(f"/api/v1/jobs/{job_mailto.id}/gmail")
    assert mailto_get.status_code == 200
    m_data = mailto_get.json()
    assert m_data["recipient_email"] == "careers@acme-labs.example"
    assert m_data["recipient_source"] == "apply_url_mailto"
    assert m_data["recipient_unverified"] is False
    assert m_data["recipient_warnings"] == []

    # 2. Prepare with opt-in attachment & manual recipient
    prep_res = await pg_client.post(
        f"/api/v1/jobs/{job_http.id}/gmail/prepare",
        json={
            "recipient_email": "campus@razorpay.com",
            "subject": "Application for Backend Engineering Intern - Hero Candidate",
            "body_text": "Dear Razorpay team,\nPlease find my portfolio and CV attached.",
            "attach_resume": True,
            "resume_id": str(resume_a.id),
        },
        headers=CSRF_HEADER,
    )
    assert prep_res.status_code == 200, prep_res.text
    prep = prep_res.json()
    assert prep["dispatch_status"] == "prepared"
    assert prep["attach_resume"] is True
    assert prep["attachment"]["content_sha256"] == hashlib.sha256(original_pdf).hexdigest()
    assert prep["attachment"]["size_bytes"] == len(original_pdf)
    assert prep["payload_hmac_sha256"]
    assert prep["recipient_unverified"] is True
    assert len(prep["recipient_warnings"]) >= 2  # unverified + host domain mismatch

    # 3. Attempting approve without acknowledging unverified warning fails cleanly
    unack_res = await pg_client.post(
        f"/api/v1/jobs/{job_http.id}/gmail/approve",
        json={
            "recipient_email": "campus@razorpay.com",
            "subject": prep["subject"],
            "body_text": prep["body_text"],
            "attach_resume": True,
            "resume_id": str(resume_a.id),
            "attachment_sha256": prep["attachment"]["content_sha256"],
            "payload_hmac_sha256": prep["payload_hmac_sha256"],
            "confirmed_review": True,
            "acknowledge_unverified_recipient": False,
            "explicit_consent_version": "2026-12-15-v3",
        },
        headers=CSRF_HEADER,
    )
    assert unack_res.status_code == 422

    # 4. Text tampering triggers 409 PAYLOAD_DRIFT
    drift_res = await pg_client.post(
        f"/api/v1/jobs/{job_http.id}/gmail/approve",
        json={
            "recipient_email": "campus@razorpay.com",
            "subject": prep["subject"],
            "body_text": "Modified body text not matching HMAC!",
            "attach_resume": True,
            "resume_id": str(resume_a.id),
            "attachment_sha256": prep["attachment"]["content_sha256"],
            "payload_hmac_sha256": prep["payload_hmac_sha256"],
            "confirmed_review": True,
            "acknowledge_unverified_recipient": True,
            "explicit_consent_version": "2026-12-15-v3",
        },
        headers=CSRF_HEADER,
    )
    assert drift_res.status_code == 409
    assert drift_res.json()["error"]["code"] == "PAYLOAD_DRIFT"

    # 5. Swapping attachment bytes on disk between prepare and approve also triggers 409
    await storage.save(resume_a.storage_key, b"%PDF-1.4 TAMPERED RESUME BYTES")
    byte_drift = await pg_client.post(
        f"/api/v1/jobs/{job_http.id}/gmail/approve",
        json={
            "recipient_email": "campus@razorpay.com",
            "subject": prep["subject"],
            "body_text": prep["body_text"],
            "attach_resume": True,
            "resume_id": str(resume_a.id),
            "attachment_sha256": prep["attachment"]["content_sha256"],
            "payload_hmac_sha256": prep["payload_hmac_sha256"],
            "confirmed_review": True,
            "acknowledge_unverified_recipient": True,
            "explicit_consent_version": "2026-12-15-v3",
        },
        headers=CSRF_HEADER,
    )
    assert byte_drift.status_code == 409
    assert byte_drift.json()["error"]["code"] == "PAYLOAD_DRIFT"

    # Restore exact bytes and approve cleanly
    await storage.save(resume_a.storage_key, original_pdf)
    app_res = await pg_client.post(
        f"/api/v1/jobs/{job_http.id}/gmail/approve",
        json={
            "recipient_email": "campus@razorpay.com",
            "subject": prep["subject"],
            "body_text": prep["body_text"],
            "attach_resume": True,
            "resume_id": str(resume_a.id),
            "attachment_sha256": prep["attachment"]["content_sha256"],
            "payload_hmac_sha256": prep["payload_hmac_sha256"],
            "confirmed_review": True,
            "acknowledge_unverified_recipient": True,
            "explicit_consent_version": "2026-12-15-v3",
            "note": "Checked recipient via Razorpay campus sheet",
        },
        headers=CSRF_HEADER,
    )
    assert app_res.status_code == 200, app_res.text
    approved = app_res.json()
    assert approved["dispatch_status"] == "approved"
    assert approved["approved_at"] is not None
    assert approved["approval_logs"][0]["event_type"] == "gmail_send_approved"

    # Verify Condition 1 invariant in DB: status='approved', NOT submitted or applied
    async with sf() as check_db:
        app_row = (
            await check_db.execute(
                select(Application).where(
                    Application.user_id == user_a.id,
                    Application.job_id == job_http.id,
                )
            )
        ).scalar_one()
        assert app_row.status == "approved"
        assert app_row.submitted_at is None
        status_row = (
            await check_db.execute(
                select(UserJobStatus).where(
                    UserJobStatus.user_id == user_a.id,
                    UserJobStatus.job_id == job_http.id,
                )
            )
        ).scalar_one_or_none()
        assert status_row is None or status_row.status != "applied"


@pytest.mark.asyncio
async def test_same_recipient_cooldown_warn_and_block_and_idor_erasure(
    pg_client: AsyncClient,
    db_session: AsyncSession,
    tmp_path: Path,
) -> None:
    """Cross-job same-recipient cooldown warns/blocks, IDOR fails 404, export & delete work."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    sf = async_sessionmaker(bind=bind, expire_on_commit=False)
    storage = LocalDiskStorage(tmp_path / "storage")

    user_a, resume_a = await _seed_student(
        sf, email="cd.a@example.edu", name="Student A", storage=storage
    )
    await _seed_student(sf, email="cd.b@example.edu", name="Student B", storage=storage)
    job_http, job_mailto, job_private = await _seed_jobs(sf, owner_a=user_a)

    # User A prepares draft to shared-recruiter@acme.example on Job 1
    await _login(pg_client, "cd.a@example.edu")
    p1 = await pg_client.post(
        f"/api/v1/jobs/{job_http.id}/gmail/prepare",
        json={
            "recipient_email": "shared-recruiter@acme.example",
            "subject": "Application 1 - Student A",
            "body_text": "Hello recruiter, applying for Backend Engineering Intern.",
            "attach_resume": False,
        },
        headers=CSRF_HEADER,
    )
    assert p1.status_code == 200

    # User A prepares draft to the SAME recipient on Job 2 -> cooldown surface!
    p2 = await pg_client.post(
        f"/api/v1/jobs/{job_mailto.id}/gmail/prepare",
        json={
            "recipient_email": "shared-recruiter@acme.example",
            "subject": "Application 2 - Student A",
            "body_text": "Hello recruiter, applying for Founding Software Intern.",
            "attach_resume": False,
        },
        headers=CSRF_HEADER,
    )
    assert p2.status_code == 200
    d2 = p2.json()
    assert d2["same_recipient_policy"] == "warn"
    assert d2["same_recipient_blocked"] is False
    assert len(d2["duplicate_recipient_matches"]) == 1
    assert d2["duplicate_recipient_matches"][0]["job_id"] == str(job_http.id)

    # Without acknowledge_duplicate_recipient=True, approve returns 422
    no_dup_ack = await pg_client.post(
        f"/api/v1/jobs/{job_mailto.id}/gmail/approve",
        json={
            "recipient_email": "shared-recruiter@acme.example",
            "subject": d2["subject"],
            "body_text": d2["body_text"],
            "attach_resume": False,
            "payload_hmac_sha256": d2["payload_hmac_sha256"],
            "confirmed_review": True,
            "acknowledge_unverified_recipient": True,
            "acknowledge_duplicate_recipient": False,
            "explicit_consent_version": "2026-12-15-v3",
        },
        headers=CSRF_HEADER,
    )
    assert no_dup_ack.status_code == 422

    # Export includes application_email_dispatches
    exp_res = await pg_client.get("/api/v1/me/export")
    assert exp_res.status_code == 200, exp_res.text
    exported: dict[str, Any] = exp_res.json()
    assert len(exported["application_email_dispatches"]) == 2

    # Switch to policy="block" via Settings override -> approve returns 409
    from typing import cast

    app_overrides = cast(Any, pg_client._transport).app.dependency_overrides
    settings_obj = app_overrides[get_settings]()
    blocked_settings = settings_obj.model_copy(update={"gmail_same_recipient_policy": "block"})
    app_overrides[get_settings] = lambda: blocked_settings

    blocked_res = await pg_client.post(
        f"/api/v1/jobs/{job_mailto.id}/gmail/approve",
        json={
            "recipient_email": "shared-recruiter@acme.example",
            "subject": d2["subject"],
            "body_text": d2["body_text"],
            "attach_resume": False,
            "payload_hmac_sha256": d2["payload_hmac_sha256"],
            "confirmed_review": True,
            "acknowledge_unverified_recipient": True,
            "acknowledge_duplicate_recipient": True,
            "explicit_consent_version": "2026-12-15-v3",
        },
        headers=CSRF_HEADER,
    )
    assert blocked_res.status_code == 409
    assert blocked_res.json()["error"]["code"] == "SAME_RECIPIENT_COOLDOWN"

    # Cross-user IDOR: User B cannot access User A's private job draft or use User A's resume_id
    await pg_client.post("/api/v1/auth/logout", headers=CSRF_HEADER)
    await _login(pg_client, "cd.b@example.edu")
    idor_job = await pg_client.get(f"/api/v1/jobs/{job_private.id}/gmail")
    assert idor_job.status_code == 404

    idor_resume = await pg_client.post(
        f"/api/v1/jobs/{job_http.id}/gmail/prepare",
        json={
            "recipient_email": "recruiter@razorpay.com",
            "subject": "Attempting IDOR attachment",
            "body_text": "Testing cross-user resume ID check on Gmail prepare.",
            "attach_resume": True,
            "resume_id": str(resume_a.id),
        },
        headers=CSRF_HEADER,
    )
    assert idor_resume.status_code == 422
    assert idor_resume.json()["error"]["code"] == "ATTACHMENT_RESUME_MISSING"

    # User B should NEVER see User A's recipient cooldown notice on Job 2!
    b_p2 = await pg_client.post(
        f"/api/v1/jobs/{job_mailto.id}/gmail/prepare",
        json={
            "recipient_email": "shared-recruiter@acme.example",
            "subject": "User B independent application",
            "body_text": "Applying cleanly as Student B without seeing A.",
            "attach_resume": False,
        },
        headers=CSRF_HEADER,
    )
    assert b_p2.status_code == 200
    assert b_p2.json()["duplicate_recipient_matches"] == []

    # Account deletion cascades cleanly even with dispatch + approval log rows
    await pg_client.post("/api/v1/auth/logout", headers=CSRF_HEADER)
    await _login(pg_client, "cd.a@example.edu")
    del_res = await pg_client.request(
        "DELETE",
        "/api/v1/me",
        json={"password": "StudentPass!2026", "confirmation": "DELETE"},
        headers=CSRF_HEADER,
    )
    assert del_res.status_code == 200, del_res.text

    async with sf() as verify_db:
        rem = (
            (
                await verify_db.execute(
                    select(ApplicationEmailDispatch).where(
                        ApplicationEmailDispatch.user_id == user_a.id
                    )
                )
            )
            .scalars()
            .all()
        )
        assert rem == []

    # Verify CSRF is strictly enforced & extension Bearer tokens are rejected
    await _login(pg_client, "cd.b@example.edu")
    csrf_fail = await pg_client.post(
        f"/api/v1/jobs/{job_http.id}/gmail/prepare",
        json={
            "recipient_email": "jobs@razorpay.com",
            "subject": "No CSRF test",
            "body_text": "Attempt without X-Requested-With header.",
        },
    )
    assert csrf_fail.status_code == 403

    await pg_client.post("/api/v1/auth/logout", headers=CSRF_HEADER)
    bearer_fail = await pg_client.get(
        f"/api/v1/jobs/{job_http.id}/gmail",
        headers={"Authorization": "Bearer ext_fake_token_value"},
    )
    assert bearer_fail.status_code == 401
