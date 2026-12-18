"""Deterministic job filtering, query relevance tie-breaking, and resume ranking (HW-R1)."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from app.core.config import Settings
from app.core.locations import ParsedJobLocation, normalize_city_name, parse_job_location
from app.db.models.job import Job
from app.db.repositories.search_repo import UserSearchContext
from app.jobs.experience import extract_experience_requirements
from app.matching.scoring import CandidateScoreBreakdown, score_candidate_job
from app.schemas.search import SearchFilters

_NCR_EXPANSION: frozenset[str] = frozenset(
    {"delhi ncr", "delhi", "new delhi", "noida", "gurugram", "gurgaon", "faridabad", "ghaziabad"}
)


@dataclass(frozen=True, slots=True)
class RankedSearchCandidate:
    """Single scored & ranked search candidate ready for response serialization or alerts."""

    job: Job
    parsed_location: ParsedJobLocation
    breakdown: CandidateScoreBreakdown | None
    match_score: float | None
    skill_overlap_score: float
    semantic_score: float | None
    query_relevance: float
    priority: str
    reasons: list[str]
    matched_skills: list[str]
    missing_skills: list[str]
    red_flags: list[str]


def _normalize_target_locations(locations: Sequence[str]) -> tuple[set[str], bool]:
    normalized: set[str] = set()
    wants_ncr = False
    for raw in locations:
        try:
            canon = normalize_city_name(raw)
        except ValueError:
            continue
        if not canon:
            continue
        low = canon.lower()
        normalized.add(low)
        if low in _NCR_EXPANSION:
            wants_ncr = True
    return normalized, wants_ncr


def _matches_location_filter(
    parsed_loc: ParsedJobLocation,
    job: Job,
    target_cities: set[str],
    wants_ncr: bool,
) -> bool:
    if not target_cities:
        return True
    job_cities: set[str] = set()
    if parsed_loc.city:
        job_cities.add(parsed_loc.city.lower())
    if job.location:
        job_cities.add(job.location.strip().lower())
    if job_cities & target_cities:
        return True
    if wants_ncr and (job_cities & _NCR_EXPANSION):
        return True
    raw_low = f"{job.location or ''} {job.location_raw or ''}".lower()
    if any(city in raw_low for city in target_cities):
        return True
    return bool(wants_ncr and any(tok in raw_low for tok in _NCR_EXPANSION))


def _matches_min_stipend(job: Job, min_stipend_inr: int | None) -> bool:
    if min_stipend_inr is None or min_stipend_inr <= 0:
        return True
    if job.opportunity_type == "internship":
        val = job.stipend_max if job.stipend_max is not None else job.stipend_min
        if val is not None:
            return val >= min_stipend_inr
        sal = job.salary_max if job.salary_max is not None else job.salary_min
        return bool(sal is not None and sal >= min_stipend_inr)

    # Full-time jobs: check annual salary first, or monthly stipend if listed monthly.
    sal = job.salary_max if job.salary_max is not None else job.salary_min
    if sal is not None:
        return sal >= min_stipend_inr
    st = job.stipend_max if job.stipend_max is not None else job.stipend_min
    return bool(st is not None and st >= min_stipend_inr)


def _compute_query_relevance(
    job: Job,
    parsed_loc: ParsedJobLocation,
    *,
    filters: SearchFilters,
    target_cities: set[str],
    wants_ncr: bool,
) -> tuple[bool, float]:
    """Check skill/keyword inclusion and return (passes_filter, query_relevance in [0, 1])."""
    title_low = (job.title or "").lower()
    req_low = [s.strip().lower() for s in (job.required_skills or []) if s]
    pref_low = [s.strip().lower() for s in (job.preferred_skills or []) if s]
    skill_set = set(req_low) | set(pref_low)
    desc_low = (job.description_text or "")[:2500].lower()
    body_low = f"{title_low} {(job.company or '').lower()} {desc_low}"

    skill_score = 0.0
    if filters.skills:
        hits = 0
        for sk in filters.skills:
            s_low = sk.strip().lower()
            if not s_low:
                continue
            word_match = len(s_low) >= 3 and re.search(
                rf"(?<![a-z0-9]){re.escape(s_low)}(?![a-z0-9])", body_low
            )
            if s_low in skill_set or word_match:
                hits += 1
        if hits == 0:
            return False, 0.0
        skill_score = hits / len(filters.skills)

    kw_score = 0.0
    if filters.keywords:
        kw_hits = 0
        for kw in filters.keywords:
            k_low = kw.strip().lower()
            if not k_low:
                continue
            if k_low in title_low or k_low in body_low or any(k_low in sk for sk in skill_set):
                kw_hits += 1
        if not filters.skills and kw_hits == 0:
            return False, 0.0
        kw_score = kw_hits / len(filters.keywords)

    loc_hit = target_cities and _matches_location_filter(parsed_loc, job, target_cities, wants_ncr)
    loc_score = 1.0 if loc_hit else 0.0
    remote_score = 1.0 if (filters.remote_only is True and job.is_remote) else 0.0

    # Normalize weighted sum strictly over requested clauses so scores compare cleanly.
    total_w = 0.0
    weighted = 0.0
    if filters.skills:
        weighted += 0.60 * skill_score
        total_w += 0.60
    if filters.keywords:
        weighted += 0.25 * kw_score
        total_w += 0.25
    if target_cities:
        weighted += 0.15 * loc_score
        total_w += 0.15
    elif filters.remote_only is not None:
        weighted += 0.15 * remote_score
        total_w += 0.15

    rel = round(weighted / total_w, 4) if total_w > 0 else 0.5
    return True, rel


def rank_search_candidates(
    *,
    candidates: Sequence[tuple[Job, float | None]],
    filters: SearchFilters,
    user_ctx: UserSearchContext,
    settings: Settings,
    today_ist: date,
    exclude_dismissed: bool = True,
) -> list[RankedSearchCandidate]:
    """Filter candidates strictly by search filters, score with resume fit, and sort."""
    target_cities, wants_ncr = _normalize_target_locations(filters.locations)
    has_profile = user_ctx.profile is not None
    hybrid_active = bool(has_profile and user_ctx.profile_embedding is not None)
    results: list[RankedSearchCandidate] = []

    for job, precomputed_cos in candidates:
        if exclude_dismissed and user_ctx.statuses_by_job_id.get(job.id) == "dismissed":
            continue

        parsed_loc = parse_job_location(
            job.location_raw or job.location,
            country_hint=job.country,
            workplace_type="remote" if job.is_remote else None,
        )
        if not parsed_loc.india_eligible:
            continue

        if (
            filters.opportunity_type is not None
            and job.opportunity_type != filters.opportunity_type
        ):
            continue
        if filters.remote_only is True and not job.is_remote:
            continue
        if filters.remote_only is False and job.is_remote:
            continue
        if not _matches_location_filter(parsed_loc, job, target_cities, wants_ncr):
            continue
        if not _matches_min_stipend(job, filters.min_stipend_inr):
            continue

        passed_terms, query_rel = _compute_query_relevance(
            job,
            parsed_loc,
            filters=filters,
            target_cities=target_cities,
            wants_ncr=wants_ncr,
        )
        if not passed_terms:
            continue

        if has_profile:
            exp = extract_experience_requirements(job.title or "", job.description_text or "")
            breakdown = score_candidate_job(
                job=job,
                profile_skills=user_ctx.profile_skills,
                profile_skill_names=user_ctx.profile_skill_names,
                profile_embedding=user_ctx.profile_embedding,
                preference=user_ctx.preference,
                experience=exp,
                settings=settings,
                today_ist=today_ist,
                hybrid_mode=hybrid_active,
                graduation_year=user_ctx.graduation_year,
                precomputed_semantic_cosine=precomputed_cos,
                skip_job_embedding_lookup=True,
            )
            results.append(
                RankedSearchCandidate(
                    job=job,
                    parsed_location=parsed_loc,
                    breakdown=breakdown,
                    match_score=breakdown.candidate_score,
                    skill_overlap_score=breakdown.skill_overlap_score,
                    semantic_score=breakdown.semantic_score,
                    query_relevance=query_rel,
                    priority=breakdown.priority,
                    reasons=breakdown.reasons,
                    matched_skills=breakdown.matched_skills,
                    missing_skills=breakdown.missing_skills,
                    red_flags=breakdown.red_flags,
                )
            )
        else:
            default_reasons = [
                f"Matches {job.opportunity_type} scope for {job.title} at {job.company}.",
                "Confirm your resume profile to unlock personalized fit scores.",
            ]
            results.append(
                RankedSearchCandidate(
                    job=job,
                    parsed_location=parsed_loc,
                    breakdown=None,
                    match_score=None,
                    skill_overlap_score=round(query_rel * 100.0, 2),
                    semantic_score=None,
                    query_relevance=query_rel,
                    priority="ok",
                    reasons=default_reasons,
                    matched_skills=[],
                    missing_skills=[],
                    red_flags=[],
                )
            )

    def _sort_key(item: RankedSearchCandidate) -> tuple[float, float, float]:
        primary = (
            item.match_score
            if item.match_score is not None
            else round(item.query_relevance * 100.0, 2)
        )
        ts = (item.job.posted_at or item.job.first_seen_at).timestamp()
        return (primary, item.query_relevance, ts)

    results.sort(key=_sort_key, reverse=True)
    return results
