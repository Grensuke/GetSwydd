"""Grounded resume & cover-letter generation with 1-retry verifier loop (Methods D, E, F)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from app.core.config import Settings
from app.core.logging import get_logger
from app.llm.base import LLMBudgetExceededError, LLMCallContext, LLMError
from app.llm.privacy import LLMPrivacyContext
from app.llm.prompts.tailoring_v1 import (
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    build_tailoring_retry_content,
    build_tailoring_user_content,
)
from app.llm.rate_limit import PostgresDailyBudgetStore, TokenBudgetReservation, estimate_tokens
from app.llm.router import LLMRouter
from app.schemas.tailoring import (
    BlockedTailoredLinePublic,
    TailoringLLMOutput,
    VerifiedTailoredLinePublic,
)
from app.tailoring.facts import AtomicFactSet, CandidateContact
from app.tailoring.selector import (
    SelectedFactsPlan,
    build_verbatim_cover_letter_body,
    build_verbatim_resume_lines,
    render_cover_letter_framing,
)
from app.tailoring.verifier import verify_line

logger = get_logger(__name__)

TAILOR_GROQ_POOL_KEY = "groq:tailor"


@dataclass(frozen=True, slots=True)
class TailoringGenerationResult:
    """Verified resume & cover-letter generation output ready for ATS scoring & persistence."""

    resume_lines: list[VerifiedTailoredLinePublic]
    cover_letter_greeting: str
    cover_letter_body_lines: list[VerifiedTailoredLinePublic]
    cover_letter_closing: str
    blocked_lines: list[BlockedTailoredLinePublic]
    resume_markdown: str
    resume_text: str
    cover_letter_full_text: str
    provider: str
    model: str
    prompt_version: str
    input_tokens: int
    output_tokens: int
    used_fallback: bool
    fallback_reason: str | None


def render_tailored_resume_text(
    *,
    contact: CandidateContact,
    resume_lines: list[VerifiedTailoredLinePublic],
) -> tuple[str, str]:
    """Insert contact header outside LLM prompts and format Markdown/plain text."""
    header_parts = [p for p in (contact.email, contact.phone, contact.location) if p]
    link_parts = [url for _, url in contact.links[:3]]
    contact_subline = " | ".join([*header_parts, *link_parts])

    md_chunks = [f"# {contact.full_name}"]
    txt_chunks = [contact.full_name]
    if contact_subline:
        md_chunks.append(contact_subline)
        txt_chunks.append(contact_subline)

    by_section: dict[str, list[str]] = {}
    section_order = [
        "Summary",
        "Skills",
        "Experience",
        "Projects",
        "Education",
        "Certifications",
        "Achievements",
    ]
    for line in resume_lines:
        by_section.setdefault(line.section, []).append(line.text)

    ordered_sections = [s for s in section_order if s in by_section] + [
        s for s in by_section if s not in section_order
    ]

    for sec in ordered_sections:
        md_chunks.append(f"\n## {sec}")
        txt_chunks.append(f"\n{sec.upper()}")
        for entry in by_section[sec]:
            md_chunks.append(f"- {entry}")
            txt_chunks.append(f"* {entry}")

    return "\n".join(md_chunks).strip(), "\n".join(txt_chunks).strip()


def render_cover_letter_text(
    *,
    greeting: str,
    body_lines: list[VerifiedTailoredLinePublic],
    closing: str,
) -> str:
    """Assemble full plain-text cover letter from code-templated framing + verified body."""
    body_paras = "\n\n".join(line.text for line in body_lines)
    parts = [greeting]
    if body_paras:
        parts.append(body_paras)
    parts.append(closing)
    return "\n\n".join(parts)


def _canonical_section(raw: str) -> str:
    low = raw.strip().lower()
    mapping = {
        "skill": "Skills",
        "skills": "Skills",
        "technical skills": "Skills",
        "summary": "Summary",
        "experience": "Experience",
        "work experience": "Experience",
        "project": "Projects",
        "projects": "Projects",
        "education": "Education",
        "certification": "Certifications",
        "certifications": "Certifications",
        "achievement": "Achievements",
        "achievements": "Achievements",
    }
    return mapping.get(low, "Experience")


def _verify_and_finalize_batch(
    *,
    proposed: TailoringLLMOutput,
    fact_set: AtomicFactSet,
    user_id: UUID,
    repaired_from_retry: bool,
    allow_fallback_on_fail: bool,
) -> tuple[
    list[VerifiedTailoredLinePublic],
    list[VerifiedTailoredLinePublic],
    list[BlockedTailoredLinePublic],
    list[str],
]:
    verified_resume: list[VerifiedTailoredLinePublic] = []
    verified_cover: list[VerifiedTailoredLinePublic] = []
    blocked: list[BlockedTailoredLinePublic] = []
    feedback: list[str] = []
    emitted_fallback_fids: set[str] = set()

    for line in proposed.resume_lines:
        sec = _canonical_section(line.section)
        verdict = verify_line(
            section=sec,
            text=line.text,
            fact_ids=line.fact_ids,
            user_id=user_id,
            fact_map=fact_set.fact_map,
        )
        if verdict.passed:
            verified_resume.append(
                VerifiedTailoredLinePublic(
                    section=sec,
                    text=line.text.strip(),
                    fact_ids=list(dict.fromkeys(line.fact_ids)),
                    repaired_from_retry=repaired_from_retry,
                    fallback_verbatim=False,
                )
            )
        else:
            feedback.append(
                f"[{sec}] '{line.text[:90]}' -> {', '.join(verdict.reason_codes)}: "
                f"{'; '.join(verdict.reason_messages)}"
            )
            if allow_fallback_on_fail:
                replacement_fact = next(
                    (
                        fact_set.fact_map[fid]
                        for fid in line.fact_ids
                        if fid in fact_set.fact_map
                        and fact_set.fact_map[fid].user_id == user_id
                        and fid not in emitted_fallback_fids
                    ),
                    None,
                )
                resolution: Literal["replaced_with_verbatim_fact", "dropped"]
                if replacement_fact is not None:
                    emitted_fallback_fids.add(replacement_fact.fact_id)
                    verified_resume.append(
                        VerifiedTailoredLinePublic(
                            section=sec,
                            text=replacement_fact.text,
                            fact_ids=[replacement_fact.fact_id],
                            repaired_from_retry=False,
                            fallback_verbatim=True,
                        )
                    )
                    resolution = "replaced_with_verbatim_fact"
                else:
                    resolution = "dropped"
                blocked.append(
                    BlockedTailoredLinePublic(
                        section=sec,
                        original_text=line.text.strip(),
                        fact_ids=list(line.fact_ids),
                        reason_codes=list(verdict.reason_codes),
                        reason_messages=list(verdict.reason_messages),
                        resolution=resolution,
                    )
                )

    for line in proposed.cover_letter_body_lines:
        verdict = verify_line(
            section="Cover Letter",
            text=line.text,
            fact_ids=line.fact_ids,
            user_id=user_id,
            fact_map=fact_set.fact_map,
        )
        if verdict.passed:
            verified_cover.append(
                VerifiedTailoredLinePublic(
                    section="Cover Letter",
                    text=line.text.strip(),
                    fact_ids=list(dict.fromkeys(line.fact_ids)),
                    repaired_from_retry=repaired_from_retry,
                    fallback_verbatim=False,
                )
            )
        else:
            feedback.append(
                f"[Cover Letter] '{line.text[:90]}' -> {', '.join(verdict.reason_codes)}: "
                f"{'; '.join(verdict.reason_messages)}"
            )
            if allow_fallback_on_fail:
                replacement_fact = next(
                    (
                        fact_set.fact_map[fid]
                        for fid in line.fact_ids
                        if fid in fact_set.fact_map
                        and fact_set.fact_map[fid].user_id == user_id
                        and f"cl:{fid}" not in emitted_fallback_fids
                    ),
                    None,
                )
                cl_resolution: Literal["replaced_with_verbatim_fact", "dropped"]
                if replacement_fact is not None:
                    emitted_fallback_fids.add(f"cl:{replacement_fact.fact_id}")
                    verified_cover.append(
                        VerifiedTailoredLinePublic(
                            section="Cover Letter",
                            text=replacement_fact.text,
                            fact_ids=[replacement_fact.fact_id],
                            repaired_from_retry=False,
                            fallback_verbatim=True,
                        )
                    )
                    cl_resolution = "replaced_with_verbatim_fact"
                else:
                    cl_resolution = "dropped"
                blocked.append(
                    BlockedTailoredLinePublic(
                        section="Cover Letter",
                        original_text=line.text.strip(),
                        fact_ids=list(line.fact_ids),
                        reason_codes=list(verdict.reason_codes),
                        reason_messages=list(verdict.reason_messages),
                        resolution=cl_resolution,
                    )
                )

    return verified_resume, verified_cover, blocked, feedback


def _ensure_confirmed_skills_and_fallback_lines(
    *,
    resume_lines: list[VerifiedTailoredLinePublic],
    cover_lines: list[VerifiedTailoredLinePublic],
    selected: SelectedFactsPlan,
) -> tuple[list[VerifiedTailoredLinePublic], list[VerifiedTailoredLinePublic]]:
    cited_ids = {fid for ln in resume_lines for fid in ln.fact_ids}
    missing_skill_facts = [
        f for f in selected.selected_facts if f.category == "skill" and f.fact_id not in cited_ids
    ]
    if missing_skill_facts:
        names = ", ".join(f.skills[0] for f in missing_skill_facts if f.skills)
        if names:
            resume_lines.insert(
                0,
                VerifiedTailoredLinePublic(
                    section="Skills",
                    text=f"Confirmed Relevant Skills: {names}",
                    fact_ids=[f.fact_id for f in missing_skill_facts],
                    repaired_from_retry=False,
                    fallback_verbatim=True,
                ),
            )

    if not resume_lines:
        for item in build_verbatim_resume_lines(selected):
            resume_lines.append(
                VerifiedTailoredLinePublic(
                    section=str(item["section"]),
                    text=str(item["text"]),
                    fact_ids=[str(fid) for fid in item["fact_ids"]],  # type: ignore[attr-defined]
                    repaired_from_retry=False,
                    fallback_verbatim=True,
                )
            )
    if not cover_lines:
        for item in build_verbatim_cover_letter_body(selected):
            cover_lines.append(
                VerifiedTailoredLinePublic(
                    section="Cover Letter",
                    text=str(item["text"]),
                    fact_ids=[str(fid) for fid in item["fact_ids"]],  # type: ignore[attr-defined]
                    repaired_from_retry=False,
                    fallback_verbatim=True,
                )
            )
    return resume_lines, cover_lines


async def _call_tailoring_with_budget(
    *,
    router: LLMRouter,
    settings: Settings,
    user_content: str,
    privacy_ctx: LLMPrivacyContext,
    budget_store: PostgresDailyBudgetStore | None,
) -> tuple[TailoringLLMOutput, str, str, int, int]:
    est_tokens = (
        estimate_tokens(
            SYSTEM_PROMPT + "\n" + user_content,
            chars_per_token=settings.llm_chars_per_token_estimate,
        )
        + settings.tailoring_max_output_tokens
        + settings.tailoring_max_reasoning_tokens
    )
    pool_res: TokenBudgetReservation | None = None
    global_res: TokenBudgetReservation | None = None
    if budget_store is not None:
        pool_res = await budget_store.reserve_tokens(
            pool_key=TAILOR_GROQ_POOL_KEY,
            estimated_tokens=est_tokens,
            daily_token_cap=settings.tailoring_daily_llm_tokens,
        )
        try:
            global_res = await budget_store.reserve_tokens(
                pool_key="groq",
                estimated_tokens=est_tokens,
                daily_token_cap=settings.groq_tpd_limit,
            )
        except Exception:
            await budget_store.release_tokens(pool_res)
            raise

    ctx = LLMCallContext(
        purpose="tailor_application",
        prompt_version=PROMPT_VERSION,
        privacy_ctx=privacy_ctx,
        max_output_tokens=settings.tailoring_max_output_tokens,
        timeout_seconds=settings.tailoring_timeout_seconds,
    )
    try:
        res = await router.extract_structured(
            system_prompt=SYSTEM_PROMPT,
            user_content=user_content,
            schema=TailoringLLMOutput,
            ctx=ctx,
            model_override=settings.llm_primary_model_fast,
        )
    except Exception:
        if budget_store is not None:
            if global_res is not None:
                await budget_store.release_tokens(global_res)
            if pool_res is not None:
                await budget_store.release_tokens(pool_res)
        raise

    used_toks = max(1, res.usage.input_tokens + res.usage.output_tokens)
    if budget_store is not None:
        if pool_res is not None:
            await budget_store.settle_tokens(pool_res, actual_tokens=used_toks)
        if global_res is not None:
            await budget_store.settle_tokens(global_res, actual_tokens=used_toks)

    return (
        res.data,
        res.provider,
        res.model,
        res.usage.input_tokens,
        res.usage.output_tokens,
    )


async def generate_grounded_tailoring(
    *,
    fact_set: AtomicFactSet,
    selected: SelectedFactsPlan,
    job_title: str,
    job_company: str,
    required_skills: list[str],
    preferred_skills: list[str],
    router: LLMRouter,
    settings: Settings,
    privacy_ctx: LLMPrivacyContext,
    budget_store: PostgresDailyBudgetStore | None = None,
) -> TailoringGenerationResult:
    """Propose tailored lines via Groq ZDR only (no Gemini fallback), then verify & fallback."""
    greeting, closing = render_cover_letter_framing(
        company=job_company,
        job_title=job_title,
        contact=fact_set.contact,
    )

    if not selected.selected_facts:
        resume_lines, cover_lines = _ensure_confirmed_skills_and_fallback_lines(
            resume_lines=[],
            cover_lines=[],
            selected=selected,
        )
        md, txt = render_tailored_resume_text(contact=fact_set.contact, resume_lines=resume_lines)
        cl_txt = render_cover_letter_text(
            greeting=greeting, body_lines=cover_lines, closing=closing
        )
        return TailoringGenerationResult(
            resume_lines=resume_lines,
            cover_letter_greeting=greeting,
            cover_letter_body_lines=cover_lines,
            cover_letter_closing=closing,
            blocked_lines=[],
            resume_markdown=md,
            resume_text=txt,
            cover_letter_full_text=cl_txt,
            provider="deterministic",
            model="verbatim-facts-v1",
            prompt_version=PROMPT_VERSION,
            input_tokens=0,
            output_tokens=0,
            used_fallback=True,
            fallback_reason="No matching confirmed facts available.",
        )

    base_user_content = build_tailoring_user_content(
        job_title=job_title,
        required_skills=required_skills,
        preferred_skills=preferred_skills,
        job_keywords=selected.job_keywords,
        facts=selected.selected_facts,
    )

    total_in = 0
    total_out = 0
    provider = "deterministic"
    model = "verbatim-facts-v1"
    used_fallback = False
    fallback_reason: str | None = None

    try:
        draft, provider, model, in_tok, out_tok = await _call_tailoring_with_budget(
            router=router,
            settings=settings,
            user_content=base_user_content,
            privacy_ctx=privacy_ctx,
            budget_store=budget_store,
        )
        total_in += in_tok
        total_out += out_tok

        res_lines, cl_lines, blocked, feedback = _verify_and_finalize_batch(
            proposed=draft,
            fact_set=fact_set,
            user_id=fact_set.user_id,
            repaired_from_retry=False,
            allow_fallback_on_fail=False,
        )

        # At most ONE retry with explicit verifier feedback if any line failed.
        if feedback:
            retry_content = build_tailoring_retry_content(
                base_user_content=base_user_content,
                violations=feedback,
            )
            try:
                retry_draft, provider, model, r_in, r_out = await _call_tailoring_with_budget(
                    router=router,
                    settings=settings,
                    user_content=retry_content,
                    privacy_ctx=privacy_ctx,
                    budget_store=budget_store,
                )
                total_in += r_in
                total_out += r_out
                res_lines, cl_lines, blocked, _ = _verify_and_finalize_batch(
                    proposed=retry_draft,
                    fact_set=fact_set,
                    user_id=fact_set.user_id,
                    repaired_from_retry=True,
                    allow_fallback_on_fail=True,
                )
            except (LLMBudgetExceededError, LLMError) as retry_exc:
                # Re-run finalization cleanly on the initial draft replacing failed lines verbatim.
                logger.info(
                    "Tailoring retry degraded gracefully to verbatim replacement",
                    extra={"extra_fields": {"err": type(retry_exc).__name__}},
                )
                res_lines, cl_lines, blocked, _ = _verify_and_finalize_batch(
                    proposed=draft,
                    fact_set=fact_set,
                    user_id=fact_set.user_id,
                    repaired_from_retry=False,
                    allow_fallback_on_fail=True,
                )
    except (LLMBudgetExceededError, LLMError) as exc:
        logger.info(
            "Tailoring degraded cleanly to deterministic verbatim builder",
            extra={"extra_fields": {"err": type(exc).__name__}},
        )
        res_lines = []
        cl_lines = []
        blocked = []
        used_fallback = True
        fallback_reason = (
            "Groq tailoring token pool exhausted; built deterministically from confirmed facts."
            if isinstance(exc, LLMBudgetExceededError)
            else "LLM temporarily unavailable; built deterministically from confirmed facts."
        )

    final_resume, final_cover = _ensure_confirmed_skills_and_fallback_lines(
        resume_lines=res_lines,
        cover_lines=cl_lines,
        selected=selected,
    )
    md, txt = render_tailored_resume_text(contact=fact_set.contact, resume_lines=final_resume)
    cl_txt = render_cover_letter_text(greeting=greeting, body_lines=final_cover, closing=closing)

    return TailoringGenerationResult(
        resume_lines=final_resume,
        cover_letter_greeting=greeting,
        cover_letter_body_lines=final_cover,
        cover_letter_closing=closing,
        blocked_lines=blocked,
        resume_markdown=md,
        resume_text=txt,
        cover_letter_full_text=cl_txt,
        provider=provider,
        model=model,
        prompt_version=PROMPT_VERSION,
        input_tokens=total_in,
        output_tokens=total_out,
        used_fallback=used_fallback,
        fallback_reason=fallback_reason,
    )
