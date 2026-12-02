"""Non-contact profile_text builder and privacy-gated 1536-dim embedding generator."""

from collections.abc import Sequence
from dataclasses import dataclass

from app.core.config import Settings
from app.core.errors import PrivacyGateError
from app.llm.base import LLMCallContext, LLMError
from app.llm.privacy import LLMPrivacyContext
from app.llm.router import LLMRouter
from app.resume.normalizer import NormalizedSkillRecord
from app.schemas.profile import ResumeProfile


@dataclass(frozen=True)
class ProfileEmbeddingOutcome:
    """Result of optional profile embedding (gracefully nullable if gated or timed out)."""

    vector: list[float] | None
    model: str | None
    dim: int | None
    skipped_reason: str | None = None


def build_profile_text(
    profile: ResumeProfile,
    normalized_skills: Sequence[NormalizedSkillRecord],
) -> str:
    """Build compact non-contact matching text omitting contact info and contact URLs."""
    sections: list[str] = []
    if profile.inferred_seniority:
        sections.append(f"Seniority: {profile.inferred_seniority}")
    if profile.target_roles_suggested:
        sections.append(f"Target roles: {', '.join(profile.target_roles_suggested)}")
    if profile.summary:
        sections.append(f"Summary: {profile.summary}")

    skill_names: list[str] = []
    seen_skill_lower: set[str] = set()
    for sk in normalized_skills:
        name = sk.normalized_name or sk.raw_name
        key = name.strip().lower()
        if key and key not in seen_skill_lower:
            seen_skill_lower.add(key)
            skill_names.append(name.strip())
    if skill_names:
        sections.append(f"Skills: {', '.join(skill_names)}")

    if profile.education:
        edu_parts = [
            " - ".join(
                p for p in (edu.degree, edu.field_of_study, edu.institution) if p
            )
            for edu in profile.education
        ]
        sections.append("Education: " + "; ".join(p for p in edu_parts if p))

    if profile.experience:
        exp_parts = []
        for exp in profile.experience:
            bullets = " ".join(exp.summary[:2])
            exp_parts.append(f"{exp.role} at {exp.company}: {bullets}".strip())
        sections.append("Experience: " + " | ".join(exp_parts))

    if profile.projects:
        proj_parts = []
        for proj in profile.projects:
            tech = f" ({', '.join(proj.tech)})" if proj.tech else ""
            links = f" [{', '.join(proj.links)}]" if proj.links else ""
            proj_parts.append(f"{proj.name}{tech}: {proj.description}{links}")
        sections.append("Projects: " + " | ".join(proj_parts))

    if profile.certifications:
        sections.append("Certifications: " + ", ".join(profile.certifications))
    if profile.achievements:
        sections.append("Achievements: " + ", ".join(profile.achievements))

    return "\n".join(sections).strip() or "Candidate profile"


async def generate_profile_embedding(
    profile_text: str,
    *,
    router: LLMRouter,
    privacy_ctx: LLMPrivacyContext,
    settings: Settings,
) -> ProfileEmbeddingOutcome:
    """Generate unit-normalized RETRIEVAL_DOCUMENT embedding; degrade cleanly on gate/timeout."""
    ctx = LLMCallContext(
        purpose="profile_embed",
        prompt_version="embedding_v1",
        privacy_ctx=privacy_ctx,
        timeout_seconds=settings.embedding_timeout_seconds,
        max_output_tokens=0,
        estimated_reasoning_tokens=0,
    )
    try:
        res = await router.embed(
            texts=[profile_text],
            ctx=ctx,
            task_type="RETRIEVAL_DOCUMENT",
        )
    except PrivacyGateError:
        return ProfileEmbeddingOutcome(
            vector=None,
            model=None,
            dim=None,
            skipped_reason="gemini_free_tier_privacy_gate",
        )
    except (LLMError, TimeoutError) as exc:
        return ProfileEmbeddingOutcome(
            vector=None,
            model=None,
            dim=None,
            skipped_reason=f"embedding_unavailable:{type(exc).__name__}",
        )

    if not res.vectors:
        return ProfileEmbeddingOutcome(vector=None, model=None, dim=None, skipped_reason="empty")
    return ProfileEmbeddingOutcome(
        vector=res.vectors[0],
        model=res.model,
        dim=res.dimension,
    )
