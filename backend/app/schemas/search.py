"""Pydantic schemas for natural-language job search, editable filter chips, and saved searches."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.jobs.models import JobOrigin
from app.schemas.match import ApplyPriority, JobActionStatus


class SearchFilters(BaseModel):
    """Structured search filters parsed from NL queries and edited interactively via chips."""

    model_config = ConfigDict(extra="forbid")

    skills: list[str] = Field(default_factory=list, max_length=15)
    locations: list[str] = Field(default_factory=list, max_length=15)
    opportunity_type: Literal["internship", "job"] | None = None
    min_stipend_inr: int | None = Field(default=None, ge=0, le=5_000_000)
    remote_only: bool | None = None
    keywords: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("skills", "locations", "keywords", mode="before")
    @classmethod
    def _clean_string_list(cls, value: object) -> list[str]:
        if value is None:
            return []
        if not isinstance(value, list):
            return []
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in value:
            s = str(raw).strip()[:60]
            if not s:
                continue
            low = s.lower()
            if low in seen:
                continue
            seen.add(low)
            cleaned.append(s)
        return cleaned


class SearchFieldConfidence(BaseModel):
    """Per-field parser confidence scores in [0.0, 1.0]."""

    model_config = ConfigDict(extra="forbid")

    skills: float = Field(default=0.0, ge=0.0, le=1.0)
    locations: float = Field(default=0.0, ge=0.0, le=1.0)
    opportunity_type: float = Field(default=0.0, ge=0.0, le=1.0)
    min_stipend_inr: float = Field(default=0.0, ge=0.0, le=1.0)
    remote_only: float = Field(default=0.0, ge=0.0, le=1.0)


class SearchParseLLMOutput(BaseModel):
    """Strict schema validated for anonymous NL query fallback LLM responses."""

    model_config = ConfigDict(extra="forbid")

    skills: list[str] = Field(default_factory=list, max_length=10)
    locations: list[str] = Field(default_factory=list, max_length=10)
    opportunity_type: Literal["internship", "job"] | None = None
    min_stipend_inr: int | None = Field(default=None, ge=0, le=5_000_000)
    remote_only: bool | None = None
    keywords: list[str] = Field(default_factory=list, max_length=8)


class SearchParseRequest(BaseModel):
    """POST /api/v1/search/parse request body."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., min_length=1, max_length=400)


class ParsedQuery(BaseModel):
    """Parsed natural-language query returned as editable filter chips with confidence."""

    model_config = ConfigDict(extra="forbid")

    raw_query: str
    masked_query: str
    normalized_query: str
    filters: SearchFilters
    confidence: SearchFieldConfidence
    unresolved_spans: list[str] = Field(default_factory=list)
    used_llm: bool = False
    cached: bool = False
    llm_fallback_failed: bool = False
    note: str | None = None
    tokens_used: int = 0


class SearchExecuteRequest(BaseModel):
    """POST /api/v1/search request body accepting edited filter chips."""

    model_config = ConfigDict(extra="forbid")

    query_text: str | None = Field(default=None, max_length=400)
    filters: SearchFilters = Field(default_factory=SearchFilters)
    limit: int = Field(default=20, ge=1, le=50)
    offset: int = Field(default=0, ge=0, le=500)


class SearchResultItem(BaseModel):
    """Single ranked job search result with personalized resume fit score and reasons."""

    job_id: UUID
    title: str
    company: str
    location: str | None
    location_raw: str
    is_remote: bool
    opportunity_type: Literal["internship", "job"]
    stipend_min: int | None
    stipend_max: int | None
    salary_min: int | None
    salary_max: int | None
    currency: str | None
    compensation_period: str
    apply_url: str | None
    source_attribution: str | None
    origin: JobOrigin
    source_label: str | None
    visibility: Literal["shared", "private"] = "shared"
    deadline: date | None
    deadline_source: str
    posted_at: datetime | None
    match_score: float | None
    skill_overlap_score: float
    semantic_score: float | None
    query_relevance: float
    priority: ApplyPriority
    reasons: list[str]
    matched_skills: list[str]
    missing_skills: list[str]
    red_flags: list[str]
    user_status: JobActionStatus | None = None


class SearchExecuteResponse(BaseModel):
    """Ranked search results plus preference-override disclosure and query timing."""

    items: list[SearchResultItem]
    total: int
    active_job_pool_size: int
    has_confirmed_profile: bool
    overrides_preferences: bool = True
    override_note: str
    latency_ms: int
    filters: SearchFilters


class SavedSearchCreateRequest(BaseModel):
    """POST /api/v1/saved-searches request body."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=120)
    query_text: str = Field(..., min_length=1, max_length=400)
    filters: SearchFilters


class SavedSearchUpdateRequest(BaseModel):
    """PATCH /api/v1/saved-searches/{search_id} request body."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    query_text: str | None = Field(default=None, min_length=1, max_length=400)
    filters: SearchFilters | None = None
    is_active: bool | None = None


class SavedSearchPublic(BaseModel):
    """Saved search serialized for owner listing and management."""

    id: UUID
    name: str
    query_text: str
    filters: SearchFilters
    is_active: bool
    last_run_at: datetime | None
    created_at: datetime
    updated_at: datetime


class SavedSearchListResponse(BaseModel):
    """List of saved searches owned by the authenticated user."""

    items: list[SavedSearchPublic]
    max_saved_searches: int
