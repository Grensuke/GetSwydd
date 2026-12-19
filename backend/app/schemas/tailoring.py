"""Pydantic v2 schemas for HW-R2 grounded resume & cover letter tailoring."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class TailoringLLMLine(BaseModel):
    """Single generated summary, experience/project bullet, or cover letter sentence."""

    model_config = ConfigDict(extra="forbid")

    section: str = Field(max_length=40)
    text: str = Field(max_length=450)
    fact_ids: list[str] = Field(min_length=1, max_length=12)
    paragraph: int | None = Field(default=None, ge=1, le=2)


class TailoringLLMOutput(BaseModel):
    """Strict-JSON-Schema LLM contract covering ONLY summary, bullets, and 2-para cover letter."""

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
    line_origin: Literal["rewritten", "verbatim"] = "rewritten"
    fallback_verbatim: bool = False
    entry_key: str | None = None
    paragraph: int | None = None


class BlockedTailoredLinePublic(BaseModel):
    """Ungrounded/hallucinated LLM proposal rejected by verify_line with exact reason codes."""

    section: str
    original_text: str
    fact_ids: list[str]
    reason_codes: list[str]
    reason_messages: list[str]
    resolution: Literal["replaced_with_verbatim_fact", "dropped"]


class StructuredSkillGroupPublic(BaseModel):
    """Single grouped row in the single-column ATS Skills section."""

    category_label: str
    skills: list[str]
    fact_ids: list[str]


class StructuredResumeEntryPublic(BaseModel):
    """Single Experience or Project block: title line, Tech/Skills lines, and verified bullets."""

    entry_key: str
    title_line: str
    tech_line: str | None = None
    role_skills_line: str | None = None
    bullets: list[VerifiedTailoredLinePublic] = Field(default_factory=list)
    fact_ids: list[str] = Field(default_factory=list)


class StructuredEducationPublic(BaseModel):
    """Single verbatim Education entry."""

    fact_id: str
    text: str


class StructuredResumePublic(BaseModel):
    """Canonical ATS-friendly single-column structured resume rendered across TXT/MD/DOCX/PDF."""

    full_name: str
    contact_line: str
    contact_fact_ids: list[str] = Field(default_factory=list)
    relevant_skills: StructuredSkillGroupPublic | None = None
    summary_lines: list[VerifiedTailoredLinePublic] = Field(default_factory=list)
    skill_groups: list[StructuredSkillGroupPublic] = Field(default_factory=list)
    experience_entries: list[StructuredResumeEntryPublic] = Field(default_factory=list)
    project_entries: list[StructuredResumeEntryPublic] = Field(default_factory=list)
    education_entries: list[StructuredEducationPublic] = Field(default_factory=list)
    certification_lines: list[VerifiedTailoredLinePublic] = Field(default_factory=list)
    achievement_lines: list[VerifiedTailoredLinePublic] = Field(default_factory=list)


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
    no_improvement_possible: bool = False
    status_message: str | None = None
    first_pass_failure_rate: float = 0.0
    ats_before: float
    ats_after: float
    ats_gain: float
    ats_alias_before: float = 0.0
    ats_alias_after: float = 0.0
    ats_alias_gain: float = 0.0
    matched_count_before: int = 0
    matched_count_after: int = 0
    total_keywords_count: int = 0
    alias_matched_count_before: int = 0
    alias_matched_count_after: int = 0
    ats_disclaimer: str
    matched_keywords_before: list[str]
    missing_keywords_before: list[str]
    matched_keywords_after: list[str]
    missing_keywords_after: list[str]
    newly_matched_keywords: list[str] = Field(default_factory=list)
    alias_matched_keywords_before: list[str] = Field(default_factory=list)
    alias_matched_keywords_after: list[str] = Field(default_factory=list)
    alias_missing_keywords_after: list[str] = Field(default_factory=list)
    missing_required_after: list[str]
    missing_preferred_after: list[str]
    pool_remaining_tokens: int = 0
    pool_daily_limit: int = 20_000
    pool_reset_at: str | None = None
    pool_exhausted: bool = False
    resume_lines: list[VerifiedTailoredLinePublic]
    structured_resume: StructuredResumePublic | None = None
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
    pool_remaining_tokens: int = 0
    pool_daily_limit: int = 20_000
    pool_reset_at: str | None = None
    pool_exhausted: bool = False
