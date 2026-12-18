"""Deterministic PII scrubbing for anonymous natural-language search queries."""

import re
from dataclasses import dataclass

from app.resume.pii_mask import mask_sensitive_ids

_EMAIL_RE = re.compile(r"(?i)\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_URL_RE = re.compile(r"(?i)\b(?:https?://|www\.)\S+")
_HANDLE_RE = re.compile(r"(?<!\w)@[A-Za-z0-9_.-]{2,}")
# Match Indian (+91 / 10-digit starting 6-9) and international phones without masking stipends.
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?91[\s\-]?[6-9]\d{4}[\s\-]?\d{5}"
    r"|[6-9]\d{4}[\s\-]?\d{5}|\+\d{1,3}[\s\-]?\d[\d\s\-()]{7,}\d)(?!\d)"
)
_INTRO_NAME_RE = re.compile(
    r"(?i)\b(?:my\s+name\s+is|i\s+am|i'm|this\s+is)\s+[A-Z][a-z]{1,24}(?:\s+[A-Z][a-z]{1,24}){0,2}\b"
)
_MULTI_WS_RE = re.compile(r"\s+")


@dataclass(frozen=True, slots=True)
class QueryScrubResult:
    """Result of stripping PII from a natural-language query before LLM/cache handling."""

    raw_query: str
    masked_query: str
    redacted_categories: tuple[str, ...]


def scrub_query_pii(raw_query: str) -> QueryScrubResult:
    """Strip emails, phones, URLs, handles, intro names, and national IDs from a query."""
    cleaned = _MULTI_WS_RE.sub(" ", (raw_query or "").strip())
    redacted: list[str] = []

    if _EMAIL_RE.search(cleaned):
        cleaned = _EMAIL_RE.sub("[REDACTED_EMAIL]", cleaned)
        redacted.append("email")
    if _URL_RE.search(cleaned):
        cleaned = _URL_RE.sub("[REDACTED_URL]", cleaned)
        redacted.append("url")
    if _PHONE_RE.search(cleaned):
        cleaned = _PHONE_RE.sub("[REDACTED_PHONE]", cleaned)
        redacted.append("phone")
    if _HANDLE_RE.search(cleaned):
        cleaned = _HANDLE_RE.sub("[REDACTED_HANDLE]", cleaned)
        redacted.append("handle")
    if _INTRO_NAME_RE.search(cleaned):
        cleaned = _INTRO_NAME_RE.sub("[REDACTED_NAME]", cleaned)
        redacted.append("name")

    id_masked = mask_sensitive_ids(cleaned)
    if id_masked != cleaned:
        cleaned = id_masked
        redacted.append("national_id")

    cleaned = _MULTI_WS_RE.sub(" ", cleaned).strip()
    return QueryScrubResult(
        raw_query=raw_query,
        masked_query=cleaned,
        redacted_categories=tuple(dict.fromkeys(redacted)),
    )
