"""M7 LLM re-ranking, cache key builder, honesty verifier, and rolling-24h TPD budget."""

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.core.config import Settings
from app.db.models.job import Job
from app.db.models.preference import Preference
from app.jobs.experience import (
    ExperienceExtraction,
    extract_experience_requirements,
    extract_graduation_batch_eligibility,
)
from app.llm.base import LLMCallContext
from app.llm.privacy import LLMPrivacyContext
from app.llm.prompts.job_enrich_v1 import build_job_excerpt_for_llm
from app.llm.prompts.match_rerank_v1 import (
    PROMPT_VERSION as MATCH_RERANK_PROMPT_VERSION,
)
from app.llm.prompts.match_rerank_v1 import (
    SYSTEM_PROMPT as MATCH_RERANK_SYSTEM_PROMPT,
)
from app.llm.prompts.match_rerank_v1 import (
    build_match_rerank_user_content,
)
from app.llm.router import LLMRouter
from app.matching.scoring import (
    SPARSE_LISTING_NOTE,
    CandidateScoreBreakdown,
    compute_apply_priority,
    is_sparse_job_listing,
)
from app.schemas.match import ApplyPriority, MatchJudgement

_PROMPT_INJECTION_PHRASES_RE = re.compile(
    r"(?i)(?:ignore\s+previous|system\s+prompt|you\s+must\s+give|always\s+score\s+100)"
)
_FAKE_DEADLINE_CLAIM_RE = re.compile(r"(?i)\b(?:deadline|closes\s+on|apply\s+by)\b")
_FAKE_COMP_CLAIM_RE = re.compile(r"(?i)(?:₹|\binr\b|\blpa\b|\bstipend\b|\bctc\b)")
_BATCH_YEAR_CLAIM_RE = re.compile(
    r"(?i)\b(20[23]\d)\b(?=.*\b(?:batch|cohort|graduat|class|pass|eligible|intern)\b)"
    r"|\b(?:batch|cohort|graduat(?:es?|ing)|class\s+of|eligible\s+for)\b.*\b(20[23]\d)\b"
)
_POSITIVE_ELIGIBILITY_CLAIM_RE = re.compile(
    r"(?i)\b(?:eligible|open\s+to|fit(?:s)?\s+your|ideal\s+for|matches?\s+your\s+(?:graduation|batch|cohort))\b"
)
_NO_EXPERIENCE_CLAIM_RE = re.compile(
    r"(?i)\b(?:no\s+(?:prior\s+)?experience\s+required|0\s*(?:[-–to]+\s*1)?\s*years?\s+experience|fresher\s+friendly)\b"
)
_CGPA_NUMBER_CLAIM_RE = re.compile(r"(?i)\b(\d(?:\.\d{1,2})?)\s*(?:cgpa|gpa|cpi)\b")

CAP_REACHED_REASON = "AI explanation available tomorrow"


@dataclass(frozen=True, slots=True)
class RerankOutcome:
    """Validated result (LLM or deterministic Tier-2 fallback) ready for Match persistence."""

    llm_fit_score: float | None
    final_score: float
    llm_reranked: bool
    llm_unavailable_reason: str | None
    matched_skills: list[str]
    missing_skills: list[str]
    reasons: list[str]
    red_flags: list[str]
    priority: ApplyPriority
    tokens_used: int
    provider: str | None
    model: str | None
    cache_key: str | None
    cache_hit: bool = False


_LOCATION_ONLY_REASON_RE = re.compile(
    r"(?i)(?:\blocation\b|\bbased\s+in\b|\blocated\s+in\b|\bpreferred\s+cit(?:y|ies)\b|\bremote\b)"
)
_SKILL_PROJECT_SIGNAL_RE = re.compile(
    r"(?i)(?:\bskill|\bproject|\bexperienc|\bstack|\bmatches?\b|\boverlap|\bbuilt\b|\bpython|"
    r"\bjava|\breact|\bnode|\bfastapi|\bnext\.js|\bmongo|\bmysql|\bpostgres|\bdocker|"
    r"\bmachine\s+learning|\bllm|\bprompt|\bpytorch|\btensorflow)"
)


def _enforce_skill_project_first_reason(
    reasons: list[str],
    *,
    matched_skills: Sequence[str],
) -> list[str]:
    if not reasons:
        return reasons
    skill_tokens = tuple(s.lower() for s in matched_skills if len(s) >= 2)

    def _is_location_only(text: str) -> bool:
        low = text.lower()
        has_skill_tok = any(tok in low for tok in skill_tokens)
        return (
            bool(_LOCATION_ONLY_REASON_RE.search(text))
            and not has_skill_tok
            and not bool(_SKILL_PROJECT_SIGNAL_RE.search(text))
        )

    skill_first = [r for r in reasons if not _is_location_only(r)]
    loc_secondary = [r for r in reasons if _is_location_only(r)]
    return [*skill_first, *loc_secondary]


def effective_rerank_content_hash(job: Job) -> str:
    """Return content + enrichment + skill fingerprint so new enrichment invalidates stale cache."""
    enrich_state = "1" if job.enrichment_content_hash == job.content_hash else "0"
    skills_blob = ",".join(
        sorted(
            s.strip().lower()
            for s in [*(job.required_skills or []), *(job.preferred_skills or [])]
            if s and s.strip()
        )
    )
    skills_sig = hashlib.sha256(skills_blob.encode("utf-8")).hexdigest()[:12]
    return f"{job.content_hash}:{enrich_state}:{skills_sig}"


def build_rerank_cache_key(
    *,
    profile_id: object,
    job_id: object,
    job_content_hash: str,
    provider: str,
    model: str,
    prompt_version: str = MATCH_RERANK_PROMPT_VERSION,
) -> str:
    """Build deterministic per-(profile, job, content, provider, model, prompt) cache key."""
    return f"{profile_id}:{job_id}:{job_content_hash}:{provider}:{model}:{prompt_version}"


def _is_batch_excluded_for_student(
    batch_min: int | None,
    batch_max: int | None,
    allowed_years: tuple[int, ...],
    target_cohort: int | None,
    requires_grad_only: bool,
    graduation_year: int | None,
) -> bool:
    if graduation_year is None:
        return requires_grad_only
    if allowed_years and graduation_year not in allowed_years:
        return True
    if batch_min is not None and graduation_year < batch_min:
        return True
    if batch_max is not None and graduation_year > batch_max:
        return True
    if target_cohort is not None and graduation_year >= target_cohort + 2:
        return True
    return requires_grad_only


def verify_match_judgement(
    judgement: MatchJudgement,
    *,
    job: Job,
    allowed_profile_skills: Sequence[str],
    allowed_job_skills: Sequence[str],
    fallback_breakdown: CandidateScoreBreakdown,
    graduation_year: int | None = None,
    profile_json: Mapping[str, Any] | None = None,
    experience: ExperienceExtraction | None = None,
    settings: Settings | None = None,
) -> MatchJudgement:
    """Reject hallucinated skills or ungrounded deadline/comp/eligibility/injection claims."""
    del profile_json
    profile_low = {s.strip().lower(): s.strip() for s in allowed_profile_skills if s and s.strip()}
    job_low = {s.strip().lower(): s.strip() for s in allowed_job_skills if s and s.strip()}
    all_allowed = {**job_low, **profile_low}

    verified_matched: list[str] = []
    for item in judgement.matched_skills:
        canon = all_allowed.get(item.strip().lower())
        if canon and canon.lower() not in {x.lower() for x in verified_matched}:
            verified_matched.append(canon)
    if not verified_matched and fallback_breakdown.matched_skills:
        verified_matched = list(fallback_breakdown.matched_skills)

    verified_missing: list[str] = []
    for item in judgement.missing_skills:
        canon = job_low.get(item.strip().lower())
        if (
            canon
            and canon.lower() not in profile_low
            and canon.lower() not in {x.lower() for x in verified_missing}
        ):
            verified_missing.append(canon)
    if not verified_missing and fallback_breakdown.missing_skills:
        verified_missing = list(fallback_breakdown.missing_skills)

    jd_low = f"{job.title or ''}\n{job.description_text or ''}".lower()
    has_any_comp_evidence = any(
        v is not None for v in (job.stipend_min, job.stipend_max, job.salary_min, job.salary_max)
    ) or bool(_FAKE_COMP_CLAIM_RE.search(jd_low))
    has_any_deadline_evidence = job.deadline is not None or bool(
        _FAKE_DEADLINE_CLAIM_RE.search(jd_low)
    )

    batch = extract_graduation_batch_eligibility(job.title or "", job.description_text or "")
    exp = experience or extract_experience_requirements(
        job.title or "",
        job.description_text or "",
        opportunity_type=job.opportunity_type,
    )
    batch_mismatch = _is_batch_excluded_for_student(
        batch.min_grad_year,
        batch.max_grad_year,
        batch.allowed_grad_years,
        batch.target_cohort_year,
        batch.requires_graduated_only,
        graduation_year,
    )
    sparse_listing = settings is not None and is_sparse_job_listing(job, settings)

    verified_reasons: list[str] = []
    for reason in judgement.reasons:
        cleaned = re.sub(r"\s+", " ", reason).strip()[:220]
        if not cleaned or _PROMPT_INJECTION_PHRASES_RE.search(cleaned):
            continue
        if _FAKE_DEADLINE_CLAIM_RE.search(cleaned) and not has_any_deadline_evidence:
            continue
        if _FAKE_COMP_CLAIM_RE.search(cleaned) and not has_any_comp_evidence:
            continue

        batch_yr_bad = False
        for ym in _BATCH_YEAR_CLAIM_RE.finditer(cleaned):
            yr_str = ym.group(1) or ym.group(2)
            if (
                yr_str
                and yr_str not in jd_low
                and (graduation_year is None or int(yr_str) != graduation_year)
            ):
                batch_yr_bad = True
                break
        if batch_yr_bad:
            continue

        if batch_mismatch and _POSITIVE_ELIGIBILITY_CLAIM_RE.search(cleaned):
            continue

        if (
            exp.min_experience_years is not None
            and exp.min_experience_years >= 2
            and job.opportunity_type != "internship"
            and _NO_EXPERIENCE_CLAIM_RE.search(cleaned)
        ):
            continue

        cgpa_bad = False
        for cm in _CGPA_NUMBER_CLAIM_RE.finditer(cleaned):
            if cm.group(1) not in jd_low:
                cgpa_bad = True
                break
        if cgpa_bad:
            continue

        verified_reasons.append(cleaned)

    verified_reasons = _enforce_skill_project_first_reason(
        verified_reasons, matched_skills=verified_matched
    )
    for fb_reason in fallback_breakdown.reasons:
        if len(verified_reasons) >= 2:
            break
        if fb_reason not in verified_reasons:
            verified_reasons.append(fb_reason)
    verified_reasons = _enforce_skill_project_first_reason(
        verified_reasons, matched_skills=verified_matched
    )

    verified_flags: list[str] = list(fallback_breakdown.red_flags)
    if batch_mismatch and batch.evidence:
        cohort_flag = f"Batch/cohort restriction in posting ({batch.evidence})."
        if cohort_flag.lower() not in {f.lower() for f in verified_flags}:
            verified_flags.append(cohort_flag)
    if (
        exp.min_experience_years is not None
        and exp.min_experience_years >= 2
        and job.opportunity_type != "internship"
    ):
        exp_flag = f"Requires {exp.min_experience_years}+ years experience."
        if exp_flag.lower() not in {f.lower() for f in verified_flags}:
            verified_flags.append(exp_flag)
    if sparse_listing and SPARSE_LISTING_NOTE.lower() not in {f.lower() for f in verified_flags}:
        verified_flags.append(SPARSE_LISTING_NOTE)

    for flag in judgement.red_flags:
        cleaned = re.sub(r"\s+", " ", flag).strip()[:200]
        if not cleaned or _PROMPT_INJECTION_PHRASES_RE.search(cleaned):
            continue
        if cleaned.lower() not in {f.lower() for f in verified_flags}:
            verified_flags.append(cleaned)

    effective_fit_score = int(judgement.fit_score)
    if sparse_listing and settings is not None:
        effective_fit_score = min(effective_fit_score, int(settings.match_sparse_job_max_score))

    has_known_deadline = job.deadline is not None and (job.deadline_source or "").lower() not in {
        "unknown",
        "none",
    }
    effective_priority = judgement.apply_priority
    if effective_priority == "apply_soon" and not has_known_deadline:
        effective_priority = "good_fit" if effective_fit_score >= 55 else "ok"
    if effective_fit_score < 55:
        effective_priority = "ok"

    return MatchJudgement(
        fit_score=effective_fit_score,
        matched_skills=verified_matched[:25],
        missing_skills=verified_missing[:20],
        reasons=verified_reasons[:4],
        red_flags=verified_flags[:4],
        apply_priority=effective_priority,
    )


def build_deterministic_tier2_outcome(
    *,
    breakdown: CandidateScoreBreakdown,
    unavailable_reason: str | None = None,
) -> RerankOutcome:
    """Return deterministic Tier-2 match result with grounded reasons and optional cap notice."""
    return RerankOutcome(
        llm_fit_score=None,
        final_score=breakdown.candidate_score,
        llm_reranked=False,
        llm_unavailable_reason=unavailable_reason,
        matched_skills=list(breakdown.matched_skills),
        missing_skills=list(breakdown.missing_skills),
        reasons=list(breakdown.reasons),
        red_flags=list(breakdown.red_flags),
        priority=breakdown.priority,
        tokens_used=0,
        provider=None,
        model=None,
        cache_key=None,
    )


async def rerank_candidate_job(
    *,
    profile_id: object,
    profile_text: str,
    profile_skills: Sequence[str],
    preference: Preference | None,
    graduation_year: int | None,
    job: Job,
    breakdown: CandidateScoreBreakdown,
    router: LLMRouter,
    privacy_ctx: LLMPrivacyContext,
    settings: Settings,
    today_ist: date,
) -> RerankOutcome:
    """Run privacy-safe structured LLM re-rank and blend final_score = 0.4*cand + 0.6*llm."""
    excerpt = build_job_excerpt_for_llm(
        job.description_text or "",
        max_chars=settings.match_rerank_max_input_chars,
    )
    user_content = build_match_rerank_user_content(
        profile_text=profile_text,
        profile_skills=profile_skills,
        desired_roles=list(preference.desired_roles) if preference is not None else [],
        preferred_locations=list(preference.locations) if preference is not None else [],
        graduation_year=graduation_year,
        job_title=job.title,
        company=job.company,
        location_raw=job.location_raw,
        is_remote=job.is_remote,
        opportunity_type=job.opportunity_type,
        required_skills=list(job.required_skills or []),
        preferred_skills=list(job.preferred_skills or []),
        deadline_iso=job.deadline.isoformat() if job.deadline is not None else None,
        description_excerpt=excerpt,
    )
    ctx = LLMCallContext(
        purpose="match_rerank",
        prompt_version=MATCH_RERANK_PROMPT_VERSION,
        privacy_ctx=privacy_ctx,
        model_tier="fast",
        timeout_seconds=settings.match_rerank_timeout_seconds,
        max_output_tokens=settings.match_rerank_max_output_tokens,
        estimated_reasoning_tokens=settings.match_rerank_max_reasoning_tokens,
        rate_limit_max_wait_seconds=settings.match_rerank_rate_limit_wait_seconds,
    )
    res = await router.extract_structured(
        system_prompt=MATCH_RERANK_SYSTEM_PROMPT,
        user_content=user_content,
        schema=MatchJudgement,
        ctx=ctx,
    )
    verified = verify_match_judgement(
        res.data,
        job=job,
        allowed_profile_skills=profile_skills,
        allowed_job_skills=[*(job.required_skills or []), *(job.preferred_skills or [])],
        fallback_breakdown=breakdown,
        graduation_year=graduation_year,
        experience=extract_experience_requirements(
            job.title or "",
            job.description_text or "",
            opportunity_type=job.opportunity_type,
        ),
        settings=settings,
    )
    w_sum = max(1e-6, settings.match_candidate_weight + settings.match_llm_weight)
    blended = round(
        max(
            0.0,
            min(
                100.0,
                (
                    (settings.match_candidate_weight * breakdown.candidate_score)
                    + (settings.match_llm_weight * float(verified.fit_score))
                )
                / w_sum,
            ),
        ),
        2,
    )
    llm_fit = float(verified.fit_score)
    if is_sparse_job_listing(job, settings):
        cap = float(settings.match_sparse_job_max_score)
        llm_fit = min(llm_fit, cap)
        blended = min(blended, cap)
    priority = compute_apply_priority(
        blended,
        deadline=job.deadline,
        deadline_source=job.deadline_source,
        today_ist=today_ist,
        apply_soon_threshold=settings.match_apply_soon_threshold,
        deadline_days=settings.match_apply_soon_deadline_days,
    )
    return RerankOutcome(
        llm_fit_score=llm_fit,
        final_score=blended,
        llm_reranked=True,
        llm_unavailable_reason=None,
        matched_skills=verified.matched_skills,
        missing_skills=verified.missing_skills,
        reasons=verified.reasons,
        red_flags=verified.red_flags,
        priority=priority,
        tokens_used=res.usage.input_tokens + res.usage.output_tokens,
        provider=res.provider,
        model=res.model,
        cache_key=build_rerank_cache_key(
            profile_id=profile_id,
            job_id=job.id,
            job_content_hash=effective_rerank_content_hash(job),
            provider=res.provider,
            model=res.model,
        ),
        cache_hit=False,
    )
