"""Compact job embedding text builder and token-budget-spaced Gemini batch executor."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.core.config import Settings
from app.db.models.job import Job
from app.llm.base import LLMCallContext
from app.llm.privacy import LLMPrivacyContext
from app.llm.rate_limit import estimate_tokens
from app.llm.router import LLMRouter

EMBEDDING_TASK_TYPE = "RETRIEVAL_DOCUMENT"
JOB_PUBLIC_PRIVACY_CTX = LLMPrivacyContext(is_real_user_data=False, is_owner_dev=False)


def _format_eligibility_summary(eligibility_json: dict[str, object]) -> str:
    parts: list[str] = []
    min_y = eligibility_json.get("min_grad_year")
    max_y = eligibility_json.get("max_grad_year")
    if min_y and max_y and min_y != max_y:
        parts.append(f"Batch {min_y}-{max_y}")
    elif min_y or max_y:
        parts.append(f"Batch {min_y or max_y}")
    degrees = eligibility_json.get("allowed_degrees")
    if isinstance(degrees, list) and degrees:
        parts.append("Degrees: " + ", ".join(str(d) for d in degrees[:6]))
    branches = eligibility_json.get("allowed_branches")
    if isinstance(branches, list) and branches:
        parts.append("Branches: " + ", ".join(str(b) for b in branches[:6]))
    min_cgpa = eligibility_json.get("min_cgpa")
    scale = eligibility_json.get("cgpa_scale")
    if min_cgpa is not None:
        parts.append(f"Min CGPA: {min_cgpa}" + (f"/{scale}" if scale else ""))
    return "; ".join(parts)


def build_job_embedding_text(job: Job, *, max_chars: int = 2_500) -> str:
    """Build compact <=2,500-char embedding text cleanly below Gemini's 2,048-token cap."""
    sections: list[str] = [
        f"Title: {job.title.strip()}",
        f"Company: {job.company.strip()}",
        f"Type: {job.opportunity_type}",
    ]
    loc_bits: list[str] = []
    if job.location:
        loc_bits.append(job.location)
    elif job.location_raw:
        loc_bits.append(job.location_raw)
    if job.country:
        loc_bits.append(job.country)
    if job.is_remote:
        loc_bits.append("Remote")
    if loc_bits:
        sections.append(f"Location: {', '.join(loc_bits)}")

    if job.required_skills:
        sections.append("Required skills: " + ", ".join(job.required_skills[:20]))
    if job.preferred_skills:
        sections.append("Preferred skills: " + ", ".join(job.preferred_skills[:12]))

    elig_summary = _format_eligibility_summary(job.eligibility_json or {})
    if elig_summary:
        sections.append(f"Eligibility: {elig_summary}")

    header = "\n".join(sections)
    remaining = max(120, max_chars - len(header) - 20)
    desc = re.sub(r"\s+", " ", job.description_text or "").strip()
    if len(desc) > remaining:
        desc = desc[:remaining].rsplit(" ", 1)[0].rstrip() or desc[:remaining].rstrip()
    if desc:
        return f"{header}\nDescription: {desc}"
    return header


def plan_token_spaced_batches(
    items: Sequence[tuple[Job, str]],
    *,
    max_batch_size: int,
    max_batch_tokens: int,
    chars_per_token: float,
) -> list[list[tuple[Job, str]]]:
    """Group embedding inputs into token- and count-bounded batches preventing TPM spikes."""
    batch_cap = max(1, min(100, max_batch_size))
    tok_cap = max(500, max_batch_tokens)
    batches: list[list[tuple[Job, str]]] = []
    current: list[tuple[Job, str]] = []
    current_tokens = 0

    for job, text in items:
        est = max(1, estimate_tokens(text, chars_per_token=chars_per_token))
        if current and (len(current) >= batch_cap or current_tokens + est > tok_cap):
            batches.append(current)
            current = []
            current_tokens = 0
        current.append((job, text))
        current_tokens += est

    if current:
        batches.append(current)
    return batches


@dataclass(frozen=True, slots=True)
class JobBatchEmbedOutcome:
    """Vectors + provider metadata produced for a single chunked embedding batch."""

    vectors: list[list[float]]
    model: str
    dimension: int
    tokens_used: int


async def embed_job_text_batch(
    texts: Sequence[str],
    *,
    router: LLMRouter,
    settings: Settings,
) -> JobBatchEmbedOutcome:
    """Embed a bounded batch of global job texts using RETRIEVAL_DOCUMENT."""
    ctx = LLMCallContext(
        purpose="job_embed",
        prompt_version="job_embed_v1",
        privacy_ctx=JOB_PUBLIC_PRIVACY_CTX,
        timeout_seconds=settings.embedding_timeout_seconds,
        max_output_tokens=0,
        estimated_reasoning_tokens=0,
        rate_limit_max_wait_seconds=settings.job_embed_rate_limit_wait_seconds,
    )
    res = await router.embed(
        texts=list(texts),
        ctx=ctx,
        task_type=EMBEDDING_TASK_TYPE,
    )
    return JobBatchEmbedOutcome(
        vectors=res.vectors,
        model=res.model,
        dimension=res.dimension,
        tokens_used=res.usage.input_tokens,
    )
