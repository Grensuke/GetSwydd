"""Service orchestrating HW-R2 grounded resume & cover-letter tailoring (ADR-054)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import NotFoundError, RateLimitExceededError, ValidationDomainError
from app.db.models.tailoring import TailoredDocument
from app.db.repositories.profile_repo import ProfileRepository
from app.db.repositories.tailoring_repo import TailoringRepository
from app.llm.privacy import resolve_privacy_context
from app.llm.prompts.tailoring_v1 import PROMPT_VERSION
from app.llm.rate_limit import PostgresDailyBudgetStore
from app.llm.router import LLMRouter
from app.schemas.tailoring import (
    BlockedTailoredLinePublic,
    TailoredDocumentPublic,
    TailorGetResponse,
    TailoringFactPublic,
    VerifiedTailoredLinePublic,
)
from app.tailoring.ats_score import compute_ats_score
from app.tailoring.facts import (
    AtomicFactSet,
    build_raw_resume_baseline_text,
    compute_job_hash,
    extract_confirmed_facts,
)
from app.tailoring.generator import (
    generate_grounded_tailoring,
    render_cover_letter_text,
    render_tailored_resume_text,
)
from app.tailoring.selector import select_facts_for_job

ATS_DISCLAIMER = (
    "Deterministic keyword proxy (required skill = 2x, preferred skill = 1x via taxonomy aliases), "
    "not a formal commercial ATS parser."
)


def _to_public(
    *,
    doc: TailoredDocument,
    fact_set: AtomicFactSet,
    cached: bool,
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
    resume_md, resume_txt = render_tailored_resume_text(
        contact=fact_set.contact,
        resume_lines=resume_lines,
    )
    cl_full = render_cover_letter_text(
        greeting=doc.cover_letter_greeting,
        body_lines=cover_lines,
        closing=doc.cover_letter_closing,
    )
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
        ats_before=round(float(doc.ats_before), 1),
        ats_after=round(float(doc.ats_after), 1),
        ats_gain=round(float(doc.ats_after) - float(doc.ats_before), 1),
        ats_disclaimer=ATS_DISCLAIMER,
        matched_keywords_before=list(doc.matched_keywords_before or []),
        missing_keywords_before=list(doc.missing_keywords_before or []),
        matched_keywords_after=list(doc.matched_keywords_after or []),
        missing_keywords_after=list(doc.missing_keywords_after or []),
        missing_required_after=list(doc.missing_required_after or []),
        missing_preferred_after=list(doc.missing_preferred_after or []),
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
    """Grounded tailored resume & cover-letter generation, caching, and IDOR checks."""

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

    async def get_tailored_state(self, *, user_id: UUID, job_id: UUID) -> TailorGetResponse:
        """Return cached tailored document for (user, job) if present plus quota counters."""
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
                )

            return TailorGetResponse(
                exists=True,
                document=_to_public(doc=cached_row, fact_set=fact_set, cached=True),
                daily_used=daily_used,
                daily_limit=self.settings.tailoring_user_daily_limit,
            )

    async def generate_for_job(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        force_refresh: bool = False,
    ) -> TailoredDocumentPublic:
        """Generate (or return cached) verified tailored resume & cover letter for job_id."""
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
                if existing is not None:
                    return _to_public(doc=existing, fact_set=fact_set, cached=True)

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
            baseline_text = build_raw_resume_baseline_text(
                resume_extracted_text=(resume.extracted_text if resume else None),
                profile=profile,
            )
            ats_before_res = compute_ats_score(
                document_text=baseline_text,
                required_skills=job.required_skills,
                preferred_skills=job.preferred_skills,
                fallback_description=job.description_text,
            )

            privacy_ctx = resolve_privacy_context(
                user.email if user else None,
                is_synthetic=bool(user and user.email.endswith(("@example.edu", "@example.com"))),
                settings=self.settings,
            )

            # Enforce ADR-049/ADR-054: Groq ZDR only, zero Gemini fallback for tailoring prompts.
            router = self._router_override or LLMRouter(
                self.settings,
                disable_fallback=True,
                profile_repo=ProfileRepository(db),
            )
            budget_store = self._budget_store_override or PostgresDailyBudgetStore(
                lambda: self.session_factory
            )

            gen = await generate_grounded_tailoring(
                fact_set=fact_set,
                selected=selected,
                job_title=job.title,
                job_company=job.company,
                required_skills=list(job.required_skills),
                preferred_skills=list(job.preferred_skills),
                router=router,
                settings=self.settings,
                privacy_ctx=privacy_ctx,
                budget_store=budget_store,
            )

            ats_after_res = compute_ats_score(
                document_text=gen.resume_text,
                required_skills=job.required_skills,
                preferred_skills=job.preferred_skills,
                fallback_description=job.description_text,
            )

            facts_snapshot: list[dict[str, object]] = [
                {
                    "fact_id": f.fact_id,
                    "category": f.category,
                    "title": f.title,
                    "text": f.text,
                    "evidence": f.evidence,
                }
                for f in fact_set.facts
            ]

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
                ats_before=ats_before_res.score,
                ats_after=ats_after_res.score,
                matched_keywords_before=list(ats_before_res.matched_keywords),
                missing_keywords_before=list(ats_before_res.missing_keywords),
                matched_keywords_after=list(ats_after_res.matched_keywords),
                missing_keywords_after=list(ats_after_res.missing_keywords),
                missing_required_after=list(ats_after_res.missing_required),
                missing_preferred_after=list(ats_after_res.missing_preferred),
                input_tokens=gen.input_tokens,
                output_tokens=gen.output_tokens,
                used_fallback=gen.used_fallback,
                fallback_reason=gen.fallback_reason,
            )
            await repo.record_tailor_audit_event(
                user_id=user_id,
                job_id=job_id,
                blocked_count=len(gen.blocked_lines),
                used_fallback=gen.used_fallback,
            )
            return _to_public(doc=saved_row, fact_set=fact_set, cached=False)
