"""Unit tests for P2-M2 URL checks, platform policy gate, extraction, and null-link emails."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

import pytest
from app.core.config import get_settings
from app.core.errors import PolicyViolationError, ValidationDomainError
from app.db.models.notification import Notification
from app.db.models.user import User
from app.jobs.capture import (
    DEFAULT_CAPTURE_SOURCE_LABEL,
    check_capture_platform_policy,
    clean_capture_text,
    extract_deterministic_capture_fields,
    scrub_capture_text_for_llm,
    validate_capture_apply_url,
)
from app.jobs.models import SOURCE_PRIORITY
from app.jobs.policy import SourcePolicy
from app.notifications.templates import render_notification_email


def test_source_priority_removes_dead_unstop_entry() -> None:
    assert "unstop" not in SOURCE_PRIORITY
    assert SOURCE_PRIORITY == {
        "greenhouse": 40,
        "lever": 35,
        "manual_csv": 25,
        "adzuna": 10,
    }


@pytest.mark.parametrize(
    "bad_url",
    [
        "javascript:alert(1)",
        "file:///etc/passwd",
        "ftp://example.com/job",
        "https://user:pass@example.com/apply",
        "http://localhost/jobs/1",
        "http://localhost:8000/jobs/1",
        "https://sub.localhost/apply",
        "https://service.internal/apply",
        "http://127.0.0.1/apply",
        "http://10.0.0.8/apply",
        "http://172.16.5.4/apply",
        "http://192.168.1.20/apply",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/apply",
        "http://[::ffff:127.0.0.1]/apply",
        "http://intranet/job",
        "https://example.com/" + ("a" * 1000),
    ],
)
def test_validate_capture_apply_url_blocks_ssrf_and_invalid_schemes(bad_url: str) -> None:
    with pytest.raises(ValidationDomainError):
        validate_capture_apply_url(bad_url)


def test_validate_capture_apply_url_accepts_public_and_empty() -> None:
    assert validate_capture_apply_url(None) is None
    assert validate_capture_apply_url("   ") is None
    assert (
        validate_capture_apply_url(" https://unstop.com/internships/backend-123 ")
        == "https://unstop.com/internships/backend-123"
    )
    assert (
        validate_capture_apply_url("https://careers.acme.in/jobs/swe-intern")
        == "https://careers.acme.in/jobs/swe-intern"
    )


def test_platform_gate_derives_labels_and_refuses_disallowed_platforms() -> None:
    policy = SourcePolicy.load(get_settings())
    text_plain = (
        "Backend Intern at KaveriCloud. Python, FastAPI, PostgreSQL. Stipend Rs 25,000/month."
    )

    assert (
        check_capture_platform_policy(
            policy=policy,
            apply_url="https://unstop.com/internships/backend-intern-999",
            pasted_text=text_plain,
        )
        == "Source: Unstop"
    )
    assert (
        check_capture_platform_policy(
            policy=policy,
            apply_url="https://careers.kavericloud.in/roles/1",
            pasted_text=text_plain,
        )
        == DEFAULT_CAPTURE_SOURCE_LABEL
    )
    assert (
        check_capture_platform_policy(
            policy=policy,
            apply_url=None,
            pasted_text=text_plain,
        )
        == DEFAULT_CAPTURE_SOURCE_LABEL
    )

    # Disallowed apply_url platforms refused strictly.
    for blocked in (
        "https://internshala.com/internship/detail/backend-xyz",
        "https://www.naukri.com/job-listings-sde-1234",
        "https://www.linkedin.com/jobs/view/9999999/",
        "https://in.linkedin.com/company/acme",
    ):
        with pytest.raises(PolicyViolationError):
            check_capture_platform_policy(policy=policy, apply_url=blocked, pasted_text=text_plain)

    # Disallowed job-listing URLs inside pasted text trigger refusal cleanly.
    for job_url in (
        "See https://www.linkedin.com/jobs/view/424242 for details",
        "Apply at https://internshala.com/internship/detail/python-intern-99",
        "Posting https://internshala.com/job/sde-fresher-12",
        "Link: https://www.naukri.com/job-listings-backend-intern-bengaluru-123",
    ):
        with pytest.raises(PolicyViolationError):
            check_capture_platform_policy(policy=policy, apply_url=None, pasted_text=job_url)

    # Company social links or plain prose mentions MUST NOT be refused when apply_url is safe.
    safe_company_text = (
        "Role: Backend Intern at Deccan Labs\n"
        "Follow us on LinkedIn: https://www.linkedin.com/company/deccan-labs/ "
        "or contact recruiter https://linkedin.com/in/jane-doe. "
        "Python, PostgreSQL, Remote."
    )
    assert (
        check_capture_platform_policy(policy=policy, apply_url=None, pasted_text=safe_company_text)
        == DEFAULT_CAPTURE_SOURCE_LABEL
    )


def test_clean_scrub_and_deterministic_extraction() -> None:
    with pytest.raises(ValidationDomainError):
        clean_capture_text("too short", min_chars=80, max_chars=15_000)

    raw_html = (
        "<script>alert(1)</script><b>Role:</b> Backend Engineering Intern<br>"
        "Company: KaveriCloud<br>Location: Bengaluru (Remote)<br>"
        "Stipend: Rs 30,000 - 40,000/month.<br>Apply by 2026-12-29.<br>"
        "Email hr@kavericloud.in or call +91 98765 43210 for B.Tech 2027 batch."
    )
    cleaned = clean_capture_text(raw_html, min_chars=80, max_chars=15_000)
    assert "<script>" not in cleaned
    assert "alert(1)" not in cleaned
    assert "Backend Engineering Intern" in cleaned

    scrubbed = scrub_capture_text_for_llm(cleaned)
    assert "hr@kavericloud.in" not in scrubbed
    assert "98765" not in scrubbed

    draft = extract_deterministic_capture_fields(cleaned, settings=get_settings())
    assert draft.title == "Backend Engineering Intern"
    assert draft.company == "KaveriCloud"
    assert draft.parsed_location.city == "Bengaluru"
    assert draft.parsed_location.is_remote is True
    assert draft.opportunity_type == "internship"
    assert draft.stipend_min == 30000
    assert draft.stipend_max == 40000
    assert draft.currency == "INR"
    assert draft.compensation_period == "monthly"
    assert draft.deadline == date(2026, 12, 29)
    assert draft.max_grad_year == 2027 or draft.min_grad_year == 2027


@pytest.mark.parametrize("kind", ["new_strong_match", "deadline_reminder", "daily_digest"])
def test_email_templates_handle_null_apply_url_cleanly(kind: str) -> None:
    settings = get_settings()
    user = User(
        id=uuid.uuid4(),
        email="student@example.edu",
        password_hash="x",
        full_name="Aarav Sharma",
        timezone="Asia/Kolkata",
        email_verified=True,
        consent_version="v2",
        consent_at=datetime.now(UTC),
    )
    job_id = uuid.uuid4()
    if kind == "daily_digest":
        payload = {
            "digest_date": "2026-12-14",
            "new_matches_count": 1,
            "upcoming_deadlines_count": 1,
            "matches": [
                {
                    "job_id": str(job_id),
                    "title": "Captured Backend Intern",
                    "company": "KaveriCloud",
                    "apply_url": None,
                    "final_score": 82.0,
                }
            ],
            "deadlines": [
                {
                    "job_id": str(job_id),
                    "title": "Captured Backend Intern",
                    "company": "KaveriCloud",
                    "apply_url": None,
                    "deadline": "2026-12-17",
                    "days_left": 3,
                }
            ],
        }
        nid_job = None
    else:
        payload = {
            "job_id": str(job_id),
            "title": "Captured Backend Intern",
            "company": "KaveriCloud",
            "location": "Bengaluru",
            "is_remote": False,
            "apply_url": None,
            "deadline": "2026-12-17",
            "deadline_source": "user_provided",
            "final_score": 82.0,
            "reasons": ["Matches Python and FastAPI."],
            "days_left": 3,
        }
        nid_job = job_id

    notif = Notification(
        id=uuid.uuid4(),
        user_id=user.id,
        job_id=nid_job,
        kind=kind,
        channel="email",
        status="pending",
        dedupe_key=f"test:{kind}",
        payload_json=payload,
        scheduled_for=datetime.now(UTC),
    )
    subject, text_body, html_body = render_notification_email(notif, user, settings=settings)
    assert subject
    assert "None" not in text_body
    assert "None" not in html_body
    if kind != "daily_digest":
        assert f"/jobs/{job_id}" in text_body
        assert f"/jobs/{job_id}" in html_body
