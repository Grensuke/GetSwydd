"""Grounded resume & cover-letter generation with 1-retry verifier loop (Methods D, E, F)."""

from __future__ import annotations

from collections.abc import Sequence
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
    StructuredResumePublic,
    TailoringLLMOutput,
    VerifiedTailoredLinePublic,
)
from app.tailoring.ats_score import (
    AtsScoreResult,
    _text_contains_literal_keyword,
    compute_ats_score,
)
from app.tailoring.facts import (
    AtomicFactSet,
    CandidateContact,
    strip_raw_tech_markers,
)
from app.tailoring.formatter import (
    build_baseline_structured_resume,
    build_structured_resume,
    fix_article_grammar,
    flatten_structured_resume_lines,
    render_structured_resume_markdown,
    render_structured_resume_text,
)
from app.tailoring.selector import (
    SelectedFactsPlan,
    build_verbatim_cover_letter_body,
    render_cover_letter_framing,
)
from app.tailoring.taxonomy import extract_taxonomy_skills
from app.tailoring.verifier import verify_line

logger = get_logger(__name__)

TAILOR_GROQ_POOL_KEY = "groq:tailor"
NO_IMPROVEMENT_MSG = "No improvement possible: you don't have these required skills"


@dataclass(frozen=True, slots=True)
class TailoringGenerationResult:
    """Verified resume & cover-letter generation output ready for ATS scoring & persistence."""

    structured_resume: StructuredResumePublic
    resume_lines: list[VerifiedTailoredLinePublic]
    cover_letter_greeting: str
    cover_letter_body_lines: list[VerifiedTailoredLinePublic]
    cover_letter_closing: str
    blocked_lines: list[BlockedTailoredLinePublic]
    resume_markdown: str
    resume_text: str
    cover_letter_full_text: str
    ats_before: AtsScoreResult
    ats_after: AtsScoreResult
    no_improvement_possible: bool
    status_message: str | None
    first_pass_failure_rate: float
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
        by_section.setdefault(line.section, []).append(strip_raw_tech_markers(line.text))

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
    """Assemble full plain-text cover letter grouping paragraph=1 and paragraph=2 cleanly."""
    para1: list[str] = []
    para2: list[str] = []
    extra: list[str] = []

    for idx, line in enumerate(body_lines):
        cleaned = fix_article_grammar(strip_raw_tech_markers(line.text)).strip()
        if not cleaned:
            continue
        p = line.paragraph
        if p == 1 or (p is None and idx == 0):
            para1.append(cleaned)
        elif p == 2 or (p is None and idx >= 1):
            para2.append(cleaned)
        else:
            extra.append(cleaned)

    parts = [greeting]
    if para1:
        parts.append(" ".join(para1))
    if para2:
        parts.append(" ".join(para2))
    if extra:
        parts.append(" ".join(extra))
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


def _clean_verified_text(text: str) -> str:
    return fix_article_grammar(strip_raw_tech_markers(text.strip()))


def _verify_and_finalize_batch(
    *,
    proposed: TailoringLLMOutput,
    fact_set: AtomicFactSet,
    user_id: UUID,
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
        cleaned_proposed = _clean_verified_text(line.text)
        verdict = verify_line(
            section=sec,
            text=cleaned_proposed,
            fact_ids=line.fact_ids,
            user_id=user_id,
            fact_map=fact_set.fact_map,
        )
        if verdict.passed:
            first_fact = next(
                (fact_set.fact_map[fid] for fid in line.fact_ids if fid in fact_set.fact_map),
                None,
            )
            verified_resume.append(
                VerifiedTailoredLinePublic(
                    section=sec,
                    text=cleaned_proposed,
                    fact_ids=list(dict.fromkeys(line.fact_ids)),
                    line_origin="rewritten",
                    fallback_verbatim=False,
                    entry_key=first_fact.entry_key if first_fact is not None else None,
                )
            )
        else:
            feedback.append(
                f"[{sec}] '{cleaned_proposed[:90]}' -> {', '.join(verdict.reason_codes)}: "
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
                        and fact_set.fact_map[fid].category in {"summary", "experience", "project"}
                    ),
                    None,
                )
                resolution: Literal["replaced_with_verbatim_fact", "dropped"]
                if replacement_fact is not None:
                    emitted_fallback_fids.add(replacement_fact.fact_id)
                    verified_resume.append(
                        VerifiedTailoredLinePublic(
                            section=sec,
                            text=_clean_verified_text(replacement_fact.text),
                            fact_ids=[replacement_fact.fact_id],
                            line_origin="verbatim",
                            fallback_verbatim=True,
                            entry_key=replacement_fact.entry_key,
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

    for idx, line in enumerate(proposed.cover_letter_body_lines):
        cleaned_cl = _clean_verified_text(line.text)
        para = line.paragraph if line.paragraph in (1, 2) else (1 if idx == 0 else 2)
        verdict = verify_line(
            section="Cover Letter",
            text=cleaned_cl,
            fact_ids=line.fact_ids,
            user_id=user_id,
            fact_map=fact_set.fact_map,
        )
        if verdict.passed:
            verified_cover.append(
                VerifiedTailoredLinePublic(
                    section="Cover Letter",
                    text=cleaned_cl,
                    fact_ids=list(dict.fromkeys(line.fact_ids)),
                    line_origin="rewritten",
                    fallback_verbatim=False,
                    paragraph=para,
                )
            )
        else:
            feedback.append(
                f"[Cover Letter] '{cleaned_cl[:90]}' -> {', '.join(verdict.reason_codes)}: "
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
                            text=_clean_verified_text(replacement_fact.text),
                            fact_ids=[replacement_fact.fact_id],
                            line_origin="verbatim",
                            fallback_verbatim=True,
                            paragraph=para,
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


def _preserve_matched_keywords_per_line(
    *,
    lines: list[VerifiedTailoredLinePublic],
    fact_set: AtomicFactSet,
    job_keywords: Sequence[str],
) -> list[VerifiedTailoredLinePublic]:
    """Never let a rewritten line drop a job keyword present in its source confirmed fact."""
    if not job_keywords:
        return lines

    out: list[VerifiedTailoredLinePublic] = []
    for ln in lines:
        if ln.line_origin != "rewritten" or not ln.fact_ids:
            out.append(ln)
            continue
        primary = fact_set.fact_map.get(ln.fact_ids[0])
        if primary is None:
            out.append(ln)
            continue
        orig_clean = _clean_verified_text(primary.text)
        orig_skills = {s.lower() for s in extract_taxonomy_skills(orig_clean)}
        new_skills = {s.lower() for s in extract_taxonomy_skills(ln.text)}

        dropped = False
        for kw in job_keywords:
            kw_low = kw.lower()
            had_kw = kw_low in orig_skills or _text_contains_literal_keyword(orig_clean, kw)
            has_kw = kw_low in new_skills or _text_contains_literal_keyword(ln.text, kw)
            if had_kw and not has_kw:
                dropped = True
                break

        if dropped:
            out.append(
                VerifiedTailoredLinePublic(
                    section=ln.section,
                    text=orig_clean,
                    fact_ids=[primary.fact_id],
                    line_origin="verbatim",
                    fallback_verbatim=True,
                    entry_key=primary.entry_key,
                    paragraph=ln.paragraph,
                )
            )
        else:
            out.append(ln)
    return out


def _extract_para_num(val: object) -> int:
    return val if isinstance(val, int) and val in (1, 2) else 1


def _ensure_cover_letter_body(
    *,
    cover_lines: list[VerifiedTailoredLinePublic],
    selected: SelectedFactsPlan,
) -> list[VerifiedTailoredLinePublic]:
    if cover_lines:
        has_p1 = any((ln.paragraph or 1) == 1 for ln in cover_lines)
        has_p2 = any(ln.paragraph == 2 for ln in cover_lines)
        if has_p1 and has_p2:
            return cover_lines
        fallback_items = build_verbatim_cover_letter_body(selected)
        out = list(cover_lines)
        for item in fallback_items:
            para = _extract_para_num(item.get("paragraph"))
            if (para == 1 and not has_p1) or (para == 2 and not has_p2):
                out.append(
                    VerifiedTailoredLinePublic(
                        section="Cover Letter",
                        text=_clean_verified_text(str(item["text"])),
                        fact_ids=[str(fid) for fid in item["fact_ids"]],  # type: ignore[attr-defined]
                        line_origin="verbatim",
                        fallback_verbatim=True,
                        paragraph=para,
                    )
                )
                if para == 1:
                    has_p1 = True
                else:
                    has_p2 = True
        return out

    return [
        VerifiedTailoredLinePublic(
            section="Cover Letter",
            text=_clean_verified_text(str(item["text"])),
            fact_ids=[str(fid) for fid in item["fact_ids"]],  # type: ignore[attr-defined]
            line_origin="verbatim",
            fallback_verbatim=True,
            paragraph=_extract_para_num(item.get("paragraph")),
        )
        for item in build_verbatim_cover_letter_body(selected)
    ]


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
    job_description_text: str = "",
    router: LLMRouter,
    settings: Settings,
    privacy_ctx: LLMPrivacyContext,
    budget_store: PostgresDailyBudgetStore | None = None,
) -> TailoringGenerationResult:
    """Propose tailored editable lines via Groq ZDR only, verify, format, and guard score."""
    greeting, closing = render_cover_letter_framing(
        company=job_company,
        job_title=job_title,
        contact=fact_set.contact,
    )

    baseline_structured = build_baseline_structured_resume(fact_set)
    baseline_text = render_structured_resume_text(baseline_structured)
    ats_before = compute_ats_score(
        document_text=baseline_text,
        required_skills=required_skills,
        preferred_skills=preferred_skills,
        fallback_description=job_description_text,
    )

    total_in = 0
    total_out = 0
    provider = "deterministic"
    model = "verbatim-facts-v2"
    used_fallback = False
    fallback_reason: str | None = None
    first_pass_failure_rate = 0.0

    editable_facts = selected.llm_editable_facts
    res_lines: list[VerifiedTailoredLinePublic] = []
    cl_lines: list[VerifiedTailoredLinePublic] = []
    blocked: list[BlockedTailoredLinePublic] = []

    if not editable_facts:
        used_fallback = True
        fallback_reason = (
            "No editable summary, experience, or project facts available; built deterministically."
        )
    else:
        base_user_content = build_tailoring_user_content(
            job_title=job_title,
            required_skills=required_skills,
            preferred_skills=preferred_skills,
            job_keywords=selected.job_keywords,
            facts=editable_facts,
        )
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
                allow_fallback_on_fail=False,
            )

            first_pass_total = len(draft.resume_lines) + len(draft.cover_letter_body_lines)
            first_pass_failed = len(feedback)
            first_pass_failure_rate = (
                round(first_pass_failed / first_pass_total, 4) if first_pass_total > 0 else 0.0
            )
            logger.info(
                "Tailoring first-pass verification complete",
                extra={
                    "extra_fields": {
                        "first_pass_total": first_pass_total,
                        "first_pass_failed": first_pass_failed,
                        "first_pass_failure_rate": first_pass_failure_rate,
                        "prompt_version": PROMPT_VERSION,
                    }
                },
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
                        allow_fallback_on_fail=True,
                    )
                except (LLMBudgetExceededError, LLMError) as retry_exc:
                    logger.info(
                        "Tailoring retry degraded gracefully to verbatim replacement",
                        extra={"extra_fields": {"err": type(retry_exc).__name__}},
                    )
                    res_lines, cl_lines, blocked, _ = _verify_and_finalize_batch(
                        proposed=draft,
                        fact_set=fact_set,
                        user_id=fact_set.user_id,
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

    res_lines = _preserve_matched_keywords_per_line(
        lines=res_lines,
        fact_set=fact_set,
        job_keywords=selected.job_keywords,
    )
    final_cover = _ensure_cover_letter_body(cover_lines=cl_lines, selected=selected)

    structured_resume = build_structured_resume(
        fact_set=fact_set,
        resume_lines=res_lines,
        job_keywords=selected.job_keywords,
        include_bullet_derived_skills=True,
        reorder_by_relevance=True,
    )
    resume_txt = render_structured_resume_text(structured_resume)
    resume_md = render_structured_resume_markdown(structured_resume)
    final_resume = flatten_structured_resume_lines(structured_resume)

    ats_after = compute_ats_score(
        document_text=resume_txt,
        required_skills=required_skills,
        preferred_skills=preferred_skills,
        fallback_description=job_description_text,
    )

    dropped_matched = set(ats_before.matched_keywords) - set(ats_after.matched_keywords)
    no_improvement_possible = False
    status_message: str | None = None

    if dropped_matched or ats_after.score < ats_before.score:
        # Invariant 1b: never lose a matched keyword or regress below baseline.
        structured_resume = baseline_structured
        resume_txt = baseline_text
        resume_md = render_structured_resume_markdown(baseline_structured)
        final_resume = flatten_structured_resume_lines(baseline_structured)
        ats_after = ats_before

    if ats_after.score <= ats_before.score and len(ats_after.missing_required) > 0:
        structured_resume = baseline_structured
        resume_txt = baseline_text
        resume_md = render_structured_resume_markdown(baseline_structured)
        final_resume = flatten_structured_resume_lines(baseline_structured)
        ats_after = ats_before
        no_improvement_possible = True
        status_message = NO_IMPROVEMENT_MSG

    cl_txt = render_cover_letter_text(greeting=greeting, body_lines=final_cover, closing=closing)

    return TailoringGenerationResult(
        structured_resume=structured_resume,
        resume_lines=final_resume,
        cover_letter_greeting=greeting,
        cover_letter_body_lines=final_cover,
        cover_letter_closing=closing,
        blocked_lines=blocked,
        resume_markdown=resume_md,
        resume_text=resume_txt,
        cover_letter_full_text=cl_txt,
        ats_before=ats_before,
        ats_after=ats_after,
        no_improvement_possible=no_improvement_possible,
        status_message=status_message,
        first_pass_failure_rate=first_pass_failure_rate,
        provider=provider,
        model=model,
        prompt_version=PROMPT_VERSION,
        input_tokens=total_in,
        output_tokens=total_out,
        used_fallback=used_fallback,
        fallback_reason=fallback_reason,
    )
