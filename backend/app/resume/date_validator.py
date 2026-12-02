"""Deterministic date format, chronological ordering, and future-date sanity checks."""

import re
from datetime import UTC, datetime

from app.schemas.profile import Education, Experience, ResumeProfile

_PRESENT_VALUES = frozenset({"present", "current", "ongoing", "now", "till date", "to date"})
_YM_RE = re.compile(r"^(\d{4})-(\d{2})$")
_Y_RE = re.compile(r"^(\d{4})$")


def _parse_year_month(raw: str) -> tuple[int, int] | None:
    m = _YM_RE.match(raw)
    if m:
        yr, mo = int(m.group(1)), int(m.group(2))
        if 1970 <= yr <= 2100 and 1 <= mo <= 12:
            return (yr, mo)
        return None
    m_yr = _Y_RE.match(raw)
    if m_yr:
        yr = int(m_yr.group(1))
        if 1970 <= yr <= 2100:
            return (yr, 1)
    return None


def _normalize_exp_date(
    raw: str | None,
    *,
    allow_present: bool,
    max_ym: tuple[int, int] | None = None,
) -> tuple[str | None, bool]:
    if raw is None:
        return None, False
    cleaned = raw.strip()
    if not cleaned:
        return None, False
    if cleaned.lower() in _PRESENT_VALUES:
        return ("present", False) if allow_present else (None, True)
    parsed = _parse_year_month(cleaned)
    if parsed is None:
        return None, True
    if max_ym is not None and parsed > max_ym:
        return None, True
    if _YM_RE.match(cleaned):
        return f"{parsed[0]:04d}-{parsed[1]:02d}", False
    return f"{parsed[0]:04d}", False


def validate_profile_dates(
    profile: ResumeProfile,
    *,
    reference_now: datetime | None = None,
) -> tuple[ResumeProfile, list[str]]:
    """Enforce valid date formats, non-inverted spans, and plausible bounds on dates."""
    now = reference_now or datetime.now(UTC)
    max_start_month_total = now.year * 12 + (now.month - 1) + 2
    max_start_ym = (max_start_month_total // 12, (max_start_month_total % 12) + 1)
    max_edu_start_year = now.year + 1
    max_edu_end_year = now.year + 6

    reasons: list[str] = []

    clean_edu: list[Education] = []
    for edu in profile.education:
        start_y = edu.start_year
        end_y = edu.end_year
        if start_y is not None and (start_y < 1970 or start_y > max_edu_start_year):
            start_y = None
            reasons.append("invalid_edu_start_year")
        if end_y is not None and (end_y < 1970 or end_y > max_edu_end_year):
            end_y = None
            reasons.append("invalid_edu_end_year")
        if start_y is not None and end_y is not None and start_y > end_y:
            end_y = None
            reasons.append("inverted_edu_dates")
        clean_edu.append(edu.model_copy(update={"start_year": start_y, "end_year": end_y}))

    clean_exp: list[Experience] = []
    for exp in profile.experience:
        start_val, start_bad = _normalize_exp_date(
            exp.start, allow_present=False, max_ym=max_start_ym
        )
        if start_bad:
            reasons.append("invalid_exp_start_date")
        end_val, end_bad = _normalize_exp_date(
            exp.end, allow_present=True, max_ym=max_start_ym
        )
        if end_bad:
            reasons.append("invalid_exp_end_date")
        if start_val is not None and end_val is not None and end_val != "present":
            s_ym = _parse_year_month(start_val)
            e_ym = _parse_year_month(end_val)
            if s_ym is not None and e_ym is not None and s_ym > e_ym:
                end_val = None
                reasons.append("inverted_exp_dates")
        clean_exp.append(exp.model_copy(update={"start": start_val, "end": end_val}))

    return profile.model_copy(update={"education": clean_edu, "experience": clean_exp}), reasons
