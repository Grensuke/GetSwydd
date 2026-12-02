"""Profile parsing pipeline, skill normalization, embedding persistence, and read service."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.core.errors import NotFoundError
from app.core.logging import get_logger
from app.db.models.profile import Profile, ProfileSkill, Skill
from app.db.models.resume import Resume
from app.db.repositories.profile_repo import ProfileRepository
from app.db.repositories.skill_repo import SkillRepository
from app.llm.base import LLMCallContext
from app.llm.privacy import LLMPrivacyContext
from app.llm.prompts.resume_extract_v1 import (
    PROMPT_VERSION as RESUME_EXTRACT_PROMPT_VERSION,
)
from app.llm.prompts.resume_extract_v1 import (
    SYSTEM_PROMPT as RESUME_EXTRACT_SYSTEM_PROMPT,
)
from app.llm.prompts.resume_extract_v1 import (
    build_resume_extract_user_content,
)
from app.llm.rate_limit import check_resume_input_token_budget
from app.llm.router import LLMRouter
from app.resume.embedder import (
    ProfileEmbeddingOutcome,
    build_profile_text,
    generate_profile_embedding,
)
from app.resume.evidence import EvidenceDrop, verify_skill_evidence
from app.resume.normalizer import NormalizedSkillRecord, SkillNormalizer
from app.resume.sanitizer import SanitizationReport, sanitize_resume_profile
from app.schemas.profile import (
    ExtractedSkill,
    LLMResumeProfile,
    ProfilePublic,
    ProfileSkillPublic,
    ProfileWorkspaceStatePublic,
    ResumeProfile,
    SkillTaxonomyItem,
)

logger = get_logger("app.services.profile_service")


@dataclass(frozen=True)
class ProfilePipelineOutput:
    """In-memory artifacts from running the structured parsing & normalization pipeline."""

    raw_extracted_skills: tuple[ExtractedSkill, ...]
    sanitized_profile: ResumeProfile
    normalized_skills: tuple[NormalizedSkillRecord, ...]
    profile_text: str
    embedding_outcome: ProfileEmbeddingOutcome
    sanitize_report: SanitizationReport
    evidence_drops: tuple[EvidenceDrop, ...]
    provider: str
    model: str


def _dedupe_normalized_skills(
    records: Sequence[NormalizedSkillRecord],
) -> list[NormalizedSkillRecord]:
    """Keep the highest-confidence occurrence per (canonical_or_raw_key)."""
    by_key: dict[str, NormalizedSkillRecord] = {}
    for rec in records:
        key = (rec.normalized_name or rec.raw_name).strip().lower()
        existing = by_key.get(key)
        if existing is None or rec.confidence > existing.confidence:
            by_key[key] = rec
    return list(by_key.values())


async def run_profile_extraction_pipeline(
    *,
    extracted_text: str,
    extracted_links: Sequence[dict[str, Any]] | None,
    taxonomy_skills: Sequence[Skill],
    privacy_ctx: LLMPrivacyContext,
    router: LLMRouter,
    settings: Settings,
    generate_embedding: bool = True,
) -> ProfilePipelineOutput:
    """Run LLM extraction, deterministic filters, taxonomy normalization, and optional embedding."""
    user_content = build_resume_extract_user_content(
        extracted_text,
        list(extracted_links) if extracted_links else None,
    )
    check_resume_input_token_budget(user_content, settings=settings)

    extract_ctx = LLMCallContext(
        purpose="resume_extract",
        prompt_version=RESUME_EXTRACT_PROMPT_VERSION,
        privacy_ctx=privacy_ctx,
        model_tier="strong",
        timeout_seconds=settings.llm_parse_timeout_seconds,
        max_output_tokens=settings.llm_max_output_tokens_resume_parse,
        estimated_reasoning_tokens=settings.llm_max_reasoning_tokens_estimate,
    )
    llm_result = await router.extract_structured(
        system_prompt=RESUME_EXTRACT_SYSTEM_PROMPT,
        user_content=user_content,
        schema=LLMResumeProfile,
        ctx=extract_ctx,
    )
    raw_profile = llm_result.data.to_resume_profile()
    raw_skills = tuple(raw_profile.skills)

    # Verify verbatim evidence before narrative redaction inserts '[REDACTED]' placeholders,
    # while verify_skill_evidence and sanitize_resume_profile both scrub every stored string.
    verified_skills, evidence_drops = verify_skill_evidence(
        raw_profile.skills,
        extracted_text=extracted_text,
    )
    final_profile, sanitize_report = sanitize_resume_profile(
        raw_profile.model_copy(update={"skills": verified_skills}),
        extracted_links=extracted_links,
        extracted_text=extracted_text,
        max_link_chars=settings.max_extracted_link_chars,
    )

    normalizer = SkillNormalizer(
        taxonomy_skills,
        fuzzy_threshold=settings.skill_fuzzy_threshold,
    )
    normalized_raw = await normalizer.normalize_skills(
        verified_skills,
        router=router,
        settings=settings,
        base_ctx=extract_ctx,
    )
    normalized_skills = _dedupe_normalized_skills(normalized_raw)
    profile_text = build_profile_text(final_profile, normalized_skills)

    if generate_embedding:
        embed_outcome = await generate_profile_embedding(
            profile_text,
            router=router,
            privacy_ctx=privacy_ctx,
            settings=settings,
        )
    else:
        embed_outcome = ProfileEmbeddingOutcome(
            vector=None,
            model=None,
            dim=None,
            skipped_reason="disabled",
        )

    return ProfilePipelineOutput(
        raw_extracted_skills=raw_skills,
        sanitized_profile=final_profile,
        normalized_skills=tuple(normalized_skills),
        profile_text=profile_text,
        embedding_outcome=embed_outcome,
        sanitize_report=sanitize_report,
        evidence_drops=tuple(evidence_drops),
        provider=llm_result.provider,
        model=llm_result.model,
    )


def to_profile_public(profile: Profile, skills: Sequence[ProfileSkill]) -> ProfilePublic:
    """Serialize Profile ORM and ProfileSkill rows into ProfilePublic."""
    return ProfilePublic(
        id=profile.id,
        resume_id=profile.resume_id,
        version_number=profile.version_number,
        confirmed_by_user=profile.confirmed_by_user,
        confirmed_at=profile.confirmed_at,
        is_active=profile.is_active,
        embedding_model=profile.embedding_model,
        embedding_dim=profile.embedding_dim,
        has_embedding=profile.embedding is not None,
        profile=ResumeProfile.model_validate(profile.profile_json),
        skills=[ProfileSkillPublic.model_validate(skill) for skill in skills],
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )


class ProfileService:
    """Service layer managing draft profile generation and read queries."""

    def __init__(
        self,
        profile_repo: ProfileRepository,
        skill_repo: SkillRepository,
        settings: Settings,
    ) -> None:
        self.profile_repo = profile_repo
        self.skill_repo = skill_repo
        self.settings = settings

    async def generate_draft_for_resume(
        self,
        *,
        resume: Resume,
        privacy_ctx: LLMPrivacyContext,
        router: LLMRouter,
    ) -> Profile:
        """Parse extracted resume text into a versioned unconfirmed draft Profile idempotently."""
        generation_key = str(resume.parse_generation_id or resume.id)
        existing = await self.profile_repo.get_by_generation_key(resume.user_id, generation_key)
        if existing is not None:
            return existing

        taxonomy_skills = await self.skill_repo.list_all()
        pipeline = await run_profile_extraction_pipeline(
            extracted_text=resume.extracted_text or "",
            extracted_links=resume.extracted_links,
            taxonomy_skills=taxonomy_skills,
            privacy_ctx=privacy_ctx,
            router=router,
            settings=self.settings,
            generate_embedding=True,
        )

        # Allocate monotonic profile version inside transaction lock without deactivating confirmed.
        await self.profile_repo.acquire_user_profile_lock(resume.user_id)
        existing = await self.profile_repo.get_by_generation_key(resume.user_id, generation_key)
        if existing is not None:
            return existing

        version_number = await self.profile_repo.next_version_number(resume.user_id)
        profile_row = Profile(
            user_id=resume.user_id,
            resume_id=resume.id,
            version_number=version_number,
            generation_key=generation_key,
            profile_json=pipeline.sanitized_profile.model_dump(mode="json"),
            profile_text=pipeline.profile_text,
            embedding=pipeline.embedding_outcome.vector,
            embedding_model=pipeline.embedding_outcome.model,
            embedding_dim=pipeline.embedding_outcome.dim,
            confirmed_by_user=False,
            confirmed_at=None,
            is_active=False,
        )
        skill_rows = [
            ProfileSkill(
                skill_id=rec.skill_id,
                raw_name=rec.raw_name,
                normalized_name=rec.normalized_name,
                category=rec.category,
                evidence=rec.evidence,
                source=rec.source,
                confidence=rec.confidence,
                user_confirmed=False,
            )
            for rec in pipeline.normalized_skills
        ]
        try:
            created = await self.profile_repo.create_profile_with_skills(profile_row, skill_rows)
        except IntegrityError:
            await self.profile_repo.session.rollback()
            fallback = await self.profile_repo.get_by_generation_key(resume.user_id, generation_key)
            if fallback is not None:
                return fallback
            raise

        logger.info(
            "Draft profile generated",
            extra={
                "extra_fields": {
                    "user_id": str(resume.user_id),
                    "resume_id": str(resume.id),
                    "profile_id": str(created.id),
                    "version": created.version_number,
                    "skill_count": len(skill_rows),
                    "evidence_drops": len(pipeline.evidence_drops),
                    "dropped_urls": pipeline.sanitize_report.dropped_unverified_urls,
                    "has_embedding": pipeline.embedding_outcome.vector is not None,
                    "embed_skip_reason": pipeline.embedding_outcome.skipped_reason,
                }
            },
        )
        return created

    async def get_current_profile(self, user_id: UUID) -> ProfilePublic:
        """Return active confirmed profile or latest draft profile for authenticated user."""
        result = await self.profile_repo.get_active_or_latest_for_user(user_id)
        if result is None:
            raise NotFoundError(
                "No structured profile found yet. Upload a resume first.",
                code="PROFILE_NOT_FOUND",
            )
        profile, skills = result
        return to_profile_public(profile, skills)

    async def get_latest_draft_profile(self, user_id: UUID) -> ProfilePublic:
        """Return newest unconfirmed draft profile for user_id without activating it."""
        result = await self.profile_repo.get_latest_draft_for_user(user_id)
        if result is None:
            raise NotFoundError(
                "No unconfirmed draft profile found.",
                code="PROFILE_DRAFT_NOT_FOUND",
            )
        profile, skills = result
        return to_profile_public(profile, skills)

    async def get_profile_workspace_state(self, user_id: UUID) -> ProfileWorkspaceStatePublic:
        """Return active confirmed profile and latest pending draft profile distinctly."""
        active_pair, draft_pair = await self.profile_repo.get_profile_workspace_state(user_id)
        return ProfileWorkspaceStatePublic(
            active=to_profile_public(active_pair[0], active_pair[1]) if active_pair else None,
            draft=to_profile_public(draft_pair[0], draft_pair[1]) if draft_pair else None,
        )

    async def list_skill_taxonomy(self) -> list[SkillTaxonomyItem]:
        """Return all seeded canonical skills and aliases."""
        rows = await self.skill_repo.list_all()
        return [SkillTaxonomyItem.model_validate(row) for row in rows]
