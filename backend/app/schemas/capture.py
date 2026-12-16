"""Strict Pydantic v2 schemas for P2-M2 private student capture preview, confirm, and delete."""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.jobs.capture_reasons import CaptureRejectionAction
from app.jobs.models import CompensationPeriod, DeadlineSource, OpportunityType


class CaptureLLMExtraction(BaseModel):
    """Structured LLM extraction contract for student-pasted third-party job postings."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=200)
    company: str | None = Field(default=None, max_length=160)
    location_raw: str | None = Field(default=None, max_length=200)
    is_remote: bool = False
    opportunity_type: OpportunityType = "internship"
    deadline_kind: Literal["explicit_date", "none"] = "none"
    explicit_date_iso: str | None = None
    deadline_raw_text: str | None = Field(default=None, max_length=120)
    deadline_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    compensation_kind: Literal["stipend", "salary", "none"] = "none"
    min_amount: int | None = Field(default=None, ge=0)
    max_amount: int | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, max_length=8)
    compensation_period: CompensationPeriod = "unknown"
    required_skills: list[str] = Field(default_factory=list, max_length=20)
    preferred_skills: list[str] = Field(default_factory=list, max_length=15)
    min_grad_year: int | None = None
    max_grad_year: int | None = None
    min_experience_years: int | None = None
    notes: str | None = Field(default=None, max_length=200)


class CaptureDuplicateMatch(BaseModel):
    """Non-leaking reference to an existing shared or own-captured posting."""

    model_config = ConfigDict(extra="forbid")

    job_id: UUID
    title: str
    company: str
    visibility: Literal["shared", "private"]
    message: str


class CapturePreviewRequest(BaseModel):
    """Step 1 input: pasted posting text plus optional apply link."""

    model_config = ConfigDict(extra="forbid")

    pasted_text: str = Field(min_length=1, max_length=30_000)
    apply_url: str | None = Field(default=None, max_length=1_000)


class CapturePreviewResponse(BaseModel):
    """Editable extracted fields returned by preview without DB persistence."""

    model_config = ConfigDict(extra="forbid")

    title: str
    company: str
    location: str | None = None
    location_raw: str = ""
    is_remote: bool
    opportunity_type: OpportunityType
    apply_url: str | None = None
    source_label: str
    description_text: str
    deadline: date | None = None
    deadline_source: DeadlineSource
    stipend_min: int | None = None
    stipend_max: int | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    currency: str | None = None
    compensation_period: CompensationPeriod
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    min_grad_year: int | None = None
    max_grad_year: int | None = None
    min_experience_years: int | None = None
    used_llm: bool
    llm_fallback_reason: str | None = None
    duplicate_match: CaptureDuplicateMatch | None = None
    preview_remaining_today: int
    captures_remaining_today: int


class CaptureConfirmRequest(BaseModel):
    """Step 2 input: student-edited/confirmed opportunity persisted as private capture."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=2, max_length=300)
    company: str = Field(min_length=2, max_length=200)
    location: str | None = Field(default=None, max_length=120)
    is_remote: bool = False
    opportunity_type: OpportunityType = "internship"
    apply_url: str | None = Field(default=None, max_length=1_000)
    description_text: str = Field(min_length=20, max_length=15_000)
    deadline: date | None = None
    stipend_min: int | None = Field(default=None, ge=0)
    stipend_max: int | None = Field(default=None, ge=0)
    salary_min: int | None = Field(default=None, ge=0)
    salary_max: int | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, max_length=8)
    compensation_period: CompensationPeriod = "unknown"
    required_skills: list[str] = Field(default_factory=list, max_length=25)
    preferred_skills: list[str] = Field(default_factory=list, max_length=20)
    min_grad_year: int | None = Field(default=None, ge=2000, le=2040)
    max_grad_year: int | None = Field(default=None, ge=2000, le=2040)
    min_experience_years: int | None = Field(default=None, ge=0, le=20)
    auto_save: bool = True


class CaptureConfirmResponse(BaseModel):
    """Result returned after confirming a private captured listing."""

    model_config = ConfigDict(extra="forbid")

    job_id: UUID
    title: str
    company: str
    source_label: str
    visibility: Literal["private", "shared"] = "private"
    origin: Literal["user_capture", "official_api", "manual_csv"] = "user_capture"
    matched_immediately: bool
    filter_rejection_reason: str | None = None
    filter_rejection_message: str | None = None
    filter_rejection_action: CaptureRejectionAction | None = None
    saved_to_tracker: bool
    already_existed: bool = False
    duplicate_kind: Literal["shared", "private_own"] | None = None
    message: str
    captures_remaining_today: int


class CaptureDeleteResponse(BaseModel):
    """Result of deleting an owner's private captured listing."""

    model_config = ConfigDict(extra="forbid")

    deleted: bool
    job_id: UUID
    message: str
