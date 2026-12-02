"""Structured JSON logging with request-ID propagation and PII redaction."""

import json
import logging
import re
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)

SENSITIVE_KEYS = frozenset(
    {
        "email",
        "phone",
        "password",
        "password_hash",
        "resume_text",
        "extracted_text",
        "raw_text",
        "extracted_links",
        "links",
        "link",
        "url",
        "urls",
        "token",
        "access_token",
        "refresh_token",
        "api_key",
        "authorization",
        "cookie",
        "full_name",
    }
)

_URL_RE = re.compile(
    r"(?:https?|file)://[^\s<>\"'\])}]+|(?:javascript|mailto):[^\s<>\"']+",
    re.IGNORECASE,
)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d[\d\s\-()]{8,15}\d)(?!\w)")


def scrub_pii(value: Any) -> Any:
    """Recursively mask sensitive keys, URLs, emails, and phone patterns from log payloads."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            if str(k).lower() in SENSITIVE_KEYS:
                cleaned[str(k)] = "[REDACTED]"
            else:
                cleaned[str(k)] = scrub_pii(v)
        return cleaned
    if isinstance(value, list):
        return [scrub_pii(item) for item in value]
    if isinstance(value, str):
        masked = _URL_RE.sub("[REDACTED_URL]", value)
        masked = _EMAIL_RE.sub("[REDACTED_EMAIL]", masked)
        return _PHONE_RE.sub("[REDACTED_PHONE]", masked)
    return value


class JsonLogFormatter(logging.Formatter):
    """Format log records as single-line JSON without personal data."""

    def format(self, record: logging.LogRecord) -> str:
        """Serialize a LogRecord into redacted JSON."""
        payload: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": scrub_pii(record.getMessage()),
        }
        req_id = request_id_ctx.get()
        if req_id:
            payload["request_id"] = req_id

        extra_fields = getattr(record, "extra_fields", None)
        if isinstance(extra_fields, dict):
            payload.update(scrub_pii(extra_fields))

        if record.exc_info:
            payload["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else "Exception"

        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Configure root logger to emit structured JSON logs."""
    root = logging.getLogger()
    root.setLevel(level.upper())
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLogFormatter())
    root.handlers = [handler]


def get_logger(name: str) -> logging.Logger:
    """Return a named logger."""
    return logging.getLogger(name)
