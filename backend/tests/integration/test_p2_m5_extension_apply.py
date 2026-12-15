"""Postgres integration tests for P2-M5 Apply Kit scopes, shared budget ledger & confirm log."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from app.apply_kit.semantic_matcher import APPLY_SEMANTIC_POOL_KEY, clear_semantic_match_cache
from app.core.config import DEV_EXTENSION_ORIGIN, get_settings
from app.core.security import hash_password
from app.db.models.application import Application, ApplicationApprovalLog
from app.db.models.job import Job, JobSource
from app.db.models.match import UserJobStatus
from app.db.models.profile import LLMDailyBudget, Profile, ProfileSkill
from app.db.models.resume import Resume
from app.db.models.user import ExtensionToken, User
from app.db.session import validate_test_database_name
from app.llm.fake_client import FakeLLMClient
from app.llm.router import LLMRouter
from app.services.extension_apply_service import ExtensionApplyService
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[2]
CSRF_HEADER = {"X-Requested-With": "GetSwydd"}
EXT_ORIGIN_HEADER = {
    "Origin": DEV_EXTENSION_ORIGIN,
    "X-Requested-With": "GetSwydd",
}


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


async def _seed_user_and_lever_job(
    sf: async_sessionmaker[AsyncSession],
    *,
    email: str,
    name: str,
    lever_id: str = "99887766",
) -> tuple[User, Job]:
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
            file_sha256="3" * 64,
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
                "contact": {"links": {"github": "https://github.com/hero-m5"}},
            },
            profile_text="B.Tech CSE 2027 student with Python FastAPI PostgreSQL",
            confirmed_by_user=True,
            confirmed_at=now,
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
                evidence="Python",
                source="explicit",
                confidence=0.95,
                user_confirmed=True,
            )
        )

        src = (
            await db.execute(select(JobSource).where(JobSource.kind == "lever"))
        ).scalar_one_or_none()
        if src is None:
            src = JobSource(
                id=uuid.uuid4(),
                name="lever:paytm-m5",
                kind="lever",
                base_url="https://jobs.lever.co/paytm",
                enabled=True,
            )
            db.add(src)
            await db.flush()

        job = Job(
            id=uuid.uuid4(),
            source_id=src.id,
            external_id=f"lv-{uuid.uuid4().hex[:8]}",
            canonical_key=f"ck-lv-{uuid.uuid4().hex[:8]}",
            title="Software Engineer Intern",
            company="Paytm",
            opportunity_type="internship",
            location="Bengaluru",
            eligibility_json={"india_eligible": True},
            description_text="Python FastAPI internship",
            apply_url=f"https://jobs.lever.co/paytm/{lever_id}",
            origin="official_api",
            source_label="Lever",
            visibility="shared",
            content_hash=uuid.uuid4().hex,
            first_seen_at=now,
            last_seen_at=now,
            is_active=True,
        )
        db.add(job)
        return user, job


@pytest.mark.asyncio
async def test_alembic_0018_upgrade_and_downgrade_reversible(
    db_session: AsyncSession,
) -> None:
    """Migration 0018 expands extension scopes + token budget columns cleanly and downgrades."""
    settings = get_settings()
    test_db_url = settings.test_database_url
    validate_test_database_name(test_db_url)
    env = {**os.environ, "DATABASE_URL": test_db_url}

    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    await db_session.close()
    await bind.dispose()

    async with bind.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))

    try:
        _run_alembic_sync(env, "upgrade", "0017_p2_m4b_apply_kit")
        _run_alembic_sync(env, "upgrade", "0018_p2_m5_extension_apply")

        async with bind.begin() as conn:
            uid = uuid.uuid4()
            await conn.execute(
                text(
                    "INSERT INTO users "
                    "(id, email, password_hash, full_name, timezone, consent_version, consent_at) "
                    "VALUES (:uid, 'mig18@example.edu', 'hash', 'Mig User', 'Asia/Kolkata', "
                    "'2026-12-15-v3', NOW())"
                ),
                {"uid": uid},
            )
            await conn.execute(
                text(
                    "INSERT INTO extension_tokens "
                    "(user_id, name, token_prefix, token_hash, scopes, expires_at) "
                    "VALUES (:uid, 'T1', 'gsw_ext_m18', :th, "
                    "ARRAY['capture:write','apply:read','apply:confirm']::text[], "
                    "NOW() + INTERVAL '30 days')"
                ),
                {"uid": uid, "th": "h" * 64},
            )
            cols = (
                (
                    await conn.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_name = 'llm_daily_budgets' "
                            "AND column_name IN ('reserved_tokens', 'spent_tokens') "
                            "ORDER BY column_name"
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert list(cols) == ["reserved_tokens", "spent_tokens"]

        _run_alembic_sync(env, "downgrade", "0017_p2_m4b_apply_kit")
        async with bind.connect() as conn:
            rev = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
        assert rev == "0017_p2_m4b_apply_kit"
    finally:
        _run_alembic_sync(env, "upgrade", "head")


@pytest.mark.asyncio
async def test_extension_apply_scopes_expiry_isolation_payload_and_confirm_flow(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Verify least-privilege defaults (90d vs 30d), scope separation, no-store, and confirm."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    sf = async_sessionmaker(bind=bind, expire_on_commit=False)

    user_a, lever_job = await _seed_user_and_lever_job(
        sf, email="extapply.a@example.edu", name="Aarav Mehta"
    )
    user_b, _ = await _seed_user_and_lever_job(
        sf,
        email="extapply.b@example.edu",
        name="Beta Student",
        lever_id="55443322",
    )

    pg_client.cookies.clear()
    login_a = await pg_client.post(
        "/api/v1/auth/login",
        json={"email": user_a.email, "password": "StudentPass!2026"},
        headers=CSRF_HEADER,
    )
    assert login_a.status_code == 200

    # Save encrypted Apply Kit answers for User A
    ans_resp = await pg_client.put(
        "/api/v1/apply-answers",
        json={
            "consent_accepted": True,
            "consent_version": "2026-12-15-v3",
            "phone": "+91 98765 11223",
            "mailing_address": "14 Church St, Bengaluru 560001",
            "city": "Bengaluru",
            "postal_code": "560001",
            "work_authorization": "india_authorized",
            "notice_period_days": 0,
            "custom_answers": [
                {
                    "question_label": "Why backend engineering?",
                    "answer_text": "Built resilient Postgres systems.",
                }
            ],
        },
        headers=CSRF_HEADER,
    )
    assert ans_resp.status_code == 200

    # 1. Mint capture-only default token -> defaults to ['capture:write'] and 90-day expiry
    cap_mint = await pg_client.post(
        "/api/v1/extension-tokens",
        json={"name": "Capture Only"},
        headers=CSRF_HEADER,
    )
    assert cap_mint.status_code == 201
    cap_tok = cap_mint.json()["raw_token"]
    assert cap_mint.json()["token"]["scopes"] == ["capture:write"]
    cap_exp = datetime.fromisoformat(cap_mint.json()["token"]["expires_at"])
    cap_created = datetime.fromisoformat(cap_mint.json()["token"]["created_at"])
    assert 89 <= (cap_exp - cap_created).days <= 90

    # 2. Mint Apply Kit-enabled token -> defaults to 30-day expiry (plus explicit 90-day option)
    apply_mint_30 = await pg_client.post(
        "/api/v1/extension-tokens",
        json={"name": "Apply Kit 30d", "scopes": ["apply:read", "apply:confirm"]},
        headers=CSRF_HEADER,
    )
    assert apply_mint_30.status_code == 201
    apply_tok = apply_mint_30.json()["raw_token"]
    assert set(apply_mint_30.json()["token"]["scopes"]) == {"apply:read", "apply:confirm"}
    app_exp = datetime.fromisoformat(apply_mint_30.json()["token"]["expires_at"])
    app_created = datetime.fromisoformat(apply_mint_30.json()["token"]["created_at"])
    assert 29 <= (app_exp - app_created).days <= 30

    apply_mint_90 = await pg_client.post(
        "/api/v1/extension-tokens",
        json={
            "name": "Apply Kit 90d",
            "scopes": ["capture:write", "apply:read", "apply:confirm"],
            "expires_days": 90,
        },
        headers=CSRF_HEADER,
    )
    assert apply_mint_90.status_code == 201
    assert (
        datetime.fromisoformat(apply_mint_90.json()["token"]["expires_at"])
        - datetime.fromisoformat(apply_mint_90.json()["token"]["created_at"])
    ).days >= 89

    # Clear web session cookies: all extension calls run purely on Bearer tokens
    pg_client.cookies.clear()

    # capture:write-only token CANNOT access ANY Apply Kit endpoint (403)
    apply_kit_checks: list[tuple[str, str, dict[str, str] | None, dict[str, Any] | None]] = [
        (
            "GET",
            "/api/v1/extension/apply-kit/resolve",
            {"tab_url": "https://jobs.lever.co/paytm/99887766/apply"},
            None,
        ),
        (
            "POST",
            "/api/v1/extension/apply-kit/payload",
            None,
            {"target_url": "https://jobs.lever.co/paytm/99887766/apply"},
        ),
        (
            "POST",
            "/api/v1/extension/apply-kit/semantic-match",
            None,
            {
                "target_url": "https://jobs.lever.co/paytm/99887766/apply",
                "fields": [
                    {
                        "field_id": "f1",
                        "label": "GitHub",
                        "input_type": "url",
                        "tag_name": "input",
                    }
                ],
            },
        ),
        (
            "POST",
            "/api/v1/extension/apply-kit/confirm-submitted",
            None,
            {
                "job_id": str(lever_job.id),
                "target_url": "https://jobs.lever.co/paytm/99887766/apply",
                "confirmed_review": True,
                "explicit_consent_version": "2026-12-15-v3",
            },
        ),
    ]
    for method, ep, params, body in apply_kit_checks:
        cap_denied = await pg_client.request(
            method,
            ep,
            headers={**EXT_ORIGIN_HEADER, "Authorization": f"Bearer {cap_tok}"},
            params=params,
            json=body,
        )
        assert cap_denied.status_code == 403, f"Expected 403 for capture token on {ep}"

    # apply:read+confirm token (without capture:write) works on /extension/status (200),
    # CANNOT call capture endpoints (403), and CANNOT access ANY normal web route (401)
    status_ok = await pg_client.get(
        "/api/v1/extension/status",
        headers={**EXT_ORIGIN_HEADER, "Authorization": f"Bearer {apply_tok}"},
    )
    assert status_ok.status_code == 200
    assert set(status_ok.json()["scopes"]) == {"apply:read", "apply:confirm"}

    cap_scope_denied = await pg_client.post(
        "/api/v1/extension/captures/preview",
        json={"pasted_text": "Role: Backend Intern at Razorpay Bengaluru " * 5},
        headers={**EXT_ORIGIN_HEADER, "Authorization": f"Bearer {apply_tok}"},
    )
    assert cap_scope_denied.status_code == 403

    web_checks: list[tuple[str, str, dict[str, Any] | None]] = [
        ("GET", "/api/v1/apply-answers", None),
        ("GET", "/api/v1/me", None),
        ("GET", f"/api/v1/jobs/{lever_job.id}", None),
        ("GET", "/api/v1/matches", None),
        ("GET", "/api/v1/extension-tokens", None),
        ("POST", "/api/v1/captures", {"title": "X", "company": "Y", "description_text": "Z" * 90}),
    ]
    for method, web_ep, body in web_checks:
        web_denied = await pg_client.request(
            method,
            web_ep,
            headers={"Authorization": f"Bearer {apply_tok}", **CSRF_HEADER},
            json=body,
        )
        assert web_denied.status_code == 401, f"Expected 401 for extension token on {web_ep}"

    # Missing X-Requested-With fails on POST
    csrf_denied = await pg_client.post(
        "/api/v1/extension/apply-kit/payload",
        json={"target_url": "https://jobs.lever.co/paytm/99887766/apply"},
        headers={"Origin": DEV_EXTENSION_ORIGIN, "Authorization": f"Bearer {apply_tok}"},
    )
    assert csrf_denied.status_code == 403

    # /resolve matches existing Lever posting even on '/apply' URL with ZERO PII returned
    resolved = await pg_client.get(
        "/api/v1/extension/apply-kit/resolve",
        params={"tab_url": "https://jobs.lever.co/paytm/99887766/apply"},
        headers={**EXT_ORIGIN_HEADER, "Authorization": f"Bearer {apply_tok}"},
    )
    assert resolved.status_code == 200
    assert resolved.headers.get("cache-control") == "no-store"
    res_body = resolved.json()
    assert res_body["supported"] is True
    assert res_body["site_family"] == "lever"
    assert res_body["job_matched"] is True
    assert res_body["job_id"] == str(lever_job.id)
    assert "98765" not in str(res_body)
    assert "Church St" not in str(res_body)

    # Generic HTTPS site returns supported=False cleanly on /resolve & 403 on /payload
    unsupported = await pg_client.get(
        "/api/v1/extension/apply-kit/resolve",
        params={"tab_url": "https://careers.arbitrary.example/apply"},
        headers={**EXT_ORIGIN_HEADER, "Authorization": f"Bearer {apply_tok}"},
    )
    assert unsupported.status_code == 200
    assert unsupported.json()["supported"] is False

    payload_refused = await pg_client.post(
        "/api/v1/extension/apply-kit/payload",
        json={"target_url": "https://careers.arbitrary.example/apply"},
        headers={**EXT_ORIGIN_HEADER, "Authorization": f"Bearer {apply_tok}"},
    )
    assert payload_refused.status_code == 403

    # /payload omits sensitive phone/address unless explicitly requested
    p_non_sens = await pg_client.post(
        "/api/v1/extension/apply-kit/payload",
        json={
            "target_url": "https://jobs.lever.co/paytm/99887766/apply",
            "include_sensitive_contact": False,
        },
        headers={**EXT_ORIGIN_HEADER, "Authorization": f"Bearer {apply_tok}"},
    )
    assert p_non_sens.status_code == 200
    assert p_non_sens.headers.get("cache-control") == "no-store"
    assert p_non_sens.json()["first_name"] == "Aarav"
    assert p_non_sens.json()["last_name"] == "Mehta"
    assert p_non_sens.json()["phone"] is None
    assert p_non_sens.json()["mailing_address"] is None
    assert p_non_sens.json()["custom_answers"] == []

    p_sens = await pg_client.post(
        "/api/v1/extension/apply-kit/payload",
        json={
            "target_url": "https://jobs.lever.co/paytm/99887766/apply",
            "include_sensitive_contact": True,
        },
        headers={**EXT_ORIGIN_HEADER, "Authorization": f"Bearer {apply_tok}"},
    )
    assert p_sens.status_code == 200
    assert p_sens.json()["phone"] == "+91 98765 11223"
    assert p_sens.json()["mailing_address"] == "14 Church St, Bengaluru 560001"
    assert len(p_sens.json()["custom_answers"]) == 1

    # Decision 2: /confirm-submitted refuses nonexistent/unsaved job_id cleanly (no auto-create)
    unsaved_confirm = await pg_client.post(
        "/api/v1/extension/apply-kit/confirm-submitted",
        json={
            "job_id": str(uuid.uuid4()),
            "target_url": "https://jobs.lever.co/paytm/99887766/apply",
            "confirmed_review": True,
            "explicit_consent_version": "2026-12-15-v3",
            "checked_keys": ["full_name", "email"],
        },
        headers={**EXT_ORIGIN_HEADER, "Authorization": f"Bearer {apply_tok}"},
    )
    assert unsaved_confirm.status_code == 404
    assert unsaved_confirm.json()["error"]["code"] == "JOB_NOT_SAVED_REQUIRED"

    # Also verify private job of User A cannot be confirmed by User B (IDOR)
    async with sf() as db, db.begin():
        cap_src = (
            await db.execute(select(JobSource).where(JobSource.kind == "user_capture"))
        ).scalar_one_or_none()
        if cap_src is None:
            cap_src = JobSource(
                id=uuid.uuid4(),
                name="user_capture",
                kind="user_capture",
                base_url="https://app.getswydd.local/capture",
                enabled=True,
            )
            db.add(cap_src)
            await db.flush()
        priv_job = Job(
            id=uuid.uuid4(),
            source_id=cap_src.id,
            external_id=f"p-{uuid.uuid4().hex[:8]}",
            canonical_key=f"ck-p-{uuid.uuid4().hex[:8]}",
            title="Private Intern",
            company="Stealth",
            opportunity_type="internship",
            description_text="Private job",
            apply_url="https://jobs.lever.co/stealth/1",
            origin="user_capture",
            visibility="private",
            owner_user_id=user_a.id,
            content_hash=uuid.uuid4().hex,
            first_seen_at=datetime.now(UTC),
            last_seen_at=datetime.now(UTC),
            is_active=True,
        )
        db.add(priv_job)
        await db.flush()
        priv_id = priv_job.id

    # Valid /confirm-submitted on saved Lever job -> extension_autofill_confirmed HMAC log
    confirm_ok = await pg_client.post(
        "/api/v1/extension/apply-kit/confirm-submitted",
        json={
            "job_id": str(lever_job.id),
            "target_url": "https://jobs.lever.co/paytm/99887766/apply",
            "confirmed_review": True,
            "explicit_consent_version": "2026-12-15-v3",
            "checked_keys": ["full_name", "email", "phone"],
            "ai_approved_keys": ["github_url"],
            "note": "Submitted via Lever Chrome popup",
        },
        headers={**EXT_ORIGIN_HEADER, "Authorization": f"Bearer {apply_tok}"},
    )
    assert confirm_ok.status_code == 200
    c_body = confirm_ok.json()
    assert c_body["status"] == "submitted"
    assert c_body["user_job_status"] == "applied"
    assert c_body["approval_log"]["event_type"] == "extension_autofill_confirmed"
    assert len(c_body["approval_log"]["payload_hmac_sha256"]) == 64

    async with sf() as db:
        ujs = (
            await db.execute(
                select(UserJobStatus).where(
                    UserJobStatus.user_id == user_a.id,
                    UserJobStatus.job_id == lever_job.id,
                )
            )
        ).scalar_one()
        assert ujs.status == "applied"
        app_row = (
            await db.execute(
                select(Application).where(
                    Application.user_id == user_a.id, Application.job_id == lever_job.id
                )
            )
        ).scalar_one()
        assert app_row.status == "submitted"
        log_row = (
            await db.execute(
                select(ApplicationApprovalLog).where(
                    ApplicationApprovalLog.application_id == app_row.id
                )
            )
        ).scalar_one()
        assert log_row.event_type == "extension_autofill_confirmed"

    # IDOR check: User B's apply token gets 404 confirming User A's private job
    pg_client.cookies.clear()
    await pg_client.post(
        "/api/v1/auth/login",
        json={"email": user_b.email, "password": "StudentPass!2026"},
        headers=CSRF_HEADER,
    )
    b_mint = await pg_client.post(
        "/api/v1/extension-tokens",
        json={"name": "Beta Ext", "scopes": ["apply:read", "apply:confirm"]},
        headers=CSRF_HEADER,
    )
    b_tok = b_mint.json()["raw_token"]
    pg_client.cookies.clear()
    b_idor = await pg_client.post(
        "/api/v1/extension/apply-kit/confirm-submitted",
        json={
            "job_id": str(priv_id),
            "target_url": "https://jobs.lever.co/stealth/1",
            "confirmed_review": True,
            "explicit_consent_version": "2026-12-15-v3",
        },
        headers={**EXT_ORIGIN_HEADER, "Authorization": f"Bearer {b_tok}"},
    )
    assert b_idor.status_code == 404

    # Silence unused import check cleanly
    assert ExtensionToken is not None


@pytest.mark.asyncio
async def test_semantic_match_enforces_15k_postgres_reservation_ledger(
    db_session: AsyncSession,
) -> None:
    """Shared PostgreSQL reservation ledger tracks spent_tokens and blocks overflow past 15K."""
    clear_semantic_match_cache()
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    sf = async_sessionmaker(bind=bind, expire_on_commit=False)

    user_a, _ = await _seed_user_and_lever_job(
        sf, email="budget.m5@example.edu", name="Budget Student"
    )
    settings = get_settings().model_copy(
        update={
            "llm_primary_provider": "fake",
            "apply_semantic_match_provider": "groq",
            "apply_semantic_daily_llm_tokens": 15_000,
        }
    )
    fake_router = LLMRouter(settings, primary=FakeLLMClient(settings), disable_fallback=True)
    svc = ExtensionApplyService(
        session_factory=sf,
        settings=settings,
        router_override=fake_router,
    )
    from app.schemas.apply_kit_extension import SemanticFieldCandidate, SemanticFieldMatchRequest

    res = await svc.semantic_match_fields(
        user_id=user_a.id,
        payload=SemanticFieldMatchRequest(
            target_url="https://jobs.lever.co/paytm/99887766/apply",
            fields=[
                SemanticFieldCandidate(
                    field_id="q1",
                    label="Code repository / GitHub link",
                    input_type="url",
                )
            ],
        ),
    )
    assert res.suggestions[0].status == "matched"
    assert res.suggestions[0].suggested_key == "github_url"
    assert res.suggestions[0].requires_review is True

    # Confirm real DB budget row recorded non-zero spent_tokens
    utc_day = datetime.now(UTC).date()
    async with sf() as db, db.begin():
        row = (
            await db.execute(
                select(LLMDailyBudget).where(
                    LLMDailyBudget.utc_day == utc_day,
                    LLMDailyBudget.provider == APPLY_SEMANTIC_POOL_KEY,
                )
            )
        ).scalar_one()
        assert row.spent_tokens > 0
        # Simulate pool saturation near 15,000 limit cleanly
        row.spent_tokens = 14_990

    clear_semantic_match_cache()
    res_saturated = await svc.semantic_match_fields(
        user_id=user_a.id,
        payload=SemanticFieldMatchRequest(
            target_url="https://jobs.lever.co/paytm/99887766/apply",
            fields=[
                SemanticFieldCandidate(
                    field_id="q2",
                    label="Link to project showcase",
                    input_type="url",
                )
            ],
        ),
    )
    assert res_saturated.provider_used == "degraded_manual"
    assert "budget" in (res_saturated.degraded_reason or "").lower()
    assert res_saturated.suggestions[0].status == "manual_only"
