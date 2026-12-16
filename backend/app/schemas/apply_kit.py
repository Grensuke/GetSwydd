"""Strict Pydantic v2 schemas for P2-M4b Apply Kit answers, checklist, and approval logs."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.jobs.capture import validate_capture_apply_url

WorkAuthorization = Literal["india_authorized", "requires_sponsorship", "other_note"]
ApplicationStatus = Literal[
    "draft",
    "awaiting_approval",
    "approved",
    "submitted",
    "confirmed",
    "failed",
    "cancelled",
]
ApplicationProviderKind = Literal["guided_form", "automated_ats"]
ApprovalEventType = Literal[
    "manual_applied_confirmation",
    "manual_applied_undone",
    "extension_autofill_confirmed",
    "gmail_send_approved",
    "gmail_send_succeeded",
    "gmail_send_failed",
]


class CustomAnswerItem(BaseModel):
    """One reusable student-entered Q&A template (encrypted at rest, never sent to AI)."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=64)
    question_hash: str = Field(min_length=8, max_length=64)
    question_label: str = Field(min_length=1, max_length=200)
    answer_text: str = Field(min_length=1, max_length=2000)
    last_confirmed_at: datetime


class CustomAnswerInput(BaseModel):
    """Input payload item when saving reusable custom Q&A templates."""

    model_config = ConfigDict(extra="forbid")

    id: str | None = Field(default=None, max_length=64)
    question_label: str = Field(min_length=2, max_length=200)
    answer_text: str = Field(min_length=1, max_length=2000)


class ApplicationAnswersUpdateRequest(BaseModel):
    """PUT /api/v1/apply-answers payload with explicit DPDP consent gate."""

    model_config = ConfigDict(extra="forbid")

    consent_accepted: bool
    consent_version: str = Field(min_length=4, max_length=64)
    phone: str | None = Field(default=None, max_length=32)
    mailing_address: str | None = Field(default=None, max_length=500)
    city: str | None = Field(default=None, max_length=120)
    postal_code: str | None = Field(default=None, max_length=16)
    work_authorization: WorkAuthorization | None = None
    work_authorization_note: str | None = Field(default=None, max_length=200)
    notice_period_days: int | None = Field(default=None, ge=0, le=365)
    earliest_join_date: date | None = None
    willing_to_relocate: bool | None = None
    cgpa_scale_10: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("10"))
    linkedin_url: str | None = Field(default=None, max_length=300)
    github_url: str | None = Field(default=None, max_length=300)
    portfolio_url: str | None = Field(default=None, max_length=300)
    custom_answers: list[CustomAnswerInput] = Field(default_factory=list, max_length=30)

    @field_validator("linkedin_url", "github_url", "portfolio_url")
    @classmethod
    def _validate_urls(cls, value: str | None) -> str | None:
        return validate_capture_apply_url(value)


class ApplicationAnswersPublic(BaseModel):
    """GET /api/v1/apply-answers response (decrypted user-owned details + rotation cues)."""

    configured: bool
    phone: str | None = None
    mailing_address: str | None = None
    city: str | None = None
    postal_code: str | None = None
    work_authorization: WorkAuthorization | None = None
    work_authorization_note: str | None = None
    notice_period_days: int | None = None
    earliest_join_date: date | None = None
    willing_to_relocate: bool | None = None
    cgpa_scale_10: Decimal | None = None
    linkedin_url: str | None = None
    github_url: str | None = None
    portfolio_url: str | None = None
    custom_answers: list[CustomAnswerItem] = Field(default_factory=list)
    consent_version: str | None = None
    required_consent_version: str
    consent_at: datetime | None = None
    last_confirmed_at: datetime | None = None
    undecipherable_fields: list[str] = Field(default_factory=list)


class ApplyChecklistItem(BaseModel):
    """Deterministic copyable field mapped from confirmed profile + application_answers."""

    key: str
    label: str
    category: Literal["profile", "contact_and_logistics", "links", "custom_qa"]
    value: str | None = None
    is_sensitive: bool = False
    is_missing: bool = False
    fix_path: str | None = None


class ApprovalLogPublic(BaseModel):
    """Immutable human approval / undo event entry for audit transparency."""

    id: UUID
    application_id: UUID
    event_type: ApprovalEventType
    profile_id: UUID | None = None
    resume_id: UUID | None = None
    target_apply_url: str | None = None
    payload_hmac_sha256: str
    explicit_consent_version: str
    note: str | None = None
    approved_at: datetime


class ApplicationRecordPublic(BaseModel):
    """Persisted Apply Kit state summary."""

    id: UUID
    job_id: UUID
    profile_id: UUID | None = None
    resume_id: UUID | None = None
    status: ApplicationStatus
    provider_kind: ApplicationProviderKind
    target_apply_url: str | None = None
    answers_snapshot_json: dict[str, object] = Field(default_factory=dict)
    approved_at: datetime | None = None
    submitted_at: datetime | None = None
    cancelled_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ApplyKitUpdateRequest(BaseModel):
    """PUT /api/v1/jobs/{job_id}/apply-kit state/notes update (zero LLM)."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["draft", "awaiting_approval", "cancelled"] = "draft"
    checked_keys: list[str] = Field(default_factory=list, max_length=64)
    cover_note: str | None = Field(default=None, max_length=4000)


class MarkAppliedRequest(BaseModel):
    """POST /api/v1/jobs/{job_id}/apply-kit/mark-applied HITL confirmation payload."""

    model_config = ConfigDict(extra="forbid")

    confirmed_review: bool
    explicit_consent_version: str = Field(min_length=4, max_length=64)
    checked_keys: list[str] = Field(default_factory=list, max_length=64)
    cover_note: str | None = Field(default=None, max_length=4000)
    note: str | None = Field(default=None, max_length=300)


class UndoAppliedRequest(BaseModel):
    """POST /api/v1/jobs/{job_id}/apply-kit/undo-applied payload appending an undo event."""

    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=300)


class ApplyKitResponse(BaseModel):
    """Complete deterministic Apply Kit view for /jobs/[id]."""

    job_id: UUID
    job_title: str
    company: str
    apply_url: str | None = None
    source_attribution: str | None = None
    source_label: str | None = None
    deadline: date | None = None
    has_confirmed_profile: bool
    answers_configured: bool
    required_consent_version: str
    undecipherable_fields: list[str] = Field(default_factory=list)
    checklist: list[ApplyChecklistItem]
    application: ApplicationRecordPublic | None = None
    approval_logs: list[ApprovalLogPublic] = Field(default_factory=list)


class ApplicationsListItem(BaseModel):
    """Summary entry in GET /api/v1/applications."""

    application: ApplicationRecordPublic
    job_title: str
    company: str
    latest_event_type: ApprovalEventType | None = None
    latest_approved_at: datetime | None = None


class ApplicationsListResponse(BaseModel):
    """List response for GET /api/v1/applications."""

    total: int
    items: list[ApplicationsListItem]
