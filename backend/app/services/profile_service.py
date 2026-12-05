"""Profile parsing pipeline, skill normalization, embedding persistence, and read service."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.core.errors import ConflictError, NotFoundError
from app.core.logging import get_logger
from app.db.models.profile import Profile, ProfileSkill, Skill
from app.db.models.resume import Resume
from app.db.repositories.profile_repo import ProfileRepository
from app.db.repositories.resume_repo import ResumeRepository
from app.db.repositories.skill_repo import SkillRepository
from app.llm.base import LLMCallContext
from app.llm.privacy import LLMPrivacyContext, resolve_privacy_context
from app.llm.prompts.resume_extract_v1 import (
    PROMPT_VERSION as RESUME_EXTRACT_PROMPT_VERSION,
)
from app.llm.prompts.resume_extract_v1 import (
    SYSTEM_PROMPT as RESUME_EXTRACT_SYSTEM_PROMPT,
)
from app.llm.prompts.resume_extract_v1 import (
    build_resume_extract_user_content,
)
from app.llm.rate_limit import check_resume_input_token_budget, llm_run_scope
from app.llm.router import LLMRouter
from app.resume.embedder import (
    ProfileEmbeddingOutcome,
    build_profile_text,
    generate_profile_embedding,
)
from app.resume.evidence import (
    MANUAL_SKILL_EVIDENCE_DEFAULT,
    EvidenceDrop,
    find_evidence_span,
    verify_skill_evidence,
)
from app.resume.implications import augment_profile_skills_with_taxonomy_and_implications
from app.resume.normalizer import NormalizedSkillRecord, SkillNormalizer
from app.resume.sanitizer import SanitizationReport, sanitize_resume_profile
from app.schemas.profile import (
    ContactInfo,
    Education,
    Experience,
    ExtractedSkill,
    LLMResumeProfile,
    ProfileDiscardResponse,
    ProfileMutationPublic,
    ProfilePublic,
    ProfileSkillPublic,
    ProfileUpdateRequest,
    ProfileVersionItem,
    ProfileWorkspaceStatePublic,
    Project,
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
    augmented_raw = augment_profile_skills_with_taxonomy_and_implications(
        extracted_text=extracted_text,
        existing_records=normalized_raw,
        taxonomy_skills=taxonomy_skills,
    )
    normalized_skills = _dedupe_normalized_skills(augmented_raw)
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


def _dedupe_normalized_skills_with_confirmation(
    records: Sequence[NormalizedSkillRecord],
    confirmed_flags: Sequence[bool],
) -> list[tuple[NormalizedSkillRecord, bool]]:
    """Dedupe normalized skills while preserving whether the student accepted/added each skill."""
    by_key: dict[str, tuple[NormalizedSkillRecord, bool]] = {}
    for rec, is_confirmed in zip(records, confirmed_flags, strict=True):
        clean_raw = rec.raw_name.strip()
        if not clean_raw or clean_raw == "[REDACTED]":
            continue
        key = (rec.normalized_name or clean_raw).strip().lower()
        existing = by_key.get(key)
        if existing is None:
            by_key[key] = (rec, is_confirmed)
            continue
        prev_rec, prev_confirmed = existing
        combined_confirmed = prev_confirmed or is_confirmed
        chosen = rec if rec.confidence > prev_rec.confidence else prev_rec
        by_key[key] = (chosen, combined_confirmed)
    return list(by_key.values())


def to_profile_public(
    profile: Profile,
    skills: Sequence[ProfileSkill],
    *,
    extracted_text: str | None = None,
) -> ProfilePublic:
    """Serialize Profile ORM and ProfileSkill rows with server-verified evidence spans."""
    serialized_skills: list[ProfileSkillPublic] = []
    for skill in skills:
        span = find_evidence_span(extracted_text, skill.evidence)
        serialized_skills.append(
            ProfileSkillPublic(
                id=skill.id,
                skill_id=skill.skill_id,
                raw_name=skill.raw_name,
                normalized_name=skill.normalized_name,
                category=skill.category,
                evidence=skill.evidence,
                evidence_start=span[0] if span is not None else None,
                evidence_end=span[1] if span is not None else None,
                evidence_found=span is not None,
                source=skill.source,
                confidence=skill.confidence,
                user_confirmed=skill.user_confirmed,
            )
        )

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
        skills=serialized_skills,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )


class ProfileService:
    """Service layer managing profile generation, edits, confirmation, versioning, and reads."""

    def __init__(
        self,
        profile_repo: ProfileRepository,
        skill_repo: SkillRepository,
        settings: Settings,
        resume_repo: ResumeRepository | None = None,
    ) -> None:
        self.profile_repo = profile_repo
        self.skill_repo = skill_repo
        self.settings = settings
        self.resume_repo = resume_repo or ResumeRepository(profile_repo.session)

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

    async def _serialize(self, profile: Profile, skills: Sequence[ProfileSkill]) -> ProfilePublic:
        text_map = await self.profile_repo.get_resume_text_map({profile.resume_id})
        return to_profile_public(
            profile,
            skills,
            extracted_text=text_map.get(profile.resume_id),
        )

    async def get_current_profile(self, user_id: UUID) -> ProfilePublic:
        """Return active confirmed profile or latest draft profile for authenticated user."""
        result = await self.profile_repo.get_active_or_latest_for_user(user_id)
        if result is None:
            raise NotFoundError(
                "No structured profile found yet. Upload a resume first.",
                code="PROFILE_NOT_FOUND",
            )
        profile, skills = result
        return await self._serialize(profile, skills)

    async def get_latest_draft_profile(self, user_id: UUID) -> ProfilePublic:
        """Return newest unconfirmed draft profile for user_id without activating it."""
        result = await self.profile_repo.get_latest_draft_for_user(user_id)
        if result is None:
            raise NotFoundError(
                "No unconfirmed draft profile found.",
                code="PROFILE_DRAFT_NOT_FOUND",
            )
        profile, skills = result
        return await self._serialize(profile, skills)

    async def get_profile_workspace_state(self, user_id: UUID) -> ProfileWorkspaceStatePublic:
        """Return active confirmed profile and latest pending draft profile distinctly."""
        active_pair, draft_pair = await self.profile_repo.get_profile_workspace_state(user_id)
        resume_ids = {pair[0].resume_id for pair in (active_pair, draft_pair) if pair is not None}
        text_map = await self.profile_repo.get_resume_text_map(resume_ids)
        return ProfileWorkspaceStatePublic(
            active=(
                to_profile_public(
                    active_pair[0],
                    active_pair[1],
                    extracted_text=text_map.get(active_pair[0].resume_id),
                )
                if active_pair
                else None
            ),
            draft=(
                to_profile_public(
                    draft_pair[0],
                    draft_pair[1],
                    extracted_text=text_map.get(draft_pair[0].resume_id),
                )
                if draft_pair
                else None
            ),
        )

    async def list_skill_taxonomy(self) -> list[SkillTaxonomyItem]:
        """Return all seeded canonical skills and aliases."""
        rows = await self.skill_repo.list_all()
        return [SkillTaxonomyItem.model_validate(row) for row in rows]

    async def list_profile_versions(self, user_id: UUID) -> list[ProfileVersionItem]:
        """Return all profile versions for user_id newest-first."""
        rows = await self.profile_repo.list_versions_for_user(user_id)
        return [
            ProfileVersionItem(
                id=row.profile.id,
                resume_id=row.profile.resume_id,
                resume_filename=row.resume_filename,
                resume_version_number=row.resume_version_number,
                version_number=row.profile.version_number,
                confirmed_by_user=row.profile.confirmed_by_user,
                confirmed_at=row.profile.confirmed_at,
                is_active=row.profile.is_active,
                skill_count=row.skill_count,
                has_embedding=row.profile.embedding is not None,
                created_at=row.profile.created_at,
                updated_at=row.profile.updated_at,
            )
            for row in rows
        ]

    async def _maybe_recompute_embedding(
        self,
        *,
        profile_text: str,
        user_email: str | None,
        router: LLMRouter | None,
    ) -> ProfileEmbeddingOutcome:
        effective_router = router or LLMRouter(self.settings, profile_repo=self.profile_repo)
        privacy_ctx = resolve_privacy_context(
            user_email,
            is_synthetic=False,
            settings=self.settings,
        )
        async with llm_run_scope():
            return await generate_profile_embedding(
                profile_text,
                router=effective_router,
                privacy_ctx=privacy_ctx,
                settings=self.settings,
            )

    async def update_profile(
        self,
        *,
        user_id: UUID,
        payload: ProfileUpdateRequest,
    ) -> ProfileMutationPublic:
        """Apply student edits to a draft (or fork a new draft if no pending draft exists)."""
        await self.profile_repo.acquire_user_profile_lock(user_id)

        pending_draft = await self.profile_repo.get_latest_draft_for_user(user_id)
        if payload.profile_id is not None:
            resolved = await self.profile_repo.get_by_id_for_user(payload.profile_id, user_id)
        else:
            resolved = pending_draft
            if resolved is None:
                resolved = await self.profile_repo.get_active_or_latest_for_user(user_id)

        if resolved is None:
            raise NotFoundError(
                "No profile found to edit. Upload a resume first.",
                code="PROFILE_NOT_FOUND",
            )

        target, existing_skills = resolved
        if target.confirmed_by_user and pending_draft is not None:
            raise ConflictError(
                "A pending draft profile already exists. Edit or discard that draft before "
                "modifying the active profile.",
                code="PROFILE_DRAFT_EXISTS",
            )

        expected_utc = (
            payload.expected_updated_at.replace(tzinfo=UTC)
            if payload.expected_updated_at.tzinfo is None
            else payload.expected_updated_at.astimezone(UTC)
        )
        target_utc = (
            target.updated_at.replace(tzinfo=UTC)
            if target.updated_at.tzinfo is None
            else target.updated_at.astimezone(UTC)
        )
        if abs((target_utc - expected_utc).total_seconds()) > 0.001:
            raise ConflictError(
                "This profile was updated elsewhere. Reload before saving changes.",
                code="PROFILE_STALE_DRAFT",
            )

        parent_resume = await self.profile_repo.get_owned_resume(target.resume_id, user_id)
        if parent_resume is None:
            raise NotFoundError("Linked resume not found.", code="RESUME_NOT_FOUND")

        existing_by_id = {sk.id: sk for sk in existing_skills}
        raw_skills: list[ExtractedSkill] = []
        confirmed_flags: list[bool] = []
        for skill_in in payload.skills:
            clean_name = skill_in.name.strip()
            if not clean_name:
                continue
            supplied_ev = (skill_in.evidence or "").strip()

            if skill_in.id is not None:
                existing_skill = existing_by_id.get(skill_in.id)
                if existing_skill is None:
                    raise NotFoundError(
                        "Referenced skill was not found on this profile.",
                        code="SKILL_ID_NOT_FOUND",
                    )
                skill_changed = (
                    clean_name != existing_skill.raw_name
                    or skill_in.category != existing_skill.category
                )
                if not skill_changed:
                    # Unchanged skill: ignore client evidence/source/confidence;
                    # honor user_confirmed only.
                    ev_text = existing_skill.evidence
                    eff_source = existing_skill.source
                    eff_conf = existing_skill.confidence
                    eff_confirmed = bool(skill_in.user_confirmed)
                else:
                    eff_source = "explicit"
                    eff_conf = 1.0
                    eff_confirmed = True
                    if supplied_ev and supplied_ev != existing_skill.evidence:
                        ev_text = supplied_ev[:200]
                    elif clean_name.lower() in existing_skill.evidence.lower():
                        ev_text = existing_skill.evidence
                    else:
                        ev_text = MANUAL_SKILL_EVIDENCE_DEFAULT
            else:
                eff_source = "explicit"
                eff_conf = 1.0
                eff_confirmed = True
                ev_text = supplied_ev[:200] if supplied_ev else MANUAL_SKILL_EVIDENCE_DEFAULT

            raw_skills.append(
                ExtractedSkill(
                    name=clean_name[:128],
                    category=skill_in.category,
                    evidence=ev_text[:200],
                    source=eff_source,
                    confidence=eff_conf,
                )
            )
            confirmed_flags.append(eff_confirmed)

        raw_profile = ResumeProfile(
            contact=ContactInfo.model_validate(payload.contact.model_dump()),
            summary=payload.summary,
            education=[Education.model_validate(e.model_dump()) for e in payload.education],
            experience=[Experience.model_validate(e.model_dump()) for e in payload.experience],
            projects=[Project.model_validate(p.model_dump()) for p in payload.projects],
            skills=raw_skills,
            certifications=payload.certifications,
            achievements=payload.achievements,
            languages_spoken=payload.languages_spoken,
            inferred_seniority=payload.inferred_seniority,
            target_roles_suggested=payload.target_roles_suggested,
        )
        sanitized_profile, sanitize_report = sanitize_resume_profile(
            raw_profile,
            extracted_links=parent_resume.extracted_links,
            extracted_text=parent_resume.extracted_text or "",
            max_link_chars=self.settings.max_extracted_link_chars,
            allow_manual_https=True,
        )

        taxonomy = await self.skill_repo.list_all()
        normalizer = SkillNormalizer(
            taxonomy,
            fuzzy_threshold=self.settings.skill_fuzzy_threshold,
        )
        normalized_records = normalizer.normalize_deterministic(sanitized_profile.skills)
        deduped_pairs = _dedupe_normalized_skills_with_confirmation(
            normalized_records, confirmed_flags
        )
        deduped_records = [pair[0] for pair in deduped_pairs]

        # Keep profile_json.skills synchronized with deduplicated, normalized raw names/evidence.
        synced_profile_skills = [
            ExtractedSkill(
                name=rec.raw_name,
                category=rec.category,
                evidence=rec.evidence[:200],
                source=rec.source,
                confidence=rec.confidence,
            )
            for rec in deduped_records
        ]
        final_profile = sanitized_profile.model_copy(update={"skills": synced_profile_skills})
        profile_text = build_profile_text(final_profile, deduped_records)

        now = datetime.now(UTC)
        new_skill_rows = [
            ProfileSkill(
                skill_id=rec.skill_id,
                raw_name=rec.raw_name,
                normalized_name=rec.normalized_name,
                category=rec.category,
                evidence=rec.evidence,
                source=rec.source,
                confidence=rec.confidence,
                user_confirmed=is_confirmed,
            )
            for rec, is_confirmed in deduped_pairs
        ]

        if target.confirmed_by_user:
            # Fork a new unconfirmed draft version; embeddings compute only upon confirm_profile.
            next_ver = await self.profile_repo.next_version_number(user_id)
            draft_row = Profile(
                user_id=user_id,
                resume_id=target.resume_id,
                version_number=next_ver,
                generation_key=f"manual-edit:{target.id}:{uuid4()}",
                profile_json=final_profile.model_dump(mode="json"),
                profile_text=profile_text,
                embedding=None,
                embedding_model=None,
                embedding_dim=None,
                confirmed_by_user=False,
                confirmed_at=None,
                is_active=False,
            )
            saved_profile = await self.profile_repo.create_profile_with_skills(
                draft_row, new_skill_rows
            )
            saved_skills = new_skill_rows
        else:
            target.profile_json = final_profile.model_dump(mode="json")
            if profile_text != target.profile_text:
                target.embedding = None
                target.embedding_model = None
                target.embedding_dim = None
            target.profile_text = profile_text
            target.updated_at = now
            saved_profile = target
            saved_skills = await self.profile_repo.replace_profile_skills(target.id, new_skill_rows)

        await self.profile_repo.add_audit_event(
            user_id=user_id,
            event="profile_update",
            meta_json={
                "profile_id": str(saved_profile.id),
                "version_number": saved_profile.version_number,
                "skill_count": len(saved_skills),
                "warning_count": len(sanitize_report.warnings),
            },
        )
        await self.profile_repo.session.commit()
        await self.profile_repo.session.refresh(saved_profile)
        return ProfileMutationPublic(
            profile=to_profile_public(
                saved_profile,
                saved_skills,
                extracted_text=parent_resume.extracted_text,
            ),
            warnings=list(sanitize_report.warnings),
        )

    async def confirm_profile(
        self,
        *,
        user_id: UUID,
        user_email: str | None,
        profile_id: UUID | None = None,
        accepted_skill_ids: list[UUID] | None = None,
        router: LLMRouter | None = None,
    ) -> ProfileMutationPublic:
        """Confirm and activate a profile atomically, syncing the linked resume's active flag."""
        await self.profile_repo.acquire_user_profile_lock(user_id)
        await self.resume_repo.acquire_user_active_lock(user_id)

        if profile_id is not None:
            resolved = await self.profile_repo.get_by_id_for_user(profile_id, user_id)
        else:
            resolved = await self.profile_repo.get_latest_draft_for_user(user_id)
            if resolved is None:
                resolved = await self.profile_repo.get_active_or_latest_for_user(user_id)

        if resolved is None:
            raise NotFoundError(
                "No structured profile found to confirm.",
                code="PROFILE_NOT_FOUND",
            )

        target, skills = resolved
        parent_resume = await self.profile_repo.get_owned_resume(target.resume_id, user_id)
        if parent_resume is None:
            raise NotFoundError("Linked resume not found.", code="RESUME_NOT_FOUND")

        if accepted_skill_ids is not None:
            skills = await self.profile_repo.mark_skills_confirmed(target.id, accepted_skill_ids)

        parsed_profile = ResumeProfile.model_validate(target.profile_json)
        sanitized_profile, sanitize_report = sanitize_resume_profile(
            parsed_profile,
            extracted_links=parent_resume.extracted_links,
            extracted_text=parent_resume.extracted_text or "",
            max_link_chars=self.settings.max_extracted_link_chars,
            allow_manual_https=True,
        )
        norm_records = [
            NormalizedSkillRecord(
                skill_id=s.skill_id,
                raw_name=s.raw_name,
                normalized_name=s.normalized_name,
                category=s.category,
                evidence=s.evidence,
                source=s.source,
                confidence=s.confidence,
                match_tier="exact_alias" if s.skill_id else "unknown",
            )
            for s in skills
        ]
        new_profile_text = build_profile_text(sanitized_profile, norm_records)

        if new_profile_text != target.profile_text or target.embedding is None:
            embed_outcome = await self._maybe_recompute_embedding(
                profile_text=new_profile_text,
                user_email=user_email,
                router=router,
            )
            target.embedding = embed_outcome.vector
            target.embedding_model = embed_outcome.model
            target.embedding_dim = embed_outcome.dim

        now = datetime.now(UTC)
        target.profile_json = sanitized_profile.model_dump(mode="json")
        target.profile_text = new_profile_text
        target.confirmed_by_user = True
        target.confirmed_at = now
        target.updated_at = now

        activated = await self.profile_repo.activate_confirmed_profile(
            user_id=user_id,
            profile_id=target.id,
        )
        activated_resume = await self.resume_repo.activate_resume(user_id, target.resume_id)
        if activated_resume is not None and activated_resume.status in ("parsed", "needs_review"):
            activated_resume.status = "confirmed"

        await self.profile_repo.add_audit_event(
            user_id=user_id,
            event="profile_confirm",
            meta_json={
                "profile_id": str(activated.id),
                "resume_id": str(activated.resume_id),
                "version_number": activated.version_number,
            },
        )
        await self.profile_repo.session.commit()
        await self.profile_repo.session.refresh(activated)
        return ProfileMutationPublic(
            profile=to_profile_public(
                activated,
                skills,
                extracted_text=parent_resume.extracted_text,
            ),
            warnings=list(sanitize_report.warnings),
        )

    async def delete_profile_version(
        self, *, user_id: UUID, profile_id: UUID
    ) -> ProfileDiscardResponse:
        """Hard-delete a non-active profile version while protecting the active profile."""
        await self.profile_repo.acquire_user_profile_lock(user_id)
        resolved = await self.profile_repo.get_by_id_for_user(profile_id, user_id)
        if resolved is None:
            raise NotFoundError("Profile version not found.", code="PROFILE_NOT_FOUND")

        target, _skills = resolved
        if target.is_active:
            raise ConflictError(
                "Your active profile cannot be deleted. Activate another version first.",
                code="PROFILE_CANNOT_DELETE_ACTIVE",
            )

        resume_id = target.resume_id
        version_number = target.version_number
        was_confirmed = target.confirmed_by_user
        await self.profile_repo.delete_profile_version(profile=target, user_id=user_id)
        await self.profile_repo.add_audit_event(
            user_id=user_id,
            event="profile_version_delete",
            meta_json={
                "profile_id": str(profile_id),
                "resume_id": str(resume_id),
                "version_number": version_number,
                "was_confirmed": was_confirmed,
            },
        )
        await self.profile_repo.session.commit()
        return ProfileDiscardResponse(deleted=True, profile_id=profile_id)
