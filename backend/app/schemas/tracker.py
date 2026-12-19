"""Pydantic schemas for HW-R3 Kanban tracker, reminders, analytics, and interview prep."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.tailoring import TailoringFactPublic

TrackerStage = Literal["saved", "applied", "interview", "offer", "rejected"]
ReminderIntervalDays = Literal[3, 7, 14]


class StageHistoryItemPublic(BaseModel):
    """Single stage transition event on an application card."""

    id: UUID
    from_stage: TrackerStage | None = None
    to_stage: TrackerStage
    at: datetime


class TrackerCardPublic(BaseModel):
    """Single job card displayed in the 5-column Kanban application tracker."""

    job_id: UUID
    title: str
    company: str
    location: str | None = None
    is_remote: bool = False
    opportunity_type: str = "job"
    apply_url: str | None = None
    source_kind: str = "unknown"
    source_label: str = "Job Board"
    deadline: date | None = None
    is_active: bool = True
    stage: TrackerStage
    no_reply_badge: bool = False
    days_since_applied: int | None = None
    applied_at: datetime | None = None
    stage_updated_at: datetime | None = None
    reminder_interval_days: ReminderIntervalDays | None = None
    last_reminded_at: datetime | None = None
    next_reminder_at: datetime | None = None
    has_cached_interview_prep: bool = False
    history: list[StageHistoryItemPublic] = Field(default_factory=list)


class TrackerColumnSummary(BaseModel):
    """Summary count for each fixed Kanban column."""

    stage: TrackerStage
    label: str
    count: int


class TrackerBoardResponse(BaseModel):
    """Full Kanban board payload grouped cleanly for rendering."""

    columns: list[TrackerColumnSummary]
    cards: list[TrackerCardPublic]
    no_reply_threshold_days: int = 14


class TrackerMoveRequest(BaseModel):
    """Move a job card to a new stage and/or update follow-up reminder cadence."""

    stage: TrackerStage | None = None
    reminder_interval_days: int | None = Field(default=None)
    update_reminder: bool = False


class SourceAnalyticsRow(BaseModel):
    """Per-source application volume and response rate metrics."""

    source_key: str
    source_label: str
    applied_count: int
    responses_count: int
    response_rate_pct: float
    small_sample: bool = False


class TrackerAnalyticsResponse(BaseModel):
    """Aggregated response-rate analytics across all job sources."""

    total_applied: int
    total_responses: int
    overall_response_rate_pct: float
    small_sample_threshold: int = 5
    small_sample_note: str
    sources: list[SourceAnalyticsRow]


class InterviewQuestionPublic(BaseModel):
    """Role-specific interview question linked strictly to confirmed profile facts."""

    question: str
    category: Literal["technical", "project_deep_dive", "problem_solving", "behavioral"]
    why_asked: str
    key_points: list[str] = Field(default_factory=list)
    fact_ids: list[str] = Field(default_factory=list)
    origin: Literal["llm", "question_bank"] = "question_bank"


class InterviewPrepLLMItem(BaseModel):
    """Single structured interview prep question returned by Groq ZDR."""

    question: str = Field(min_length=12, max_length=320)
    category: Literal["technical", "project_deep_dive", "problem_solving", "behavioral"]
    why_asked: str = Field(min_length=8, max_length=220)
    key_points: list[str] = Field(default_factory=list, max_length=4)
    fact_ids: list[str] = Field(min_length=1, max_length=6)


class InterviewPrepLLMOutput(BaseModel):
    """Structured Groq output containing 8-10 grounded interview questions."""

    questions: list[InterviewPrepLLMItem] = Field(min_length=8, max_length=10)


class InterviewPrepResponse(BaseModel):
    """Cached or freshly built fact-cited interview prep questions for a job."""

    id: UUID
    job_id: UUID
    profile_id: UUID
    job_title: str
    company: str
    model: str
    provider: str
    cached: bool
    used_fallback: bool
    fallback_reason: str | None = None
    required_skills: list[str] = Field(default_factory=list)
    questions: list[InterviewQuestionPublic]
    facts: list[TailoringFactPublic]
    created_at: datetime
    updated_at: datetime
