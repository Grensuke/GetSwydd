"""Pydantic schemas for HW-R4 role-based admin moderation and zero-PII audit logs."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

FlagReason = Literal["expired", "broken_link", "spam_or_scam", "wrong_location", "other"]
FlagStatus = Literal["open", "resolved", "dismissed"]
AdminResolutionAction = Literal["deactivate_job", "flag_bad_link", "dismiss_flag", "resolve_only"]


class JobFlagCreateRequest(BaseModel):
    """Candidate request to flag a shared job listing for moderator review."""

    model_config = ConfigDict(extra="forbid")

    reason: FlagReason
    details: str | None = Field(default=None, max_length=500)


class JobFlagPublic(BaseModel):
    """Sanitized confirmation returned to the reporting student (no PII)."""

    id: UUID
    job_id: UUID
    reason: FlagReason
    status: FlagStatus
    created_at: datetime


class AdminFlagItemPublic(BaseModel):
    """Admin moderation queue row — strictly shared job metadata and counts, zero student PII."""

    id: UUID
    job_id: UUID
    job_title: str
    company: str
    source_kind: str
    source_label: str
    apply_url: str | None = None
    job_is_active: bool
    reason: FlagReason
    details_sanitized: str | None = None
    status: FlagStatus
    resolution_action: str | None = None
    resolution_note: str | None = None
    reviewed_at: datetime | None = None
    created_at: datetime


class AdminFlagListResponse(BaseModel):
    """Paginated moderation flags list."""

    items: list[AdminFlagItemPublic]
    total: int


class AdminFlagResolveRequest(BaseModel):
    """Moderator action on a job flag."""

    model_config = ConfigDict(extra="forbid")

    action: AdminResolutionAction
    note: str | None = Field(default=None, max_length=400)


class AdminDirectJobFlagRequest(BaseModel):
    """Direct admin flag/deactivation action on any shared job listing."""

    model_config = ConfigDict(extra="forbid")

    reason: FlagReason = "other"
    deactivate: bool = True
    note: str | None = Field(default=None, max_length=400)


class AdminSourceCountPublic(BaseModel):
    """Aggregate job volume per ingestion source (zero user data)."""

    source_kind: str
    source_label: str
    active_count: int
    inactive_count: int


class AdminPipelineRunPublic(BaseModel):
    """Recent pipeline execution summary."""

    id: UUID
    kind: str
    status: str
    started_at: datetime
    finished_at: datetime | None = None


class AdminOverviewResponse(BaseModel):
    """Aggregate system counts and moderation totals for /admin (zero PII)."""

    total_shared_jobs: int
    active_shared_jobs: int
    inactive_shared_jobs: int
    open_flags_count: int
    resolved_flags_count: int
    total_candidates: int
    total_admins: int
    jobs_by_source: list[AdminSourceCountPublic]
    recent_pipeline_runs: list[AdminPipelineRunPublic]


class AdminAuditEventPublic(BaseModel):
    """Read-only zero-PII audit event returned to admins."""

    id: UUID
    user_id: UUID | None = None
    event: str
    meta_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class AdminAuditLogListResponse(BaseModel):
    """Paginated read-only audit log list."""

    items: list[AdminAuditEventPublic]
    total: int
