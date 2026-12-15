"""Strict Pydantic v2 schemas for P2-M5 Chrome extension Apply Kit & semantic matching."""

from __future__ import annotations

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.apply_kit import ApprovalLogPublic, CustomAnswerItem, WorkAuthorization

SupportedSiteFamily = Literal["greenhouse", "lever", "unstop", "local_fixture"]
ExtensionFieldInputType = Literal[
    "text",
    "email",
    "tel",
    "url",
    "number",
    "date",
    "textarea",
    "select",
    "radio",
    "checkbox",
    "file",
    "unknown",
]


class ExtensionApplyResolveResponse(BaseModel):
    """GET /api/v1/extension/apply-kit/resolve non-PII readiness response."""

    model_config = ConfigDict(extra="forbid")

    supported: bool
    site_family: SupportedSiteFamily | None = None
    blocked_reason: str | None = None
    job_matched: bool = False
    job_id: UUID | None = None
    job_title: str | None = None
    company: str | None = None
    apply_url: str | None = None
    application_status: str | None = None
    has_confirmed_profile: bool = False
    answers_configured: bool = False
    has_phone: bool = False
    has_mailing_address: bool = False
    custom_qa_count: int = 0
    undecipherable_fields: list[str] = Field(default_factory=list)
    required_consent_version: str


class ExtensionApplyPayloadRequest(BaseModel):
    """POST /api/v1/extension/apply-kit/payload request gated by supported host policy."""

    model_config = ConfigDict(extra="forbid")

    target_url: str = Field(min_length=8, max_length=1000)
    frame_origins: list[str] = Field(default_factory=list, max_length=12)
    include_sensitive_contact: bool = False


class ExtensionApplyPayloadResponse(BaseModel):
    """Scoped Apply Kit answers delivered to volatile extension RAM (Cache-Control: no-store)."""

    model_config = ConfigDict(extra="forbid")

    site_family: SupportedSiteFamily
    normalized_host: str
    full_name: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    email: str | None = None
    education_summary: str | None = None
    skills_summary: str | None = None
    city: str | None = None
    postal_code: str | None = None
    work_authorization: WorkAuthorization | None = None
    work_authorization_note: str | None = None
    notice_period_days: int | None = None
    earliest_join_date: date | None = None
    willing_to_relocate: bool | None = None
    cgpa_scale_10: str | None = None
    linkedin_url: str | None = None
    github_url: str | None = None
    portfolio_url: str | None = None
    phone: str | None = None
    mailing_address: str | None = None
    custom_answers: list[CustomAnswerItem] = Field(default_factory=list)
    sensitive_included: bool = False
    required_consent_version: str
    undecipherable_fields: list[str] = Field(default_factory=list)


class SemanticFieldCandidate(BaseModel):
    """One unmatched/low-confidence DOM field sent to semantic matcher (zero user PII)."""

    model_config = ConfigDict(extra="forbid")

    field_id: str = Field(min_length=1, max_length=128)
    label: str = Field(default="", max_length=250)
    surrounding_question_text: str = Field(default="", max_length=400)
    placeholder: str = Field(default="", max_length=160)
    input_type: ExtensionFieldInputType = "text"
    tag_name: Literal["input", "textarea", "select", "unknown"] = "input"
    options: list[str] = Field(default_factory=list, max_length=25)
    required: bool = False


class SemanticFieldMatchRequest(BaseModel):
    """POST /api/v1/extension/apply-kit/semantic-match zero-PII classification payload."""

    model_config = ConfigDict(extra="forbid")

    target_url: str = Field(min_length=8, max_length=1000)
    frame_origins: list[str] = Field(default_factory=list, max_length=12)
    fields: list[SemanticFieldCandidate] = Field(min_length=1, max_length=25)


class SemanticFieldMatchSuggestion(BaseModel):
    """Structured semantic field mapping suggestion enforcing mandatory review."""

    model_config = ConfigDict(extra="forbid")

    field_id: str
    suggested_key: str | None = None
    status: Literal["matched", "unmatched", "manual_only"]
    match_source: Literal["ai_semantic", "local_bge", "policy_guard", "none"]
    confidence: float = Field(ge=0.0, le=1.0)
    explanation: str
    requires_review: bool = True
    is_sensitive: bool = False
    is_high_risk: bool = False


class SemanticFieldMatchResponse(BaseModel):
    """Structured suggestions from Layer 3 semantic field matching."""

    model_config = ConfigDict(extra="forbid")

    site_family: SupportedSiteFamily
    provider_used: str
    cached: bool = False
    degraded_reason: str | None = None
    suggestions: list[SemanticFieldMatchSuggestion]


class ExtensionConfirmSubmittedRequest(BaseModel):
    """POST /api/v1/extension/apply-kit/confirm-submitted HITL confirmation payload."""

    model_config = ConfigDict(extra="forbid")

    job_id: UUID
    target_url: str = Field(min_length=8, max_length=1000)
    frame_origins: list[str] = Field(default_factory=list, max_length=12)
    confirmed_review: bool
    explicit_consent_version: str = Field(min_length=4, max_length=64)
    checked_keys: list[str] = Field(default_factory=list, max_length=64)
    ai_approved_keys: list[str] = Field(default_factory=list, max_length=64)
    note: str | None = Field(default=None, max_length=300)


class ExtensionConfirmSubmittedResponse(BaseModel):
    """Confirmation summary after logging extension_autofill_confirmed in PostgreSQL."""

    model_config = ConfigDict(extra="forbid")

    job_id: UUID
    application_id: UUID
    status: str
    user_job_status: str = "applied"
    approval_log: ApprovalLogPublic
