"""Strict Pydantic v2 schemas for M6 LLM job enrichment and verified persistence."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ExtractedJobSkill(BaseModel):
    """Skill extracted from a job posting with a verbatim source snippet."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    evidence: str = Field(min_length=1, max_length=200)


class JobDeadlineExtracted(BaseModel):
    """Structured deadline extraction candidate verified deterministically afterwards."""

    model_config = ConfigDict(extra="forbid")

    deadline_kind: Literal["explicit_date", "relative_to_posted", "none"]
    explicit_date_iso: str | None = None
    relative_days: int | None = None
    deadline_raw_text: str | None = None
    evidence: str | None = Field(default=None, max_length=200)
    confidence: float = Field(ge=0.0, le=1.0)


class JobEligibility(BaseModel):
    """Structured student eligibility criteria extracted from a posting."""

    model_config = ConfigDict(extra="forbid")

    min_grad_year: int | None = None
    max_grad_year: int | None = None
    allowed_degrees: list[str] | None = None
    allowed_branches: list[str] | None = None
    min_cgpa: float | None = None
    cgpa_scale: Literal["10", "4", "percent"] | None = None
    min_experience_years: int | None = None
    max_experience_years: int | None = None
    notes: str | None = None


class JobCompensationExtracted(BaseModel):
    """Structured compensation stated verbatim in posting text (never converted)."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["stipend", "salary", "none"]
    min_amount: int | None = None
    max_amount: int | None = None
    currency: str | None = None
    period: Literal["monthly", "annual", "hourly", "unknown"]
    evidence: str | None = Field(default=None, max_length=200)


class JobEnrichment(BaseModel):
    """Strict structured output contract for global M6 job posting enrichment."""

    model_config = ConfigDict(extra="forbid")

    opportunity_type: Literal["internship", "job"]
    opportunity_type_evidence: str | None = Field(default=None, max_length=200)
    is_remote_confirmed: bool
    remote_evidence: str | None = Field(default=None, max_length=200)
    deadline: JobDeadlineExtracted
    required_skills: list[ExtractedJobSkill] = Field(default_factory=list)
    preferred_skills: list[ExtractedJobSkill] = Field(default_factory=list)
    eligibility: JobEligibility
    compensation: JobCompensationExtracted
