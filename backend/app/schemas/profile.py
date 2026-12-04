"""Pydantic v2 structured-output contracts for ResumeProfile and profile REST schemas."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

SkillCategory = Literal[
    "language",
    "framework",
    "database",
    "tool",
    "cloud",
    "concept",
    "soft_skill",
    "other",
]
SkillSource = Literal["explicit", "inferred"]
InferredSeniority = Literal["student", "fresher", "junior", "mid", "senior"]


class ContactLinkEntry(BaseModel):
    """Labeled URL entry compatible with strict JSON Schema objects (no arbitrary dict)."""

    model_config = ConfigDict(extra="forbid")

    label: str
    url: str


class ContactInfo(BaseModel):
    """Contact metadata extracted strictly during initial resume parsing."""

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    links: dict[str, str] = Field(default_factory=dict)


class LLMContactInfo(BaseModel):
    """Strict-schema contact DTO converted to ContactInfo after extraction."""

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    links: list[ContactLinkEntry] = Field(default_factory=list)


class Education(BaseModel):
    """Education entry parsed from resume."""

    model_config = ConfigDict(extra="forbid")

    institution: str
    degree: str | None = None
    field_of_study: str | None = None
    start_year: int | None = None
    end_year: int | None = None
    grade: str | None = None


class Experience(BaseModel):
    """Work or internship experience entry parsed from resume."""

    model_config = ConfigDict(extra="forbid")

    company: str
    role: str
    start: str | None = None
    end: str | None = None
    summary: list[str] = Field(default_factory=list)
    skills_used: list[str] = Field(default_factory=list)


class Project(BaseModel):
    """Academic, personal, or open-source project parsed from resume."""

    model_config = ConfigDict(extra="forbid")

    name: str
    description: str
    tech: list[str] = Field(default_factory=list)
    links: list[str] = Field(default_factory=list)


class ExtractedSkill(BaseModel):
    """Skill entry backed by an exact <=200-char evidence snippet from resume text."""

    model_config = ConfigDict(extra="forbid")

    name: str
    category: SkillCategory
    evidence: str = Field(max_length=200)
    source: SkillSource
    confidence: float = Field(ge=0.0, le=1.0)


class ResumeProfile(BaseModel):
    """Validated structured resume output (zero DPDP-forbidden personal attributes)."""

    model_config = ConfigDict(extra="forbid")

    contact: ContactInfo
    summary: str | None = None
    education: list[Education] = Field(default_factory=list)
    experience: list[Experience] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    skills: list[ExtractedSkill] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)
    languages_spoken: list[str] = Field(default_factory=list)
    inferred_seniority: InferredSeniority | None = None
    target_roles_suggested: list[str] = Field(default_factory=list)


class LLMResumeProfile(BaseModel):
    """Groq/Gemini strict-schema extraction DTO converted to canonical ResumeProfile."""

    model_config = ConfigDict(extra="forbid")

    contact: LLMContactInfo
    summary: str | None = None
    education: list[Education] = Field(default_factory=list)
    experience: list[Experience] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    skills: list[ExtractedSkill] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)
    languages_spoken: list[str] = Field(default_factory=list)
    inferred_seniority: InferredSeniority | None = None
    target_roles_suggested: list[str] = Field(default_factory=list)

    def to_resume_profile(self) -> ResumeProfile:
        """Convert strict list-based contact links to canonical ResumeProfile dict."""
        link_map: dict[str, str] = {}
        for entry in self.contact.links:
            key = entry.label.strip().lower() or "website"
            if entry.url.strip() and key not in link_map:
                link_map[key] = entry.url.strip()
        return ResumeProfile(
            contact=ContactInfo(
                full_name=self.contact.full_name,
                email=self.contact.email,
                phone=self.contact.phone,
                location=self.contact.location,
                links=link_map,
            ),
            summary=self.summary,
            education=self.education,
            experience=self.experience,
            projects=self.projects,
            skills=self.skills,
            certifications=self.certifications,
            achievements=self.achievements,
            languages_spoken=self.languages_spoken,
            inferred_seniority=self.inferred_seniority,
            target_roles_suggested=self.target_roles_suggested,
        )


class NormalizedSkillDecision(BaseModel):
    """LLM fallback normalization response picking from canonical names or 'unknown'."""

    model_config = ConfigDict(extra="forbid")

    raw_name: str
    canonical_name: str  # Exact taxonomy canonical_name or "unknown"


class NormalizedSkillBatch(BaseModel):
    """Batch response for LLM skill taxonomy disambiguation."""

    model_config = ConfigDict(extra="forbid")

    items: list[NormalizedSkillDecision] = Field(default_factory=list)


class ProfileSkillPublic(BaseModel):
    """Normalized skill returned by profile read endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    skill_id: UUID | None
    raw_name: str
    normalized_name: str | None
    category: SkillCategory
    evidence: str
    evidence_start: int | None = None
    evidence_end: int | None = None
    evidence_found: bool = False
    source: SkillSource
    confidence: float
    user_confirmed: bool


class ProfileSkillUpdateInput(BaseModel):
    """User-editable skill payload submitted on PUT /api/v1/profile."""

    model_config = ConfigDict(extra="forbid")

    id: UUID | None = None
    name: str = Field(min_length=1, max_length=128)
    category: SkillCategory = "other"
    evidence: str | None = Field(default=None, max_length=200)
    source: SkillSource = "explicit"
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    user_confirmed: bool = True


class ProfileUpdateContactInfo(BaseModel):
    """Bounded contact payload submitted on PUT /api/v1/profile."""

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, max_length=160)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=40)
    location: str | None = Field(default=None, max_length=160)
    links: dict[Annotated[str, Field(max_length=40)], Annotated[str, Field(max_length=300)]] = (
        Field(default_factory=dict, max_length=20)
    )


class ProfileUpdateEducation(BaseModel):
    """Bounded education entry submitted on PUT /api/v1/profile."""

    model_config = ConfigDict(extra="forbid")

    institution: str = Field(max_length=200)
    degree: str | None = Field(default=None, max_length=120)
    field_of_study: str | None = Field(default=None, max_length=120)
    start_year: int | None = Field(default=None, ge=1950, le=2050)
    end_year: int | None = Field(default=None, ge=1950, le=2050)
    grade: str | None = Field(default=None, max_length=40)


class ProfileUpdateExperience(BaseModel):
    """Bounded experience entry submitted on PUT /api/v1/profile."""

    model_config = ConfigDict(extra="forbid")

    company: str = Field(max_length=200)
    role: str = Field(max_length=200)
    start: str | None = Field(default=None, max_length=32)
    end: str | None = Field(default=None, max_length=32)
    summary: list[Annotated[str, Field(max_length=500)]] = Field(
        default_factory=list, max_length=15
    )
    skills_used: list[Annotated[str, Field(max_length=128)]] = Field(
        default_factory=list, max_length=30
    )


class ProfileUpdateProject(BaseModel):
    """Bounded project entry submitted on PUT /api/v1/profile."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(max_length=200)
    description: str = Field(max_length=2000)
    tech: list[Annotated[str, Field(max_length=128)]] = Field(default_factory=list, max_length=30)
    links: list[Annotated[str, Field(max_length=300)]] = Field(default_factory=list, max_length=10)


class ProfileUpdateRequest(BaseModel):
    """Editable structured profile payload submitted during student review."""

    model_config = ConfigDict(extra="forbid")

    profile_id: UUID | None = None
    expected_updated_at: datetime
    contact: ProfileUpdateContactInfo
    summary: str | None = Field(default=None, max_length=4000)
    education: list[ProfileUpdateEducation] = Field(default_factory=list, max_length=10)
    experience: list[ProfileUpdateExperience] = Field(default_factory=list, max_length=20)
    projects: list[ProfileUpdateProject] = Field(default_factory=list, max_length=20)
    skills: list[ProfileSkillUpdateInput] = Field(default_factory=list, max_length=80)
    certifications: list[Annotated[str, Field(max_length=200)]] = Field(
        default_factory=list, max_length=30
    )
    achievements: list[Annotated[str, Field(max_length=300)]] = Field(
        default_factory=list, max_length=30
    )
    languages_spoken: list[Annotated[str, Field(max_length=64)]] = Field(
        default_factory=list, max_length=20
    )
    inferred_seniority: InferredSeniority | None = None
    target_roles_suggested: list[Annotated[str, Field(max_length=128)]] = Field(
        default_factory=list, max_length=20
    )


class ProfileConfirmRequest(BaseModel):
    """Confirmation request activating a target profile and optionally accepting specific skills."""

    model_config = ConfigDict(extra="forbid")

    profile_id: UUID | None = None
    accepted_skill_ids: list[UUID] | None = None


class ProfilePublic(BaseModel):
    """Structured candidate profile read response."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    resume_id: UUID
    version_number: int
    confirmed_by_user: bool
    confirmed_at: datetime | None
    is_active: bool
    embedding_model: str | None
    embedding_dim: int | None
    has_embedding: bool = False
    profile: ResumeProfile
    skills: list[ProfileSkillPublic] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class ProfileMutationPublic(BaseModel):
    """Profile mutation response pairing updated ProfilePublic with non-fatal sanitizer warnings."""

    profile: ProfilePublic
    warnings: list[str] = Field(default_factory=list)


class ProfileDiscardResponse(BaseModel):
    """Response confirming hard deletion of an unconfirmed draft profile."""

    deleted: bool = True
    profile_id: UUID


class ProfileVersionItem(BaseModel):
    """Version history summary returned by GET /api/v1/profile/versions."""

    id: UUID
    resume_id: UUID
    resume_filename: str
    resume_version_number: int
    version_number: int
    confirmed_by_user: bool
    confirmed_at: datetime | None
    is_active: bool
    skill_count: int
    has_embedding: bool
    created_at: datetime
    updated_at: datetime


class ProfileWorkspaceStatePublic(BaseModel):
    """Distinct active confirmed profile and latest unconfirmed draft profile for M4."""

    active: ProfilePublic | None = None
    draft: ProfilePublic | None = None


class SkillTaxonomyItem(BaseModel):
    """Canonical skill entry exposed by GET /api/v1/skills/taxonomy."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    canonical_name: str
    category: SkillCategory
    aliases: list[str]
