"""Postgres integration & security hardening tests for P2-M7."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from app.core.config import DEV_EXTENSION_ORIGIN, Settings, get_settings
from app.core.security import generate_opaque_token, hash_password, hash_token
from app.db.models.job import Job, JobSource
from app.db.models.preference import Preference
from app.db.models.user import AuthToken, ExtensionPairingCode, ExtensionToken, User
from app.db.session import validate_test_database_name
from httpx import AsyncClient
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[2]
CSRF_HEADER = {"X-Requested-With": "GetSwydd"}
EXT_ORIGIN_HEADERS = {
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


async def _seed_user(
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
        db.add(
            Preference(
                id=uuid.uuid4(),
                user_id=user.id,
                opportunity_types=["internship", "job"],
                desired_roles=["Backend Engineer"],
                locations=["Bengaluru"],
                remote_ok=True,
                min_stipend_inr=20000,
                min_salary_inr=600000,
                graduation_year=2027,
                notification_channels=["inapp"],
            )
        )
        return user


async def _login(client: AsyncClient, email: str) -> None:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StudentPass!2026"},
        headers=CSRF_HEADER,
    )
    assert resp.status_code == 200, resp.text


@pytest.mark.asyncio
async def test_alembic_0020_upgrade_and_downgrade_reversible(
    db_session: AsyncSession,
) -> None:
    """Migration 0020 upgrades cleanly from 0019 and downgrades back cleanly."""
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
        _run_alembic_sync(env, "upgrade", "0019_p2_m6a_gmail_drafts")
        _run_alembic_sync(env, "upgrade", "0020_p2_m7_extension_pairing")
        async with bind.connect() as conn:
            exists = (
                await conn.execute(
                    text(
                        "SELECT EXISTS (SELECT 1 FROM information_schema.tables "
                        "WHERE table_schema = 'public' "
                        "AND table_name = 'extension_pairing_codes')"
                    )
                )
            ).scalar_one()
            assert exists is True

        _run_alembic_sync(env, "downgrade", "0019_p2_m6a_gmail_drafts")
        async with bind.connect() as conn:
            rev = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
            assert rev == "0019_p2_m6a_gmail_drafts"
    finally:
        await bind.dispose()
        _run_alembic_sync(env, "upgrade", "head")


def test_extension_allowed_origins_rejects_wildcards_and_non_extension_origins() -> None:
    """Settings rejects wildcards and malformed EXTENSION_ALLOWED_ORIGINS entries."""
    with pytest.raises(ValidationError):
        Settings(EXTENSION_ALLOWED_ORIGINS="chrome-extension://*")

    with pytest.raises(ValidationError):
        Settings(EXTENSION_ALLOWED_ORIGINS="https://app.example.com")

    valid = Settings(
        EXTENSION_ALLOWED_ORIGINS="chrome-extension://lihlbakgodeimfinabijgafiidaiafgl"
    )
    assert valid.extension_allowed_origins == [
        "chrome-extension://lihlbakgodeimfinabijgafiidaiafgl"
    ]


@pytest.mark.asyncio
async def test_pairing_exchange_lockout_ttl_password_reset_revocation_and_erasure(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Test 8-char pairing, single-use replay/lockout, 7d/14d TTL, pwd reset revoke & delete."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    sf = async_sessionmaker(bind=bind, expire_on_commit=False)

    user_a = await _seed_user(sf, email="m7.pair.a@example.edu", name="Pairing Student")
    await _login(pg_client, "m7.pair.a@example.edu")

    # 1. Mint 8-char single-use pairing code with Apply Kit scopes (7-day token lifetime)
    pair_res = await pg_client.post(
        "/api/v1/extension-tokens/pair",
        json={
            "name": "Paired Browser",
            "scopes": ["capture:write", "apply:read", "apply:confirm"],
        },
        headers=CSRF_HEADER,
    )
    assert pair_res.status_code == 201, pair_res.text
    p_data = pair_res.json()
    raw_code = p_data["pairing_code"]
    assert len(raw_code.replace("-", "")) == 8
    assert p_data["token_expires_days"] == 7
    assert p_data["expires_in_seconds"] == 300

    # Clear cookies — extension exchanges code without cookies!
    pg_client.cookies.clear()

    # Wrong origin rejected (403)
    bad_origin = await pg_client.post(
        "/api/v1/extension/pair/exchange",
        json={"pairing_code": raw_code},
        headers={"Origin": "https://evil.example.com", "X-Requested-With": "GetSwydd"},
    )
    assert bad_origin.status_code == 403

    # Missing CSRF rejected (403)
    no_csrf = await pg_client.post(
        "/api/v1/extension/pair/exchange",
        json={"pairing_code": raw_code},
        headers={"Origin": DEV_EXTENSION_ORIGIN},
    )
    assert no_csrf.status_code == 403

    # Valid exchange succeeds & clears failure counter
    ex_res = await pg_client.post(
        "/api/v1/extension/pair/exchange",
        json={"pairing_code": raw_code.lower()},
        headers=EXT_ORIGIN_HEADERS,
    )
    assert ex_res.status_code == 200, ex_res.text
    ex_data = ex_res.json()
    raw_ext_tok = ex_data["raw_token"]
    assert raw_ext_tok.startswith("gsw_ext_")
    tok_exp = datetime.fromisoformat(ex_data["token"]["expires_at"])
    tok_created = datetime.fromisoformat(ex_data["token"]["created_at"])
    assert 6 <= (tok_exp - tok_created).days <= 7

    # Single-use: replaying the same code fails cleanly (401)
    replay_res = await pg_client.post(
        "/api/v1/extension/pair/exchange",
        json={"pairing_code": raw_code},
        headers=EXT_ORIGIN_HEADERS,
    )
    assert replay_res.status_code == 401
    assert replay_res.json()["error"]["code"] == "INVALID_PAIRING_CODE"

    # Attempt limit & lockout: 4 more failed guesses reach 5 failures -> next hits 429 lockout
    for i in range(4):
        bad = await pg_client.post(
            "/api/v1/extension/pair/exchange",
            json={"pairing_code": f"BADCODE{i}"},
            headers=EXT_ORIGIN_HEADERS,
        )
        assert bad.status_code == 401

    locked = await pg_client.post(
        "/api/v1/extension/pair/exchange",
        json={"pairing_code": "ZZZZ-2222"},
        headers=EXT_ORIGIN_HEADERS,
    )
    assert locked.status_code == 429

    # Issued token works on /extension/captures/status right now
    status_ok = await pg_client.get(
        "/api/v1/extension/captures/status",
        headers={
            **EXT_ORIGIN_HEADERS,
            "Authorization": f"Bearer {raw_ext_tok}",
        },
    )
    assert status_ok.status_code == 200

    # Password reset MUST immediately revoke ALL active extension tokens owned by user_a
    raw_reset = generate_opaque_token()
    now_utc = datetime.now(UTC)
    async with sf() as db, db.begin():
        db.add(
            AuthToken(
                user_id=user_a.id,
                kind="reset_password",
                token_hash=hash_token(raw_reset),
                expires_at=now_utc + timedelta(minutes=30),
            )
        )

    reset_res = await pg_client.post(
        "/api/v1/auth/reset-password",
        json={"token": raw_reset, "new_password": "NewStudentPass!2026"},
        headers=CSRF_HEADER,
    )
    assert reset_res.status_code == 200, reset_res.text

    # Previously active extension token now fails with 401!
    status_revoked = await pg_client.get(
        "/api/v1/extension/captures/status",
        headers={
            **EXT_ORIGIN_HEADERS,
            "Authorization": f"Bearer {raw_ext_tok}",
        },
    )
    assert status_revoked.status_code == 401

    async with sf() as db:
        tok_rows = (
            (await db.execute(select(ExtensionToken).where(ExtensionToken.user_id == user_a.id)))
            .scalars()
            .all()
        )
        assert len(tok_rows) == 1
        assert tok_rows[0].revoked_at is not None

    # Login with new password, create another pairing code, then verify DELETE /me cascades it
    login_new = await pg_client.post(
        "/api/v1/auth/login",
        json={"email": "m7.pair.a@example.edu", "password": "NewStudentPass!2026"},
        headers=CSRF_HEADER,
    )
    assert login_new.status_code == 200
    pair_two = await pg_client.post(
        "/api/v1/extension-tokens/pair",
        json={"name": "Second Device", "scopes": ["capture:write"]},
        headers=CSRF_HEADER,
    )
    assert pair_two.status_code == 201
    assert pair_two.json()["token_expires_days"] == 14

    del_res = await pg_client.request(
        "DELETE",
        "/api/v1/me",
        json={"password": "NewStudentPass!2026", "confirmation": "DELETE"},
        headers=CSRF_HEADER,
    )
    assert del_res.status_code == 200
    async with sf() as verify_db:
        rem_codes = (
            (
                await verify_db.execute(
                    select(ExtensionPairingCode).where(ExtensionPairingCode.user_id == user_a.id)
                )
            )
            .scalars()
            .all()
        )
        assert rem_codes == []


@pytest.mark.asyncio
async def test_capture_and_saved_expose_targeted_rejection_actions(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Confirm non-preference rejections set action='none' while unconfirmed -> 'profile'."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    sf = async_sessionmaker(bind=bind, expire_on_commit=False)

    user = await _seed_user(sf, email="m7.rej@example.edu", name="Rejection Student")
    await _login(pg_client, "m7.rej@example.edu")

    # Confirm a captured job without confirmed profile -> action == 'profile'
    conf = await pg_client.post(
        "/api/v1/captures",
        json={
            "title": "Systems Engineer Intern",
            "company": "Acme Corp",
            "location": "Bengaluru, India",
            "is_remote": False,
            "opportunity_type": "internship",
            "apply_url": "https://unstop.com/internships/acme-systems-1",
            "description_text": (
                "Build reliable backend queues in Python and PostgreSQL for 2027 batch."
            ),
            "deadline": (datetime.now(UTC).date() + timedelta(days=5)).isoformat(),
            "required_skills": ["python", "postgresql"],
            "auto_save": True,
        },
        headers=CSRF_HEADER,
    )
    assert conf.status_code == 201, conf.text
    c_data = conf.json()
    assert c_data["filter_rejection_reason"] == "no_confirmed_profile"
    assert c_data["filter_rejection_action"] == "profile"

    # Seed another private captured job whose deadline already passed -> saved action == 'none'
    async with sf() as db, db.begin():
        src = (
            await db.execute(select(JobSource).where(JobSource.kind == "user_capture"))
        ).scalar_one()
        expired_job = Job(
            id=uuid.uuid4(),
            source_id=src.id,
            external_id=f"exp-{uuid.uuid4().hex[:8]}",
            canonical_key=f"ck-exp-{uuid.uuid4().hex[:8]}",
            title="Expired Intern",
            company="Old Labs",
            opportunity_type="internship",
            location="Bengaluru",
            country="India",
            eligibility_json={"india_eligible": True},
            description_text="Old posting.",
            apply_url=None,
            origin="user_capture",
            source_label="Added by you",
            visibility="private",
            owner_user_id=user.id,
            deadline=datetime.now(UTC).date() - timedelta(days=2),
            deadline_source="user_provided",
            content_hash=uuid.uuid4().hex,
            first_seen_at=datetime.now(UTC),
            last_seen_at=datetime.now(UTC),
            is_active=False,
            deactivation_reason="expired",
        )
        db.add(expired_job)
        await db.flush()
        from app.db.models.match import UserJobStatus

        db.add(UserJobStatus(user_id=user.id, job_id=expired_job.id, status="saved"))

    saved_res = await pg_client.get("/api/v1/jobs/saved")
    assert saved_res.status_code == 200
    by_id = {item["job"]["id"]: item for item in saved_res.json()["items"]}
    assert by_id[c_data["job_id"]]["filter_rejection_action"] == "profile"
    assert by_id[str(expired_job.id)]["filter_rejection_action"] == "none"
