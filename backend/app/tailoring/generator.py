"""Grounded resume & cover-letter generation with 1-retry verifier loop (Methods D, E, F)."""

from __future__ import annotations

import hashlib
import io
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

import pdfplumber
from pydantic import SecretStr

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
from app.tailoring.exporter import render_tailored_resume_pdf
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
    clean_cover_letter_clause,
    render_cover_letter_framing,
)
from app.tailoring.taxonomy import extract_taxonomy_skills
from app.tailoring.verifier import verify_line

logger = get_logger(__name__)

TAILOR_GROQ_POOL_KEY = "groq:tailor"
MSG_ALREADY_COVERED = "Your resume already covers every keyword the job lists"
MSG_MISSING_REQUIRED = "You are missing these required skills; GetSwydd will not add them"


def resolve_tailor_pool_key(settings: Settings) -> str:
    """Scope the daily tailoring budget bucket by active Groq key fingerprint (<=32 chars)."""
    raw_key = settings.groq_api_key
    key = (
        raw_key.get_secret_value() if isinstance(raw_key, SecretStr) else str(raw_key or "")
    ).strip()
    if not key:
        return TAILOR_GROQ_POOL_KEY
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]
    return f"{TAILOR_GROQ_POOL_KEY}:{digest}"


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
    newly_matched_keywords: list[str]
    no_improvement_possible: bool
    status_message: str | None
    first_pass_failure_rate: float
    pool_remaining_tokens: int
    pool_daily_limit: int
    pool_reset_at: str
    pool_exhausted: bool
    provider: str
    model: str
    prompt_version: str
    input_tokens: int
    output_tokens: int
    used_fallback: bool
    fallback_reason: str | None


def _default_reset_iso_and_label() -> tuple[str, str]:
    now = datetime.now(UTC)
    reset_utc = datetime(now.year, now.month, now.day, tzinfo=UTC) + timedelta(days=1)
    ist_reset = reset_utc + timedelta(hours=5, minutes=30)
    return (
        reset_utc.isoformat(),
        f"{ist_reset.strftime('%H:%M')} IST ({reset_utc.strftime('%H:%M')} UTC)",
    )


def _format_reset_label(reset_iso: str) -> str:
    try:
        dt = datetime.fromisoformat(reset_iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        ist_dt = dt.astimezone(UTC) + timedelta(hours=5, minutes=30)
        return f"{ist_dt.strftime('%H:%M')} IST ({dt.astimezone(UTC).strftime('%H:%M')} UTC)"
    except ValueError:
        return "midnight UTC"


def extract_pdf_text(pdf_bytes: bytes) -> str:
    """Extract selectable plain text from rendered resume PDF for ATS parity scoring."""
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        return "\n".join((page.extract_text() or "") for page in pdf.pages).strip()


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
        "Relevant skills for this role",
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


def _looks_like_raw_bullet_paste(text: str, fact_set: AtomicFactSet, fact_ids: list[str]) -> bool:
    if "[tech:" in text.lower():
        return True
    # Detect unedited "<Name>, <tagline> - <verb>..." appositive dumps inside cover letter lines.
    if re.search(r",\s*[^,]{5,60}\s+[-\u2013\u2014]\s+", text):
        return True
    for fid in fact_ids:
        f = fact_set.fact_map.get(fid)
        if (
            f is not None
            and f.category in {"experience", "project"}
            and len(f.text) > 85
            and f.text.strip().rstrip(".") in text
        ):
            return True
    return False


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
                        and fact_set.fact_map[fid].category in {"experience", "project"}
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
        if _looks_like_raw_bullet_paste(cleaned_cl, fact_set, list(line.fact_ids)):
            primary_cl = next(
                (fact_set.fact_map[fid] for fid in line.fact_ids if fid in fact_set.fact_map),
                None,
            )
            if primary_cl is not None:
                clause = clean_cover_letter_clause(primary_cl.text, primary_cl.entry_title or "")
                if clause:
                    if primary_cl.entry_title:
                        cleaned_cl = fix_article_grammar(
                            f"In my {primary_cl.entry_title} project, I {clause}."
                            if primary_cl.category == "project"
                            else f"During my {primary_cl.entry_title} role, I {clause}."
                        )
                    else:
                        cleaned_cl = fix_article_grammar(f"In my prior work, I {clause}.")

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
                    clause = clean_cover_letter_clause(
                        replacement_fact.text, replacement_fact.entry_title or ""
                    )
                    templated_txt = (
                        fix_article_grammar(
                            f"In my {replacement_fact.entry_title} work, I {clause}."
                        )
                        if replacement_fact.entry_title and clause
                        else _clean_verified_text(replacement_fact.text)
                    )
                    verified_cover.append(
                        VerifiedTailoredLinePublic(
                            section="Cover Letter",
                            text=templated_txt,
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
    fallback_items = build_verbatim_cover_letter_body(selected)
    if cover_lines:
        has_p1 = any((ln.paragraph or 1) == 1 for ln in cover_lines)
        has_p2 = any(ln.paragraph == 2 for ln in cover_lines)
        has_edu = any(any(fid.startswith("edu:") for fid in ln.fact_ids) for ln in cover_lines)
        out = list(cover_lines)
        for item in fallback_items:
            para = _extract_para_num(item.get("paragraph"))
            fids = [str(fid) for fid in item["fact_ids"]]  # type: ignore[attr-defined]
            is_edu_item = any(fid.startswith("edu:") for fid in fids)
            if (
                (para == 1 and not has_p1)
                or (para == 2 and not has_p2)
                or (is_edu_item and not has_edu)
            ):
                out.append(
                    VerifiedTailoredLinePublic(
                        section="Cover Letter",
                        text=_clean_verified_text(str(item["text"])),
                        fact_ids=fids,
                        line_origin="verbatim",
                        fallback_verbatim=True,
                        paragraph=para,
                    )
                )
                if para == 1:
                    has_p1 = True
                if para == 2:
                    has_p2 = True
                if is_edu_item:
                    has_edu = True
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
        for item in fallback_items
    ]


async def _call_tailoring_with_budget(
    *,
    router: LLMRouter,
    settings: Settings,
    user_content: str,
    privacy_ctx: LLMPrivacyContext,
    budget_store: PostgresDailyBudgetStore | None,
) -> tuple[TailoringLLMOutput, str, str, int, int]:
    """Reserve strictly from dedicated groq:tailor allotment so search/rerank never starve it."""
    est_tokens = (
        estimate_tokens(
            SYSTEM_PROMPT + "\n" + user_content,
            chars_per_token=settings.llm_chars_per_token_estimate,
        )
        + settings.tailoring_max_output_tokens
        + settings.tailoring_max_reasoning_tokens
    )
    pool_key = resolve_tailor_pool_key(settings)
    pool_res: TokenBudgetReservation | None = None
    if budget_store is not None:
        pool_res = await budget_store.reserve_tokens(
            pool_key=pool_key,
            estimated_tokens=est_tokens,
            daily_token_cap=settings.tailoring_daily_llm_tokens,
        )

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
        if budget_store is not None and pool_res is not None:
            await budget_store.release_tokens(pool_res)
        raise

    used_toks = max(1, res.usage.input_tokens + res.usage.output_tokens)
    if budget_store is not None and pool_res is not None:
        await budget_store.settle_tokens(pool_res, actual_tokens=used_toks)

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
    original_resume_text: str | None = None,
    router: LLMRouter,
    settings: Settings,
    privacy_ctx: LLMPrivacyContext,
    budget_store: PostgresDailyBudgetStore | None = None,
) -> TailoringGenerationResult:
    """Propose tailored editable lines via dedicated Groq allotment, verify, format, and score."""
    greeting, closing = render_cover_letter_framing(
        company=job_company,
        job_title=job_title,
        contact=fact_set.contact,
    )

    baseline_structured = build_baseline_structured_resume(fact_set)
    baseline_text = render_structured_resume_text(baseline_structured)
    before_doc_text = (
        original_resume_text.strip()
        if (original_resume_text and original_resume_text.strip())
        else baseline_text
    )
    ats_before = compute_ats_score(
        document_text=before_doc_text,
        required_skills=required_skills,
        preferred_skills=preferred_skills,
        fallback_description=job_description_text,
    )

    total_in = 0
    total_out = 0
    provider = "deterministic"
    model = "verbatim-facts-v3"
    used_fallback = False
    fallback_reason: str | None = None
    first_pass_failure_rate = 0.0

    pool_reset_iso, pool_reset_label = _default_reset_iso_and_label()
    pool_daily_limit = settings.tailoring_daily_llm_tokens
    pool_remaining_tokens = pool_daily_limit
    pool_exhausted = False

    pool_key = resolve_tailor_pool_key(settings)
    if budget_store is not None and hasattr(budget_store, "inspect_token_pool"):
        (
            pool_remaining_tokens,
            pool_daily_limit,
            pool_reset_iso,
            pool_exhausted,
        ) = await budget_store.inspect_token_pool(
            pool_key,
            daily_token_cap=settings.tailoring_daily_llm_tokens,
        )
        pool_reset_label = _format_reset_label(pool_reset_iso)

    editable_facts = selected.llm_editable_facts
    res_lines: list[VerifiedTailoredLinePublic] = []
    cl_lines: list[VerifiedTailoredLinePublic] = []
    blocked: list[BlockedTailoredLinePublic] = []

    if pool_exhausted:
        used_fallback = True
        fallback_reason = (
            f"AI rewriting is paused until {pool_reset_label}. "
            "This draft reorganizes your confirmed facts."
        )
    elif not editable_facts:
        used_fallback = True
        fallback_reason = (
            "No editable experience or project facts available; built deterministically."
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
                    if isinstance(retry_exc, LLMBudgetExceededError):
                        pool_exhausted = True
                    res_lines, cl_lines, blocked, _ = _verify_and_finalize_batch(
                        proposed=draft,
                        fact_set=fact_set,
                        user_id=fact_set.user_id,
                        allow_fallback_on_fail=True,
                    )
        except (LLMBudgetExceededError, LLMError) as exc:
            logger.info(
                "Tailoring degraded cleanly to deterministic builder",
                extra={"extra_fields": {"err": type(exc).__name__}},
            )
            res_lines = []
            cl_lines = []
            blocked = []
            used_fallback = True
            if isinstance(exc, LLMBudgetExceededError):
                pool_exhausted = True
                pool_remaining_tokens = 0
                fallback_reason = (
                    f"AI rewriting is paused until {pool_reset_label}. "
                    "This draft reorganizes your confirmed facts."
                )
            else:
                fallback_reason = (
                    "AI rewriting temporarily unavailable. "
                    "This draft reorganizes your confirmed facts."
                )

    if (
        budget_store is not None
        and not pool_exhausted
        and hasattr(budget_store, "inspect_token_pool")
    ):
        (
            pool_remaining_tokens,
            pool_daily_limit,
            pool_reset_iso,
            pool_exhausted,
        ) = await budget_store.inspect_token_pool(
            pool_key,
            daily_token_cap=settings.tailoring_daily_llm_tokens,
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
        raw_required_skills=selected.raw_required_skills,
        raw_preferred_skills=selected.raw_preferred_skills,
        include_bullet_derived_skills=True,
        reorder_by_relevance=True,
        rebuild_role_summary=True,
        align_aliases=True,
    )
    resume_txt = render_structured_resume_text(structured_resume)
    resume_md = render_structured_resume_markdown(structured_resume)
    final_resume = flatten_structured_resume_lines(structured_resume)

    # 1a: Score `after` directly on text extracted from exported PDF bytes.
    exported_pdf_text = extract_pdf_text(render_tailored_resume_pdf(structured_resume))
    ats_after = compute_ats_score(
        document_text=exported_pdf_text or resume_txt,
        required_skills=required_skills,
        preferred_skills=preferred_skills,
        fallback_description=job_description_text,
    )

    # Guard against losing confirmed-profile keywords compared to baseline render.
    ats_baseline_struct = compute_ats_score(
        document_text=baseline_text,
        required_skills=required_skills,
        preferred_skills=preferred_skills,
        fallback_description=job_description_text,
    )
    if (
        ats_after.score < ats_baseline_struct.score
        or ats_after.alias_score < ats_baseline_struct.alias_score
    ):
        structured_resume = baseline_structured
        resume_txt = baseline_text
        resume_md = render_structured_resume_markdown(baseline_structured)
        final_resume = flatten_structured_resume_lines(baseline_structured)
        ats_after = compute_ats_score(
            document_text=extract_pdf_text(render_tailored_resume_pdf(baseline_structured))
            or baseline_text,
            required_skills=required_skills,
            preferred_skills=preferred_skills,
            fallback_description=job_description_text,
        )

    before_lit_low = {k.lower() for k in ats_before.matched_keywords}
    newly_matched = [kw for kw in ats_after.matched_keywords if kw.lower() not in before_lit_low]

    no_improvement_possible = False
    status_message: str | None = None
    if ats_after.total_count > 0 and len(ats_after.missing_keywords) == 0:
        no_improvement_possible = True
        status_message = MSG_ALREADY_COVERED
    elif (
        ats_after.score <= ats_before.score
        and ats_after.alias_score <= ats_before.alias_score
        and len(ats_after.missing_required) > 0
    ):
        no_improvement_possible = True
        status_message = MSG_MISSING_REQUIRED

    cl_txt = render_cover_letter_text(greeting=greeting, body_lines=final_cover, closing=closing)

    return TailoringGenerationResult(
        structured_resume=structured_resume,
        resume_lines=final_resume,
        cover_letter_greeting=greeting,
        cover_letter_body_lines=final_cover,
        cover_letter_closing=closing,
        blocked_lines=blocked,
        resume_markdown=md_val if (md_val := resume_md) else "",
        resume_text=resume_txt,
        cover_letter_full_text=cl_txt,
        ats_before=ats_before,
        ats_after=ats_after,
        newly_matched_keywords=newly_matched,
        no_improvement_possible=no_improvement_possible,
        status_message=status_message,
        first_pass_failure_rate=first_pass_failure_rate,
        pool_remaining_tokens=pool_remaining_tokens,
        pool_daily_limit=pool_daily_limit,
        pool_reset_at=pool_reset_iso,
        pool_exhausted=pool_exhausted,
        provider=provider,
        model=model,
        prompt_version=PROMPT_VERSION,
        input_tokens=total_in,
        output_tokens=total_out,
        used_fallback=used_fallback,
        fallback_reason=fallback_reason,
    )
