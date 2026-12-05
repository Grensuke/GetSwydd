"""Deterministic M7 hard filters with ADR-024 location, eligibility, and experience guards."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.core.locations import ParsedJobLocation, parse_job_location
from app.db.models.job import Job
from app.db.models.preference import Preference
from app.jobs.experience import (
    BatchEligibilityExtraction,
    ExperienceExtraction,
    extract_experience_requirements,
    extract_graduation_batch_eligibility,
    is_hard_excluded_experience,
)

_NCR_EXPANSION: frozenset[str] = frozenset(
    {"delhi ncr", "delhi", "new delhi", "noida", "gurugram", "gurgaon", "faridabad", "ghaziabad"}
)
_STUDENT_JUNIOR_SENIORITIES: frozenset[str] = frozenset({"student", "fresher", "junior", ""})

_TECH_CANDIDATE_TOKENS_RE = re.compile(
    r"(?i)\b(?:software|developer|engineer(?:ing)?|backend|front\s?-?end|full\s?-?stack|"
    r"sde|swe|web|mobile|android|ios|cloud|devops|data|ml|ai|machine\s+learning|"
    r"security|cyber|qa|sdet|systems?|platform)\b"
)
_TECH_JOB_OVERRIDE_RE = re.compile(
    r"(?i)\b(?:software|developer|backend|front\s?-?end|full\s?-?stack|sde|swe|"
    r"machine\s+learning|data\s+scien(?:tist|ce)|data\s+engineer|devops|sdet|"
    r"quality\s+assurance|\bqa\b|cloud\s+engineer|platform\s+engineer|security\s+engineer|"
    r"android|ios|react|python|java|node)\b"
)
_NON_TECH_ROLE_FAMILIES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "marketing",
        re.compile(
            r"(?i)\b(?:digital\s+marketing|social\s+media|seo|sem|performance\s+marketing|"
            r"growth\s+marketing|brand\s+marketing|marketing\s+intern|content\s+marketing|"
            r"copywrit(?:er|ing)|content\s+writ(?:er|ing)|influencer\s+marketing)\b"
        ),
    ),
    (
        "accounting_finance",
        re.compile(
            r"(?i)\b(?:accounting|accountant|bookkeeping|payroll|chartered\s+accountant|"
            r"taxation|audit(?:ing|or)?|accounts\s+payable|accounts\s+receivable|"
            r"finance\s+(?:intern|analyst|apprentice|executive))\b"
        ),
    ),
    (
        "hr_people",
        re.compile(
            r"(?i)\b(?:human\s+resources|\bhr\b|people\s+operations|people\s+partner|"
            r"talent\s+acquisition|recruiter|recruiting|campus\s+recruiting)\b"
        ),
    ),
    (
        "sales_bd",
        re.compile(
            r"(?i)\b(?:business\s+development|sales\s+executive|inside\s+sales|"
            r"account\s+executive|telecaller|lead\s+generation|customer\s+success|"
            r"customer\s+support\s+executive|bpo|voice\s+process)\b"
        ),
    ),
    (
        "ops_legal_creative",
        re.compile(
            r"(?i)\b(?:supply\s+chain|logistics|procurement|legal\s+counsel|paralegal|"
            r"graphic\s+design(?:er)?|video\s+editor|workplace\s+experience|"
            r"learning\s+experience\s+design|instructional\s+design)\b"
        ),
    ),
)

_COMPANY_SUFFIX_RE = re.compile(
    r"(?i)\b(?:job\s+board|careers?|technologies|technology|tech|solutions?|"
    r"private\s+limited|pvt\.?\s*ltd\.?|limited|ltd\.?|inc\.?|llc\.?|corp\.?)\b"
)
_PUNCT_WS_RE = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True, slots=True)
class FilterDecision:
    """Outcome of M7 deterministic hard filters for a single candidate job."""

    passed: bool
    rejection_reason: str | None
    parsed_location: ParsedJobLocation
    experience: ExperienceExtraction


def is_role_family_mismatch(
    job_title: str,
    *,
    profile_json: dict[str, Any],
    preference: Preference | None,
) -> bool:
    """Reject non-tech role families when candidate targets technical engineering roles."""
    desired = list(preference.desired_roles) if preference is not None else []
    suggested = profile_json.get("target_roles_suggested") or []
    candidate_roles_text = " ".join(str(r) for r in (*desired, *suggested) if r)
    if not candidate_roles_text or not _TECH_CANDIDATE_TOKENS_RE.search(candidate_roles_text):
        return False

    title = (job_title or "").strip()
    if not title or _TECH_JOB_OVERRIDE_RE.search(title):
        return False

    for _family, pattern in _NON_TECH_ROLE_FAMILIES:
        if pattern.search(title):
            return not pattern.search(candidate_roles_text)
    return False


def _norm_dedupe_part(raw: str) -> str:
    return _PUNCT_WS_RE.sub(" ", (raw or "").strip().lower()).strip()


def build_job_dedupe_key(
    job: Job,
    parsed_loc: ParsedJobLocation | None = None,
) -> tuple[str, str, str]:
    """Build normalized (company, title, city_or_country) key for feed deduplication."""
    loc = parsed_loc or parse_job_location(
        job.location_raw,
        country_hint=job.country,
        workplace_type=("remote" if job.is_remote else None),
    )
    comp_stripped = _COMPANY_SUFFIX_RE.sub(" ", job.company or "")
    company_key = _norm_dedupe_part(comp_stripped) or _norm_dedupe_part(job.company or "")
    title_key = _norm_dedupe_part(job.title or "")
    loc_key = _norm_dedupe_part(
        loc.city or job.location or job.location_raw or loc.country or job.country or "india"
    )
    return (company_key, title_key, loc_key)


def dedupe_scored_candidates(
    items: Sequence[tuple[Job, FilterDecision, Any]],
    *,
    status_map: dict[Any, str],
) -> list[tuple[Job, FilterDecision, Any]]:
    """Keep a single highest-priority/richest posting per (company, normalized title, location)."""
    winners: dict[tuple[str, str, str], tuple[Job, FilterDecision, Any]] = {}

    def _rank_tuple(entry: tuple[Job, FilterDecision, Any]) -> tuple[Any, ...]:
        job, _dec, bd = entry
        u_stat = status_map.get(job.id, "new")
        is_tracked = 1 if u_stat in {"saved", "applied"} else 0
        has_emb = 1 if job.embedding is not None else 0
        has_dl = 1 if job.deadline is not None else 0
        skill_cnt = len(job.required_skills or []) + len(job.preferred_skills or [])
        cand_score = float(getattr(bd, "candidate_score", 0.0))
        recency = job.posted_at or job.created_at
        recency_ts = recency.timestamp() if recency is not None else 0.0
        return (is_tracked, cand_score, has_emb, has_dl, skill_cnt, recency_ts, str(job.id))

    for entry in items:
        job, dec, _bd = entry
        key = build_job_dedupe_key(job, dec.parsed_location)
        existing = winners.get(key)
        if existing is None or _rank_tuple(entry) > _rank_tuple(existing):
            winners[key] = entry
    return list(winners.values())


def resolve_job_batch_eligibility(job: Job) -> BatchEligibilityExtraction:
    """Merge persisted eligibility_json grad bounds with deterministic batch/GET extraction."""
    det = extract_graduation_batch_eligibility(job.title or "", job.description_text or "")
    elig = job.eligibility_json or {}
    stored_min = _parse_opt_int(elig.get("min_grad_year"))
    stored_max = _parse_opt_int(elig.get("max_grad_year"))
    stored_req_grad = bool(elig.get("requires_graduated_only"))

    eff_min = det.min_grad_year if det.min_grad_year is not None else stored_min
    eff_max = det.max_grad_year if det.max_grad_year is not None else stored_max
    if det.allowed_grad_years:
        allowed_years = det.allowed_grad_years
    elif eff_min is not None and eff_max is not None and 0 <= eff_max - eff_min <= 6:
        allowed_years = tuple(range(eff_min, eff_max + 1))
    else:
        allowed_years = ()

    return BatchEligibilityExtraction(
        min_grad_year=eff_min,
        max_grad_year=eff_max,
        allowed_grad_years=allowed_years,
        requires_graduated_only=det.requires_graduated_only or stored_req_grad,
        target_cohort_year=det.target_cohort_year,
        evidence=det.evidence,
    )


def _expand_preferred_cities(locations: list[str]) -> set[str]:
    cities = {loc.strip().lower() for loc in locations if loc and loc.strip()}
    if "delhi ncr" in cities:
        cities.update(_NCR_EXPANSION)
    return cities


def _parse_opt_int(val: Any) -> int | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int):
        return val
    try:
        return int(str(val).strip())
    except ValueError:
        return None


def resolve_job_experience(job: Job) -> ExperienceExtraction:
    """Merge persisted eligibility_json experience fields with deterministic Task 1.1 fallback."""
    det = extract_experience_requirements(
        job.title or "",
        job.description_text or "",
        opportunity_type=job.opportunity_type,
    )
    elig = job.eligibility_json or {}
    stored_min = _parse_opt_int(elig.get("min_experience_years"))
    stored_max = _parse_opt_int(elig.get("max_experience_years"))
    stored_pref = _parse_opt_int(elig.get("preferred_experience_years"))

    eff_min = det.min_experience_years if det.min_experience_years is not None else stored_min
    eff_max = det.max_experience_years if det.max_experience_years is not None else stored_max
    eff_pref = (
        det.preferred_experience_years
        if det.preferred_experience_years is not None
        else stored_pref
    )
    return ExperienceExtraction(
        min_experience_years=eff_min,
        max_experience_years=eff_max,
        preferred_experience_years=eff_pref,
        has_fresher_cue=det.has_fresher_cue or bool(elig.get("has_fresher_cue")),
        has_seniority_manager=det.has_seniority_manager,
        has_seniority_associate=det.has_seniority_associate,
        evidence=det.evidence,
    )


def evaluate_job_filters(
    job: Job,
    *,
    profile_json: dict[str, Any],
    preference: Preference | None,
    today_ist: date,
    user_status: str | None = None,
) -> FilterDecision:
    """Apply M7 deterministic hard filters without ever dropping uncertain eligibility."""
    parsed_loc = parse_job_location(
        job.location_raw,
        country_hint=job.country,
        workplace_type=("remote" if job.is_remote else None),
    )
    exp = resolve_job_experience(job)

    if not job.is_active:
        return FilterDecision(False, "inactive_job", parsed_loc, exp)

    if job.deadline is not None and job.deadline < today_ist:
        return FilterDecision(False, "deadline_passed", parsed_loc, exp)

    if user_status in {"dismissed", "applied"}:
        return FilterDecision(False, f"user_status_{user_status}", parsed_loc, exp)

    if not parsed_loc.india_eligible and (job.country or "").strip().lower() != "india":
        return FilterDecision(False, "not_india_eligible", parsed_loc, exp)

    opp_types = (
        list(preference.opportunity_types)
        if preference is not None and preference.opportunity_types
        else ["internship", "job"]
    )
    if job.opportunity_type not in opp_types:
        return FilterDecision(False, "opportunity_type_mismatch", parsed_loc, exp)

    if is_role_family_mismatch(job.title or "", profile_json=profile_json, preference=preference):
        return FilterDecision(False, "role_family_mismatch", parsed_loc, exp)

    # Experience guard: hard-exclude min >= 3 for student/fresher/junior profiles
    raw_seniority = str(profile_json.get("inferred_seniority") or "").strip().lower()
    if raw_seniority in _STUDENT_JUNIOR_SENIORITIES and is_hard_excluded_experience(
        job.opportunity_type, exp
    ):
        return FilterDecision(False, "experience_min_3plus_years", parsed_loc, exp)

    # Location & remote matching
    pref_locs = list(preference.locations) if preference is not None else []
    remote_ok = bool(preference.remote_ok) if preference is not None else True
    job_is_remote = bool(job.is_remote or parsed_loc.is_remote)
    if pref_locs:
        allowed_cities = _expand_preferred_cities(pref_locs)
        city_match = bool(parsed_loc.city and parsed_loc.city.lower() in allowed_cities)
        if not (city_match or (remote_ok and job_is_remote)):
            return FilterDecision(False, "location_mismatch", parsed_loc, exp)
    elif not remote_ok and job_is_remote and not parsed_loc.city:
        return FilterDecision(False, "remote_not_accepted", parsed_loc, exp)

    # Graduation-year & recent-graduate-only eligibility (strictly enforced when explicitly stated)
    student_grad_year = (
        preference.graduation_year if preference is not None else None
    ) or _parse_opt_int(profile_json.get("graduation_year"))
    batch = resolve_job_batch_eligibility(job)
    if student_grad_year is not None:
        if batch.allowed_grad_years:
            if student_grad_year < batch.allowed_grad_years[0]:
                return FilterDecision(False, "grad_year_below_min", parsed_loc, exp)
            if student_grad_year > batch.allowed_grad_years[-1]:
                return FilterDecision(False, "grad_year_above_max", parsed_loc, exp)
            if student_grad_year not in batch.allowed_grad_years:
                return FilterDecision(False, "grad_year_batch_mismatch", parsed_loc, exp)
        else:
            if batch.min_grad_year is not None and student_grad_year < batch.min_grad_year:
                return FilterDecision(False, "grad_year_below_min", parsed_loc, exp)
            if batch.max_grad_year is not None and student_grad_year > batch.max_grad_year:
                return FilterDecision(False, "grad_year_above_max", parsed_loc, exp)
        if batch.requires_graduated_only and student_grad_year > (today_ist.year + 1):
            return FilterDecision(False, "requires_recent_graduate_or_get", parsed_loc, exp)

    # Compensation guard (only when stated in INR and known below floor; missing passes)
    currency = (job.currency or "INR").strip().upper()
    if preference is not None and currency == "INR":
        if job.opportunity_type == "internship" and preference.min_stipend_inr is not None:
            ceiling = job.stipend_max if job.stipend_max is not None else job.stipend_min
            if ceiling is not None and ceiling < preference.min_stipend_inr:
                return FilterDecision(False, "stipend_below_min", parsed_loc, exp)
        if job.opportunity_type == "job" and preference.min_salary_inr is not None:
            ceiling = job.salary_max if job.salary_max is not None else job.salary_min
            if ceiling is not None and ceiling < preference.min_salary_inr:
                return FilterDecision(False, "salary_below_min", parsed_loc, exp)

    return FilterDecision(True, None, parsed_loc, exp)
