"""Unit tests for config, PII log scrubbing, and error envelopes."""

import json
import logging

from app.core.config import Settings
from app.core.errors import PrivacyGateError, error_envelope
from app.core.logging import JsonLogFormatter, request_id_ctx, scrub_pii


def test_settings_defaults_match_architecture() -> None:
    """Verify default provider, model, embedding, and timezone settings."""
    settings = Settings()
    assert settings.default_timezone == "Asia/Kolkata"
    assert settings.llm_primary_provider == "groq"
    assert settings.llm_fallback_provider == "gemini"
    assert settings.llm_primary_model_fast == "openai/gpt-oss-20b"
    assert settings.llm_primary_model_strong == "openai/gpt-oss-120b"
    assert settings.llm_primary_reasoning_effort == "low"
    assert settings.llm_fallback_model_fast == "gemini-3.5-flash-lite"
    assert settings.embedding_provider == "local"
    assert settings.embedding_model == "BAAI/bge-small-en-v1.5"
    assert settings.embedding_dim == 384
    assert settings.gemini_tier == "free"
    assert settings.match_rerank_top_n == 10
    assert settings.allowed_origins == ["http://localhost:3000"]


def test_scrub_pii_masks_keys_and_inline_patterns() -> None:
    """Verify sensitive keys, URLs, emails, and phone numbers are redacted."""
    payload = {
        "user_id": "u_123",
        "email": "student@example.edu",
        "resume_text": "secret resume",
        "extracted_links": [{"url": "https://github.com/student/secret-repo"}],
        "note": (
            "Call +91 9876543210, mail hero@college.ac.in, or visit https://linkedin.com/in/hero"
        ),
    }
    cleaned = scrub_pii(payload)
    assert cleaned["user_id"] == "u_123"
    assert cleaned["email"] == "[REDACTED]"
    assert cleaned["resume_text"] == "[REDACTED]"
    assert cleaned["extracted_links"] == "[REDACTED]"
    assert "[REDACTED_EMAIL]" in cleaned["note"]
    assert "[REDACTED_PHONE]" in cleaned["note"]
    assert "[REDACTED_URL]" in cleaned["note"]
    assert "linkedin.com" not in cleaned["note"]


def test_json_log_formatter_includes_request_id_and_redacts() -> None:
    """Verify JSON formatter emits valid JSON with request_id and no raw PII or URLs."""
    formatter = JsonLogFormatter()
    token = request_id_ctx.set("req-abc-123")
    try:
        record = logging.LogRecord(
            name="app.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="User hero@example.com shared https://github.com/aarav/repo",
            args=(),
            exc_info=None,
        )
        record.extra_fields = {
            "user_id": "u_42",
            "phone": "+919999988888",
            "url": "https://aaravsharma.dev",
        }
        formatted = formatter.format(record)
        parsed = json.loads(formatted)
        assert parsed["request_id"] == "req-abc-123"
        assert parsed["user_id"] == "u_42"
        assert parsed["phone"] == "[REDACTED]"
        assert parsed["url"] == "[REDACTED]"
        assert "hero@example.com" not in parsed["message"]
        assert "github.com" not in formatted
        assert "aaravsharma.dev" not in formatted
    finally:
        request_id_ctx.reset(token)


def test_error_envelope_and_privacy_gate_error() -> None:
    """Verify standard error payload structure."""
    err = PrivacyGateError("Blocked free-tier call")
    assert err.status_code == 403
    assert err.code == "PRIVACY_GATE_BLOCKED"
    envelope = error_envelope(err.code, err.message, {"tier": "free"})
    assert envelope == {
        "error": {
            "code": "PRIVACY_GATE_BLOCKED",
            "message": "Blocked free-tier call",
            "details": {"tier": "free"},
        }
    }
