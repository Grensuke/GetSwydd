"""Normalization, validation, pre-filtering, hashing, and raw_json hygiene for jobs."""

import hashlib
import json
import re
from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from app.core.locations import parse_job_location
from app.jobs.html_clean import strip_html_to_text
from app.jobs.http import redact_json_secrets
from app.jobs.models import JobOrigin, NormalizedJob, OpportunityType, RawJob

_LEGAL_SUFFIX_RE = re.compile(
    r"\b(?:pvt\.?\s*ltd\.?|private\s+limited|limited|ltd\.?|inc\.?|llc|llp|corp\.?|co\.?)\b",
    re.IGNORECASE,
)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_INTERN_RE = re.compile(
    r"\b(?:intern|internship|internships|co-op|coop|apprentice|"
    r"apprenticeship|trainee|summer analyst)\b",
    re.IGNORECASE,
)
_DEFAULT_SENIORITY_TERMS: tuple[str, ...] = (
    "staff",
    "principal",
    "distinguished",
    "fellow",
    "director",
    "vp",
    "vice president",
    "chief",
    "head of",
    "senior manager",
    "engineering manager",
    "architect",
    "senior",
    "sr",
    "lead",
    "tech lead",
    "team lead",
    "iii",
    "iv",
    "v",
)
_LARGE_RAW_BODY_KEYS = frozenset(
    {
        "content",
        "description",
        "descriptionplain",
        "descriptionbody",
        "descriptionbodyplain",
        "lists",
        "additional",
        "additionalplain",
        "opening",
        "openingplain",
    }
)


def validate_apply_url(raw_url: str | None) -> str:
    """Validate that apply_url is a well-formed HTTP/HTTPS URL <= 1000 chars for any source."""
    cleaned = (raw_url or "").strip()
    if not cleaned:
        raise ValueError("apply_url is required")
    if len(cleaned) > 1000:
        raise ValueError("apply_url exceeds 1000 characters")
    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError("apply_url must be a valid http or https URL")
    return cleaned


def detect_opportunity_type(
    *,
    title: str,
    commitment: str | None = None,
    description_text: str = "",
) -> OpportunityType:
    """Deterministically classify a posting as 'internship' or 'job'."""
    if commitment and _INTERN_RE.search(commitment):
        return "internship"
    if _INTERN_RE.search(title):
        return "internship"
    snippet = description_text[:600]
    if re.search(
        r"\b(?:internship\s+program|summer\s+internship|paid\s+internship)\b", snippet, re.I
    ):
        return "internship"
    return "job"


def should_drop_by_seniority(
    title: str,
    *,
    enabled: bool = True,
    blocked_terms: Sequence[str] | None = None,
) -> bool:
    """Return True if a title indicates senior/leadership level excluded by source pre-filter."""
    if not enabled or not title:
        return False
    # Never suppress explicit internships or trainee/apprentice roles
    if _INTERN_RE.search(title):
        return False
    terms = blocked_terms if blocked_terms is not None else _DEFAULT_SENIORITY_TERMS
    escaped = "|".join(re.escape(term.strip().lower()) for term in terms if term.strip())
    if not escaped:
        return False
    pattern = re.compile(rf"\b(?:{escaped})\b", re.IGNORECASE)
    return pattern.search(title) is not None


def _normalize_company_token(company: str) -> str:
    without_suffix = _LEGAL_SUFFIX_RE.sub(" ", company.lower())
    return _NON_ALNUM_RE.sub("", without_suffix)


_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TRUNCATION_SUFFIX = " [Truncated]"


def compute_canonical_key(
    company: str,
    title: str,
    city: str | None,
    *,
    country: str | None = None,
    opportunity_type: str = "job",
) -> str:
    """Compute SHA-256 canonical_key across sources distinguishing type, city, and country."""
    comp_tok = _normalize_company_token(company)
    opp_tok = _NON_ALNUM_RE.sub(" ", opportunity_type.lower()).strip()
    title_tok = _NON_ALNUM_RE.sub(" ", title.lower()).strip()
    city_tok = _NON_ALNUM_RE.sub(" ", (city or "").lower()).strip()
    country_tok = _NON_ALNUM_RE.sub(" ", (country or "").lower()).strip()
    material = f"{comp_tok}|{opp_tok}|{title_tok}|{city_tok}|{country_tok}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def parse_posted_at(raw_value: datetime | str | int | float | None) -> datetime | None:
    """Convert provider-native publish dates (ISO string or epoch ms/sec) to UTC datetime."""
    if raw_value is None:
        return None
    if isinstance(raw_value, datetime):
        return raw_value.astimezone(UTC) if raw_value.tzinfo else raw_value.replace(tzinfo=UTC)
    if isinstance(raw_value, (int, float)):
        ts = float(raw_value)
        if ts > 1e12:  # epoch milliseconds (e.g. Lever createdAt)
            ts /= 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=UTC)
        except (OverflowError, OSError, ValueError):
            return None
    cleaned = str(raw_value).strip()
    if not cleaned:
        return None
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def parse_deadline_date(
    raw_value: date | datetime | str | None,
    *,
    target_timezone: str = "Asia/Kolkata",
) -> date | None:
    """Parse structured deadline into calendar date, converting tz-aware datetimes cleanly."""
    if raw_value is None:
        return None
    tz = ZoneInfo(target_timezone)
    if isinstance(raw_value, datetime):
        if raw_value.tzinfo is not None:
            return raw_value.astimezone(tz).date()
        return raw_value.date()
    if isinstance(raw_value, date):
        return raw_value
    cleaned = str(raw_value).strip()
    if not cleaned:
        return None
    if _DATE_ONLY_RE.match(cleaned):
        try:
            return date.fromisoformat(cleaned)
        except ValueError:
            return None
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        return parsed.astimezone(tz).date()
    return parsed.date()


def truncate_description_cleanly(
    description: str,
    *,
    max_chars: int = 30_000,
) -> tuple[str, bool]:
    """Bound job description text cleanly at a word boundary without corrupting content."""
    cap = max(1, max_chars)
    if len(description) <= cap:
        return description, False
    if cap <= len(_TRUNCATION_SUFFIX):
        return description[:cap].rstrip(), True

    budget = cap - len(_TRUNCATION_SUFFIX)
    prefix = description[:budget]
    search_start = max(0, budget - 200)
    last_ws = -1
    for sep in ("\n", " "):
        idx = prefix.rfind(sep, search_start)
        if idx > last_ws:
            last_ws = idx
    if last_ws > 0:
        prefix = prefix[:last_ws]
    trimmed = prefix.rstrip()
    if not trimmed:
        trimmed = description[:budget].rstrip()
    return f"{trimmed}{_TRUNCATION_SUFFIX}"[:cap], True


def sanitize_raw_payload(
    raw_payload: dict[str, Any],
    *,
    extra_secrets: Sequence[str] = (),
    max_bytes: int = 16_384,
) -> dict[str, Any]:
    """Strip duplicated description blobs, redact secrets, and enforce size limit on raw_json."""
    stripped: dict[str, Any] = {
        str(k): v for k, v in raw_payload.items() if str(k).lower() not in _LARGE_RAW_BODY_KEYS
    }
    redacted = redact_json_secrets(stripped, extra_secrets)
    if not isinstance(redacted, dict):
        return {}

    encoded = json.dumps(redacted, separators=(",", ":"), sort_keys=True, default=str).encode(
        "utf-8"
    )
    if len(encoded) <= max_bytes:
        return redacted

    # Drop verbose secondary structures iteratively until under cap
    compact: dict[str, Any] = {}
    for priority_key in (
        "id",
        "requisition_id",
        "internal_job_id",
        "first_published",
        "createdAt",
        "created",
        "salary_is_predicted",
        "contract_type",
        "contract_time",
        "workplaceType",
        "country",
        "categories",
    ):
        if priority_key in redacted:
            compact[priority_key] = redacted[priority_key]
    compact["_truncated"] = True

    compact_bytes = json.dumps(compact, separators=(",", ":"), sort_keys=True, default=str).encode(
        "utf-8"
    )
    if len(compact_bytes) <= max_bytes:
        return compact

    return {
        "id": str(redacted.get("id", ""))[:128],
        "_truncated": True,
    }


def compute_content_hash(
    *,
    title: str,
    company: str,
    location: str | None,
    country: str | None,
    is_remote: bool,
    opportunity_type: str,
    description_text: str,
    description_truncated: bool,
    apply_url: str,
    deadline: date | None,
    stipend_min: int | None,
    stipend_max: int | None,
    salary_min: int | None,
    salary_max: int | None,
    currency: str | None,
    compensation_period: str,
    is_estimated: bool,
) -> str:
    """Compute SHA-256 over normalized meaningful fields only (excluding volatile timestamps)."""
    canonical = {
        "title": title,
        "company": company,
        "location": location,
        "country": country,
        "is_remote": is_remote,
        "opportunity_type": opportunity_type,
        "description_text": description_text,
        "description_truncated": description_truncated,
        "apply_url": apply_url,
        "deadline": deadline.isoformat() if deadline else None,
        "stipend_min": stipend_min,
        "stipend_max": stipend_max,
        "salary_min": salary_min,
        "salary_max": salary_max,
        "currency": currency,
        "compensation_period": compensation_period,
        "is_estimated": is_estimated,
    }
    encoded = json.dumps(canonical, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def normalize_raw_job(
    raw: RawJob,
    *,
    extra_secrets: Sequence[str] = (),
    max_raw_bytes: int = 16_384,
    max_description_chars: int = 30_000,
    target_timezone: str = "Asia/Kolkata",
    default_origin: JobOrigin = "official_api",
    default_source_label: str | None = None,
) -> NormalizedJob:
    """Validate URL, strip HTML, cap description, parse location/tz, and hash one RawJob."""
    title = re.sub(r"\s+", " ", raw.title).strip()[:300]
    company = re.sub(r"\s+", " ", raw.company).strip()[:200]
    ext_id = raw.external_id.strip()[:255]
    if not ext_id:
        raise ValueError("external_id is required")
    if not title or not company:
        raise ValueError("title and company are required")

    apply_url = validate_apply_url(raw.apply_url)
    for secret in extra_secrets:
        token = (secret or "").strip()
        if len(token) >= 4 and token in apply_url:
            raise ValueError("apply_url contains a configured API credential")
    raw_desc = strip_html_to_text(raw.description_html_or_text)
    if not raw_desc:
        raw_desc = title
    description_text, description_truncated = truncate_description_cleanly(
        raw_desc,
        max_chars=max_description_chars,
    )

    parsed_loc = parse_job_location(
        raw.location_raw,
        country_hint=raw.country_hint,
        workplace_type=raw.workplace_type,
    )
    opp_type = detect_opportunity_type(
        title=title,
        commitment=raw.commitment,
        description_text=description_text,
    )

    posted_at = parse_posted_at(raw.posted_at_raw)
    deadline = parse_deadline_date(raw.deadline_raw, target_timezone=target_timezone)
    deadline_source = raw.deadline_source if deadline is not None else "none"
    deadline_confidence = raw.deadline_confidence
    if deadline_source == "source_field" and deadline is not None and deadline_confidence is None:
        deadline_confidence = 1.0

    # Keep source-native amounts cleanly typed without converting annual <-> monthly at ingest
    stipend_min: int | None = None
    stipend_max: int | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    comp_min = raw.salary_min if raw.salary_min is not None and raw.salary_min >= 0 else None
    comp_max = raw.salary_max if raw.salary_max is not None and raw.salary_max >= 0 else None
    if comp_min is not None and comp_max is not None and comp_max < comp_min:
        comp_min, comp_max = comp_max, comp_min

    if opp_type == "internship":
        stipend_min = comp_min
        stipend_max = comp_max
    else:
        salary_min = comp_min
        salary_max = comp_max

    currency = (raw.currency or "").strip().upper()[:8] or None
    canonical_key = compute_canonical_key(
        company,
        title,
        parsed_loc.city,
        country=parsed_loc.country,
        opportunity_type=opp_type,
    )
    content_hash = compute_content_hash(
        title=title,
        company=company,
        location=parsed_loc.city,
        country=parsed_loc.country,
        is_remote=parsed_loc.is_remote,
        opportunity_type=opp_type,
        description_text=description_text,
        description_truncated=description_truncated,
        apply_url=apply_url,
        deadline=deadline,
        stipend_min=stipend_min,
        stipend_max=stipend_max,
        salary_min=salary_min,
        salary_max=salary_max,
        currency=currency,
        compensation_period=raw.compensation_period,
        is_estimated=raw.is_estimated,
    )
    raw_json = sanitize_raw_payload(
        raw.raw_payload,
        extra_secrets=extra_secrets,
        max_bytes=max_raw_bytes,
    )

    resolved_origin: JobOrigin = raw.origin or default_origin
    resolved_label = (
        raw.source_label.strip()[:120]
        if raw.source_label and raw.source_label.strip()
        else default_source_label
    )

    return NormalizedJob(
        external_id=ext_id,
        canonical_key=canonical_key,
        title=title,
        company=company,
        location=parsed_loc.city,
        location_raw=parsed_loc.location_raw,
        country=parsed_loc.country,
        is_remote=parsed_loc.is_remote,
        india_eligible=parsed_loc.india_eligible,
        opportunity_type=opp_type,
        description_text=description_text,
        description_truncated=description_truncated,
        apply_url=apply_url,
        source_attribution=(raw.source_attribution or "").strip()[:255] or None,
        origin=resolved_origin,
        source_label=resolved_label,
        posted_at=posted_at,
        deadline=deadline,
        deadline_source=deadline_source,
        deadline_confidence=deadline_confidence,
        stipend_min=stipend_min,
        stipend_max=stipend_max,
        salary_min=salary_min,
        salary_max=salary_max,
        currency=currency,
        compensation_period=raw.compensation_period,
        is_estimated=raw.is_estimated,
        raw_json=raw_json,
        content_hash=content_hash,
    )
