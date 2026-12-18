"""Deterministic M7 candidate scoring, semantic calibration, penalties, and priority rules."""

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from app.core.config import Settings
from app.db.models.job import Job
from app.db.models.preference import Preference
from app.db.models.profile import ProfileSkill
from app.jobs.experience import (
    ExperienceExtraction,
    extract_graduation_batch_eligibility,
)
from app.schemas.match import ApplyPriority

SPARSE_LISTING_NOTE = "Short listing summary — review the apply page for full requirements."


def is_sparse_job_listing(job: Job, settings: Settings) -> bool:
    """Return True for thin/truncated aggregator snippets lacking full requirements."""
    desc = (job.description_text or "").strip()
    req_count = len([s for s in (job.required_skills or []) if s and s.strip()])
    pref_count = len([s for s in (job.preferred_skills or []) if s and s.strip()])
    looks_truncated = (
        bool(job.description_truncated)
        or desc.endswith(("\u2026", "..."))
        or "adzuna" in (job.source_attribution or "").lower()
    )
    if not looks_truncated:
        return False
    return (
        len(desc) <= settings.match_sparse_job_min_chars
        and (req_count + pref_count) < settings.match_sparse_job_min_skills
    )


@dataclass(frozen=True, slots=True)
class CandidateScoreBreakdown:
    """Deterministic pre-LLM score breakdown and transparency signals for one job."""

    skill_overlap_score: float
    semantic_score: float | None
    candidate_score: float
    matched_skills: list[str]
    missing_skills: list[str]
    penalties: list[str]
    red_flags: list[str]
    reasons: list[str]
    priority: ApplyPriority


def _clamp(value: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, float(value)))


def cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    """Compute bounded cosine similarity for 1536-dim vectors safely."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for a, b in zip(vec_a, vec_b, strict=True):
        fa = float(a)
        fb = float(b)
        dot += fa * fb
        norm_a += fa * fa
        norm_b += fb * fb
    denom = math.sqrt(norm_a) * math.sqrt(norm_b)
    if denom <= 0.0:
        return 0.0
    return max(-1.0, min(1.0, dot / denom))


def calibrate_semantic_score(
    cosine_sim: float,
    *,
    floor: float,
    ceil: float,
) -> float:
    """Rescale raw cosine similarity from [floor, ceil] into calibrated [0, 100] score."""
    span = max(1e-6, ceil - floor)
    scaled = ((cosine_sim - floor) / span) * 100.0
    return round(_clamp(scaled, 0.0, 100.0), 2)


def is_hybrid_scoring_active(
    profile_embedding: Sequence[float] | None,
    candidate_jobs: Sequence[Job],
) -> bool:
    """Return True when the profile has an embedding (isolates unembedded jobs cleanly)."""
    del candidate_jobs
    return profile_embedding is not None


_GENERIC_ROLE_STOP_WORDS: frozenset[str] = frozenset(
    {
        "intern",
        "internship",
        "internships",
        "trainee",
        "apprentice",
        "fresher",
        "freshers",
        "junior",
        "associate",
        "engineer",
        "developer",
        "graduate",
        "get",
    }
)


def _has_domain_role_hit(title: str | None, desired_roles: Sequence[str]) -> bool:
    if not desired_roles or not title:
        return False
    low_title = title.lower()
    for role in desired_roles:
        for tok in re.split(r"[\s/,+-]+", role.strip()):
            t = tok.lower()
            if (
                len(t) >= 3
                and t not in _GENERIC_ROLE_STOP_WORDS
                and re.search(rf"\b{re.escape(t)}\b", low_title)
            ):
                return True
    return False


def _sparse_skill_confidence(total_job_skills: int) -> float:
    """Dampen tiny skill lists (<3 skills) so 1/1 never inflates to 100% overlap."""
    if total_job_skills <= 0:
        return 1.0
    if total_job_skills == 1:
        return 0.35
    if total_job_skills == 2:
        return 0.65
    return 1.0


def compute_skill_overlap(
    *,
    profile_skills: Sequence[ProfileSkill],
    profile_skill_names: Sequence[str] = (),
    job: Job,
    desired_roles: Sequence[str] = (),
) -> tuple[float, list[str], list[str]]:
    """Compute weighted skill overlap (required weight 2, preferred weight 1) with <3 dampening."""
    profile_canon_map: dict[str, str] = {}
    for ps in profile_skills:
        display = (ps.normalized_name or ps.raw_name or "").strip()
        if display:
            profile_canon_map[display.lower()] = display
            if ps.raw_name and ps.raw_name.strip():
                profile_canon_map.setdefault(ps.raw_name.strip().lower(), display)
    for raw in profile_skill_names:
        clean = (raw or "").strip()
        if clean:
            profile_canon_map.setdefault(clean.lower(), clean)

    req_skills = [s.strip() for s in (job.required_skills or []) if s and s.strip()]
    pref_skills_raw = [s.strip() for s in (job.preferred_skills or []) if s and s.strip()]
    req_low = {s.lower() for s in req_skills}
    pref_skills = [s for s in pref_skills_raw if s.lower() not in req_low]

    if not req_skills and not pref_skills:
        fallback = 25.0 if _has_domain_role_hit(job.title, desired_roles) else 10.0
        return fallback, [], []

    matched: list[str] = []
    missing_req: list[str] = []
    missing_pref: list[str] = []
    matched_weight = 0.0
    total_weight = 0.0

    for sk in req_skills:
        total_weight += 2.0
        if sk.lower() in profile_canon_map:
            matched.append(profile_canon_map[sk.lower()])
            matched_weight += 2.0
        else:
            missing_req.append(sk)

    for sk in pref_skills:
        total_weight += 1.0
        if sk.lower() in profile_canon_map:
            canon = profile_canon_map[sk.lower()]
            if canon.lower() not in {m.lower() for m in matched}:
                matched.append(canon)
            matched_weight += 1.0
        else:
            missing_pref.append(sk)

    raw_pct = (matched_weight / max(1e-6, total_weight)) * 100.0
    dampened = raw_pct * _sparse_skill_confidence(len(req_skills) + len(pref_skills))
    score = _clamp(dampened)
    missing = [*missing_req, *missing_pref][:20]
    return round(score, 2), matched[:25], missing


def compute_apply_priority(
    final_score: float,
    *,
    deadline: date | None,
    deadline_source: str | None = None,
    today_ist: date,
    apply_soon_threshold: int = 78,
    deadline_days: int = 7,
) -> ApplyPriority:
    """Assign actionable priority; 'apply_soon' requires a verified/known application deadline."""
    has_known_deadline = deadline is not None and (deadline_source or "").lower() not in {
        "unknown",
        "none",
    }
    if has_known_deadline and deadline is not None:
        days_left = (deadline - today_ist).days
        if (0 <= days_left <= deadline_days and final_score >= 55.0) or (
            days_left >= 0 and final_score >= apply_soon_threshold
        ):
            return "apply_soon"
    if final_score >= 55.0:
        return "good_fit"
    return "ok"


def build_deterministic_reasons(
    *,
    job: Job,
    matched_skills: Sequence[str],
    missing_skills: Sequence[str],
    semantic_score: float | None,
    penalties: Sequence[str],
    today_ist: date,
) -> list[str]:
    """Generate 2-4 grounded reasons leading with skill/project fit (location secondary)."""
    reasons: list[str] = []
    if matched_skills:
        listed = ", ".join(matched_skills[:5])
        reasons.append(f"Matches your confirmed CV skills in {listed}.")
    elif missing_skills:
        listed = ", ".join(missing_skills[:4])
        reasons.append(
            f"Posting highlights {listed}; aligned with your target {job.opportunity_type} track."
        )
    else:
        reasons.append(f"Matches {job.opportunity_type} scope for {job.title} at {job.company}.")

    if semantic_score is not None:
        if semantic_score >= 70.0:
            reasons.append("Strong semantic alignment with your resume projects and experience.")
        elif semantic_score >= 45.0:
            reasons.append("Moderate overall alignment with your resume projects.")
        else:
            reasons.append("Limited semantic overlap with your current project focus.")
    elif missing_skills and matched_skills:
        reasons.append(f"Key skills to prepare: {', '.join(missing_skills[:3])}.")

    if job.deadline is not None and (job.deadline_source or "").lower() not in {"unknown", "none"}:
        days_left = (job.deadline - today_ist).days
        if days_left == 0:
            reasons.append("Application deadline is today.")
        elif days_left > 0:
            reasons.append(
                f"Stated deadline on {job.deadline.isoformat()} ({days_left} days left)."
            )

    if penalties and len(reasons) < 4:
        reasons.append(penalties[0])

    # Location is strictly secondary after skill/project/deadline points.
    if len(reasons) < 3 and (job.location or job.location_raw or job.is_remote):
        loc_note = "Remote" if job.is_remote else (job.location or job.location_raw or "India")
        reasons.append(f"Secondary fit: location matches your preferences ({loc_note}).")

    if len(reasons) < 2:
        reasons.append(f"Eligible {job.opportunity_type} role at {job.company}.")
    return reasons[:4]


def score_candidate_job(
    *,
    job: Job,
    profile_skills: Sequence[ProfileSkill],
    profile_skill_names: Sequence[str] = (),
    profile_embedding: Sequence[float] | None,
    preference: Preference | None,
    experience: ExperienceExtraction,
    settings: Settings,
    today_ist: date,
    hybrid_mode: bool,
    graduation_year: int | None = None,
    semantic_floor_override: float | None = None,
    semantic_ceil_override: float | None = None,
    precomputed_semantic_cosine: float | None = None,
    skip_job_embedding_lookup: bool = False,
) -> CandidateScoreBreakdown:
    """Compute calibrated hybrid or strict skill-only score with experience/seniority penalties."""
    desired_roles = list(preference.desired_roles) if preference is not None else []
    skill_score, matched, missing = compute_skill_overlap(
        profile_skills=profile_skills,
        profile_skill_names=profile_skill_names,
        job=job,
        desired_roles=desired_roles,
    )

    semantic_score: float | None = None
    has_sem_signal = precomputed_semantic_cosine is not None or (
        not skip_job_embedding_lookup and job.embedding is not None
    )
    if hybrid_mode and profile_embedding is not None and has_sem_signal:
        raw_cos = (
            float(precomputed_semantic_cosine)
            if precomputed_semantic_cosine is not None
            else cosine_similarity(profile_embedding, job.embedding or ())
        )
        floor = (
            semantic_floor_override
            if semantic_floor_override is not None
            else settings.match_semantic_floor
        )
        ceil = (
            semantic_ceil_override
            if semantic_ceil_override is not None
            else settings.match_semantic_ceil
        )
        semantic_score = calibrate_semantic_score(raw_cos, floor=floor, ceil=ceil)
        w_sum = max(1e-6, settings.match_skill_weight + settings.match_semantic_weight)
        base_score = (
            (settings.match_skill_weight * skill_score)
            + (settings.match_semantic_weight * semantic_score)
        ) / w_sum
    else:
        # Never mix or fabricate neutral 50 when profile lacks an embedding.
        base_score = skill_score

    penalties: list[str] = []
    red_flags: list[str] = []
    penalty_pts = 0.0

    if (
        job.opportunity_type != "internship"
        and experience.min_experience_years is not None
        and experience.min_experience_years in {1, 2}
    ):
        penalty_pts += settings.match_exp_1_to_2yr_penalty
        msg = f"Requires {experience.min_experience_years}+ years experience."
        penalties.append(msg)
        red_flags.append(msg)
    elif (
        job.opportunity_type != "internship"
        and experience.preferred_experience_years is not None
        and experience.preferred_experience_years >= 2
    ):
        penalty_pts += settings.match_exp_preferred_penalty
        msg = (
            f"States {experience.preferred_experience_years}+ years preferred "
            "(not strictly required)."
        )
        penalties.append(msg)
        red_flags.append(msg)

    if experience.has_seniority_manager:
        penalty_pts += settings.match_seniority_manager_penalty
        msg = "Title indicates manager-level track."
        penalties.append(msg)
        red_flags.append(msg)
    elif experience.has_seniority_associate:
        penalty_pts += settings.match_seniority_associate_penalty
        msg = "Non-intern associate title — verify entry-level scope."
        penalties.append(msg)
        red_flags.append(msg)

    eff_grad_year = graduation_year or (
        preference.graduation_year if preference is not None else None
    )
    batch = extract_graduation_batch_eligibility(job.title or "", job.description_text or "")
    if (
        batch.target_cohort_year is not None
        and eff_grad_year is not None
        and eff_grad_year >= batch.target_cohort_year + 2
    ):
        penalty_pts += settings.match_cohort_year_mismatch_penalty
        msg = (
            f"Targets {batch.target_cohort_year} internship cohort "
            f"(your graduation year is {eff_grad_year})."
        )
        penalties.append(msg)
        red_flags.append(msg)

    if job.opportunity_type == "internship":
        opp_pref = (
            list(preference.opportunity_types)
            if preference is not None and preference.opportunity_types
            else []
        )
        if opp_pref == ["internship"]:
            base_score = min(100.0, base_score + 4.0)

    if _has_domain_role_hit(job.title, desired_roles):
        base_score = min(100.0, base_score + 5.0)

    candidate_score = round(_clamp(base_score - penalty_pts, 0.0, 100.0), 2)
    if is_sparse_job_listing(job, settings):
        sparse_cap = float(settings.match_sparse_job_max_score)
        if candidate_score > sparse_cap:
            candidate_score = round(sparse_cap, 2)
        if SPARSE_LISTING_NOTE not in red_flags:
            red_flags.append(SPARSE_LISTING_NOTE)

    reasons = build_deterministic_reasons(
        job=job,
        matched_skills=matched,
        missing_skills=missing,
        semantic_score=semantic_score,
        penalties=penalties,
        today_ist=today_ist,
    )
    priority = compute_apply_priority(
        candidate_score,
        deadline=job.deadline,
        deadline_source=job.deadline_source,
        today_ist=today_ist,
        apply_soon_threshold=settings.match_apply_soon_threshold,
        deadline_days=settings.match_apply_soon_deadline_days,
    )
    return CandidateScoreBreakdown(
        skill_overlap_score=skill_score,
        semantic_score=semantic_score,
        candidate_score=candidate_score,
        matched_skills=matched,
        missing_skills=missing,
        penalties=penalties,
        red_flags=red_flags[:4],
        reasons=reasons,
        priority=priority,
    )
