"""Unit tests for P2-M6a Gmail draft helpers, sanitization, HMAC & Open in Gmail URL builder."""

from __future__ import annotations

import hashlib
import uuid
from types import SimpleNamespace
from typing import cast
from urllib.parse import parse_qs, urlparse

import pytest
from app.core.config import Settings
from app.db.models.job import Job
from app.schemas.gmail import (
    GmailDraftApproveRequest,
    GmailDraftPrepareRequest,
    validate_header_safe_subject,
    validate_single_recipient_email,
)
from app.services.gmail_draft_service import (
    _evaluate_recipient_warnings,
    _sanitize_attachment_filename,
    build_open_in_gmail_url,
    compute_gmail_draft_hmac,
    extract_mailto_recipient,
)
from pydantic import ValidationError


def _fake_settings() -> Settings:
    return Settings()


def test_validate_single_recipient_email_rejects_crlf_and_bulk() -> None:
    """Recipient validator rejects CRLF/null injection and multi-recipient syntax."""
    assert validate_single_recipient_email("  Careers@Acme.COM ") == "careers@acme.com"
    for bad in (
        "hr@acme.com\r\nBcc: evil@attacker.tld",
        "hr@acme.com\nSubject: Hijacked",
        "hr@acme.com\x00",
        "hr@acme.com, other@acme.com",
        "hr@acme.com; other@acme.com",
        "Recruiter <hr@acme.com>",
        "not-an-email",
        "",
    ):
        with pytest.raises(ValueError):
            validate_single_recipient_email(bad)


def test_validate_header_safe_subject_rejects_crlf() -> None:
    """Subject validator blocks CR/LF/NULL header injection and normalizes spaces."""
    assert validate_header_safe_subject("  Application   for Intern  ") == "Application for Intern"
    for bad in (
        "Hello\r\nBcc: spy@evil.com",
        "Hello\nBody: evil",
        "Hello\x00World",
        "A",
    ):
        with pytest.raises(ValueError):
            validate_header_safe_subject(bad)


def test_schemas_forbid_extra_and_default_attach_resume_false() -> None:
    """Draft prepare/approve schemas forbid unknown keys and keep attach_resume=False default."""
    req = GmailDraftPrepareRequest(
        recipient_email="jobs@razorpay.com",
        subject="Application for Backend Intern - Hero",
        body_text="Hello hiring team, I am applying for this internship.",
    )
    assert req.attach_resume is False
    assert req.resume_id is None

    with pytest.raises(ValidationError):
        GmailDraftPrepareRequest(
            recipient_email="jobs@razorpay.com",
            subject="Application for Backend Intern",
            body_text="Hello hiring team, I am applying.",
            extra_field="unexpected",  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        GmailDraftApproveRequest(
            recipient_email="jobs@razorpay.com",
            subject="Subject\r\nX-Test: 1",
            body_text="Hello hiring team, applying cleanly.",
            payload_hmac_sha256="a" * 64,
            confirmed_review=True,
            explicit_consent_version="2026-12-15-v3",
        )


def test_sanitize_attachment_filename_strips_traversal_and_quotes() -> None:
    """Attachment filename sanitizer strips path traversal, CRLF, quotes and preserves ext."""
    cleaned = _sanitize_attachment_filename(
        '../../My "CV"\r\nBcc: evil.pdf',
        "application/pdf",
    )
    assert "/" not in cleaned
    assert "\\" not in cleaned
    assert "\r" not in cleaned
    assert "\n" not in cleaned
    assert '"' not in cleaned
    assert cleaned.endswith(".pdf")

    docx_name = _sanitize_attachment_filename(
        "résumé-final.bin",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    assert docx_name.endswith(".docx")


def test_compute_gmail_draft_hmac_binds_attachment_content_hash() -> None:
    """Changing even 1 byte of attachment content SHA-256 invalidates the frozen HMAC."""
    settings = _fake_settings()
    uid = uuid.uuid4()
    jid = uuid.uuid4()
    rid = uuid.uuid4()
    h1 = hashlib.sha256(b"%PDF-1.4 resume bytes v1").hexdigest()
    h2 = hashlib.sha256(b"%PDF-1.4 resume bytes v2").hexdigest()

    mac1 = compute_gmail_draft_hmac(
        settings=settings,
        user_id=uid,
        job_id=jid,
        recipient_email_norm="jobs@acme.in",
        subject="Backend Intern Application",
        body_text="Hello team, please consider my profile.",
        attach_resume=True,
        attachment_resume_id=rid,
        attachment_filename="cv.pdf",
        attachment_sha256=h1,
        attachment_size_bytes=24,
        explicit_consent_version="2026-12-15-v3",
    )
    mac2 = compute_gmail_draft_hmac(
        settings=settings,
        user_id=uid,
        job_id=jid,
        recipient_email_norm="jobs@acme.in",
        subject="Backend Intern Application",
        body_text="Hello team, please consider my profile.",
        attach_resume=True,
        attachment_resume_id=rid,
        attachment_filename="cv.pdf",
        attachment_sha256=h2,
        attachment_size_bytes=24,
        explicit_consent_version="2026-12-15-v3",
    )
    mac_filename_changed = compute_gmail_draft_hmac(
        settings=settings,
        user_id=uid,
        job_id=jid,
        recipient_email_norm="jobs@acme.in",
        subject="Backend Intern Application",
        body_text="Hello team, please consider my profile.",
        attach_resume=True,
        attachment_resume_id=rid,
        attachment_filename="other.pdf",
        attachment_sha256=h1,
        attachment_size_bytes=24,
        explicit_consent_version="2026-12-15-v3",
    )
    assert len(mac1) == 64
    assert mac1 != mac2
    assert mac1 != mac_filename_changed


def test_build_open_in_gmail_url_respects_length_cap_and_encodes_safely() -> None:
    """Open-in-Gmail URL builder truncates very long bodies cleanly without dropping parameters."""
    short_url, truncated = build_open_in_gmail_url(
        recipient_email="talent@acme.in",
        subject="Application for Intern",
        body_text="Hello team,\nLooking forward to connecting.",
        max_url_chars=1800,
    )
    assert truncated is False
    parsed = urlparse(short_url)
    assert parsed.scheme == "https"
    assert parsed.netloc == "mail.google.com"
    qs = parse_qs(parsed.query)
    assert qs["view"] == ["cm"]
    assert qs["to"] == ["talent@acme.in"]
    assert qs["su"] == ["Application for Intern"]

    long_body = "FastAPI Python PostgreSQL project experience. " * 200
    long_url, truncated_long = build_open_in_gmail_url(
        recipient_email="talent@acme.in",
        subject="Application for Intern",
        body_text=long_body,
        max_url_chars=1200,
    )
    assert truncated_long is True
    assert len(long_url) <= 1200


def test_extract_mailto_and_recipient_warnings() -> None:
    """Verified mailto: recipient produces zero warnings; manual/mismatched host warns."""
    assert extract_mailto_recipient("https://boards.greenhouse.io/acme/1") is None
    assert extract_mailto_recipient("mailto:Careers@Acme.IN?subject=Hi") == "careers@acme.in"

    job = cast(
        Job,
        SimpleNamespace(apply_url="https://careers.acme.com/jobs/123"),
    )
    src_v, unverified_v, warns_v = _evaluate_recipient_warnings(
        recipient_email="careers@acme.com",
        mailto_from_job="careers@acme.com",
        job=job,
    )
    assert (src_v, unverified_v, warns_v) == ("apply_url_mailto", False, [])

    src_m, unverified_m, warns_m = _evaluate_recipient_warnings(
        recipient_email="someone@random-domain.org",
        mailto_from_job=None,
        job=job,
    )
    assert src_m == "manual_typed"
    assert unverified_m is True
    assert len(warns_m) == 2
    assert "Unverified recipient address" in warns_m[0]
    assert "differs from the listing apply host" in warns_m[1]
