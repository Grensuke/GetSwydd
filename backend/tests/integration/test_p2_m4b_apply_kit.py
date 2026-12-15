"""Postgres integration tests for P2-M4b Apply Kit answers, append-only guard, IDOR, and erasure."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from app.core.config import get_settings
from app.core.security import hash_password
from app.db.models.application import Application, ApplicationAnswer, ApplicationApprovalLog
from app.db.models.job import Job, JobSource
from app.db.models.match import UserJobStatus
from app.db.models.profile import Profile, ProfileSkill
from app.db.models.resume import Resume
from app.db.models.user import User
from app.db.session import validate_test_database_name
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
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


async def _seed_student_and_profile(
    sf: async_sessionmaker[AsyncSession],
    *,
    email: str,
    name: str,
) -> User:
    now = datetime.now(UTC)
    async with sf() as db, db.begin():
        user = User(
            id=uuid.uuid4(),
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
            original_filename="cv.pdf",
            mime_type="application/pdf",
            size_bytes=512,
            storage_key=f"test/{user.id}/cv.pdf",
            file_sha256="2" * 64,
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
                "skills": [],
                "contact": {"links": {"github": "https://github.com/student"}},
            },
            profile_text="B.Tech CSE 2027 student with Python FastAPI PostgreSQL",
            confirmed_by_user=True,
            confirmed_at=now,
            is_active=True,
        )
        db.add(profile)
        await db.flush()

        for skill_name in ("Python", "FastAPI"):
            db.add(
                ProfileSkill(
                    id=uuid.uuid4(),
                    profile_id=profile.id,
                    raw_name=skill_name,
                    normalized_name=skill_name,
                    category="tool",
                    evidence=skill_name,
                    source="explicit",
                    confidence=0.95,
                    user_confirmed=True,
                )
            )
        return user


async def _ensure_sources_and_jobs(
    sf: async_sessionmaker[AsyncSession],
    *,
    owner_a: User,
) -> tuple[Job, Job]:
    """Create one shared official job and one private captured job with apply_url=None."""
    now = datetime.now(UTC)
    async with sf() as db, db.begin():
        shared_src = (
            await db.execute(select(JobSource).where(JobSource.kind == "greenhouse"))
        ).scalar_one_or_none()
        if shared_src is None:
            shared_src = JobSource(
                id=uuid.uuid4(),
                name="greenhouse:applykit-test",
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

        shared_job = Job(
            id=uuid.uuid4(),
            source_id=shared_src.id,
            external_id=f"shared-{uuid.uuid4().hex[:8]}",
            canonical_key=f"ck-shared-{uuid.uuid4().hex[:8]}",
            title="Backend Engineering Intern",
            company="Razorpay",
            opportunity_type="internship",
            location="Bengaluru",
            eligibility_json={"india_eligible": True},
            description_text="Python FastAPI PostgreSQL",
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
        private_null_url_job = Job(
            id=uuid.uuid4(),
            source_id=capture_src.id,
            external_id=f"priv-{uuid.uuid4().hex[:8]}",
            canonical_key=f"ck-priv-{uuid.uuid4().hex[:8]}",
            title="Platform Intern (Campus Notice)",
            company="Stealth Systems",
            opportunity_type="internship",
            location="Bengaluru",
            eligibility_json={"india_eligible": True},
            description_text="Systems programming with Go and Linux",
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
        db.add_all([shared_job, private_null_url_job])
        return shared_job, private_null_url_job


@pytest.mark.asyncio
async def test_alembic_0017_upgrade_and_downgrade_reversible(
    db_session: AsyncSession,
) -> None:
    """Migration 0017 upgrades cleanly, downgrades to 0016, and re-upgrades to head."""
    settings = get_settings()
    test_db_url = settings.test_database_url
    validate_test_database_name(test_db_url)
    env = {**os.environ, "DATABASE_URL": test_db_url}

    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    await db_session.close()
    await bind.dispose()

    try:
        _run_alembic_sync(env, "upgrade", "0016_p2_m4_local_embedding_dim")
        _run_alembic_sync(env, "upgrade", "0017_p2_m4b_apply_kit")
        async with bind.connect() as conn:
            tables = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT table_name FROM information_schema.tables
                            WHERE table_schema = 'public'
                              AND table_name IN (
                                'application_answers',
                                'applications',
                                'application_approval_logs'
                              )
                            ORDER BY table_name
                            """
                        )
                    )
                )
                .scalars()
                .all()
            )
        assert list(tables) == [
            "application_answers",
            "application_approval_logs",
            "applications",
        ]

        _run_alembic_sync(env, "downgrade", "0016_p2_m4_local_embedding_dim")
        async with bind.connect() as conn:
            rev = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
        assert rev == "0016_p2_m4_local_embedding_dim"
    finally:
        _run_alembic_sync(env, "upgrade", "head")


@pytest.mark.asyncio
async def test_approval_logs_append_only_guard_and_user_erasure_cascade(
    db_session: AsyncSession,
) -> None:
    """DB trigger (0017) blocks UPDATE/DELETE while allowing user erasure cascades."""
    settings = get_settings()
    test_db_url = settings.test_database_url
    validate_test_database_name(test_db_url)
    env = {**os.environ, "DATABASE_URL": test_db_url}

    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    await db_session.close()

    async with bind.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))

    _run_alembic_sync(env, "upgrade", "head")

    sf = async_sessionmaker(bind=bind, expire_on_commit=False)

    user_a = await _seed_student_and_profile(sf, email="guard.a@example.edu", name="Guard Student")
    shared_job, _ = await _ensure_sources_and_jobs(sf, owner_a=user_a)

    async with sf() as db, db.begin():
        app_row = Application(
            id=uuid.uuid4(),
            user_id=user_a.id,
            job_id=shared_job.id,
            status="submitted",
            provider_kind="guided_form",
            target_apply_url=shared_job.apply_url,
        )
        db.add(app_row)
        await db.flush()
        log_row = ApplicationApprovalLog(
            id=uuid.uuid4(),
            application_id=app_row.id,
            user_id=user_a.id,
            event_type="manual_applied_confirmation",
            payload_hmac_sha256="a" * 64,
            explicit_consent_version="2026-12-15-v3",
            note="Confirmed manually",
        )
        db.add(log_row)
        log_id = log_row.id
        app_id = app_row.id

    # Direct UPDATE on application_approval_logs must fail at DB level
    with pytest.raises(DBAPIError):
        async with sf() as db, db.begin():
            await db.execute(
                text("UPDATE application_approval_logs SET note = 'tampered' WHERE id = :lid"),
                {"lid": log_id},
            )

    # Direct DELETE on application_approval_logs must fail at DB level
    with pytest.raises(DBAPIError):
        async with sf() as db, db.begin():
            await db.execute(
                text("DELETE FROM application_approval_logs WHERE id = :lid"),
                {"lid": log_id},
            )

    # Direct DELETE on applications (cascading to approval logs) must also fail without user erasure
    with pytest.raises(DBAPIError):
        async with sf() as db, db.begin():
            await db.execute(
                text("DELETE FROM applications WHERE id = :aid"),
                {"aid": app_id},
            )

    # Deleting the user fires trg_users_erasure_cascade cleanly and removes all logs/apps
    async with sf() as db, db.begin():
        await db.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": user_a.id})

    async with sf() as db:
        rem_apps = (
            (await db.execute(select(Application).where(Application.user_id == user_a.id)))
            .scalars()
            .all()
        )
        rem_logs = (
            (
                await db.execute(
                    select(ApplicationApprovalLog).where(
                        ApplicationApprovalLog.user_id == user_a.id
                    )
                )
            )
            .scalars()
            .all()
        )
    assert rem_apps == []
    assert rem_logs == []


@pytest.mark.asyncio
async def test_apply_kit_end_to_end_encryption_idor_null_url_undo_export_delete(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Full end-to-end API flow: encryption, ext-token block, IDOR, null URL, undo & erasure."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    sf = async_sessionmaker(bind=bind, expire_on_commit=False)

    user_a = await _seed_student_and_profile(
        sf, email="applykit.a@example.edu", name="Student Alpha"
    )
    user_b = await _seed_student_and_profile(
        sf, email="applykit.b@example.edu", name="Student Beta"
    )
    shared_job, private_job = await _ensure_sources_and_jobs(sf, owner_a=user_a)

    # Unauthenticated access -> 401
    unauth = await pg_client.get("/api/v1/apply-answers")
    assert unauth.status_code == 401

    # Log in as User A
    pg_client.cookies.clear()
    login_a = await pg_client.post(
        "/api/v1/auth/login",
        json={"email": user_a.email, "password": "StudentPass!2026"},
        headers=CSRF_HEADER,
    )
    assert login_a.status_code == 200

    # Mint extension token -> verify Bearer extension tokens CANNOT access Apply Kit endpoints
    mint_resp = await pg_client.post(
        "/api/v1/extension-tokens",
        json={"name": "Test Chrome"},
        headers=CSRF_HEADER,
    )
    assert mint_resp.status_code == 201
    ext_token = mint_resp.json()["raw_token"]

    # Temporarily send Bearer token WITHOUT session cookie
    saved_cookies = dict(pg_client.cookies)
    pg_client.cookies.clear()
    ext_denied = await pg_client.get(
        "/api/v1/apply-answers",
        headers={"Authorization": f"Bearer {ext_token}"},
    )
    assert ext_denied.status_code == 401
    for ck_name, ck_val in saved_cookies.items():
        pg_client.cookies.set(ck_name, ck_val)

    # Missing CSRF header -> 403
    no_csrf = await pg_client.put(
        "/api/v1/apply-answers",
        json={"consent_accepted": True, "consent_version": "2026-12-15-v3"},
    )
    assert no_csrf.status_code == 403

    # Save encrypted application answers for User A
    put_ans = await pg_client.put(
        "/api/v1/apply-answers",
        json={
            "consent_accepted": True,
            "consent_version": "2026-12-15-v3",
            "phone": "+91 98765 43210",
            "mailing_address": "42 Indiranagar 100ft Rd, Bengaluru 560038",
            "city": "Bengaluru",
            "postal_code": "560038",
            "work_authorization": "india_authorized",
            "notice_period_days": 0,
            "earliest_join_date": "2027-01-15",
            "willing_to_relocate": True,
            "cgpa_scale_10": "8.95",
            "linkedin_url": "https://www.linkedin.com/in/alpha-dev",
            "github_url": "https://github.com/alpha-dev",
            "portfolio_url": "https://alpha.dev",
            "custom_answers": [
                {
                    "question_label": "Why interested in backend systems?",
                    "answer_text": "Built distributed queues and FastAPI services.",
                }
            ],
        },
        headers=CSRF_HEADER,
    )
    assert put_ans.status_code == 200
    assert put_ans.headers.get("cache-control") == "no-store"
    ans_body = put_ans.json()
    assert ans_body["configured"] is True
    assert ans_body["phone"] == "+91 98765 43210"
    assert ans_body["mailing_address"] == "42 Indiranagar 100ft Rd, Bengaluru 560038"
    assert len(ans_body["custom_answers"]) == 1

    # Verify DB stores ciphertext ONLY (no raw phone/address/custom answer plaintext in DB)
    async with sf() as db:
        db_row = (
            await db.execute(
                select(ApplicationAnswer).where(ApplicationAnswer.user_id == user_a.id)
            )
        ).scalar_one()
        assert db_row.phone_encrypted is not None and db_row.phone_encrypted.startswith("v1:")
        assert "98765" not in db_row.phone_encrypted
        assert db_row.mailing_address_encrypted is not None
        assert "Indiranagar" not in db_row.mailing_address_encrypted
        assert db_row.custom_answers_encrypted is not None
        assert "distributed queues" not in db_row.custom_answers_encrypted

    # Load Apply Kit on private captured job with apply_url=None
    kit_get = await pg_client.get(f"/api/v1/jobs/{private_job.id}/apply-kit")
    assert kit_get.status_code == 200
    assert kit_get.headers.get("cache-control") == "no-store"
    kit_data = kit_get.json()
    assert kit_data["apply_url"] is None
    assert kit_data["has_confirmed_profile"] is True
    assert kit_data["answers_configured"] is True
    keys = {item["key"]: item for item in kit_data["checklist"]}
    assert keys["phone"]["value"] == "+91 98765 43210"
    assert keys["phone"]["is_sensitive"] is True
    assert keys["education"]["value"] is not None
    assert any(k.startswith("custom_qa:") for k in keys)

    # Save draft checklist progress + cover note
    kit_put = await pg_client.put(
        f"/api/v1/jobs/{private_job.id}/apply-kit",
        json={
            "status": "awaiting_approval",
            "checked_keys": ["full_name", "phone"],
            "cover_note": "Checked campus notice instructions.",
        },
        headers=CSRF_HEADER,
    )
    assert kit_put.status_code == 200
    assert kit_put.json()["application"]["status"] == "awaiting_approval"

    # Mark as applied -> creates HMAC approval log + sets status submitted + user_job_status applied
    mark_resp = await pg_client.post(
        f"/api/v1/jobs/{private_job.id}/apply-kit/mark-applied",
        json={
            "confirmed_review": True,
            "explicit_consent_version": "2026-12-15-v3",
            "checked_keys": ["full_name", "phone"],
            "cover_note": "Checked campus notice instructions.",
            "note": "Submitted via placement form",
        },
        headers=CSRF_HEADER,
    )
    assert mark_resp.status_code == 200
    assert mark_resp.headers.get("cache-control") == "no-store"
    mark_data = mark_resp.json()
    assert mark_data["application"]["status"] == "submitted"
    assert len(mark_data["approval_logs"]) == 1
    assert mark_data["approval_logs"][0]["event_type"] == "manual_applied_confirmation"
    assert len(mark_data["approval_logs"][0]["payload_hmac_sha256"]) == 64

    async with sf() as db:
        ujs = (
            await db.execute(
                select(UserJobStatus).where(
                    UserJobStatus.user_id == user_a.id,
                    UserJobStatus.job_id == private_job.id,
                )
            )
        ).scalar_one()
        assert ujs.status == "applied"

    # Undo mark-as-applied -> appends manual_applied_undone event, resets draft & saved status
    undo_resp = await pg_client.post(
        f"/api/v1/jobs/{private_job.id}/apply-kit/undo-applied",
        json={"reason": "Portal session timed out"},
        headers=CSRF_HEADER,
    )
    assert undo_resp.status_code == 200
    undo_data = undo_resp.json()
    assert undo_data["application"]["status"] == "draft"
    assert [lg["event_type"] for lg in undo_data["approval_logs"]] == [
        "manual_applied_undone",
        "manual_applied_confirmation",
    ]

    async with sf() as db:
        ujs2 = (
            await db.execute(
                select(UserJobStatus).where(
                    UserJobStatus.user_id == user_a.id,
                    UserJobStatus.job_id == private_job.id,
                )
            )
        ).scalar_one()
        assert ujs2.status == "saved"

    # Re-mark applied cleanly -> 3 immutable logs
    mark_again = await pg_client.post(
        f"/api/v1/jobs/{private_job.id}/apply-kit/mark-applied",
        json={
            "confirmed_review": True,
            "explicit_consent_version": "2026-12-15-v3",
            "checked_keys": ["full_name", "phone"],
        },
        headers=CSRF_HEADER,
    )
    assert mark_again.status_code == 200
    assert len(mark_again.json()["approval_logs"]) == 3

    # Export JSON includes decrypted answers, applications, and all 3 approval logs
    export_resp = await pg_client.get("/api/v1/me/export")
    assert export_resp.status_code == 200
    exp = export_resp.json()
    assert exp["application_answers"]["phone"] == "+91 98765 43210"
    assert len(exp["applications"]) == 1
    assert len(exp["application_approval_logs"]) == 3

    # Switch to User B: IDOR isolation across private job + answers + applications
    pg_client.cookies.clear()
    login_b = await pg_client.post(
        "/api/v1/auth/login",
        json={"email": user_b.email, "password": "StudentPass!2026"},
        headers=CSRF_HEADER,
    )
    assert login_b.status_code == 200

    b_ans = await pg_client.get("/api/v1/apply-answers")
    assert b_ans.status_code == 200
    assert b_ans.json()["configured"] is False

    b_apps = await pg_client.get("/api/v1/applications")
    assert b_apps.status_code == 200
    assert b_apps.json()["total"] == 0

    for method, url in (
        ("GET", f"/api/v1/jobs/{private_job.id}/apply-kit"),
        ("PUT", f"/api/v1/jobs/{private_job.id}/apply-kit"),
        ("POST", f"/api/v1/jobs/{private_job.id}/apply-kit/mark-applied"),
        ("POST", f"/api/v1/jobs/{private_job.id}/apply-kit/undo-applied"),
    ):
        payload = {}
        if method == "POST" and url.endswith("mark-applied"):
            payload = {"confirmed_review": True, "explicit_consent_version": "2026-12-15-v3"}
        resp = await pg_client.request(
            method, url, json=payload if method != "GET" else None, headers=CSRF_HEADER
        )
        assert resp.status_code == 404

    # User B can still open shared job's Apply Kit without ever seeing User A's answers
    b_shared = await pg_client.get(f"/api/v1/jobs/{shared_job.id}/apply-kit")
    assert b_shared.status_code == 200
    assert b_shared.json()["answers_configured"] is False
    assert b_shared.json()["approval_logs"] == []

    # Log back in as User A and test DELETE /api/v1/me erasure cascade
    pg_client.cookies.clear()
    login_a2 = await pg_client.post(
        "/api/v1/auth/login",
        json={"email": user_a.email, "password": "StudentPass!2026"},
        headers=CSRF_HEADER,
    )
    assert login_a2.status_code == 200

    del_resp = await pg_client.request(
        "DELETE",
        "/api/v1/me",
        json={"password": "StudentPass!2026", "confirmation": "DELETE"},
        headers=CSRF_HEADER,
    )
    assert del_resp.status_code == 200

    async with sf() as db:
        assert (
            await db.execute(
                select(ApplicationAnswer).where(ApplicationAnswer.user_id == user_a.id)
            )
        ).scalars().all() == []
        assert (
            await db.execute(select(Application).where(Application.user_id == user_a.id))
        ).scalars().all() == []
        assert (
            await db.execute(
                select(ApplicationApprovalLog).where(ApplicationApprovalLog.user_id == user_a.id)
            )
        ).scalars().all() == []
