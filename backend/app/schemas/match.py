"""Pydantic v2 schemas for M7 matching LLM output and public API contracts."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.jobs.capture_reasons import CaptureRejectionAction
from app.jobs.models import JobOrigin

ApplyPriority = Literal["apply_soon", "good_fit", "ok"]
JobActionStatus = Literal["new", "saved", "dismissed", "applied"]
MatchRunTrigger = Literal["manual_refresh", "profile_confirm", "daily_cron", "cli", "eval"]
MatchRunStatus = Literal[
    "queued", "running", "success", "partial_success", "failed", "skipped_locked"
]


class MatchJudgement(BaseModel):
    """Strict structured output contract for M7 top-N LLM match re-ranking."""

    model_config = ConfigDict(extra="forbid")

    fit_score: int = Field(ge=0, le=100)
    matched_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(min_length=2, max_length=4)
    red_flags: list[str] = Field(default_factory=list, max_length=4)
    apply_priority: ApplyPriority


class MatchJobSummaryPublic(BaseModel):
    """Compact public job metadata embedded inside match and saved-job responses."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    title: str
    company: str
    location: str | None = None
    location_raw: str | None = None
    country: str | None = None
    is_remote: bool
    opportunity_type: Literal["internship", "job"]
    apply_url: str | None = None
    source_attribution: str | None = None
    origin: JobOrigin = "official_api"
    source_label: str | None = None
    visibility: Literal["shared", "private"] = "shared"
    posted_at: datetime | None = None
    deadline: date | None = None
    deadline_source: str
    stipend_min: int | None = None
    stipend_max: int | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    currency: str | None = None
    compensation_period: str
    is_estimated: bool
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    is_active: bool


class MatchItemPublic(BaseModel):
    """Ranked match row returned to the student dashboard and job detail views."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    job_id: UUID
    profile_id: UUID
    run_id: UUID | None = None
    skill_overlap_score: float
    semantic_score: float | None = None
    candidate_score: float
    llm_fit_score: float | None = None
    final_score: float
    llm_reranked: bool
    llm_unavailable_reason: str | None = None
    matched_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    red_flags: list[str] = Field(default_factory=list)
    priority: ApplyPriority
    user_status: JobActionStatus = "new"
    updated_at: datetime
    job: MatchJobSummaryPublic


class MatchListResponse(BaseModel):
    """Paginated match feed response including active run metadata."""

    model_config = ConfigDict(extra="forbid")

    items: list[MatchItemPublic]
    total: int
    limit: int
    offset: int
    scoring_mode: Literal["hybrid", "skill_only"]
    unembedded_isolated_count: int = 0
    llm_unavailable_reason: str | None = None
    latest_run: "MatchRunPublic | None" = None


class MatchRunPublic(BaseModel):
    """Asynchronous match refresh status payload polled by the UI."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    user_id: UUID
    profile_id: UUID | None = None
    trigger: MatchRunTrigger
    status: MatchRunStatus
    total_candidates: int
    passed_filter: int
    unembedded_isolated_count: int
    reranked_count: int
    llm_tokens_used: int
    llm_unavailable_reason: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    started_at: datetime
    finished_at: datetime | None = None


class MatchRefreshAcceptedResponse(BaseModel):
    """Immediate 202 Accepted response returned by POST /api/v1/matches/refresh."""

    model_config = ConfigDict(extra="forbid")

    run_id: UUID
    status: MatchRunStatus
    trigger: MatchRunTrigger


class JobStatusUpdateRequest(BaseModel):
    """Request body for PUT /api/v1/jobs/{job_id}/status."""

    model_config = ConfigDict(extra="forbid")

    status: JobActionStatus


class JobStatusUpdateResponse(BaseModel):
    """Updated job status payload."""

    model_config = ConfigDict(extra="forbid")

    job_id: UUID
    status: JobActionStatus
    updated_at: datetime


class SavedJobItemPublic(BaseModel):
    """Saved or Applied job row backed directly by user_job_status JOIN jobs."""

    model_config = ConfigDict(extra="forbid")

    job: MatchJobSummaryPublic
    user_status: JobActionStatus
    status_updated_at: datetime
    match_score: float | None = None
    match_priority: ApplyPriority | None = None
    matched_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    red_flags: list[str] = Field(default_factory=list)
    filter_rejection_reason: str | None = None
    filter_rejection_message: str | None = None
    filter_rejection_action: CaptureRejectionAction | None = None


class SavedJobsListResponse(BaseModel):
    """List response for GET /api/v1/jobs/saved."""

    model_config = ConfigDict(extra="forbid")

    items: list[SavedJobItemPublic]
    total: int


class MatchDetailPublic(BaseModel):
    """Single job + optional match breakdown for /jobs/[id]."""

    model_config = ConfigDict(extra="forbid")

    job: MatchJobSummaryPublic
    description_text: str
    eligibility_json: dict[str, object]
    user_status: JobActionStatus = "new"
    match: MatchItemPublic | None = None
