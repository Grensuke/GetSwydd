"""Deterministic Task 1.1 experience extraction and non-intern seniority signals."""

import re
from dataclasses import dataclass

HARD_EXCLUDE_MIN_EXPERIENCE_YEARS = 3
_MAX_SANE_EXPERIENCE_YEARS = 25

_INTERN_TITLE_RE = re.compile(
    r"\b(?:intern|internship|internships|co-op|coop|apprentice|apprenticeship|"
    r"trainee|summer\s+analyst)\b",
    re.IGNORECASE,
)

# Strictly score signals for M7 (never a blind ingestion title drop)
_SENIORITY_MANAGER_RE = re.compile(r"\bmanager\b", re.IGNORECASE)
_SENIORITY_ASSOCIATE_RE = re.compile(r"\bassociate\b", re.IGNORECASE)

_FRESHER_CUE_RE = re.compile(
    r"\b(?:freshers?|fresh\s+graduates?|entry[\s-]level|new\s+grads?|graduate\s+engineers?|"
    r"0\s*[-–to]+\s*1\s*\+?\s*(?:years?|yrs?))\b",
    re.IGNORECASE,
)

_PREFERRED_LINE_RE = re.compile(
    r"\b(?:preferred|nice\s+to\s+have|good\s+to\s+have|bonus|desirable|plus|ideally|"
    r"advantage(?:ous)?|optional)\b",
    re.IGNORECASE,
)

_PREFERRED_SECTION_HDR_RE = re.compile(
    r"^\s*(?:#+\s*|[-*•]?\s*)(?:preferred|nice\s+to\s+have|good\s+to\s+have|"
    r"bonus(?:\s+points?)?|desired|optional)\b",
    re.IGNORECASE,
)

_RESET_SECTION_HDR_RE = re.compile(
    r"^\s*(?:#+\s*|[-*•]?\s*)(?:required|requirements?|minimum|min\.?\s+qualifications?|"
    r"basic\s+qualifications?|must\s+have|what\s+you(?:'ll|\s+will)?\s+(?:need|bring)|"
    r"responsibilities|eligibility|qualifications?|skills)\b",
    re.IGNORECASE,
)

# Reject company-history, marketing tenure, and academic duration false positives
_NON_EXPERIENCE_AFTER_RE = re.compile(
    r"^\s*(?:of\s+)?(?:in\s+business|history|heritage|in\s+the\s+market|old\b|ago\b|"
    r"degree|b\.?\s?tech|b\.?\s?e\.?|bachelor(?:'?s)?|master(?:'?s)?|m\.?\s?tech|"
    r"mba|phd|diploma|course|program|warranty|bond)\b",
    re.IGNORECASE,
)
_NON_EXPERIENCE_CONTEXT_RE = re.compile(
    r"\b(?:in\s+business|of\s+history|company\s+history|of\s+heritage|in\s+the\s+market|"
    r"serving\s+customers|since\s+(?:19|20)\d{2}|bachelor(?:'?s)?\s+degree|"
    r"master(?:'?s)?\s+degree|\d[\s-]*year\s+(?:degree|b\.?\s?tech|b\.?\s?e\.?|diploma|mba))\b",
    re.IGNORECASE,
)

_YEARS_BEFORE_EXP_CONTEXT_RE = re.compile(
    r"(?i)\b(?:(?:minimum|min\.?|at\s+least|requires?|requiring|must\s+have|with|around|"
    r"over|more\s+than)\s+)?"
    r"(\d{1,2})(?:\s*[-–to]+\s*(\d{1,2}))?\s*\+?\s*(?:years?|yrs?)\s+"
    r"(?:of\s+)?(?:[A-Za-z0-9/+&-]+\s+){0,3}"
    r"(?:experience|exp\b)"
)

_EXP_CONTEXT_BEFORE_YEARS_RE = re.compile(
    r"(?i)\b(?:minimum|min\.?|at\s+least|requires?|requiring|must\s+have|required|"
    r"(?:[A-Za-z0-9/+.-]+\s+){0,2}(?:experience|exp\.?))"
    r"\s*(?::|-|–|of|in|with|required|is|should\s+be|\()?\s*"
    r"(\d{1,2})(?:\s*[-–to]+\s*(\d{1,2}))?\s*\+?\s*(?:years?|yrs?)(?:\s*\))?"
)

_PREFERRED_YEARS_RE = re.compile(
    r"(?i)\b(\d{1,2})(?:\s*[-–to]+\s*(\d{1,2}))?\s*\+?\s*(?:years?|yrs?)\b"
)

_CLAUSE_SPLIT_RE = re.compile(r"[;.|]\s*")


@dataclass(frozen=True, slots=True)
class ExperienceExtraction:
    """Structured deterministic experience and non-intern title-signal extraction."""

    min_experience_years: int | None
    max_experience_years: int | None
    preferred_experience_years: int | None
    has_fresher_cue: bool
    has_seniority_manager: bool
    has_seniority_associate: bool
    evidence: str | None = None

    def seniority_signals(self) -> list[str]:
        """Return ordered non-intern seniority review signals for scoring/flags."""
        signals: list[str] = []
        if self.has_seniority_manager:
            signals.append("manager")
        if self.has_seniority_associate:
            signals.append("associate")
        return signals


def _parse_year_bounds(lo_raw: str, hi_raw: str | None) -> tuple[int, int | None] | None:
    lo = int(lo_raw)
    hi = int(hi_raw) if hi_raw is not None else None
    if lo < 0 or lo > _MAX_SANE_EXPERIENCE_YEARS:
        return None
    if hi is not None:
        if hi > _MAX_SANE_EXPERIENCE_YEARS or hi < 0:
            return None
        if hi < lo:
            lo, hi = hi, lo
    return lo, hi


def _collect_clause_matches(
    clause: str, *, is_preferred: bool
) -> tuple[list[tuple[int, int | None, str]], list[tuple[int, int | None, str]]]:
    req: list[tuple[int, int | None, str]] = []
    pref: list[tuple[int, int | None, str]] = []
    if not clause.strip() or _NON_EXPERIENCE_CONTEXT_RE.search(clause):
        return req, pref

    used_spans: list[tuple[int, int]] = []
    patterns = (
        (_YEARS_BEFORE_EXP_CONTEXT_RE, _EXP_CONTEXT_BEFORE_YEARS_RE, _PREFERRED_YEARS_RE)
        if is_preferred
        else (_YEARS_BEFORE_EXP_CONTEXT_RE, _EXP_CONTEXT_BEFORE_YEARS_RE)
    )
    for rx in patterns:
        for m in rx.finditer(clause):
            start, end = m.span()
            if any(not (end <= u0 or start >= u1) for u0, u1 in used_spans):
                continue
            trailing = clause[end : end + 40]
            if _NON_EXPERIENCE_AFTER_RE.match(trailing):
                continue
            parsed = _parse_year_bounds(m.group(1), m.group(2))
            if parsed is None:
                continue
            used_spans.append((start, end))
            lo, hi = parsed
            snippet = m.group(0).strip()[:200]
            if is_preferred:
                pref.append((lo, hi, snippet))
            else:
                req.append((lo, hi, snippet))
    return req, pref


def extract_experience_requirements(
    title: str,
    description_text: str,
    *,
    opportunity_type: str = "job",
) -> ExperienceExtraction:
    """Extract required vs preferred min/max experience years and title review signals."""
    clean_title = (title or "").strip()
    is_intern = opportunity_type == "internship" or bool(_INTERN_TITLE_RE.search(clean_title))
    has_mgr = not is_intern and bool(_SENIORITY_MANAGER_RE.search(clean_title))
    has_assoc = not is_intern and bool(_SENIORITY_ASSOCIATE_RE.search(clean_title))

    combined = f"{clean_title}\n{description_text or ''}"
    has_fresher_cue = bool(_FRESHER_CUE_RE.search(combined))

    req_hits: list[tuple[int, int | None, str]] = []
    pref_hits: list[tuple[int, int | None, str]] = []
    in_preferred_section = False

    for raw_line in combined.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if _PREFERRED_SECTION_HDR_RE.match(line):
            in_preferred_section = True
        elif _RESET_SECTION_HDR_RE.match(line):
            in_preferred_section = False

        clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(line) if c.strip()]
        if not clauses:
            clauses = [line]
        for clause in clauses:
            clause_pref = in_preferred_section or bool(_PREFERRED_LINE_RE.search(clause))
            c_req, c_pref = _collect_clause_matches(clause, is_preferred=clause_pref)
            req_hits.extend(c_req)
            pref_hits.extend(c_pref)

    min_req: int | None = max((lo for lo, _, _ in req_hits), default=None)
    max_req_candidates = [hi for _, hi, _ in req_hits if hi is not None]
    max_req: int | None = max(max_req_candidates) if max_req_candidates else None
    pref_min: int | None = min((lo for lo, _, _ in pref_hits), default=None)

    evidence: str | None = None
    if req_hits:
        best_req = max(req_hits, key=lambda item: item[0])
        evidence = best_req[2]
    elif pref_hits:
        evidence = pref_hits[0][2]

    return ExperienceExtraction(
        min_experience_years=min_req,
        max_experience_years=max_req,
        preferred_experience_years=pref_min,
        has_fresher_cue=has_fresher_cue,
        has_seniority_manager=has_mgr,
        has_seniority_associate=has_assoc,
        evidence=evidence,
    )


def is_hard_excluded_experience(
    opportunity_type: str,
    extraction: ExperienceExtraction,
) -> bool:
    """Return True when deterministic min experience >= 3 excludes non-internship student jobs."""
    return (
        opportunity_type != "internship"
        and extraction.min_experience_years is not None
        and extraction.min_experience_years >= HARD_EXCLUDE_MIN_EXPERIENCE_YEARS
    )


def enrichment_priority_bucket(
    opportunity_type: str,
    extraction: ExperienceExtraction,
) -> int:
    """Order survivor jobs for enrichment backfill: internships, <=1yr, 2yr band, rest."""
    if opportunity_type == "internship":
        return 0
    if (
        extraction.min_experience_years is not None and extraction.min_experience_years <= 1
    ) or extraction.has_fresher_cue:
        return 1
    if extraction.min_experience_years == 2:
        return 2
    return 3


_GRAD_YEAR_MIN = 2020
_GRAD_YEAR_MAX = 2035

_YEAR_LIST_FRAG = r"(20[23]\d(?:\s*(?:,|/|&|\band\b|\bor\b|-|–|to)\s*20[23]\d)*)"
_GRAD_YEARS_BEFORE_KW_RE = re.compile(
    rf"(?i)\b{_YEAR_LIST_FRAG}\s*(?:batch(?:es)?|graduat(?:es?|ing)|class|pass(?:ing)?\s*-?\s*out(?:s)?)\b"
)
_GRAD_KW_BEFORE_YEARS_RE = re.compile(
    rf"(?i)\b(?:class\s+of|batch\s+of|graduat(?:es?|ing)\s+(?:of|in|batch(?:\s+of)?)|"
    rf"passing\s+out\s+(?:in|batch(?:\s+of)?)|eligible\s+batch(?:es)?\s*:?|for\s+batches?\s*:?)\s*"
    rf"{_YEAR_LIST_FRAG}\b"
)
_GRAD_ENGINEER_TRAINEE_RE = re.compile(r"\bgraduate\s+engineer\s+trainee\b", re.IGNORECASE)
_RECENT_GRAD_ONLY_RE = re.compile(
    r"(?i)\b(?:recent\s+graduates?\s+only|fresh\s+graduates?\s+only|graduates?\s+only|"
    r"completed\s+graduation|already\s+graduated)\b"
)
_CURRENT_STUDENT_CUE_RE = re.compile(
    r"(?i)\b(?:currently\s+enrolled|pursuing\s+(?:their\s+|a\s+)?(?:b\.?\s?tech|b\.?\s?e|degree|"
    r"bachelor|master)|pre-final\s+year|ongoing\s+degree)\b"
)
_YEAR_TOKEN_RE = re.compile(r"\b(20[23]\d)\b")
_COHORT_TITLE_YEAR_RE = re.compile(
    r"(?i)\b(?:(20[23]\d)\s*(?:\([^)]*\)\s*)?"
    r"(?:(?:6[\s-]*month|summer|winter|spring|fall)\s+)?(?:intern(?:ship)?s?|co-?op)"
    r"|(?:summer|winter|spring|fall|cohort)\s+(20[23]\d))\b"
)


@dataclass(frozen=True, slots=True)
class BatchEligibilityExtraction:
    """Deterministic graduation-batch and recent-graduate-only eligibility cues."""

    min_grad_year: int | None
    max_grad_year: int | None
    allowed_grad_years: tuple[int, ...]
    requires_graduated_only: bool
    target_cohort_year: int | None = None
    evidence: str | None = None


def extract_graduation_batch_eligibility(
    title: str,
    description_text: str,
) -> BatchEligibilityExtraction:
    """Extract explicit graduation year/batch restrictions and Graduate Trainee constraints."""
    clean_title = (title or "").strip()
    combined = f"{clean_title}\n{description_text or ''}"
    years_found: set[int] = set()
    evidence_parts: list[str] = []

    for rx in (_GRAD_YEARS_BEFORE_KW_RE, _GRAD_KW_BEFORE_YEARS_RE):
        for match in rx.finditer(combined):
            snippet = re.sub(r"\s+", " ", match.group(0)).strip()[:160]
            raw_years = [int(y) for y in _YEAR_TOKEN_RE.findall(match.group(1))]
            valid = [y for y in raw_years if _GRAD_YEAR_MIN <= y <= _GRAD_YEAR_MAX]
            if valid:
                # Expand compact ranges like "2026-2028" when 2 years separated by dash/to.
                if len(valid) == 2 and re.search(r"[-–]|\bto\b", match.group(1), re.IGNORECASE):
                    lo, hi = min(valid), max(valid)
                    if hi - lo <= 5:
                        years_found.update(range(lo, hi + 1))
                    else:
                        years_found.update(valid)
                else:
                    years_found.update(valid)
                if snippet and snippet not in evidence_parts:
                    evidence_parts.append(snippet)

    cohort_year: int | None = None
    cohort_m = _COHORT_TITLE_YEAR_RE.search(clean_title)
    if cohort_m:
        y_str = cohort_m.group(1) or cohort_m.group(2)
        if y_str:
            cand_y = int(y_str)
            if _GRAD_YEAR_MIN <= cand_y <= _GRAD_YEAR_MAX:
                cohort_year = cand_y
                if not evidence_parts:
                    evidence_parts.append(cohort_m.group(0).strip()[:160])

    has_get_title = bool(_GRAD_ENGINEER_TRAINEE_RE.search(clean_title))
    has_recent_only = bool(_RECENT_GRAD_ONLY_RE.search(combined))
    allows_current_student = bool(_CURRENT_STUDENT_CUE_RE.search(combined))
    requires_grad_only = (has_get_title or has_recent_only) and not allows_current_student
    if requires_grad_only and not evidence_parts:
        evidence_parts.append(clean_title if has_get_title else "recent graduates only")

    sorted_years = tuple(sorted(years_found))
    return BatchEligibilityExtraction(
        min_grad_year=sorted_years[0] if sorted_years else None,
        max_grad_year=sorted_years[-1] if sorted_years else None,
        allowed_grad_years=sorted_years,
        requires_graduated_only=requires_grad_only,
        target_cohort_year=cohort_year,
        evidence=evidence_parts[0] if evidence_parts else None,
    )
