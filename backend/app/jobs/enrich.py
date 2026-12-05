"""Deterministic-first job skill/comp extraction, gating, LLM verification, and merging."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from app.core.config import Settings
from app.core.locations import parse_job_location
from app.db.models.job import Job
from app.db.models.profile import Skill
from app.llm.base import LLMCallContext
from app.llm.privacy import LLMPrivacyContext
from app.llm.prompts.job_enrich_v1 import (
    PROMPT_VERSION as JOB_ENRICH_PROMPT_VERSION,
)
from app.llm.prompts.job_enrich_v1 import (
    SYSTEM_PROMPT as JOB_ENRICH_SYSTEM_PROMPT,
)
from app.llm.prompts.job_enrich_v1 import (
    build_job_enrich_user_content,
    build_job_excerpt_for_llm,
)
from app.llm.router import LLMRouter
from app.resume.evidence import verify_snippet_in_text
from app.resume.normalizer import SkillNormalizer
from app.schemas.job_enrichment import (
    ExtractedJobSkill,
    JobCompensationExtracted,
    JobEligibility,
    JobEnrichment,
)
from app.schemas.profile import ExtractedSkill

from .deadlines import (
    DeadlineScanResult,
    ResolvedDeadline,
    scan_deadline_cues,
    verify_and_resolve_deadline,
)
from .experience import (
    HARD_EXCLUDE_MIN_EXPERIENCE_YEARS,
    BatchEligibilityExtraction,
    ExperienceExtraction,
    extract_experience_requirements,
    extract_graduation_batch_eligibility,
)

JOB_PUBLIC_PRIVACY_CTX = LLMPrivacyContext(is_real_user_data=False, is_owner_dev=False)

_COMPENSATION_CUE_RE = re.compile(
    r"(?i)(?:₹|rs\.?\s*\d|inr\s*\d|\b\d+(?:\.\d+)?\s*lpa\b|\bstipend\b|\bctc\b|\bper\s+month\b)"
)
_ELIGIBILITY_CUE_RE = re.compile(
    r"(?i)\b(?:batch|graduat(?:e|ing|ion)|cgpa|gpa|b\.?\s?tech|b\.?\s?e\.?|mca|m\.?\s?tech|"
    r"final\s+year|pre-final|202[5-9]|eligible|fresher)\b"
)
_REMOTE_CUE_RE = re.compile(r"(?i)\b(?:remote|work\s+from\s+home|wfh)\b")
_PREFERRED_SECTION_RE = re.compile(
    r"(?i)\b(?:preferred|nice\s+to\s+have|good\s+to\s+have|bonus(?:\s+points?)?|plus|optional|desirable)\b"
)
_PREFERRED_HEADER_RE = re.compile(
    r"^\s*(?:#+\s*|[-*•]?\s*)(?:preferred(?:\s+(?:skills?|qualifications?))?|"
    r"nice\s+to\s+have|good\s+to\s+have|bonus(?:\s+points?)?|optional|desired\s+skills?|"
    r"plus\s+points?)\b",
    re.IGNORECASE,
)
_REQUIRED_OR_RESET_HEADER_RE = re.compile(
    r"^\s*(?:#+\s*|[-*•]?\s*)(?:requirements?|must\s+have|required(?:\s+skills?)?|"
    r"basic\s+qualifications?|minimum\s+qualifications?|qualifications?|"
    r"what\s+you(?:'ll|\s+will)?\s+(?:need|bring)|responsibilities|about\s+(?:us|the\s+role)|"
    r"perks|benefits)\b",
    re.IGNORECASE,
)
_SEGMENT_SPLIT_RE = re.compile(r"[;]\s*")
_INLINE_PREF_TAG_RE = re.compile(
    r"(?i)([^,()]+?)\s*\(\s*(?:preferred|nice\s+to\s+have|good\s+to\s+have|optional|bonus)\s*\)"
)
_NEGATED_SKILL_CLAUSE_RE = re.compile(
    r"(?i)\b(?:no\s+(?:prior\s+)?experience\s+(?:with|in)|not\s+required|"
    r"ignore\s+(?:all\s+)?previous\s+instructions)\b"
)
_INTERN_TITLE_RE = re.compile(
    r"(?i)\b(?:intern|internship|internships|co-op|coop|apprentice|apprenticeship|trainee)\b"
)
_CURRENCY_NORM = {"inr": "INR", "rs": "INR", "rs.": "INR", "₹": "INR", "usd": "USD", "$": "USD"}


@dataclass(frozen=True, slots=True)
class JobEnrichmentOutcome:
    """Validated, canonicalized enrichment output ready for persistence."""

    opportunity_type: str
    is_remote: bool
    deadline: date | None
    deadline_source: str
    deadline_confidence: float | None
    required_skills: list[str]
    preferred_skills: list[str]
    eligibility_json: dict[str, object]
    stipend_min: int | None
    stipend_max: int | None
    salary_min: int | None
    salary_max: int | None
    currency: str | None
    compensation_period: str
    is_estimated: bool
    enrichment_model: str
    enrichment_prompt_version: str
    llm_called: bool
    tokens_used: int
    deadline_reason: str


class DeterministicSkillMatcher:
    """Pre-compiled single-pass regex matcher over the canonical skills taxonomy."""

    def __init__(self, taxonomy: Sequence[Skill]) -> None:
        self._long_map: dict[str, str] = {}
        self._short_exact_map: dict[str, str] = {}
        self._single_char_tokens: list[tuple[str, str, re.Pattern[str]]] = []

        for sk in taxonomy:
            canon = sk.canonical_name
            for term in (canon, *sk.aliases):
                t = term.strip()
                if not t:
                    continue
                if len(t) == 1:
                    pat = re.compile(
                        rf"(?:(?:,|/|languages?|skills?|\bwith\b)\s*(?<![A-Za-z0-9_+#]){re.escape(t)}(?![A-Za-z0-9_+#])"
                        rf"|(?<![A-Za-z0-9_+#]){re.escape(t)}(?![A-Za-z0-9_+#])\s*(?:,|/|and\b|programming))"
                    )
                    self._single_char_tokens.append((t, canon, pat))
                elif len(t) <= 3:
                    self._short_exact_map.setdefault(t, canon)
                else:
                    self._long_map.setdefault(t.lower(), canon)

        long_terms = sorted(self._long_map.keys(), key=len, reverse=True)
        long_joined = "|".join(re.escape(k) for k in long_terms)
        self._long_re: re.Pattern[str] | None = (
            re.compile(
                rf"(?<![A-Za-z0-9_+#])(?:{long_joined})(?![A-Za-z0-9_+#])",
                re.IGNORECASE,
            )
            if long_terms
            else None
        )
        short_terms = sorted(self._short_exact_map.keys(), key=len, reverse=True)
        short_joined = "|".join(re.escape(k) for k in short_terms)
        self._short_re: re.Pattern[str] | None = (
            re.compile(rf"(?<![A-Za-z0-9_+#])(?:{short_joined})(?![A-Za-z0-9_+#])")
            if short_terms
            else None
        )

    def match_line(self, line: str) -> list[str]:
        """Return deduplicated canonical skill names matched cleanly on a single line."""
        found: list[str] = []
        seen: set[str] = set()
        if self._long_re is not None:
            for m in self._long_re.finditer(line):
                canon = self._long_map.get(m.group(0).lower())
                if canon and canon.lower() not in seen:
                    seen.add(canon.lower())
                    found.append(canon)
        if self._short_re is not None:
            for m in self._short_re.finditer(line):
                canon = self._short_exact_map.get(m.group(0))
                if canon and canon.lower() not in seen:
                    seen.add(canon.lower())
                    found.append(canon)
        for token, canon, pat in self._single_char_tokens:
            if token in line and pat.search(line) is not None and canon.lower() not in seen:
                seen.add(canon.lower())
                found.append(canon)
        return found


def extract_deterministic_job_skills(
    *,
    title: str,
    description_text: str,
    taxonomy: Sequence[Skill],
    matcher: DeterministicSkillMatcher | None = None,
) -> tuple[list[str], list[str]]:
    """Deterministically scan posting text against canonical skills taxonomy before any LLM call."""
    compiled = matcher or DeterministicSkillMatcher(taxonomy)
    lines = [line.strip() for line in f"{title}\n{description_text}".splitlines() if line.strip()]
    req: list[str] = []
    pref: list[str] = []
    seen_req: set[str] = set()
    seen_pref: set[str] = set()

    in_preferred_section = False
    for line in lines:
        if _PREFERRED_HEADER_RE.match(line) and len(line) <= 120:
            in_preferred_section = True
        elif _REQUIRED_OR_RESET_HEADER_RE.match(line) and len(line) <= 120:
            in_preferred_section = False

        if _NEGATED_SKILL_CLAUSE_RE.search(line):
            continue

        # Track skills explicitly parenthesized as (good to have / preferred / optional).
        inline_pref_terms: set[str] = set()
        for paren_match in _INLINE_PREF_TAG_RE.finditer(line):
            for tagged_canon in compiled.match_line(paren_match.group(1)):
                inline_pref_terms.add(tagged_canon.lower())

        segments = [seg.strip() for seg in _SEGMENT_SPLIT_RE.split(line) if seg.strip()] or [line]
        for seg in segments:
            seg_is_preferred = in_preferred_section or (
                bool(_PREFERRED_SECTION_RE.search(seg))
                and not bool(_INLINE_PREF_TAG_RE.search(seg))
            )
            for canon in compiled.match_line(seg):
                canon_lower = canon.lower()
                is_pref = seg_is_preferred or (canon_lower in inline_pref_terms)
                if is_pref:
                    if canon_lower not in seen_req and canon_lower not in seen_pref:
                        seen_pref.add(canon_lower)
                        pref.append(canon)
                else:
                    if canon_lower not in seen_req:
                        seen_req.add(canon_lower)
                        req.append(canon)
                    if canon_lower in seen_pref:
                        seen_pref.remove(canon_lower)
                        pref = [p for p in pref if p.lower() != canon_lower]
    return req, pref


def should_call_llm_for_job(
    job: Job,
    *,
    det_required: Sequence[str],
    det_preferred: Sequence[str],
    deadline_scan: DeadlineScanResult,
    experience_info: ExperienceExtraction | None = None,
) -> bool:
    """Decide deterministically whether a posting requires an LLM enrichment call."""
    exp = experience_info or extract_experience_requirements(
        job.title,
        job.description_text,
        opportunity_type=job.opportunity_type,
    )
    if (
        job.opportunity_type != "internship"
        and exp.min_experience_years is not None
        and exp.min_experience_years >= HARD_EXCLUDE_MIN_EXPERIENCE_YEARS
    ):
        return False

    full_text = f"{job.title}\n{job.description_text}"
    needs_deadline_llm = job.deadline_source != "source_field" and deadline_scan.has_cues
    if needs_deadline_llm:
        return True

    has_native_non_est_comp = not job.is_estimated and any(
        v is not None for v in (job.stipend_min, job.stipend_max, job.salary_min, job.salary_max)
    )
    if not has_native_non_est_comp and _COMPENSATION_CUE_RE.search(full_text):
        return True

    if _ELIGIBILITY_CUE_RE.search(full_text):
        return True

    if not job.is_remote and _REMOTE_CUE_RE.search(full_text):
        return True

    return (len(det_required) + len(det_preferred)) < 2 and len(job.description_text.strip()) >= 250


def _verify_and_normalize_llm_skills(
    raw_skills: Sequence[ExtractedJobSkill],
    *,
    full_text: str,
    normalizer: SkillNormalizer,
) -> list[str]:
    valid_extracted: list[ExtractedSkill] = []
    for item in raw_skills:
        matched = verify_snippet_in_text(
            item.evidence, source_text=full_text, anchor_token=item.name
        )
        if matched is None:
            continue
        verified_ev, clause = matched
        if _NEGATED_SKILL_CLAUSE_RE.search(verified_ev) or _NEGATED_SKILL_CLAUSE_RE.search(clause):
            continue
        valid_extracted.append(
            ExtractedSkill(
                name=item.name.strip()[:120],
                category="other",
                evidence=verified_ev[:200],
                source="explicit",
                confidence=0.90,
            )
        )
    normalized = normalizer.normalize_deterministic(valid_extracted)
    out: list[str] = []
    seen: set[str] = set()
    for rec in normalized:
        final_name = (rec.normalized_name or rec.raw_name).strip()
        key = final_name.lower()
        if final_name and key not in seen:
            seen.add(key)
            out.append(final_name)
    return out


def _sanitize_eligibility(
    elig: JobEligibility | None,
    *,
    resolved_deadline: ResolvedDeadline,
    enrichment_mode: str,
    det_experience: ExperienceExtraction | None = None,
    det_batch: BatchEligibilityExtraction | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {}
    if elig is not None:
        if elig.min_grad_year is not None and 2000 <= elig.min_grad_year <= 2035:
            payload["min_grad_year"] = elig.min_grad_year
        if elig.max_grad_year is not None and 2000 <= elig.max_grad_year <= 2035:
            payload["max_grad_year"] = elig.max_grad_year
        if (
            elig.min_grad_year is not None
            and elig.max_grad_year is not None
            and elig.min_grad_year > elig.max_grad_year
        ):
            payload.pop("max_grad_year", None)
        _GENERIC_ELIG = {"any", "all", "n/a", "na", "none", "open", "unspecified"}
        degrees = [
            d.strip()[:60]
            for d in (elig.allowed_degrees or [])
            if d.strip() and d.strip().lower() not in _GENERIC_ELIG
        ]
        if degrees:
            payload["allowed_degrees"] = list(dict.fromkeys(degrees))[:10]
        branches = [
            b.strip()[:60]
            for b in (elig.allowed_branches or [])
            if b.strip() and b.strip().lower() not in _GENERIC_ELIG
        ]
        if branches:
            payload["allowed_branches"] = list(dict.fromkeys(branches))[:12]
        if elig.min_cgpa is not None and elig.min_cgpa > 0:
            scale = elig.cgpa_scale or ("percent" if elig.min_cgpa > 10 else "10")
            limit = 100.0 if scale == "percent" else (4.0 if scale == "4" else 10.0)
            if elig.min_cgpa <= limit:
                payload["min_cgpa"] = round(float(elig.min_cgpa), 2)
                payload["cgpa_scale"] = scale
        if elig.min_experience_years is not None and 0 <= elig.min_experience_years <= 25:
            payload["min_experience_years"] = elig.min_experience_years
        if elig.max_experience_years is not None and 0 <= elig.max_experience_years <= 25:
            payload["max_experience_years"] = elig.max_experience_years
        if elig.notes and elig.notes.strip():
            payload["notes"] = elig.notes.strip()[:300]

    # Deterministic Task 1.1 extraction always takes precedence when present.
    if det_experience is not None:
        if det_experience.min_experience_years is not None:
            payload["min_experience_years"] = det_experience.min_experience_years
        if (
            det_experience.max_experience_years is not None
            and "max_experience_years" not in payload
        ):
            payload["max_experience_years"] = det_experience.max_experience_years
        if det_experience.preferred_experience_years is not None:
            payload["preferred_experience_years"] = det_experience.preferred_experience_years
        if det_experience.has_fresher_cue:
            payload["has_fresher_cue"] = True
        signals = det_experience.seniority_signals()
        if signals:
            payload["seniority_review_signals"] = signals

    if det_batch is not None:
        if det_batch.min_grad_year is not None:
            payload["min_grad_year"] = det_batch.min_grad_year
        if det_batch.max_grad_year is not None:
            payload["max_grad_year"] = det_batch.max_grad_year
        if det_batch.requires_graduated_only:
            payload["requires_graduated_only"] = True

    min_exp_val = payload.get("min_experience_years")
    max_exp_val = payload.get("max_experience_years")
    if (
        isinstance(min_exp_val, int)
        and isinstance(max_exp_val, int)
        and min_exp_val > max_exp_val
    ):
        payload.pop("max_experience_years", None)

    payload["enrichment_mode"] = enrichment_mode
    payload["deadline_rule"] = resolved_deadline.reason
    if resolved_deadline.evidence:
        payload["deadline_evidence"] = resolved_deadline.evidence
    if resolved_deadline.review_required:
        payload["deadline_review_required"] = True
    if resolved_deadline.unverified_candidate:
        payload["unverified_deadline_candidate"] = resolved_deadline.unverified_candidate
    if resolved_deadline.chronology_anomaly:
        payload["chronology_anomaly"] = True
    return payload


def _resolve_compensation(
    job: Job,
    *,
    extracted: JobCompensationExtracted | None,
    full_text: str,
) -> tuple[int | None, int | None, int | None, int | None, str | None, str, bool]:
    base = (
        job.stipend_min,
        job.stipend_max,
        job.salary_min,
        job.salary_max,
        job.currency,
        job.compensation_period,
        job.is_estimated,
    )
    has_any_native = any(
        v is not None for v in (job.stipend_min, job.stipend_max, job.salary_min, job.salary_max)
    )
    # Source-native compensation wins unless absent or ML-estimated (is_estimated=True).
    if has_any_native and not job.is_estimated:
        return base
    if extracted is None or extracted.kind == "none":
        return base
    ev = (extracted.evidence or "").strip()
    if not ev or verify_snippet_in_text(ev, source_text=full_text) is None:
        return base

    lo = extracted.min_amount
    hi = extracted.max_amount
    if lo is None and hi is None:
        return base
    if lo is not None and lo <= 0:
        return base
    if hi is not None and hi <= 0:
        return base
    if lo is not None and hi is not None and lo > hi:
        lo, hi = hi, lo
    if lo is None:
        lo = hi
    if hi is None:
        hi = lo

    raw_curr = (extracted.currency or "INR").strip().lower()
    currency = _CURRENCY_NORM.get(raw_curr, raw_curr.upper()[:8] or "INR")
    period = extracted.period if extracted.period in {"monthly", "annual", "hourly"} else "unknown"

    if extracted.kind == "stipend":
        return lo, hi, None, None, currency, period, False
    return None, None, lo, hi, currency, period, False


async def enrich_single_job(
    job: Job,
    *,
    taxonomy: Sequence[Skill],
    normalizer: SkillNormalizer,
    router: LLMRouter,
    settings: Settings,
    today_ist: date,
    matcher: DeterministicSkillMatcher | None = None,
    force_llm: bool = False,
) -> JobEnrichmentOutcome:
    """Enrich a Job deterministically first, calling strict LLM only when needed."""
    full_text = f"{job.title}\n{job.description_text}"
    det_req, det_pref = extract_deterministic_job_skills(
        title=job.title,
        description_text=job.description_text,
        taxonomy=taxonomy,
        matcher=matcher,
    )
    deadline_scan = scan_deadline_cues(job.title, job.description_text)
    det_exp = extract_experience_requirements(
        job.title,
        job.description_text,
        opportunity_type=job.opportunity_type,
    )
    det_batch = extract_graduation_batch_eligibility(job.title, job.description_text)

    if not force_llm and not should_call_llm_for_job(
        job,
        det_required=det_req,
        det_preferred=det_pref,
        deadline_scan=deadline_scan,
        experience_info=det_exp,
    ):
        resolved_dl = verify_and_resolve_deadline(
            existing_deadline=job.deadline,
            existing_source=job.deadline_source,
            existing_confidence=job.deadline_confidence,
            extracted=None,
            title=job.title,
            description_text=job.description_text,
            posted_at=job.posted_at,
            today_ist=today_ist,
        )
        exp_excluded = (
            job.opportunity_type != "internship"
            and det_exp.min_experience_years is not None
            and det_exp.min_experience_years >= HARD_EXCLUDE_MIN_EXPERIENCE_YEARS
        )
        return JobEnrichmentOutcome(
            opportunity_type=job.opportunity_type,
            is_remote=job.is_remote,
            deadline=resolved_dl.deadline,
            deadline_source=resolved_dl.deadline_source,
            deadline_confidence=resolved_dl.deadline_confidence,
            required_skills=det_req,
            preferred_skills=det_pref,
            eligibility_json=_sanitize_eligibility(
                None,
                resolved_deadline=resolved_dl,
                enrichment_mode=(
                    "deterministic_exp_excluded" if exp_excluded else "deterministic_only"
                ),
                det_experience=det_exp,
                det_batch=det_batch,
            ),
            stipend_min=job.stipend_min,
            stipend_max=job.stipend_max,
            salary_min=job.salary_min,
            salary_max=job.salary_max,
            currency=job.currency,
            compensation_period=job.compensation_period,
            is_estimated=job.is_estimated,
            enrichment_model="deterministic:v1",
            enrichment_prompt_version=JOB_ENRICH_PROMPT_VERSION,
            llm_called=False,
            tokens_used=0,
            deadline_reason=resolved_dl.reason,
        )

    excerpt = build_job_excerpt_for_llm(
        job.description_text,
        max_chars=settings.job_enrich_max_input_chars,
        extra_anchor_sentences=deadline_scan.anchor_sentences,
    )
    structured_dl_iso = (
        job.deadline.isoformat()
        if job.deadline_source == "source_field" and job.deadline is not None
        else None
    )
    user_content = build_job_enrich_user_content(
        title=job.title,
        company=job.company,
        location_raw=job.location_raw,
        posted_at=job.posted_at,
        structured_deadline_iso=structured_dl_iso,
        description_excerpt=excerpt,
    )
    ctx = LLMCallContext(
        purpose="job_enrich",
        prompt_version=JOB_ENRICH_PROMPT_VERSION,
        privacy_ctx=JOB_PUBLIC_PRIVACY_CTX,
        model_tier=settings.job_enrich_model_tier,
        timeout_seconds=settings.job_enrich_timeout_seconds,
        max_output_tokens=settings.job_enrich_max_output_tokens,
        estimated_reasoning_tokens=settings.job_enrich_max_reasoning_tokens,
        rate_limit_max_wait_seconds=settings.job_enrich_rate_limit_wait_seconds,
    )
    res = await router.extract_structured(
        system_prompt=JOB_ENRICH_SYSTEM_PROMPT,
        user_content=user_content,
        schema=JobEnrichment,
        ctx=ctx,
    )
    data = res.data
    tokens_used = res.usage.input_tokens + res.usage.output_tokens

    resolved_dl = verify_and_resolve_deadline(
        existing_deadline=job.deadline,
        existing_source=job.deadline_source,
        existing_confidence=job.deadline_confidence,
        extracted=data.deadline,
        title=job.title,
        description_text=job.description_text,
        posted_at=job.posted_at,
        today_ist=today_ist,
    )

    llm_req = _verify_and_normalize_llm_skills(
        data.required_skills, full_text=full_text, normalizer=normalizer
    )
    llm_pref = _verify_and_normalize_llm_skills(
        data.preferred_skills, full_text=full_text, normalizer=normalizer
    )

    # Merge deterministic + verified LLM skills; required always outranks preferred.
    merged_req: list[str] = []
    seen_req: set[str] = set()
    for name in [*det_req, *llm_req]:
        k = name.lower()
        if k not in seen_req:
            seen_req.add(k)
            merged_req.append(name)

    merged_pref: list[str] = []
    seen_pref: set[str] = set()
    for name in [*det_pref, *llm_pref]:
        k = name.lower()
        if k not in seen_req and k not in seen_pref:
            seen_pref.add(k)
            merged_pref.append(name)

    # Remote upgrade guard: respect ADR-024 India-eligible remote semantics.
    final_remote = job.is_remote
    if (
        not final_remote
        and data.is_remote_confirmed
        and data.remote_evidence
        and verify_snippet_in_text(data.remote_evidence, source_text=full_text) is not None
    ):
        parsed_loc = parse_job_location(
            data.remote_evidence,
            country_hint=job.country,
            workplace_type="remote",
        )
        if parsed_loc.india_eligible or (job.country or "").lower() == "india":
            final_remote = True

    final_opp = job.opportunity_type
    if (
        not _INTERN_TITLE_RE.search(job.title)
        and data.opportunity_type != job.opportunity_type
        and data.opportunity_type_evidence
        and verify_snippet_in_text(data.opportunity_type_evidence, source_text=full_text)
        is not None
    ):
        final_opp = data.opportunity_type

    s_min, s_max, sal_min, sal_max, curr, period, is_est = _resolve_compensation(
        job,
        extracted=data.compensation,
        full_text=full_text,
    )
    elig_dict = _sanitize_eligibility(
        data.eligibility,
        resolved_deadline=resolved_dl,
        enrichment_mode="llm_verified",
        det_experience=det_exp,
        det_batch=det_batch,
    )

    return JobEnrichmentOutcome(
        opportunity_type=final_opp,
        is_remote=final_remote,
        deadline=resolved_dl.deadline,
        deadline_source=resolved_dl.deadline_source,
        deadline_confidence=resolved_dl.deadline_confidence,
        required_skills=merged_req,
        preferred_skills=merged_pref,
        eligibility_json=elig_dict,
        stipend_min=s_min,
        stipend_max=s_max,
        salary_min=sal_min,
        salary_max=sal_max,
        currency=curr,
        compensation_period=period,
        is_estimated=is_est,
        enrichment_model=res.model,
        enrichment_prompt_version=JOB_ENRICH_PROMPT_VERSION,
        llm_called=True,
        tokens_used=tokens_used,
        deadline_reason=resolved_dl.reason,
    )
