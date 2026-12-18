"""Pydantic v2 schemas for HW-R2 grounded resume & cover letter tailoring."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

ResumeSectionName = Literal[
    "Skills",
    "Summary",
    "Experience",
    "Projects",
    "Education",
    "Certifications",
    "Achievements",
]


class TailoringLLMLine(BaseModel):
    """Single generated resume bullet or cover-letter sentence with required fact citations."""

    model_config = ConfigDict(extra="forbid")

    section: str = Field(max_length=40)
    text: str = Field(max_length=450)
    fact_ids: list[str] = Field(min_length=1, max_length=12)


class TailoringLLMOutput(BaseModel):
    """Strict-JSON-Schema LLM response contract (no contact/company fields generated)."""

    model_config = ConfigDict(extra="forbid")

    resume_lines: list[TailoringLLMLine] = Field(default_factory=list, max_length=24)
    cover_letter_body_lines: list[TailoringLLMLine] = Field(default_factory=list, max_length=8)


class TailoringFactPublic(BaseModel):
    """Atomic confirmed fact exposed to the UI evidence chip drawer."""

    fact_id: str
    category: str
    title: str
    text: str
    evidence: str


class VerifiedTailoredLinePublic(BaseModel):
    """Verified output line guaranteed to link to user-confirmed facts."""

    section: str
    text: str
    fact_ids: list[str]
    repaired_from_retry: bool = False
    fallback_verbatim: bool = False


class BlockedTailoredLinePublic(BaseModel):
    """Ungrounded/hallucinated LLM proposal rejected by verify_line with exact reason codes."""

    section: str
    original_text: str
    fact_ids: list[str]
    reason_codes: list[str]
    reason_messages: list[str]
    resolution: Literal["replaced_with_verbatim_fact", "dropped"]


class TailorJobRequest(BaseModel):
    """Optional POST /api/v1/jobs/{job_id}/tailor body allowing cache bypass refresh."""

    force_refresh: bool = False


class TailoredDocumentPublic(BaseModel):
    """Full verified tailoring result rendered in /jobs/[id] and exported in /me/export."""

    id: UUID
    job_id: UUID
    profile_id: UUID
    profile_hash: str
    job_hash: str
    prompt_version: str
    model: str
    provider: str
    cached: bool
    used_fallback: bool
    fallback_reason: str | None = None
    ats_before: float
    ats_after: float
    ats_gain: float
    ats_disclaimer: str
    matched_keywords_before: list[str]
    missing_keywords_before: list[str]
    matched_keywords_after: list[str]
    missing_keywords_after: list[str]
    missing_required_after: list[str]
    missing_preferred_after: list[str]
    resume_lines: list[VerifiedTailoredLinePublic]
    cover_letter_greeting: str
    cover_letter_body_lines: list[VerifiedTailoredLinePublic]
    cover_letter_closing: str
    cover_letter_full_text: str
    resume_markdown: str
    resume_text: str
    blocked_lines: list[BlockedTailoredLinePublic]
    facts: list[TailoringFactPublic]
    created_at: datetime
    updated_at: datetime


class TailorGetResponse(BaseModel):
    """GET /api/v1/jobs/{job_id}/tailor response avoiding 404 noise before first generation."""

    exists: bool
    document: TailoredDocumentPublic | None = None
    daily_used: int
    daily_limit: int
