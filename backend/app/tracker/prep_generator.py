"""Groq ZDR + question-bank fallback interview prep generator (HW-R3)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from pydantic import SecretStr

from app.core.config import Settings
from app.core.logging import get_logger
from app.llm.base import LLMBudgetExceededError, LLMCallContext, LLMError
from app.llm.privacy import LLMPrivacyContext
from app.llm.prompts.interview_prep_v1 import (
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    build_interview_prep_user_content,
)
from app.llm.rate_limit import PostgresDailyBudgetStore, TokenBudgetReservation, estimate_tokens
from app.llm.router import LLMRouter
from app.schemas.tracker import InterviewPrepLLMOutput, InterviewQuestionPublic
from app.tailoring.facts import AtomicFactSet
from app.tracker.question_bank import build_question_bank_prep

logger = get_logger(__name__)

PREP_GROQ_POOL_KEY = "groq:prep"


def resolve_prep_pool_key(settings: Settings) -> str:
    """Scope interview prep daily budget bucket by active Groq key fingerprint (<=32 chars)."""
    raw_key = settings.groq_api_key
    key = (
        raw_key.get_secret_value() if isinstance(raw_key, SecretStr) else str(raw_key or "")
    ).strip()
    if not key:
        return PREP_GROQ_POOL_KEY
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]
    return f"{PREP_GROQ_POOL_KEY}:{digest}"


@dataclass(frozen=True, slots=True)
class InterviewPrepGenerationResult:
    """Verified 8-10 role-specific questions backed strictly by confirmed profile facts."""

    questions: list[InterviewQuestionPublic]
    provider: str
    model: str
    prompt_version: str
    used_fallback: bool
    fallback_reason: str | None
    input_tokens: int
    output_tokens: int


async def generate_interview_prep(
    *,
    fact_set: AtomicFactSet,
    job_title: str,
    required_skills: list[str],
    preferred_skills: list[str],
    router: LLMRouter,
    settings: Settings,
    privacy_ctx: LLMPrivacyContext,
    budget_store: PostgresDailyBudgetStore | None = None,
) -> InterviewPrepGenerationResult:
    """Generate 8-10 fact-cited questions via Groq ZDR or deterministic question bank."""
    # Prefer projects + experience + explicit/inferred skills; never include contact PII
    ranked_facts = [
        f for f in fact_set.facts if f.category in {"project", "experience", "skill", "education"}
    ] or list(fact_set.facts)

    bank_questions = build_question_bank_prep(
        fact_set=fact_set,
        job_title=job_title,
        required_skills=required_skills,
        preferred_skills=preferred_skills,
        target_count=8,
    )
    if not ranked_facts:
        return InterviewPrepGenerationResult(
            questions=bank_questions,
            provider="deterministic",
            model="question-bank-v1",
            prompt_version=PROMPT_VERSION,
            used_fallback=True,
            fallback_reason="No confirmed profile facts available; using question bank.",
            input_tokens=0,
            output_tokens=0,
        )

    user_content = build_interview_prep_user_content(
        job_title=job_title,
        required_skills=required_skills,
        preferred_skills=preferred_skills,
        facts=ranked_facts,
    )
    est_tokens = (
        estimate_tokens(
            SYSTEM_PROMPT + "\n" + user_content,
            chars_per_token=settings.llm_chars_per_token_estimate,
        )
        + settings.interview_prep_max_output_tokens
    )
    pool_res: TokenBudgetReservation | None = None
    pool_key = resolve_prep_pool_key(settings)

    try:
        if budget_store is not None:
            pool_res = await budget_store.reserve_tokens(
                pool_key=pool_key,
                estimated_tokens=est_tokens,
                daily_token_cap=settings.interview_prep_daily_llm_tokens,
            )
        ctx = LLMCallContext(
            purpose="interview_prep",
            prompt_version=PROMPT_VERSION,
            privacy_ctx=privacy_ctx,
            max_output_tokens=settings.interview_prep_max_output_tokens,
            timeout_seconds=settings.interview_prep_timeout_seconds,
        )
        res = await router.extract_structured(
            system_prompt=SYSTEM_PROMPT,
            user_content=user_content,
            schema=InterviewPrepLLMOutput,
            ctx=ctx,
            model_override=settings.llm_primary_model_fast,
        )
        if budget_store is not None and pool_res is not None:
            used_toks = max(1, res.usage.input_tokens + res.usage.output_tokens)
            await budget_store.settle_tokens(pool_res, actual_tokens=used_toks)
    except (LLMBudgetExceededError, LLMError) as exc:
        if budget_store is not None and pool_res is not None:
            await budget_store.release_tokens(pool_res)
        reason = (
            "Interview prep AI quota reached; showing per-skill question bank."
            if isinstance(exc, LLMBudgetExceededError)
            else "AI interview prep temporarily unavailable; showing per-skill question bank."
        )
        logger.info(
            "Interview prep degraded cleanly to question bank",
            extra={"extra_fields": {"err": type(exc).__name__}},
        )
        return InterviewPrepGenerationResult(
            questions=bank_questions,
            provider="deterministic",
            model="question-bank-v1",
            prompt_version=PROMPT_VERSION,
            used_fallback=True,
            fallback_reason=reason,
            input_tokens=0,
            output_tokens=0,
        )

    # Filter LLM items strictly to citations owned by this candidate's AtomicFactSet
    valid_ids = {f.fact_id for f in fact_set.facts}
    verified: list[InterviewQuestionPublic] = []
    seen_q: set[str] = set()
    for item in res.data.questions:
        cited = [fid for fid in dict.fromkeys(item.fact_ids) if fid in valid_ids]
        if not cited:
            continue
        q_clean = item.question.strip()
        if q_clean.lower() in seen_q:
            continue
        seen_q.add(q_clean.lower())
        verified.append(
            InterviewQuestionPublic(
                question=q_clean,
                category=item.category,
                why_asked=item.why_asked.strip(),
                key_points=[kp.strip() for kp in item.key_points if kp.strip()][:4],
                fact_ids=cited,
                origin="llm",
            )
        )

    # Top up from deterministic bank if LLM returned fewer than 8 fact-cited items
    if len(verified) < 8:
        for bq in bank_questions:
            if bq.question.lower() not in seen_q:
                seen_q.add(bq.question.lower())
                verified.append(bq)
            if len(verified) >= 8:
                break

    if not verified:
        return InterviewPrepGenerationResult(
            questions=bank_questions,
            provider="deterministic",
            model="question-bank-v1",
            prompt_version=PROMPT_VERSION,
            used_fallback=True,
            fallback_reason="LLM questions lacked verified fact citations; showing question bank.",
            input_tokens=res.usage.input_tokens,
            output_tokens=res.usage.output_tokens,
        )

    return InterviewPrepGenerationResult(
        questions=verified[:10],
        provider=res.provider,
        model=res.model,
        prompt_version=PROMPT_VERSION,
        used_fallback=False,
        fallback_reason=None,
        input_tokens=res.usage.input_tokens,
        output_tokens=res.usage.output_tokens,
    )
