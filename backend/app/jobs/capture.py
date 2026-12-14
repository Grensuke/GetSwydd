"""Deterministic URL/platform policy gate and text extraction helpers for student capture."""

import ipaddress
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.core.config import Settings
from app.core.errors import PolicyViolationError, ValidationDomainError
from app.core.locations import ParsedJobLocation, parse_job_location
from app.db.models.profile import Skill
from app.jobs.deadlines import scan_deadline_cues
from app.jobs.enrich import DeterministicSkillMatcher, extract_deterministic_job_skills
from app.jobs.experience import (
    extract_experience_requirements,
    extract_graduation_batch_eligibility,
)
from app.jobs.html_clean import strip_html_to_text
from app.jobs.models import CompensationPeriod, DeadlineSource, OpportunityType
from app.jobs.normalize import compute_canonical_key, detect_opportunity_type
from app.jobs.policy import SourcePolicy

DEFAULT_CAPTURE_SOURCE_LABEL = "Added by you"

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\w)(?:\+91[-\s]?|0)?[6-9]\d{4}[-\s]?\d{5}(?!\w)")
_URL_TOKEN_RE = re.compile(r"https?://[^\s<>\"'\)\]]+", re.IGNORECASE)
_BARE_DOMAIN_PATH_RE = re.compile(
    r"(?:^|[\s(>\"'])((?:[a-z0-9-]+\.)+[a-z]{2,}(?:/[^\s<>\"'\)\]]*)?)",
    re.IGNORECASE,
)
_LOCAL_HOST_SUFFIXES = (".local", ".localhost", ".internal", ".arpa", ".home.arpa", ".lan")
_TRACKING_PARAM_PREFIXES = ("utm_", "fbclid", "gclid", "mc_cid", "mc_eid")
_TITLE_LINE_RE = re.compile(r"(?im)^(?:role|position|title|job\s*title)\s*[:\-–]\s*(.+)$")
_COMPANY_LINE_RE = re.compile(r"(?im)^(?:company|organization|employer)\s*[:\-–]\s*(.+)$")
_LOCATION_LINE_RE = re.compile(r"(?im)^(?:location|city|work\s*location)\s*[:\-–]\s*(.+)$")
_AT_ROLE_LINE_RE = re.compile(r"^(.{3,110}?)\s+(?:at|@)\s+(.{2,80})$", re.IGNORECASE)
_STIPEND_RANGE_RE = re.compile(
    r"(?i)(?:₹|rs\.?|inr)\s*([\d,]{3,9})\s*(?:[-–to]{1,3}\s*(?:₹|rs\.?|inr)?\s*([\d,]{3,9}))?\s*"
    r"(?:/\s*(?:mo(?:nth)?)|per\s+month|p\.?\s*m\.?|monthly)",
)
_LPA_RANGE_RE = re.compile(
    r"(?i)(\d+(?:\.\d+)?)\s*(?:[-–to]{1,3}\s*(\d+(?:\.\d+)?))?\s*lpa\b",
)


def _is_forbidden_hostname(hostname: str) -> bool:
    host = hostname.strip().lower().rstrip(".")
    if not host:
        return True
    if host == "localhost" or host.endswith(_LOCAL_HOST_SUFFIXES):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        # Reject single-label hostnames (e.g. http://intranet/apply) cleanly.
        return "." not in host
    else:
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            return True
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            mapped = ip.ipv4_mapped
            if (
                mapped.is_private
                or mapped.is_loopback
                or mapped.is_link_local
                or mapped.is_multicast
                or mapped.is_reserved
                or mapped.is_unspecified
            ):
                return True
        return False


def validate_capture_apply_url(raw_url: str | None) -> str | None:
    """Validate optional pasted apply URL statically (no creds, no SSRF hosts, no HTTP fetch)."""
    cleaned = (raw_url or "").strip()
    if not cleaned:
        return None
    if len(cleaned) > 1000:
        raise ValidationDomainError("Apply link must be 1000 characters or fewer.")
    if any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise ValidationDomainError("Apply link must not contain spaces or control characters.")

    parsed = urlsplit(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.netloc:
        raise ValidationDomainError("Apply link must use http:// or https://.")
    if parsed.username is not None or parsed.password is not None:
        raise ValidationDomainError("Apply link must not include embedded credentials.")

    host = parsed.hostname
    if not host or _is_forbidden_hostname(host):
        raise ValidationDomainError(
            "Apply link must point to a public web URL (localhost and private IPs are not allowed)."
        )
    return cleaned


def normalize_url_candidates(url: str | None) -> list[str]:
    """Build normalized URL comparison variants without modifying stored apply_url."""
    if not url:
        return []
    cleaned = url.strip()
    if not cleaned:
        return []
    variants = [cleaned]
    parsed = urlsplit(cleaned)
    kept_params = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if not any(k.lower().startswith(pref) for pref in _TRACKING_PARAM_PREFIXES)
    ]
    clean_path = parsed.path.rstrip("/") or "/"
    normalized = urlunsplit(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            clean_path,
            urlencode(kept_params),
            "",
        )
    )
    if normalized not in variants:
        variants.append(normalized)
    if normalized.endswith("/") and len(clean_path) > 1:
        variants.append(normalized.rstrip("/"))
    return variants


def clean_capture_text(raw_text: str, *, min_chars: int, max_chars: int) -> str:
    """Strip any raw HTML tags into plain text and enforce min/max char bounds."""
    plain = strip_html_to_text(raw_text or "")
    plain = re.sub(r"\n{3,}", "\n\n", plain).strip()
    if len(plain) < min_chars:
        raise ValidationDomainError(
            f"Please paste at least {min_chars} characters of the job posting."
        )
    if len(plain) > max_chars:
        plain = plain[:max_chars].rsplit(" ", 1)[0].rstrip() or plain[:max_chars].rstrip()
    return plain


def scrub_capture_text_for_llm(text: str) -> str:
    """Redact accidental emails or Indian phone numbers before sending third-party text to LLM."""
    scrubbed = _EMAIL_RE.sub("[redacted-email]", text)
    scrubbed = _PHONE_RE.sub("[redacted-phone]", scrubbed)
    return scrubbed


def _platform_display_name(key: str) -> str:
    names = {
        "internshala": "Internshala",
        "naukri": "Naukri",
        "linkedin": "LinkedIn",
        "unstop": "Unstop",
    }
    return names.get(key, key.title())


def _refused_platform_error(platform_key: str) -> PolicyViolationError:
    display = _platform_display_name(platform_key)
    return PolicyViolationError(
        f"Direct capture from {display} is not supported under GetSwydd's source policy.",
        details={
            "source": platform_key,
            "method": "user_capture",
            "reason": "platform_excluded_by_policy",
        },
    )


def _iter_text_urls(text: str) -> list[tuple[str, str]]:
    """Extract (host, path) pairs from http(s) URLs and bare job-domain links in pasted text."""
    results: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for m in _URL_TOKEN_RE.finditer(text):
        parsed = urlsplit(m.group(0))
        host = (parsed.hostname or "").lower().rstrip(".")
        path = (parsed.path or "/").lower()
        if host and (host, path) not in seen:
            seen.add((host, path))
            results.append((host, path))

    for m in _BARE_DOMAIN_PATH_RE.finditer(text):
        token = m.group(1).strip().rstrip(".,;:)")
        if "://" in token or "/" not in token:
            continue
        parsed = urlsplit(f"https://{token}")
        host = (parsed.hostname or "").lower().rstrip(".")
        path = (parsed.path or "/").lower()
        if host and (host, path) not in seen:
            seen.add((host, path))
            results.append((host, path))
    return results


def _path_matches_prefixes(path: str, prefixes: list[str]) -> bool:
    low_path = path.lower()
    return any(low_path.startswith(pref.lower()) for pref in prefixes)


def check_capture_platform_policy(
    *,
    policy: SourcePolicy,
    apply_url: str | None,
    pasted_text: str,
) -> str:
    """Enforce source_policy.json on apply_url and job-shaped URLs in text; return source_label."""
    # Ensure user_capture channel itself is not kill-switched globally.
    policy.require("user_capture", "user_capture")
    resolved_label = DEFAULT_CAPTURE_SOURCE_LABEL

    if apply_url:
        parsed = urlsplit(apply_url)
        matched = policy.match_host(parsed.hostname or "")
        if matched is not None:
            key, entry = matched
            if "user_capture" not in entry.allowed_methods or policy.is_kill_switched(key):
                raise _refused_platform_error(key)
            if entry.default_source_label:
                resolved_label = entry.default_source_label

    # For pasted text, refuse only URLs shaped like job listings on excluded platforms.
    for host, path in _iter_text_urls(pasted_text):
        matched = policy.match_host(host)
        if matched is None:
            continue
        key, entry = matched
        if "user_capture" not in entry.allowed_methods or policy.is_kill_switched(key):
            if entry.job_url_path_prefixes and _path_matches_prefixes(
                path, entry.job_url_path_prefixes
            ):
                raise _refused_platform_error(key)
        elif (
            resolved_label == DEFAULT_CAPTURE_SOURCE_LABEL
            and entry.default_source_label
            and (
                not entry.job_url_path_prefixes
                or _path_matches_prefixes(path, entry.job_url_path_prefixes)
            )
        ):
            resolved_label = entry.default_source_label

    return resolved_label


@dataclass(slots=True)
class DeterministicCaptureDraft:
    """Baseline structured draft extracted without LLM calls."""

    title: str | None
    company: str | None
    parsed_location: ParsedJobLocation
    location_raw: str
    opportunity_type: OpportunityType
    deadline: date | None
    deadline_source: DeadlineSource
    stipend_min: int | None
    stipend_max: int | None
    salary_min: int | None
    salary_max: int | None
    currency: str | None
    compensation_period: CompensationPeriod
    required_skills: list[str] = field(default_factory=list)
    preferred_skills: list[str] = field(default_factory=list)
    min_grad_year: int | None = None
    max_grad_year: int | None = None
    min_experience_years: int | None = None


_ISO_DEADLINE_IN_ANCHOR_RE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
_DMY_MONTH_DEADLINE_RE = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([A-Za-z]+),?\s+(20\d{2})\b"
)
_MONTH_MAP = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}


def _extract_deterministic_deadline(title: str, text: str) -> tuple[date | None, DeadlineSource]:
    scan = scan_deadline_cues(title, text)
    if not scan.has_strong_anchor:
        return None, "none"
    for anchor in scan.anchor_sentences:
        if iso_m := _ISO_DEADLINE_IN_ANCHOR_RE.search(anchor):
            try:
                return date.fromisoformat(iso_m.group(1)), "llm_extracted"
            except ValueError:
                continue
        if dmy_m := _DMY_MONTH_DEADLINE_RE.search(anchor):
            mon = _MONTH_MAP.get(dmy_m.group(2).lower())
            if mon is not None:
                try:
                    return date(int(dmy_m.group(3)), mon, int(dmy_m.group(1))), "llm_extracted"
                except ValueError:
                    continue
    return None, "none"


def extract_deterministic_capture_fields(
    text: str,
    *,
    settings: Settings,
    taxonomy: Sequence[Skill] = (),
    skill_matcher: DeterministicSkillMatcher | None = None,
) -> DeterministicCaptureDraft:
    """Deterministically infer title, company, location, skills, deadline, comp, and batch."""
    del settings
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    title: str | None = None
    company: str | None = None
    location_raw = ""

    if m_t := _TITLE_LINE_RE.search(text):
        title = re.sub(r"\s+", " ", m_t.group(1)).strip()[:200]
    if m_c := _COMPANY_LINE_RE.search(text):
        company = re.sub(r"\s+", " ", m_c.group(1)).strip()[:160]
    if m_l := _LOCATION_LINE_RE.search(text):
        location_raw = re.sub(r"\s+", " ", m_l.group(1)).strip()[:200]

    if not title and lines:
        first_line = lines[0][:140]
        if at_m := _AT_ROLE_LINE_RE.match(first_line):
            title = at_m.group(1).strip()
            company = company or at_m.group(2).strip()
        elif " - " in first_line:
            parts = [p.strip() for p in first_line.split(" - ", 1)]
            title = parts[0]
            if len(parts) > 1 and not company and len(parts[1]) <= 60:
                company = parts[1]
        elif len(first_line) <= 100:
            title = first_line

    if (
        not company
        and len(lines) >= 2
        and len(lines[1]) <= 60
        and not any(kw in lines[1].lower() for kw in ("http", "apply", "deadline", "stipend"))
    ):
        company = lines[1]

    if not location_raw:
        # Look for known city keywords inside first 500 chars via parse_job_location fallback.
        sample_loc = parse_job_location(text[:500])
        if sample_loc.city:
            location_raw = sample_loc.city
        elif sample_loc.is_remote:
            location_raw = "Remote"

    parsed_loc = parse_job_location(location_raw)
    if re.search(r"(?i)\b(?:remote|work\s+from\s+home|wfh)\b", text[:800]):
        parsed_loc = ParsedJobLocation(
            city=parsed_loc.city,
            country=parsed_loc.country or "India",
            is_remote=True,
            india_eligible=True,
            location_raw=parsed_loc.location_raw or location_raw or "Remote",
        )

    opp_type = detect_opportunity_type(title=title or "", description_text=text)
    deadline, deadline_source = _extract_deterministic_deadline(title or "", text)

    stipend_min: int | None = None
    stipend_max: int | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    currency: str | None = None
    comp_period: CompensationPeriod = "unknown"

    if st_m := _STIPEND_RANGE_RE.search(text):
        lo = int(st_m.group(1).replace(",", ""))
        hi = int(st_m.group(2).replace(",", "")) if st_m.group(2) else None
        if hi is not None and hi < lo:
            lo, hi = hi, lo
        stipend_min, stipend_max = lo, hi
        currency = "INR"
        comp_period = "monthly"
    elif lpa_m := _LPA_RANGE_RE.search(text):
        lo = int(round(float(lpa_m.group(1)) * 100_000))
        hi = int(round(float(lpa_m.group(2)) * 100_000)) if lpa_m.group(2) else None
        if hi is not None and hi < lo:
            lo, hi = hi, lo
        salary_min, salary_max = lo, hi
        currency = "INR"
        comp_period = "annual"

    exp_res = extract_experience_requirements(title=title or "", description_text=text)
    batch_res = extract_graduation_batch_eligibility(
        title=title or "",
        description_text=text,
    )

    req_skills: list[str] = []
    pref_skills: list[str] = []
    if taxonomy or skill_matcher is not None:
        req_skills, pref_skills = extract_deterministic_job_skills(
            title=title or "",
            description_text=text,
            taxonomy=taxonomy,
            matcher=skill_matcher,
        )

    return DeterministicCaptureDraft(
        title=title,
        company=company,
        parsed_location=parsed_loc,
        location_raw=location_raw,
        opportunity_type=opp_type,
        deadline=deadline,
        deadline_source=deadline_source,
        stipend_min=stipend_min,
        stipend_max=stipend_max,
        salary_min=salary_min,
        salary_max=salary_max,
        currency=currency,
        compensation_period=comp_period,
        required_skills=req_skills[:20],
        preferred_skills=pref_skills[:15],
        min_grad_year=batch_res.min_grad_year,
        max_grad_year=batch_res.max_grad_year,
        min_experience_years=exp_res.min_experience_years,
    )


def build_capture_canonical_keys(
    *,
    title: str,
    company: str,
    location: str | None,
    country: str | None = "India",
    opportunity_type: str = "job",
) -> list[str]:
    """Generate canonical_key candidates (with city and empty-city fallback) for shared dedupe."""
    primary = compute_canonical_key(
        company=company,
        title=title,
        city=location,
        country=country,
        opportunity_type=opportunity_type,
    )
    keys = [primary]
    if location:
        fallback = compute_canonical_key(
            company=company,
            title=title,
            city=None,
            country=country,
            opportunity_type=opportunity_type,
        )
        if fallback not in keys:
            keys.append(fallback)
    return keys
