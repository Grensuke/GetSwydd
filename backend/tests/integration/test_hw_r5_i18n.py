"""Postgres integration tests for HW-R5 ui_language, onboarding completion, & localized emails."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from app.core.config import get_settings
from app.core.rate_limit import limiter
from app.db.models.notification import Notification
from app.db.models.user import User
from app.notifications.templates import render_notification_email
from app.services.email_service import EmailService
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

BACKEND_DIR = Path(__file__).resolve().parents[2]
CSRF_HEADERS = {"X-Requested-With": "GetSwydd"}


@pytest.mark.asyncio
async def test_migration_0026_reversible_roundtrip(db_session: AsyncSession) -> None:
    """Verify migration 0026 upgrades and downgrades cleanly to/from 0025."""
    from app.db.session import validate_test_database_name

    db_url = os.environ.get("TEST_DATABASE_URL") or get_settings().test_database_url
    validate_test_database_name(db_url)
    env = dict(os.environ)
    env["DATABASE_URL"] = db_url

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
        assert proc.returncode == 0, (
            f"alembic {' '.join(args)} failed:\n{proc.stderr}\n{proc.stdout}"
        )

    await asyncio.to_thread(_run_alembic, "upgrade", "head")
    await asyncio.to_thread(_run_alembic, "downgrade", "0025_r3_r4_tracker_admin")
    await asyncio.to_thread(_run_alembic, "upgrade", "head")

    async with bind.connect() as conn:
        cols = set(
            (
                await conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name = 'users' "
                        "AND column_name IN ('ui_language', 'onboarding_completed_at')"
                    )
                )
            )
            .scalars()
            .all()
        )
        assert cols == {"ui_language", "onboarding_completed_at"}


@pytest.mark.asyncio
async def test_r5_ui_language_preferences_export_and_onboarding(
    pg_client: AsyncClient,
) -> None:
    """Verify ui_language + onboarding_completed_at across signup, preferences, /me, and export."""
    limiter.reset()
    email = f"r5.i18n.{uuid.uuid4().hex[:8]}@example.edu"
    signup_res = await pg_client.post(
        "/api/v1/auth/signup",
        headers=CSRF_HEADERS,
        json={
            "email": email,
            "password": "R5StrongPassword!1",
            "full_name": "Ananya Telugu",
            "ui_language": "te",
            "consent_accepted": True,
        },
    )
    assert signup_res.status_code == 201, signup_res.text
    signup_user = signup_res.json()["user"]
    assert signup_user["ui_language"] == "te"
    assert signup_user["onboarding_completed_at"] is None

    pref_res = await pg_client.get("/api/v1/preferences")
    assert pref_res.status_code == 200
    assert pref_res.json()["ui_language"] == "te"

    put_pref = await pg_client.put(
        "/api/v1/preferences",
        headers=CSRF_HEADERS,
        json={
            "opportunity_types": ["internship", "job"],
            "desired_roles": ["Backend Developer"],
            "locations": ["Hyderabad"],
            "remote_ok": True,
            "notification_channels": ["inapp", "email"],
            "digest_time_local": "08:00",
            "deadline_reminder_days": [3, 1],
            "ui_language": "hi",
        },
    )
    assert put_pref.status_code == 200, put_pref.text
    assert put_pref.json()["ui_language"] == "hi"

    bad_lang = await pg_client.patch(
        "/api/v1/me",
        headers=CSRF_HEADERS,
        json={"ui_language": "fr"},
    )
    assert bad_lang.status_code == 422

    patch_me = await pg_client.patch(
        "/api/v1/me",
        headers=CSRF_HEADERS,
        json={"ui_language": "te", "onboarding_completed": True},
    )
    assert patch_me.status_code == 200, patch_me.text
    me_body = patch_me.json()
    assert me_body["ui_language"] == "te"
    assert me_body["onboarding_completed_at"] is not None

    export_res = await pg_client.get("/api/v1/me/export")
    assert export_res.status_code == 200
    exported_user = export_res.json()["user"]
    assert exported_user["ui_language"] == "te"
    assert exported_user["onboarding_completed_at"] is not None


@pytest.mark.asyncio
async def test_r5_localized_emails_and_unsubscribe(pg_client: AsyncClient) -> None:
    """Verify notification emails, auth emails, and /unsubscribe localize to te and hi."""
    settings = get_settings()
    user_te = User(
        id=uuid.uuid4(),
        email="te.student@example.edu",
        password_hash="x",
        full_name="Sita Devi",
        timezone="Asia/Kolkata",
        role="candidate",
        ui_language="te",
        email_verified=True,
        consent_version="v1",
        consent_at=datetime.now(UTC),
    )
    notif = Notification(
        id=uuid.uuid4(),
        user_id=user_te.id,
        job_id=uuid.uuid4(),
        kind="deadline_reminder",
        channel="email",
        status="pending",
        dedupe_key="r5-deadline-test",
        payload_json={
            "title": "Backend Intern",
            "company": "NilaPay",
            "location": "Hyderabad",
            "is_remote": False,
            "deadline": "2026-12-25",
            "days_left": 2,
        },
    )
    subj_te, txt_te, html_te = render_notification_email(
        notif,
        user_te,
        settings=settings,
        unsubscribe_url="https://getswydd.example/unsubscribe?token=abc",
    )
    assert "రోజు" in subj_te
    assert "నమస్కారం Sita" in txt_te
    assert '<html lang="te">' in html_te
    assert '<span lang="en">NilaPay</span>' in html_te

    user_te.ui_language = "hi"
    subj_hi, txt_hi, html_hi = render_notification_email(notif, user_te, settings=settings)
    assert "दिन" in subj_hi
    assert "नमस्ते Sita" in txt_hi
    assert '<html lang="hi">' in html_hi

    mock_send = AsyncMock()
    with patch("app.services.email_service.aiosmtplib.send", mock_send):
        svc = EmailService(settings)
        await svc.send_verification_email(
            user_id=user_te.id,
            to_email=user_te.email,
            full_name=user_te.full_name,
            raw_token="verify-token-0123456789",
            ui_language="te",
        )
        assert mock_send.await_count == 1
        assert mock_send.await_args is not None
        sent_msg = mock_send.await_args.args[0]
        assert "GetSwydd" in sent_msg["Subject"]
        assert "ధృవీకరించండి" in sent_msg["Subject"]

    unsub_res = await pg_client.get("/api/v1/notifications/unsubscribe?lang=hi")
    assert unsub_res.status_code == 400
    assert "<html lang='hi'>" in unsub_res.text
    assert "अनसब्सक्राइब" in unsub_res.text
