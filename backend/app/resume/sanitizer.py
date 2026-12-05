"""Post-LLM deterministic sanitizer for forbidden attributes, PII, URLs, and dates."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.resume.date_validator import validate_profile_dates
from app.resume.extract_text import is_contact_link, normalize_http_url
from app.resume.pii_mask import mask_sensitive_ids
from app.resume.url_verifier import verify_profile_urls_detailed
from app.schemas.profile import Education, Experience, ExtractedSkill, Project, ResumeProfile

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,24}$")
_INLINE_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,24}"
)
_PHONE_RE = re.compile(r"^\+?\d[\d\s\-()]{7,18}\d$")
_DATE_LOOKALIKE_RE = re.compile(
    r"^(?:\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{4}[-/.]\d{1,2}[-/.]\d{1,2})$"
)
_INLINE_PHONE_RE = re.compile(r"(?<![\w+])(?:\+?\d[\d\s\-()]{8,15}\d)(?!\w)")
_URL_RE = re.compile(r"https?://[^\s<>\"'\])}]{1,1000}", re.IGNORECASE)

# Scrub forbidden demographic / identity clauses while preserving legitimate city/employer names.
_FORBIDDEN_CLAUSE_RES: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?i)\b(?:date\s*of\s*birth|d\.?o\.?b\.?|birth\s*date|born\s+on)\s*[:=-]?\s*"
        r"(?:\d{1,4}[-/.\s](?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|\d{1,2})"
        r"[-/.\s]\d{2,4}|\d{4}-\d{2}-\d{2}|[A-Za-z]+\s+\d{1,2},?\s+\d{4})"
    ),
    re.compile(r"(?i)\b(?:age)\s*[:=-]\s*\d{1,3}(?:\s*(?:years?|yrs?))?\b"),
    re.compile(r"(?i)\b\d{2}\s*[-\s]?(?:years?\s*old|yrs?\s*old)\b"),
    re.compile(
        r"(?i)\b(?:gender|sex)\s*[:=-]\s*(?:male|female|non-binary|nonbinary|other|prefer\s+not)\b"
    ),
    re.compile(r"(?i)\b(?:religion)\s*[:=-]?\s*[A-Za-z]+(?:\s+[A-Za-z]+)?"),
    re.compile(
        r"(?i)\b(?:caste|sub-?caste|category)\s*[:=-]\s*(?:sc|st|obc|ews|general|[A-Za-z]+)\b"
    ),
    re.compile(
        r"(?i)\b(?:marital\s*status)\s*[:=-]?\s*(?:single|married|unmarried|divorced|widowed)\b"
    ),
    re.compile(r"(?i)\b(?:nationality|citizenship)\s*[:=-]?\s*[A-Za-z]+(?:\s+[A-Za-z]+)?"),
    re.compile(
        r"(?i)\b(?:father(?:'?s?\s*name)?|mother(?:'?s?\s*name)?|parent'?s?\s*(?:name|details?)|"
        r"guardian(?:'?s?\s*name)?)\s*[:=-]\s*[^,.;\n]+"
    ),
    re.compile(
        r"(?i)\b(?:aadhaar|pan\s*(?:card|no\.?|number)|passport|voter\s*id|driving\s*licen[cs]e|"
        r"ration\s*card)\s*[:=-]?\s*[A-Za-z0-9\- ]{4,25}"
    ),
    re.compile(r"(?i)\b(?:profile\s*photo|profile\s*picture|headshot|photograph\s*attached)\b"),
)


_DATE_WARNING_MESSAGES: dict[str, str] = {
    "future_start_date": "Removed an implausible future start date in Experience.",
    "invalid_start_format": "Removed an invalid Experience start date (use YYYY-MM).",
    "invalid_end_format": "Removed an invalid Experience end date (use YYYY-MM or 'present').",
    "end_before_start": "Removed an Experience end date earlier than its start date.",
    "future_education_start_year": "Removed an implausible future Education start year.",
    "education_end_before_start": "Removed an Education end year earlier than its start year.",
    "implausible_education_span": "Adjusted an implausible Education year range.",
}


@dataclass(frozen=True)
class SanitizationReport:
    """Non-PII counts and user-facing messages of deterministic cleanups executed post-edit."""

    dropped_unverified_urls: int = 0
    date_audit_reasons: tuple[str, ...] = ()
    cleared_invalid_email: bool = False
    cleared_invalid_phone: bool = False
    warnings: tuple[str, ...] = ()


def scrub_narrative_text(text: str, *, strip_contact_urls: bool = True) -> str:
    """Scrub national IDs, emails, phones, forbidden attributes, and contact URLs from prose."""
    cleaned = mask_sensitive_ids(text)
    if "@" in cleaned:
        cleaned = _INLINE_EMAIL_RE.sub("[REDACTED]", cleaned)
    if any(ch.isdigit() for ch in cleaned):
        cleaned = _INLINE_PHONE_RE.sub("[REDACTED]", cleaned)
    for pattern in _FORBIDDEN_CLAUSE_RES:
        cleaned = pattern.sub("[REDACTED]", cleaned)
    if strip_contact_urls and "http" in cleaned.lower():

        def _scrub_url(match: re.Match[str]) -> str:
            raw = match.group(0).rstrip(".,;:")
            norm = normalize_http_url(raw)
            if norm is not None and not is_contact_link(norm):
                return norm
            return "[REDACTED_LINK]"

        cleaned = _URL_RE.sub(_scrub_url, cleaned)
    cleaned = re.sub(r"[ \t]+", " ", cleaned).strip()
    return cleaned


def _scrub_optional_str(value: str | None) -> str | None:
    if value is None:
        return None
    scrubbed = scrub_narrative_text(value)
    return scrubbed or None


def sanitize_resume_profile(
    profile: ResumeProfile,
    *,
    extracted_links: Sequence[dict[str, Any]] | None,
    extracted_text: str,
    max_link_chars: int = 300,
    allow_manual_https: bool = False,
) -> tuple[ResumeProfile, SanitizationReport]:
    """Validate dates/URLs/contact formats and scrub forbidden PII across every profile field."""
    dated_profile, date_reasons = validate_profile_dates(profile)
    url_profile, dropped_urls, url_warnings = verify_profile_urls_detailed(
        dated_profile,
        extracted_links=extracted_links,
        extracted_text=extracted_text,
        max_link_chars=max_link_chars,
        allow_manual_https=allow_manual_https,
    )

    warnings: list[str] = list(url_warnings)
    seen_warnings: set[str] = set(warnings)
    redacted_sections: list[str] = []

    def _add_warning(msg: str) -> None:
        if msg not in seen_warnings:
            seen_warnings.add(msg)
            warnings.append(msg)

    def _scrub_field(value: str, section: str) -> str:
        scrubbed = scrub_narrative_text(value)
        if (
            scrubbed != re.sub(r"[ \t]+", " ", value).strip()
            and ("[REDACTED" in scrubbed or "XXXX" in scrubbed)
            and section not in redacted_sections
        ):
            redacted_sections.append(section)
        return scrubbed

    def _scrub_opt(value: str | None, section: str) -> str | None:
        if value is None:
            return None
        return _scrub_field(value, section) or None

    for reason in date_reasons:
        _add_warning(_DATE_WARNING_MESSAGES.get(reason, "Adjusted an invalid date or year range."))

    email = url_profile.contact.email.strip() if url_profile.contact.email else None
    cleared_email = False
    if email and not _EMAIL_RE.match(email):
        email = None
        cleared_email = True
        _add_warning("Removed invalid email address format.")

    phone = url_profile.contact.phone.strip() if url_profile.contact.phone else None
    cleared_phone = False
    if phone:
        digits_only = re.sub(r"\D", "", phone)
        looks_like_12d_id = (
            len(digits_only) == 12
            and not phone.startswith("+")
            and not digits_only.startswith("91")
        )
        if (
            not _PHONE_RE.match(phone)
            or _DATE_LOOKALIKE_RE.match(phone)
            or len(digits_only) < 10
            or len(digits_only) > 13
            or looks_like_12d_id
        ):
            phone = None
            cleared_phone = True
            _add_warning("Removed invalid phone number or ID-like number from Contact.")

    clean_contact = url_profile.contact.model_copy(
        update={
            "full_name": _scrub_opt(url_profile.contact.full_name, "Contact"),
            "email": email,
            "phone": phone,
            "location": _scrub_opt(url_profile.contact.location, "Contact"),
        }
    )

    clean_edu: list[Education] = [
        edu.model_copy(
            update={
                "institution": _scrub_field(edu.institution, "Education"),
                "degree": _scrub_opt(edu.degree, "Education"),
                "field_of_study": _scrub_opt(edu.field_of_study, "Education"),
                "grade": _scrub_opt(edu.grade, "Education"),
            }
        )
        for edu in url_profile.education
    ]

    clean_exp: list[Experience] = [
        exp.model_copy(
            update={
                "company": _scrub_field(exp.company, "Experience"),
                "role": _scrub_field(exp.role, "Experience"),
                "summary": [
                    _scrub_field(bullet, "Experience") for bullet in exp.summary if bullet.strip()
                ],
                "skills_used": [
                    _scrub_field(s, "Experience") for s in exp.skills_used if s.strip()
                ],
            }
        )
        for exp in url_profile.experience
    ]

    clean_projects: list[Project] = [
        proj.model_copy(
            update={
                "name": _scrub_field(proj.name, "Projects"),
                "description": _scrub_field(proj.description, "Projects"),
                "tech": [_scrub_field(t, "Projects") for t in proj.tech if t.strip()],
            }
        )
        for proj in url_profile.projects
    ]

    clean_skills: list[ExtractedSkill] = [
        sk.model_copy(
            update={
                "name": _scrub_field(sk.name, "Skills"),
                "evidence": _scrub_field(sk.evidence, "Skills")[:200],
            }
        )
        for sk in url_profile.skills
    ]

    sanitized = url_profile.model_copy(
        update={
            "contact": clean_contact,
            "summary": _scrub_opt(url_profile.summary, "Summary"),
            "education": clean_edu,
            "experience": clean_exp,
            "projects": clean_projects,
            "skills": clean_skills,
            "certifications": [
                _scrub_field(c, "Certifications") for c in url_profile.certifications if c.strip()
            ],
            "achievements": [
                _scrub_field(a, "Achievements") for a in url_profile.achievements if a.strip()
            ],
            "languages_spoken": [
                _scrub_field(lang, "Languages")
                for lang in url_profile.languages_spoken
                if lang.strip()
            ],
            "target_roles_suggested": [
                _scrub_field(role, "Target roles")
                for role in url_profile.target_roles_suggested
                if role.strip()
            ],
        }
    )

    for section in redacted_sections:
        _add_warning(
            f"Redacted disallowed personal attribute, ID, or contact detail from {section}."
        )

    report = SanitizationReport(
        dropped_unverified_urls=dropped_urls,
        date_audit_reasons=tuple(date_reasons),
        cleared_invalid_email=cleared_email,
        cleared_invalid_phone=cleared_phone,
        warnings=tuple(warnings),
    )
    return sanitized, report
