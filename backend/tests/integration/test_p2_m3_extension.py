"""Postgres integration tests for P2-M3 extension tokens, isolation, origin/CSRF, and capture."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from app.core.config import DEV_EXTENSION_ORIGIN, get_settings
from app.core.security import hash_password, hash_token
from app.db.models.job import Job
from app.db.models.preference import Preference
from app.db.models.profile import Profile, ProfileSkill
from app.db.models.resume import Resume
from app.db.models.user import ExtensionToken, User
from app.db.session import validate_test_database_name
from app.jobs.capture_reasons import CAPTURE_FILTER_REASON_MESSAGES
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[2]
CSRF_HEADER = {"X-Requested-With": "GetSwydd"}


async def _seed_student(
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
            consent_version="2026-12-01-v2",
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
            file_sha256="1" * 64,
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
            profile_json={"education": [], "experience": [], "projects": [], "skills": []},
            profile_text="B.Tech CSE 2027 student with Python FastAPI PostgreSQL",
            confirmed_by_user=True,
            confirmed_at=now,
            is_active=True,
        )
        db.add(profile)
        await db.flush()

        for skill_name in ("Python", "FastAPI", "PostgreSQL"):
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

        db.add(
            Preference(
                id=uuid.uuid4(),
                user_id=user.id,
                opportunity_types=["internship", "job"],
                desired_roles=["Backend Engineer"],
                locations=["Bengaluru"],
                remote_ok=True,
                graduation_year=2027,
                notification_channels=["inapp", "email"],
            )
        )
        return user


@pytest.mark.asyncio
async def test_alembic_0015_upgrade_and_downgrade_reversible(
    db_session: AsyncSession,
) -> None:
    """Verify migration 0015 upgrades cleanly, downgrades to 0014, and re-upgrades."""
    settings = get_settings()
    test_db_url = settings.test_database_url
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
            cwd=str(BACKEND_DIR),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"{args} failed:\n{proc.stdout}\n{proc.stderr}"

    _run_alembic("upgrade", "0014_p2_m2_student_capture")
    _run_alembic("upgrade", "0015_p2_m3_extension_tokens")
    _run_alembic("downgrade", "0014_p2_m2_student_capture")
    _run_alembic("upgrade", "0015_p2_m3_extension_tokens")

    async with bind.connect() as conn:
        rev = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
    assert rev == "0015_p2_m3_extension_tokens"
    _run_alembic("upgrade", "head")


@pytest.mark.asyncio
async def test_extension_token_lifecycle_strict_isolation_and_origin_csrf(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Verify token lifecycle, IDOR, cookie/Bearer separation, origin/CSRF, and capture flow."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    sf = async_sessionmaker(bind=bind, expire_on_commit=False)

    user_a = await _seed_student(sf, email="ext.a@example.edu", name="Student A")
    user_b = await _seed_student(sf, email="ext.b@example.edu", name="Student B")

    # Log in as User A (cookie session).
    login_a = await pg_client.post(
        "/api/v1/auth/login",
        json={"email": user_a.email, "password": "StudentPass!2026"},
        headers=CSRF_HEADER,
    )
    assert login_a.status_code == 200

    # Mint an extension token as User A via cookie + CSRF route.
    mint_resp = await pg_client.post(
        "/api/v1/extension-tokens",
        json={"name": "Laptop Chrome"},
        headers=CSRF_HEADER,
    )
    assert mint_resp.status_code == 201
    minted = mint_resp.json()
    raw_token = minted["raw_token"]
    token_id = minted["token"]["id"]
    assert raw_token.startswith("gsw_ext_")
    assert minted["token"]["scopes"] == ["capture:write"]

    # Token is stored SHA-256 hashed at rest, never plaintext.
    async with sf() as db:
        row = (
            await db.execute(select(ExtensionToken).where(ExtensionToken.id == uuid.UUID(token_id)))
        ).scalar_one()
        assert row.token_hash == hash_token(raw_token)
        assert raw_token not in row.token_hash
        assert row.last_used_at is None

    # 1) Session cookies MUST NOT authenticate extension capture endpoints!
    for method, path, body in (
        ("GET", "/api/v1/extension/captures/status", None),
        (
            "POST",
            "/api/v1/extension/captures/preview",
            {
                "pasted_text": (
                    "Backend Intern at Acme Bengaluru with Python FastAPI PostgreSQL for 2027."
                ),
                "apply_url": "https://unstop.com/internships/ext-cookie-block-1",
            },
        ),
        (
            "POST",
            "/api/v1/extension/captures",
            {
                "title": "Should Fail",
                "company": "Acme",
                "description_text": "Python FastAPI internship in Bengaluru 2027 batch.",
            },
        ),
    ):
        cookie_only = await pg_client.request(
            method,
            path,
            json=body,
            headers={**CSRF_HEADER, "Origin": DEV_EXTENSION_ORIGIN},
        )
        assert cookie_only.status_code == 401

    # Log out so cookies are cleared before testing Bearer-only isolation.
    await pg_client.post("/api/v1/auth/logout", headers=CSRF_HEADER)

    ext_headers = {
        "Authorization": f"Bearer {raw_token}",
        "X-Requested-With": "GetSwydd",
        "Origin": DEV_EXTENSION_ORIGIN,
    }

    # 2) Extension Bearer tokens MUST NOT work on non-extension routes (web /captures etc.)!
    bearer_with_web_origin = {
        "Authorization": f"Bearer {raw_token}",
        "X-Requested-With": "GetSwydd",
        "Origin": "http://localhost:3000",
    }
    for method, path, body in (
        (
            "POST",
            "/api/v1/captures/preview",
            {"pasted_text": "Python FastAPI backend intern role at TestCorp Bengaluru 2027."},
        ),
        (
            "POST",
            "/api/v1/captures",
            {
                "title": "Blocked",
                "company": "TestCorp",
                "description_text": "Python FastAPI backend internship role at TestCorp Bengaluru.",
            },
        ),
        ("GET", "/api/v1/matches", None),
        ("GET", "/api/v1/jobs/saved", None),
        ("GET", "/api/v1/me/export", None),
        ("GET", "/api/v1/extension-tokens", None),
        ("POST", "/api/v1/extension-tokens", {"name": "Nested"}),
    ):
        bearer_only = await pg_client.request(
            method, path, json=body, headers=bearer_with_web_origin
        )
        assert bearer_only.status_code == 401, (
            f"Expected 401 for {method} {path}, got {bearer_only.status_code}: {bearer_only.text}"
        )

    # 2b) Extension origin is rejected on cookie-CSRF mutating web routes even if Origin is sent.
    ext_origin_web_mut = await pg_client.post(
        "/api/v1/extension-tokens",
        json={"name": "BlockedByOrigin"},
        headers={**CSRF_HEADER, "Origin": DEV_EXTENSION_ORIGIN},
    )
    assert ext_origin_web_mut.status_code == 403

    # 3) CSRF + Exact Origin enforcement on extension routes (no weakening):
    no_csrf = await pg_client.post(
        "/api/v1/extension/captures/preview",
        json={"pasted_text": "Python FastAPI backend internship at TestCorp Bengaluru."},
        headers={"Authorization": f"Bearer {raw_token}", "Origin": DEV_EXTENSION_ORIGIN},
    )
    assert no_csrf.status_code == 403

    for bad_origin in (
        "https://evil.example",
        "http://localhost:3000",
        "chrome-extension://aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    ):
        bad_orig_resp = await pg_client.get(
            "/api/v1/extension/captures/status",
            headers={"Authorization": f"Bearer {raw_token}", "Origin": bad_origin},
        )
        assert bad_orig_resp.status_code == 403

    # CORS preflight matches pinned dev extension origin and omits unknown ones.
    preflight_ok = await pg_client.options(
        "/api/v1/extension/captures/preview",
        headers={
            "Origin": DEV_EXTENSION_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type,x-requested-with",
        },
    )
    assert preflight_ok.status_code == 200
    assert preflight_ok.headers.get("access-control-allow-origin") == DEV_EXTENSION_ORIGIN

    # 4) Valid extension flow: status -> preview -> policy block -> confirm -> last_used stamped
    status_resp = await pg_client.get("/api/v1/extension/captures/status", headers=ext_headers)
    assert status_resp.status_code == 200
    assert status_resp.json()["connected"] is True
    assert status_resp.json()["user_display_name"] == "Student A"
    assert status_resp.json()["captures_remaining_today"] == 10

    refused_resp = await pg_client.post(
        "/api/v1/extension/captures/preview",
        json={
            "pasted_text": "Python Backend Intern in Bengaluru with FastAPI and PostgreSQL.",
            "apply_url": "https://internshala.com/internship/detail/backend-123",
        },
        headers=ext_headers,
    )
    assert refused_resp.status_code == 403

    preview_resp = await pg_client.post(
        "/api/v1/extension/captures/preview",
        json={
            "pasted_text": (
                "Distributed Systems Intern\n"
                "Company: RiverMesh Labs\n"
                "Location: Bengaluru (Hybrid)\n"
                "Stipend: Rs 35,000/month\n"
                "Deadline: 2026-12-28\n"
                "Skills: Python, FastAPI, PostgreSQL."
            ),
            "apply_url": "https://unstop.com/internships/rivermesh-labs-456",
        },
        headers=ext_headers,
    )
    assert preview_resp.status_code == 200
    preview_data = preview_resp.json()
    assert preview_data["source_label"] == "Source: Unstop"

    confirm_resp = await pg_client.post(
        "/api/v1/extension/captures",
        json={
            "title": preview_data["title"],
            "company": preview_data["company"],
            "location": preview_data["location"],
            "is_remote": preview_data["is_remote"],
            "opportunity_type": preview_data["opportunity_type"],
            "apply_url": preview_data["apply_url"],
            "description_text": preview_data["description_text"],
            "deadline": preview_data["deadline"],
            "required_skills": preview_data["required_skills"],
            "preferred_skills": preview_data["preferred_skills"],
            "auto_save": True,  # Intentionally forced False server-side in P2-M3
        },
        headers=ext_headers,
    )
    assert confirm_resp.status_code == 201
    created_job_id = uuid.UUID(confirm_resp.json()["job_id"])
    assert confirm_resp.json()["saved_to_tracker"] is False
    assert confirm_resp.json()["visibility"] == "private"

    async with sf() as db:
        job_row = (await db.execute(select(Job).where(Job.id == created_job_id))).scalar_one()
        assert job_row.owner_user_id == user_a.id
        assert job_row.source_label == "Source: Unstop"
        tok_row = (
            await db.execute(select(ExtensionToken).where(ExtensionToken.id == uuid.UUID(token_id)))
        ).scalar_one()
        assert tok_row.last_used_at is not None

    # 5) User B cannot revoke User A's token (404 IDOR check) & cannot access private job.
    await pg_client.post(
        "/api/v1/auth/login",
        json={"email": user_b.email, "password": "StudentPass!2026"},
        headers=CSRF_HEADER,
    )
    idor_revoke = await pg_client.delete(
        f"/api/v1/extension-tokens/{token_id}", headers=CSRF_HEADER
    )
    assert idor_revoke.status_code == 404
    idor_job = await pg_client.get(f"/api/v1/jobs/{created_job_id}")
    assert idor_job.status_code == 404

    # 6) User A revokes token in Settings API -> extension bearer token fails immediately with 401.
    await pg_client.post(
        "/api/v1/auth/login",
        json={"email": user_a.email, "password": "StudentPass!2026"},
        headers=CSRF_HEADER,
    )
    revoke_ok = await pg_client.delete(f"/api/v1/extension-tokens/{token_id}", headers=CSRF_HEADER)
    assert revoke_ok.status_code == 200
    assert revoke_ok.json()["is_active"] is False

    # Export still excludes sensitive extension tokens while including User A's private job.
    export_resp = await pg_client.get("/api/v1/me/export")
    assert export_resp.status_code == 200
    export_json = export_resp.json()
    assert raw_token not in str(export_json)
    assert str(created_job_id) in [j["id"] for j in export_json["captured_jobs"]]

    await pg_client.post("/api/v1/auth/logout", headers=CSRF_HEADER)
    after_revoke = await pg_client.get("/api/v1/extension/captures/status", headers=ext_headers)
    assert after_revoke.status_code == 401


@pytest.mark.asyncio
async def test_extension_token_max_cap_expiry_scope_and_account_delete_cascade(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Enforce max active tokens, expired/wrong-scope rejection, and DELETE /me cascade."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    sf = async_sessionmaker(bind=bind, expire_on_commit=False)
    user = await _seed_student(sf, email="ext.cap@example.edu", name="Cap Student")

    await pg_client.post(
        "/api/v1/auth/login",
        json={"email": user.email, "password": "StudentPass!2026"},
        headers=CSRF_HEADER,
    )

    max_tokens = get_settings().extension_max_active_tokens
    created_ids: list[str] = []
    for idx in range(max_tokens):
        resp = await pg_client.post(
            "/api/v1/extension-tokens",
            json={"name": f"Device {idx}"},
            headers=CSRF_HEADER,
        )
        assert resp.status_code == 201
        created_ids.append(resp.json()["token"]["id"])

    over_cap = await pg_client.post(
        "/api/v1/extension-tokens",
        json={"name": "Device Overflow"},
        headers=CSRF_HEADER,
    )
    assert over_cap.status_code == 429

    # Insert an expired token directly and verify rejection.
    expired_raw = "gsw_ext_expired_test_token_value_123456"
    async with sf() as db, db.begin():
        db.add(
            ExtensionToken(
                user_id=user.id,
                name="Expired",
                token_prefix=expired_raw[:16],
                token_hash=hash_token(expired_raw),
                scopes=["capture:write"],
                expires_at=datetime.now(UTC) - timedelta(hours=1),
            )
        )

    expired_resp = await pg_client.get(
        "/api/v1/extension/captures/status",
        headers={
            "Authorization": f"Bearer {expired_raw}",
            "Origin": DEV_EXTENSION_ORIGIN,
        },
    )
    assert expired_resp.status_code == 401

    # Account deletion cascades and removes all extension_tokens.
    del_resp = await pg_client.request(
        "DELETE",
        "/api/v1/me",
        json={"password": "StudentPass!2026", "confirmation": "DELETE"},
        headers=CSRF_HEADER,
    )
    assert del_resp.status_code == 200

    async with sf() as db:
        rem = (
            (await db.execute(select(ExtensionToken).where(ExtensionToken.user_id == user.id)))
            .scalars()
            .all()
        )
        assert rem == []


@pytest.mark.asyncio
async def test_confirm_capture_and_saved_cards_expose_filter_reason_and_omit_when_matched(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Expose friendly filter rejection reason on unmatched capture + /saved, else None."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    sf = async_sessionmaker(bind=bind, expire_on_commit=False)

    user = await _seed_student(sf, email="filter.reason@example.edu", name="Filter Student")
    async with sf() as db, db.begin():
        pref = (
            await db.execute(select(Preference).where(Preference.user_id == user.id))
        ).scalar_one()
        pref.locations = ["Bengaluru"]
        pref.remote_ok = True
        pref.min_stipend_inr = 25_000
        pref.opportunity_types = ["internship", "job"]

    await pg_client.post(
        "/api/v1/auth/login",
        json={"email": user.email, "password": "StudentPass!2026"},
        headers=CSRF_HEADER,
    )
    mint = await pg_client.post(
        "/api/v1/extension-tokens",
        json={"name": "Filter Check"},
        headers=CSRF_HEADER,
    )
    assert mint.status_code == 201
    ext_token = mint.json()["raw_token"]
    ext_headers = {
        "Authorization": f"Bearer {ext_token}",
        "X-Requested-With": "GetSwydd",
        "Origin": DEV_EXTENSION_ORIGIN,
    }

    # 1) Web capture rejected by location preference (Mumbai onsite while user wants Bengaluru)
    rejected_loc = await pg_client.post(
        "/api/v1/captures",
        json={
            "title": "Backend Intern Mumbai",
            "company": "CoastLabs",
            "location": "Mumbai",
            "is_remote": False,
            "opportunity_type": "internship",
            "apply_url": "https://unstop.com/internships/coastlabs-mumbai-1",
            "description_text": "Python FastAPI backend internship in Mumbai with PostgreSQL.",
            "stipend_min": 30000,
            "stipend_max": 35000,
            "currency": "INR",
            "compensation_period": "monthly",
            "required_skills": ["Python", "FastAPI", "PostgreSQL"],
            "auto_save": True,
        },
        headers=CSRF_HEADER,
    )
    assert rejected_loc.status_code == 201
    loc_data = rejected_loc.json()
    assert loc_data["matched_immediately"] is False
    assert loc_data["filter_rejection_reason"] == "location_mismatch"
    assert (
        loc_data["filter_rejection_message"] == CAPTURE_FILTER_REASON_MESSAGES["location_mismatch"]
    )

    # 2) Extension capture rejected by stipend floor
    rejected_stipend = await pg_client.post(
        "/api/v1/extension/captures",
        json={
            "title": "Low Stipend Backend Intern",
            "company": "TinyStipendLabs",
            "location": "Bengaluru",
            "is_remote": False,
            "opportunity_type": "internship",
            "apply_url": "https://unstop.com/internships/tinystipend-2",
            "description_text": "Python FastAPI PostgreSQL internship in Bengaluru.",
            "stipend_min": 5000,
            "stipend_max": 8000,
            "currency": "INR",
            "compensation_period": "monthly",
            "required_skills": ["Python", "FastAPI", "PostgreSQL"],
            "auto_save": False,
        },
        headers=ext_headers,
    )
    assert rejected_stipend.status_code == 201
    stipend_data = rejected_stipend.json()
    assert stipend_data["matched_immediately"] is False
    assert stipend_data["filter_rejection_reason"] == "stipend_below_min"
    assert (
        stipend_data["filter_rejection_message"]
        == CAPTURE_FILTER_REASON_MESSAGES["stipend_below_min"]
    )

    # 3) Matching capture shows NO rejection reason or message
    matched_cap = await pg_client.post(
        "/api/v1/captures",
        json={
            "title": "Matched Backend Intern Bengaluru",
            "company": "BengaluruMesh",
            "location": "Bengaluru",
            "is_remote": False,
            "opportunity_type": "internship",
            "apply_url": "https://unstop.com/internships/bengalurumesh-3",
            "description_text": "Python FastAPI PostgreSQL internship in Bengaluru for 2027 batch.",
            "stipend_min": 35000,
            "stipend_max": 45000,
            "currency": "INR",
            "compensation_period": "monthly",
            "required_skills": ["Python", "FastAPI", "PostgreSQL"],
            "auto_save": True,
        },
        headers=CSRF_HEADER,
    )
    assert matched_cap.status_code == 201
    matched_data = matched_cap.json()
    assert matched_data["matched_immediately"] is True
    assert matched_data["filter_rejection_reason"] is None
    assert matched_data["filter_rejection_message"] is None

    # Saved workspace shows filter chip for Mumbai role and NONE for the matched role!
    saved_resp = await pg_client.get("/api/v1/jobs/saved")
    assert saved_resp.status_code == 200
    saved_by_id = {item["job"]["id"]: item for item in saved_resp.json()["items"]}

    unmatched_saved = saved_by_id[loc_data["job_id"]]
    assert unmatched_saved["match_score"] is None
    assert unmatched_saved["filter_rejection_reason"] == "location_mismatch"
    assert (
        unmatched_saved["filter_rejection_message"]
        == CAPTURE_FILTER_REASON_MESSAGES["location_mismatch"]
    )

    matched_saved = saved_by_id[matched_data["job_id"]]
    assert matched_saved["match_score"] is not None
    assert matched_saved["filter_rejection_reason"] is None
    assert matched_saved["filter_rejection_message"] is None
