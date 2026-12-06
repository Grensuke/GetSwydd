"""Unit tests for M8 notification helpers, templates, quiet hours, scheduler, and location fix."""

from datetime import UTC, datetime, time
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from app.cli import cli
from app.core.config import get_settings
from app.core.locations import parse_job_location
from app.db.models.job import Job
from app.db.models.notification import Notification
from app.db.models.user import User
from app.matching.filters import evaluate_job_filters
from app.notifications.rules import (
    compute_email_scheduled_for,
    is_in_quiet_hours,
    parse_reminder_days,
    resolve_user_zone,
)
from app.notifications.templates import render_notification_email, sanitize_http_url
from app.scheduler.pipeline import DailyPipelineRunner, parse_report_window
from app.scheduler.worker import build_worker_scheduler


def test_parse_job_location_rejects_foreign_remote_despite_india_hint() -> None:
    """M7 Follow-up #1: explicit non-India location rejects even with country_hint='India'."""
    parsed_us = parse_job_location(
        "Remote (United States)",
        country_hint="India",
        workplace_type="remote",
    )
    assert parsed_us.india_eligible is False

    job = Job(
        id=uuid4(),
        source_id=uuid4(),
        external_id="us-remote-trap",
        canonical_key="k1",
        title="Backend Engineer Intern",
        company="TrapCo",
        location="Remote",
        location_raw="Remote (United States)",
        country="India",
        is_remote=True,
        opportunity_type="internship",
        description_text="Python FastAPI backend intern",
        apply_url="https://example.com/apply",
        content_hash="h1",
        required_skills=["Python"],
        preferred_skills=[],
        eligibility_json={},
        raw_json={},
        is_active=True,
    )
    decision = evaluate_job_filters(
        job,
        profile_json={},
        preference=None,
        today_ist=datetime(2026, 12, 6, tzinfo=UTC).date(),
    )
    assert decision.passed is False
    assert decision.rejection_reason == "not_india_eligible"


def test_parse_job_location_keeps_multi_hub_with_india_city() -> None:
    """Multi-hub listing naming Bengaluru alongside Austin remains India-eligible."""
    parsed = parse_job_location("Bengaluru, India / Austin, TX", country_hint=None)
    assert parsed.india_eligible is True
    assert parsed.city == "Bengaluru"
    assert parsed.country == "India"


def test_parse_job_location_rejects_foreign_country_with_apac_region() -> None:
    """Foreign country + APAC (Fivetran Japan case) is ineligible without India."""
    fivetran = parse_job_location(
        "Remote, Japan, APAC", country_hint="Japan", workplace_type="remote"
    )
    assert fivetran.india_eligible is False

    singapore_apac = parse_job_location("Remote, Singapore, APAC", workplace_type="remote")
    assert singapore_apac.india_eligible is False

    pure_apac = parse_job_location("Remote - APAC", workplace_type="remote")
    assert pure_apac.india_eligible is True

    emea_apac = parse_job_location("Remote (EMEA / APAC)", workplace_type="remote")
    assert emea_apac.india_eligible is True

    multi_india_apac = parse_job_location("Remote, India; Remote, Japan, APAC")
    assert multi_india_apac.india_eligible is True


def test_quiet_hours_wraparound_and_same_day() -> None:
    """Quiet-hours wrap-around and same-day deferral work across IST, LA, and London timezones."""
    start = time(22, 0)
    end = time(7, 0)
    assert is_in_quiet_hours(time(23, 30), start, end) is True
    assert is_in_quiet_hours(time(2, 15), start, end) is True
    assert is_in_quiet_hours(time(7, 0), start, end) is False
    assert is_in_quiet_hours(time(14, 0), start, end) is False

    # Same-day afternoon block
    assert is_in_quiet_hours(time(13, 30), time(13, 0), time(15, 0)) is True
    assert is_in_quiet_hours(time(16, 0), time(13, 0), time(15, 0)) is False

    ist = resolve_user_zone("Asia/Kolkata", default_timezone="Asia/Kolkata")
    # 2026-12-06 23:00 IST == 17:30 UTC -> defers to 2026-12-07 07:00 IST
    late_ist_utc = datetime(2026, 12, 6, 17, 30, tzinfo=UTC)
    scheduled_ist = compute_email_scheduled_for(
        now_utc=late_ist_utc,
        user_tz=ist,
        quiet_start=start,
        quiet_end=end,
    )
    assert scheduled_ist.astimezone(ist).date().isoformat() == "2026-12-07"
    assert scheduled_ist.astimezone(ist).hour == 7
    assert scheduled_ist.astimezone(ist).minute == 0

    # Outside quiet hours -> unshifted
    daytime_utc = datetime(2026, 12, 6, 5, 0, tzinfo=UTC)  # 10:30 IST
    assert (
        compute_email_scheduled_for(
            now_utc=daytime_utc,
            user_tz=ist,
            quiet_start=start,
            quiet_end=end,
        )
        == daytime_utc
    )

    # America/Los_Angeles (PST = UTC-8 in Dec): 23:15 local (07:15 UTC next day) -> 07:00 local
    la = resolve_user_zone("America/Los_Angeles", default_timezone="Asia/Kolkata")
    la_late_utc = datetime(2026, 12, 7, 7, 15, tzinfo=UTC)  # 2026-12-06 23:15 PST
    scheduled_la = compute_email_scheduled_for(
        now_utc=la_late_utc,
        user_tz=la,
        quiet_start=start,
        quiet_end=end,
    )
    assert scheduled_la.astimezone(la).date().isoformat() == "2026-12-07"
    assert scheduled_la.astimezone(la).hour == 7

    # Europe/London same-day block 13:00-15:00 -> defers to 15:00 same day
    lon = resolve_user_zone("Europe/London", default_timezone="Asia/Kolkata")
    lon_midday_utc = datetime(2026, 12, 6, 13, 30, tzinfo=UTC)
    scheduled_lon = compute_email_scheduled_for(
        now_utc=lon_midday_utc,
        user_tz=lon,
        quiet_start=time(13, 0),
        quiet_end=time(15, 0),
    )
    assert scheduled_lon.astimezone(lon).date().isoformat() == "2026-12-06"
    assert scheduled_lon.astimezone(lon).hour == 15


def test_reminder_days_and_report_window_parsing() -> None:
    """Reminder offsets and CLI report lookback durations parse and validate cleanly."""
    assert parse_reminder_days("3, 1, 7") == [3, 1, 7]
    assert parse_reminder_days("") == [3, 1]
    assert parse_report_window("7d").days == 7
    assert parse_report_window("24h").total_seconds() == 86400
    with pytest.raises(ValueError):
        parse_report_window("0d")
    with pytest.raises(ValueError):
        parse_report_window("bad")


def test_email_templates_escape_xss_and_omit_pii() -> None:
    """HTML email templates escape script payloads, strip unsafe URLs, and link /settings."""
    settings = get_settings()
    user = User(
        id=uuid4(),
        email="student.private@example.com",
        password_hash="x",
        full_name="Hero <script>alert(1)</script>",
        timezone="Asia/Kolkata",
        email_verified=True,
        consent_version="v1",
        consent_at=datetime.now(UTC),
        is_active=True,
    )
    job_id = uuid4()
    notif = Notification(
        id=uuid4(),
        user_id=user.id,
        job_id=job_id,
        kind="new_strong_match",
        channel="email",
        dedupe_key="k-email",
        payload_json={
            "title": "Intern <img src=x onerror=alert(1)>",
            "company": "Acme & Co",
            "location": "Bengaluru",
            "final_score": 64.5,
            "reasons": ["Strong Python & FastAPI match <script>x()</script>"],
            "apply_url": "javascript:alert(1)",
        },
        status="pending",
    )
    assert sanitize_http_url("javascript:alert(1)") is None
    assert sanitize_http_url("https://jobs.example.com/1") == "https://jobs.example.com/1"

    subject, text_body, html_body = render_notification_email(notif, user, settings=settings)
    assert "64%" in subject or "65%" in subject
    assert "<script>" not in html_body
    assert "<img " not in html_body
    assert "javascript:" not in text_body
    assert "javascript:" not in html_body
    assert "student.private@example.com" not in text_body
    assert "student.private@example.com" not in html_body
    assert "/settings" in text_body
    assert "/settings" in html_body


def test_build_worker_scheduler_registers_daily_and_hourly_jobs() -> None:
    """APScheduler 3.11 AsyncIOScheduler configures cron triggers without starting loop errors."""
    settings = get_settings()
    dummy_runner: Any = SimpleNamespace(
        run_daily=lambda: None,
        run_hourly_notification_tick=lambda: None,
    )
    assert isinstance(DailyPipelineRunner, type)
    scheduler = build_worker_scheduler(runner=dummy_runner, settings=settings)
    job_ids = {job.id for job in scheduler.get_jobs()}
    assert job_ids == {"daily_pipeline", "hourly_notification_tick"}
    for job in scheduler.get_jobs():
        assert job.coalesce is True
        assert job.max_instances == 1


def test_seed_dev_notifications_refuses_production(monkeypatch: pytest.MonkeyPatch) -> None:
    """seed-dev-notifications refuses to run when app_env is production."""
    from typer.testing import CliRunner

    prod_settings = get_settings().model_copy(
        update={
            "app_env": "production",
            "jwt_secret": "p" * 40,
            "cookie_secure": True,
        }
    )
    monkeypatch.setattr("app.cli.get_settings", lambda: prod_settings)
    res = CliRunner().invoke(cli, ["seed-dev-notifications", "--email", "a@example.com"])
    assert res.exit_code == 1
    assert "production" in res.output.lower()
