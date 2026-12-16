"""Strict Pydantic v2 schemas for P2-M6a email drafts, attachments, and approval logs."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.apply_kit import ApprovalLogPublic

EmailDispatchStatus = Literal["prepared", "approved", "sending", "sent", "failed", "unknown"]
RecipientSource = Literal["apply_url_mailto", "manual_typed"]
SameRecipientPolicy = Literal["warn", "block"]

_CRLF_OR_NULL_RE = re.compile(r"[\r\n\x00]")
_SINGLE_EMAIL_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
)


def validate_single_recipient_email(raw: str) -> str:
    """Validate and normalize one RFC-safe email address; forbid CRLF and multi-recipient lists."""
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError("Recipient email address is required.")
    if _CRLF_OR_NULL_RE.search(cleaned):
        raise ValueError("Recipient email must not contain line breaks or control characters.")
    if any(ch in cleaned for ch in (",", ";", "<", ">", " ")):
        raise ValueError(
            "Enter a single recipient email address (bulk or display-name lists not allowed)."
        )
    if len(cleaned) > 320 or not _SINGLE_EMAIL_RE.match(cleaned):
        raise ValueError("Enter a valid email address (for example: careers@company.com).")
    return cleaned.lower()


def validate_header_safe_subject(raw: str) -> str:
    """Validate email subject without CR/LF header injection."""
    if _CRLF_OR_NULL_RE.search(raw):
        raise ValueError("Subject must not contain line breaks or control characters.")
    cleaned = " ".join(raw.split())
    if len(cleaned) < 2:
        raise ValueError("Subject must be at least 2 characters.")
    if len(cleaned) > 250:
        raise ValueError("Subject must be at most 250 characters.")
    return cleaned


class GmailAttachmentPreview(BaseModel):
    """Verified attachment metadata bound into payload_hmac_sha256 by content hash."""

    model_config = ConfigDict(extra="forbid")

    resume_id: UUID
    filename: str
    content_type: str
    size_bytes: int
    content_sha256: str


class AvailableResumeAttachmentInfo(BaseModel):
    """Non-sensitive metadata for the student's active resume available for opt-in attach."""

    model_config = ConfigDict(extra="forbid")

    resume_id: UUID
    filename: str
    content_type: str
    size_bytes: int
    content_sha256: str


class DuplicateRecipientNotice(BaseModel):
    """Cross-job same-recipient cooldown match within N days."""

    model_config = ConfigDict(extra="forbid")

    job_id: UUID
    job_title: str
    company: str
    status: EmailDispatchStatus
    created_at: datetime
    message: str


class GmailDraftPrepareRequest(BaseModel):
    """POST /api/v1/jobs/{job_id}/gmail/prepare editable draft & opt-in attachment input."""

    model_config = ConfigDict(extra="forbid")

    recipient_email: str
    subject: str
    body_text: str = Field(min_length=10, max_length=8000)
    attach_resume: bool = False
    resume_id: UUID | None = None

    @field_validator("recipient_email")
    @classmethod
    def _clean_recipient(cls, value: str) -> str:
        return validate_single_recipient_email(value)

    @field_validator("subject")
    @classmethod
    def _clean_subject(cls, value: str) -> str:
        return validate_header_safe_subject(value)

    @field_validator("body_text")
    @classmethod
    def _clean_body(cls, value: str) -> str:
        cleaned = value.replace("\x00", "").strip()
        if len(cleaned) < 10:
            raise ValueError("Email body must be at least 10 characters.")
        return cleaned


class GmailDraftStateResponse(BaseModel):
    """GET / POST prepare & approve response for P2-M6a job application email drafts."""

    model_config = ConfigDict(extra="forbid")

    job_id: UUID
    application_id: UUID | None = None
    dispatch_id: UUID | None = None
    dispatch_status: EmailDispatchStatus | None = None
    recipient_email: str
    recipient_source: RecipientSource
    recipient_unverified: bool
    recipient_warnings: list[str] = Field(default_factory=list)
    duplicate_recipient_matches: list[DuplicateRecipientNotice] = Field(default_factory=list)
    same_recipient_policy: SameRecipientPolicy
    same_recipient_cooldown_days: int
    same_recipient_blocked: bool = False
    subject: str
    body_text: str
    attach_resume: bool = False
    attachment: GmailAttachmentPreview | None = None
    available_resume: AvailableResumeAttachmentInfo | None = None
    payload_hmac_sha256: str | None = None
    open_in_gmail_url: str
    compose_body_truncated: bool = False
    enable_gmail_send: bool = False
    required_consent_version: str
    approved_at: datetime | None = None
    approval_logs: list[ApprovalLogPublic] = Field(default_factory=list)


class GmailDraftApproveRequest(BaseModel):
    """POST /api/v1/jobs/{job_id}/gmail/approve payload-verified HITL approval request."""

    model_config = ConfigDict(extra="forbid")

    recipient_email: str
    subject: str
    body_text: str = Field(min_length=10, max_length=8000)
    attach_resume: bool = False
    resume_id: UUID | None = None
    attachment_sha256: str | None = Field(default=None, min_length=64, max_length=64)
    payload_hmac_sha256: str = Field(min_length=64, max_length=64)
    confirmed_review: bool
    acknowledge_unverified_recipient: bool = False
    acknowledge_duplicate_recipient: bool = False
    explicit_consent_version: str = Field(min_length=4, max_length=64)
    note: str | None = Field(default=None, max_length=300)

    @field_validator("recipient_email")
    @classmethod
    def _clean_recipient(cls, value: str) -> str:
        return validate_single_recipient_email(value)

    @field_validator("subject")
    @classmethod
    def _clean_subject(cls, value: str) -> str:
        return validate_header_safe_subject(value)

    @field_validator("body_text")
    @classmethod
    def _clean_body(cls, value: str) -> str:
        cleaned = value.replace("\x00", "").strip()
        if len(cleaned) < 10:
            raise ValueError("Email body must be at least 10 characters.")
        return cleaned
