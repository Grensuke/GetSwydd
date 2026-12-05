"""Non-contact profile_text builder and privacy-gated 1536-dim embedding generator."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.core.config import Settings
from app.core.errors import PrivacyGateError
from app.llm.base import LLMCallContext, LLMError
from app.llm.privacy import LLMPrivacyContext
from app.llm.router import LLMRouter
from app.resume.normalizer import NormalizedSkillRecord
from app.resume.sanitizer import scrub_narrative_text
from app.schemas.profile import ContactInfo, ResumeProfile

_POSTAL_OR_STREET_RE = re.compile(
    r"(?i)\b(?:(?:address|residence|h\.?\s*no\.?|flat\s*no\.?|door\s*no\.?)\s*[:=-]?\s*"
    r"[^.;\n]+|(?:pin|pincode|postal(?:\s*code)?)\s*[:=-]?\s*[1-9]\d{5})\b"
)


@dataclass(frozen=True)
class ProfileEmbeddingOutcome:
    """Result of optional profile embedding (gracefully nullable if gated or timed out)."""

    vector: list[float] | None
    model: str | None
    dim: int | None
    skipped_reason: str | None = None


def _strip_identity_and_contact(
    text: str,
    *,
    contact: ContactInfo,
    protected_tokens_lower: set[str],
) -> str:
    """Strip candidate identity, email, phone, contact address, and personal URLs cleanly."""
    cleaned = scrub_narrative_text(text, strip_contact_urls=True)
    if not cleaned:
        return ""

    # Remove explicit contact URLs (both with and without trailing slash) regardless of domain.
    for url in contact.links.values():
        trimmed = url.strip().rstrip("/")
        if trimmed:
            cleaned = re.sub(rf"{re.escape(trimmed)}/?", "[REDACTED_LINK]", cleaned, flags=re.I)

    # Remove exact candidate email and phone (and digits-only phone variant if long enough).
    if contact.email and contact.email.strip():
        cleaned = re.sub(re.escape(contact.email.strip()), "[REDACTED]", cleaned, flags=re.I)
    if contact.phone and contact.phone.strip():
        cleaned = re.sub(re.escape(contact.phone.strip()), "[REDACTED]", cleaned, flags=re.I)
        digits = re.sub(r"\D", "", contact.phone)
        if len(digits) >= 8:
            cleaned = re.sub(re.escape(digits[-10:]), "[REDACTED]", cleaned)

    # Remove full name and distinctive name tokens (>=3 chars) unless matching a real skill name.
    if contact.full_name and contact.full_name.strip():
        full = contact.full_name.strip()
        cleaned = re.sub(rf"\b{re.escape(full)}\b", "[CANDIDATE]", cleaned, flags=re.I)
        for token in re.findall(r"[A-Za-z]{3,}", full):
            if token.lower() not in protected_tokens_lower:
                cleaned = re.sub(rf"\b{re.escape(token)}\b", "[CANDIDATE]", cleaned, flags=re.I)

    # Remove candidate contact address without stripping legitimate employer/university cities.
    if contact.location and contact.location.strip():
        loc = contact.location.strip()
        if len(loc) >= 5 and ("," in loc or len(loc.split()) >= 2):
            cleaned = re.sub(re.escape(loc), "[REDACTED_ADDRESS]", cleaned, flags=re.I)
            for pin_tok in re.findall(r"\b[1-9]\d{5}\b", loc):
                cleaned = re.sub(rf"\b{re.escape(pin_tok)}\b", "[REDACTED_ADDRESS]", cleaned)
    cleaned = _POSTAL_OR_STREET_RE.sub("[REDACTED_ADDRESS]", cleaned)
    return re.sub(r"[ \t]+", " ", cleaned).strip()


def build_profile_text(
    profile: ResumeProfile,
    normalized_skills: Sequence[NormalizedSkillRecord],
) -> str:
    """Build compact non-contact matching text omitting identity, contact info & personal URLs."""
    skill_names: list[str] = []
    seen_skill_lower: set[str] = set()
    for sk in normalized_skills:
        name = sk.normalized_name or sk.raw_name
        key = name.strip().lower()
        if key and key not in seen_skill_lower:
            seen_skill_lower.add(key)
            skill_names.append(name.strip())

    def _clean(raw: str) -> str:
        return _strip_identity_and_contact(
            raw,
            contact=profile.contact,
            protected_tokens_lower=seen_skill_lower,
        )

    sections: list[str] = []
    if profile.inferred_seniority:
        sections.append(f"Seniority: {profile.inferred_seniority}")
    if profile.target_roles_suggested:
        roles = [_clean(r) for r in profile.target_roles_suggested if _clean(r)]
        if roles:
            sections.append(f"Target roles: {', '.join(roles)}")
    if profile.summary:
        clean_summary = _clean(profile.summary)
        if clean_summary:
            sections.append(f"Summary: {clean_summary}")

    if skill_names:
        sections.append(f"Skills: {', '.join(skill_names)}")

    if profile.education:
        edu_parts = [
            " - ".join(
                c
                for c in (_clean(p) for p in (edu.degree, edu.field_of_study, edu.institution) if p)
                if c
            )
            for edu in profile.education
        ]
        edu_clean = [p for p in edu_parts if p]
        if edu_clean:
            sections.append("Education: " + "; ".join(edu_clean))

    if profile.experience:
        exp_parts = []
        for exp in profile.experience:
            bullets = " ".join(_clean(b) for b in exp.summary[:2] if _clean(b))
            role = _clean(exp.role)
            company = _clean(exp.company)
            exp_parts.append(f"{role} at {company}: {bullets}".strip())
        sections.append("Experience: " + " | ".join(exp_parts))

    if profile.projects:
        proj_parts = []
        for proj in profile.projects:
            tech = f" ({', '.join(_clean(t) for t in proj.tech if _clean(t))})" if proj.tech else ""
            links = f" [{', '.join(proj.links)}]" if proj.links else ""
            proj_parts.append(f"{_clean(proj.name)}{tech}: {_clean(proj.description)}{links}")
        sections.append("Projects: " + " | ".join(proj_parts))

    if profile.certifications:
        certs = [_clean(c) for c in profile.certifications if _clean(c)]
        if certs:
            sections.append("Certifications: " + ", ".join(certs))
    if profile.achievements:
        achs = [_clean(a) for a in profile.achievements if _clean(a)]
        if achs:
            sections.append("Achievements: " + ", ".join(achs))

    return "\n".join(sections).strip() or "Candidate profile"


PROFILE_EMBEDDING_TASK_TYPE = "RETRIEVAL_QUERY"


async def generate_profile_embedding(
    profile_text: str,
    *,
    router: LLMRouter,
    privacy_ctx: LLMPrivacyContext,
    settings: Settings,
) -> ProfileEmbeddingOutcome:
    """Generate unit-normalized RETRIEVAL_QUERY embedding for asymmetric job retrieval."""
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
            task_type=PROFILE_EMBEDDING_TASK_TYPE,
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
