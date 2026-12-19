"""Service orchestrating HW-R2 grounded resume & cover-letter tailoring (ADR-054)."""

from __future__ import annotations

import re
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import NotFoundError, RateLimitExceededError, ValidationDomainError
from app.db.models.tailoring import TailoredDocument
from app.db.repositories.profile_repo import ProfileRepository
from app.db.repositories.tailoring_repo import TailoringRepository
from app.llm.fake_client import FakeLLMClient
from app.llm.privacy import resolve_privacy_context
from app.llm.prompts.tailoring_v1 import PROMPT_VERSION
from app.llm.rate_limit import PostgresDailyBudgetStore
from app.llm.router import LLMRouter
from app.schemas.tailoring import (
    BlockedTailoredLinePublic,
    StructuredResumePublic,
    TailoredDocumentPublic,
    TailorGetResponse,
    TailoringFactPublic,
    VerifiedTailoredLinePublic,
)
from app.tailoring.exporter import (
    render_tailored_cover_letter_docx,
    render_tailored_cover_letter_pdf,
    render_tailored_resume_docx,
    render_tailored_resume_pdf,
)
from app.tailoring.facts import (
    AtomicFactSet,
    compute_job_hash,
    extract_confirmed_facts,
)
from app.tailoring.formatter import (
    build_structured_resume,
    render_structured_resume_markdown,
    render_structured_resume_text,
)
from app.tailoring.generator import (
    _default_reset_iso_and_label,
    generate_grounded_tailoring,
    render_cover_letter_text,
    resolve_tailor_pool_key,
)
from app.tailoring.selector import select_facts_for_job

ATS_DISCLAIMER = (
    "Keyword proxy only (required = 2 pts, preferred = 1 pt): primary score requires exact "
    "whole-word matches; secondary score includes canonical skill aliases."
)


def _safe_filename_slug(raw: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", (raw or "").strip().lower()).strip("-")
    return slug[:60] or "role"


def _to_public(
    *,
    doc: TailoredDocument,
    fact_set: AtomicFactSet,
    cached: bool,
    pool_remaining_tokens: int,
    pool_daily_limit: int,
    pool_reset_at: str,
    pool_exhausted: bool,
) -> TailoredDocumentPublic:
    resume_lines = [
        VerifiedTailoredLinePublic.model_validate(item) for item in (doc.resume_lines_json or [])
    ]
    cover_lines = [
        VerifiedTailoredLinePublic.model_validate(item)
        for item in (doc.cover_letter_lines_json or [])
    ]
    blocked_lines = [
        BlockedTailoredLinePublic.model_validate(item) for item in (doc.blocked_lines_json or [])
    ]
    facts_out = [TailoringFactPublic.model_validate(item) for item in (doc.facts_json or [])]

    if doc.structured_resume_json:
        structured_resume = StructuredResumePublic.model_validate(doc.structured_resume_json)
    else:
        structured_resume = build_structured_resume(
            fact_set=fact_set,
            resume_lines=resume_lines,
            job_keywords=(),
            include_bullet_derived_skills=False,
            reorder_by_relevance=False,
            rebuild_role_summary=False,
            align_aliases=False,
        )

    resume_md = render_structured_resume_markdown(structured_resume)
    resume_txt = render_structured_resume_text(structured_resume)
    cl_full = render_cover_letter_text(
        greeting=doc.cover_letter_greeting,
        body_lines=cover_lines,
        closing=doc.cover_letter_closing,
    )
    ats_before = round(float(doc.ats_before), 1)
    ats_after = round(float(doc.ats_after), 1)
    alias_before = round(float(doc.ats_alias_before or 0.0), 1)
    alias_after = round(float(doc.ats_alias_after or 0.0), 1)

    return TailoredDocumentPublic(
        id=doc.id,
        job_id=doc.job_id,
        profile_id=doc.profile_id,
        profile_hash=doc.profile_hash,
        job_hash=doc.job_hash,
        prompt_version=doc.prompt_version,
        model=doc.model,
        provider=doc.provider,
        cached=cached,
        used_fallback=doc.used_fallback,
        fallback_reason=doc.fallback_reason,
        ats_before=ats_before,
        ats_after=ats_after,
        ats_gain=round(ats_after - ats_before, 1),
        ats_alias_before=alias_before,
        ats_alias_after=alias_after,
        ats_alias_gain=round(alias_after - alias_before, 1),
        matched_count_before=int(doc.matched_count_before or 0),
        matched_count_after=int(doc.matched_count_after or 0),
        total_keywords_count=int(doc.total_keywords_count or 0),
        alias_matched_count_before=int(doc.alias_matched_count_before or 0),
        alias_matched_count_after=int(doc.alias_matched_count_after or 0),
        ats_disclaimer=ATS_DISCLAIMER,
        no_improvement_possible=bool(doc.no_improvement_possible),
        status_message=doc.status_message,
        first_pass_failure_rate=round(float(doc.first_pass_failure_rate or 0.0), 4),
        matched_keywords_before=list(doc.matched_keywords_before or []),
        missing_keywords_before=list(doc.missing_keywords_before or []),
        matched_keywords_after=list(doc.matched_keywords_after or []),
        missing_keywords_after=list(doc.missing_keywords_after or []),
        newly_matched_keywords=list(doc.newly_matched_keywords or []),
        alias_matched_keywords_before=list(doc.alias_matched_before or []),
        alias_matched_keywords_after=list(doc.alias_matched_after or []),
        alias_missing_keywords_after=list(doc.alias_missing_after or []),
        missing_required_after=list(doc.missing_required_after or []),
        missing_preferred_after=list(doc.missing_preferred_after or []),
        pool_remaining_tokens=pool_remaining_tokens,
        pool_daily_limit=pool_daily_limit,
        pool_reset_at=pool_reset_at,
        pool_exhausted=pool_exhausted,
        structured_resume=structured_resume,
        resume_lines=resume_lines,
        cover_letter_greeting=doc.cover_letter_greeting,
        cover_letter_body_lines=cover_lines,
        cover_letter_closing=doc.cover_letter_closing,
        cover_letter_full_text=cl_full,
        resume_markdown=resume_md,
        resume_text=resume_txt,
        blocked_lines=blocked_lines,
        facts=facts_out,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


class TailoringService:
    """Grounded tailored resume & cover-letter generation, caching, export, and IDOR checks."""

    def __init__(
        self,
        *,
        engine: AsyncEngine,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        router_override: LLMRouter | None = None,
        budget_store_override: PostgresDailyBudgetStore | None = None,
    ) -> None:
        self.engine = engine
        self.session_factory = session_factory
        self.settings = settings
        self._router_override = router_override
        self._budget_store_override = budget_store_override

    def _uses_dev_fake_mode(self) -> bool:
        return (
            self._router_override is None
            and self.settings.app_env != "production"
            and self.settings.tailor_use_fake_in_dev
        )

    def _resolve_budget_store(self) -> PostgresDailyBudgetStore | None:
        if self._budget_store_override is not None:
            return self._budget_store_override
        if self._uses_dev_fake_mode():
            return None
        return PostgresDailyBudgetStore(lambda: self.session_factory)

    async def _inspect_pool(
        self, budget_store: PostgresDailyBudgetStore | None
    ) -> tuple[int, int, str, bool]:
        if budget_store is None:
            reset_iso, _ = _default_reset_iso_and_label()
            cap = self.settings.tailoring_daily_llm_tokens
            return cap, cap, reset_iso, False
        try:
            return await budget_store.inspect_token_pool(
                resolve_tailor_pool_key(self.settings),
                daily_token_cap=self.settings.tailoring_daily_llm_tokens,
            )
        except Exception:
            reset_iso, _ = _default_reset_iso_and_label()
            cap = self.settings.tailoring_daily_llm_tokens
            return cap, cap, reset_iso, False

    def _resolve_router(self, db: AsyncSession) -> LLMRouter:
        if self._router_override is not None:
            return self._router_override
        if self._uses_dev_fake_mode():
            fake_settings = self.settings.model_copy(
                update={"llm_primary_provider": "fake", "llm_fallback_provider": ""}
            )
            return LLMRouter(
                fake_settings,
                primary=FakeLLMClient(fake_settings),
                disable_fallback=True,
            )
        # Enforce ADR-049/ADR-054: Groq ZDR only, zero Gemini fallback for tailoring prompts.
        return LLMRouter(
            self.settings,
            disable_fallback=True,
            profile_repo=ProfileRepository(db),
        )

    async def get_tailored_state(self, *, user_id: UUID, job_id: UUID) -> TailorGetResponse:
        """Return cached tailored document for (user, job) if present plus quota & pool counters."""
        budget_store = self._resolve_budget_store()
        pool_rem, pool_cap, pool_reset, pool_ex = await self._inspect_pool(budget_store)

        async with self.session_factory() as db:
            repo = TailoringRepository(db)
            job = await repo.get_visible_job(user_id=user_id, job_id=job_id)
            if job is None:
                raise NotFoundError("Opportunity not found.")

            daily_used = await repo.count_daily_tailor_generations(user_id)
            bundle = await repo.get_active_confirmed_profile(user_id)
            if bundle is None:
                return TailorGetResponse(
                    exists=False,
                    document=None,
                    daily_used=daily_used,
                    daily_limit=self.settings.tailoring_user_daily_limit,
                    pool_remaining_tokens=pool_rem,
                    pool_daily_limit=pool_cap,
                    pool_reset_at=pool_reset,
                    pool_exhausted=pool_ex,
                )

            profile, skills, _resume = bundle
            user = await repo.get_user(user_id)
            fact_set = extract_confirmed_facts(
                profile=profile,
                profile_skills=skills,
                fallback_full_name=(user.full_name if user else "Candidate"),
                fallback_email=(user.email if user else None),
            )
            job_hash = compute_job_hash(
                title=job.title,
                required_skills=job.required_skills,
                preferred_skills=job.preferred_skills,
                description_text=job.description_text,
            )
            cached_row = await repo.get_cached_document(
                user_id=user_id,
                job_id=job_id,
                profile_hash=fact_set.profile_hash,
                job_hash=job_hash,
                prompt_version=PROMPT_VERSION,
            )
            if cached_row is None:
                return TailorGetResponse(
                    exists=False,
                    document=None,
                    daily_used=daily_used,
                    daily_limit=self.settings.tailoring_user_daily_limit,
                    pool_remaining_tokens=pool_rem,
                    pool_daily_limit=pool_cap,
                    pool_reset_at=pool_reset,
                    pool_exhausted=pool_ex,
                )

            return TailorGetResponse(
                exists=True,
                document=_to_public(
                    doc=cached_row,
                    fact_set=fact_set,
                    cached=True,
                    pool_remaining_tokens=pool_rem,
                    pool_daily_limit=pool_cap,
                    pool_reset_at=pool_reset,
                    pool_exhausted=pool_ex,
                ),
                daily_used=daily_used,
                daily_limit=self.settings.tailoring_user_daily_limit,
                pool_remaining_tokens=pool_rem,
                pool_daily_limit=pool_cap,
                pool_reset_at=pool_reset,
                pool_exhausted=pool_ex,
            )

    async def generate_for_job(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        force_refresh: bool = False,
    ) -> TailoredDocumentPublic:
        """Generate (or return cached) verified tailored resume & cover letter for job_id."""
        budget_store = self._resolve_budget_store()
        pool_rem, pool_cap, pool_reset, pool_ex = await self._inspect_pool(budget_store)

        async with self.session_factory() as db, db.begin():
            repo = TailoringRepository(db)
            job = await repo.get_visible_job(user_id=user_id, job_id=job_id)
            if job is None:
                raise NotFoundError("Opportunity not found.")

            bundle = await repo.get_active_confirmed_profile(user_id)
            if bundle is None:
                raise ValidationDomainError(
                    "Please review and confirm your profile before tailoring applications.",
                    code="TAILORING_REQUIRES_CONFIRMED_PROFILE",
                )
            profile, skills, resume = bundle
            user = await repo.get_user(user_id)

            fact_set = extract_confirmed_facts(
                profile=profile,
                profile_skills=skills,
                fallback_full_name=(user.full_name if user else "Candidate"),
                fallback_email=(user.email if user else None),
            )
            job_hash = compute_job_hash(
                title=job.title,
                required_skills=job.required_skills,
                preferred_skills=job.preferred_skills,
                description_text=job.description_text,
            )

            if not force_refresh:
                existing = await repo.get_cached_document(
                    user_id=user_id,
                    job_id=job_id,
                    profile_hash=fact_set.profile_hash,
                    job_hash=job_hash,
                    prompt_version=PROMPT_VERSION,
                )
                if existing is not None and not (existing.used_fallback and not pool_ex):
                    return _to_public(
                        doc=existing,
                        fact_set=fact_set,
                        cached=True,
                        pool_remaining_tokens=pool_rem,
                        pool_daily_limit=pool_cap,
                        pool_reset_at=pool_reset,
                        pool_exhausted=pool_ex,
                    )

            daily_used = await repo.count_daily_tailor_generations(user_id)
            if daily_used >= self.settings.tailoring_user_daily_limit:
                raise RateLimitExceededError(
                    f"Daily tailoring limit ({self.settings.tailoring_user_daily_limit}) reached. "
                    "Please try again tomorrow or reuse previously tailored roles.",
                    code="TAILORING_DAILY_LIMIT_REACHED",
                )

            selected = select_facts_for_job(
                fact_set=fact_set,
                job_title=job.title,
                required_skills=job.required_skills,
                preferred_skills=job.preferred_skills,
                description_text=job.description_text,
            )

            privacy_ctx = resolve_privacy_context(
                user.email if user else None,
                is_synthetic=bool(user and user.email.endswith(("@example.edu", "@example.com"))),
                settings=self.settings,
            )
            router = self._resolve_router(db)

            gen = await generate_grounded_tailoring(
                fact_set=fact_set,
                selected=selected,
                job_title=job.title,
                job_company=job.company,
                required_skills=list(job.required_skills),
                preferred_skills=list(job.preferred_skills),
                job_description_text=job.description_text,
                original_resume_text=(resume.extracted_text if resume else None),
                router=router,
                settings=self.settings,
                privacy_ctx=privacy_ctx,
                budget_store=budget_store,
            )

            facts_snapshot: list[dict[str, object]] = [
                {
                    "fact_id": "contact:0",
                    "category": "contact",
                    "title": "Confirmed Candidate Profile",
                    "text": "Header details loaded from confirmed account profile.",
                    "evidence": "Inserted outside LLM prompts from confirmed account profile.",
                }
            ]
            for f in fact_set.facts:
                facts_snapshot.append(
                    {
                        "fact_id": f.fact_id,
                        "category": f.category,
                        "title": f.title,
                        "text": f.text,
                        "evidence": f.evidence,
                    }
                )

            saved_row = await repo.upsert_cached_document(
                user_id=user_id,
                job_id=job_id,
                profile_id=fact_set.profile_id,
                profile_hash=fact_set.profile_hash,
                job_hash=job_hash,
                prompt_version=gen.prompt_version,
                model=gen.model,
                provider=gen.provider,
                resume_lines_json=[line.model_dump(mode="json") for line in gen.resume_lines],
                cover_letter_lines_json=[
                    line.model_dump(mode="json") for line in gen.cover_letter_body_lines
                ],
                blocked_lines_json=[b.model_dump(mode="json") for b in gen.blocked_lines],
                facts_json=facts_snapshot,
                cover_letter_greeting=gen.cover_letter_greeting,
                cover_letter_closing=gen.cover_letter_closing,
                ats_before=gen.ats_before.score,
                ats_after=gen.ats_after.score,
                matched_keywords_before=list(gen.ats_before.matched_keywords),
                missing_keywords_before=list(gen.ats_before.missing_keywords),
                matched_keywords_after=list(gen.ats_after.matched_keywords),
                missing_keywords_after=list(gen.ats_after.missing_keywords),
                missing_required_after=list(gen.ats_after.missing_required),
                missing_preferred_after=list(gen.ats_after.missing_preferred),
                input_tokens=gen.input_tokens,
                output_tokens=gen.output_tokens,
                used_fallback=gen.used_fallback,
                fallback_reason=gen.fallback_reason,
                structured_resume_json=gen.structured_resume.model_dump(mode="json"),
                no_improvement_possible=gen.no_improvement_possible,
                status_message=gen.status_message,
                first_pass_failure_rate=gen.first_pass_failure_rate,
                ats_alias_before=gen.ats_before.alias_score,
                ats_alias_after=gen.ats_after.alias_score,
                matched_count_before=gen.ats_before.matched_count,
                matched_count_after=gen.ats_after.matched_count,
                total_keywords_count=gen.ats_after.total_count,
                alias_matched_count_before=gen.ats_before.alias_matched_count,
                alias_matched_count_after=gen.ats_after.alias_matched_count,
                newly_matched_keywords=list(gen.newly_matched_keywords),
                alias_matched_before=list(gen.ats_before.alias_matched_keywords),
                alias_matched_after=list(gen.ats_after.alias_matched_keywords),
                alias_missing_after=list(gen.ats_after.alias_missing_keywords),
            )
            await repo.record_tailor_audit_event(
                user_id=user_id,
                job_id=job_id,
                blocked_count=len(gen.blocked_lines),
                used_fallback=gen.used_fallback,
            )
            return _to_public(
                doc=saved_row,
                fact_set=fact_set,
                cached=False,
                pool_remaining_tokens=gen.pool_remaining_tokens,
                pool_daily_limit=gen.pool_daily_limit,
                pool_reset_at=gen.pool_reset_at,
                pool_exhausted=gen.pool_exhausted,
            )

    async def export_for_job(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        fmt: Literal["docx", "pdf"],
        doc_kind: Literal["resume", "cover_letter"],
    ) -> tuple[bytes, str, str]:
        """Export cached verified tailored resume or cover letter as DOCX or PDF."""
        async with self.session_factory() as db:
            repo = TailoringRepository(db)
            job = await repo.get_visible_job(user_id=user_id, job_id=job_id)
            if job is None:
                raise NotFoundError("Opportunity not found.")

            bundle = await repo.get_active_confirmed_profile(user_id)
            if bundle is None:
                raise NotFoundError("Confirmed profile not found.")
            profile, skills, _resume = bundle
            user = await repo.get_user(user_id)
            fact_set = extract_confirmed_facts(
                profile=profile,
                profile_skills=skills,
                fallback_full_name=(user.full_name if user else "Candidate"),
                fallback_email=(user.email if user else None),
            )
            job_hash = compute_job_hash(
                title=job.title,
                required_skills=job.required_skills,
                preferred_skills=job.preferred_skills,
                description_text=job.description_text,
            )
            cached_row = await repo.get_cached_document(
                user_id=user_id,
                job_id=job_id,
                profile_hash=fact_set.profile_hash,
                job_hash=job_hash,
                prompt_version=PROMPT_VERSION,
            )
            if cached_row is None:
                raise NotFoundError(
                    "Tailored document not found for this role. Please run Tailor first."
                )

            reset_iso, _ = _default_reset_iso_and_label()
            pub = _to_public(
                doc=cached_row,
                fact_set=fact_set,
                cached=True,
                pool_remaining_tokens=self.settings.tailoring_daily_llm_tokens,
                pool_daily_limit=self.settings.tailoring_daily_llm_tokens,
                pool_reset_at=reset_iso,
                pool_exhausted=False,
            )
            slug = _safe_filename_slug(f"{job.company}-{job.title}")
            kind_slug = "resume" if doc_kind == "resume" else "cover-letter"

            if doc_kind == "resume":
                structured_obj = pub.structured_resume or build_structured_resume(
                    fact_set=fact_set,
                    resume_lines=pub.resume_lines,
                    job_keywords=(),
                    include_bullet_derived_skills=False,
                    reorder_by_relevance=False,
                    rebuild_role_summary=False,
                    align_aliases=False,
                )
                if fmt == "docx":
                    payload = render_tailored_resume_docx(structured_obj)
                else:
                    payload = render_tailored_resume_pdf(structured_obj)
            else:
                if fmt == "docx":
                    payload = render_tailored_cover_letter_docx(
                        greeting=pub.cover_letter_greeting,
                        body_lines=pub.cover_letter_body_lines,
                        closing=pub.cover_letter_closing,
                    )
                else:
                    payload = render_tailored_cover_letter_pdf(
                        greeting=pub.cover_letter_greeting,
                        body_lines=pub.cover_letter_body_lines,
                        closing=pub.cover_letter_closing,
                    )

            media_type = (
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                if fmt == "docx"
                else "application/pdf"
            )
            filename = f"getswydd-{kind_slug}-{slug}.{fmt}"
            return payload, media_type, filename
