"""Authentication, consent, and user profile API schemas."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID
from zoneinfo import available_timezones

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

_VALID_TIMEZONES = available_timezones()

UiLanguage = Literal["en", "te", "hi"]


def _validate_timezone_str(tz: str) -> str:
    cleaned = tz.strip()
    if cleaned not in _VALID_TIMEZONES:
        raise ValueError("Please choose a valid IANA timezone (e.g. Asia/Kolkata).")
    return cleaned


class UserPublic(BaseModel):
    """Public user representation returned by /auth/* and /me."""

    id: UUID
    email: EmailStr
    full_name: str
    timezone: str
    role: Literal["candidate", "admin"] = "candidate"
    ui_language: UiLanguage = "en"
    onboarding_completed_at: datetime | None = None
    email_verified: bool
    consent_version: str
    consent_at: datetime
    created_at: datetime


class SignupRequest(BaseModel):
    """Student registration payload with explicit consent."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=2, max_length=160)
    timezone: str = Field(default="Asia/Kolkata", max_length=64)
    ui_language: UiLanguage = "en"
    consent_accepted: bool

    @field_validator("timezone")
    @classmethod
    def check_timezone(cls, v: str) -> str:
        """Ensure timezone is a valid IANA zone."""
        return _validate_timezone_str(v)

    @field_validator("full_name")
    @classmethod
    def check_full_name(cls, v: str) -> str:
        """Strip whitespace and require non-empty name."""
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Please enter your full name.")
        return cleaned


class LoginRequest(BaseModel):
    """Email + password login request."""

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class VerifyEmailRequest(BaseModel):
    """One-time verification token payload."""

    token: str = Field(min_length=16, max_length=256)


class ResendVerificationRequest(BaseModel):
    """Optional email when resending verification unauthenticated."""

    email: EmailStr | None = None


class ForgotPasswordRequest(BaseModel):
    """Password reset initiation payload."""

    email: EmailStr


class ResetPasswordRequest(BaseModel):
    """One-time password reset completion payload."""

    token: str = Field(min_length=16, max_length=256)
    new_password: str = Field(min_length=8, max_length=128)


class UpdateMeRequest(BaseModel):
    """Partial update payload for PATCH /api/v1/me."""

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, min_length=2, max_length=160)
    timezone: str | None = Field(default=None, max_length=64)
    ui_language: UiLanguage | None = None
    onboarding_completed: bool | None = None

    @field_validator("timezone")
    @classmethod
    def check_timezone(cls, v: str | None) -> str | None:
        """Validate optional timezone update."""
        if v is None:
            return None
        return _validate_timezone_str(v)

    @field_validator("full_name")
    @classmethod
    def check_full_name(cls, v: str | None) -> str | None:
        """Trim optional full_name update."""
        if v is None:
            return None
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Please enter your full name.")
        return cleaned


class MessageResponse(BaseModel):
    """Standard status message payload."""

    message: str


class AuthSessionResponse(BaseModel):
    """Response returned on signup, login, and session refresh."""

    user: UserPublic
    message: str


class DeleteMeRequest(BaseModel):
    """Re-authenticated account deletion payload for DELETE /api/v1/me."""

    password: str = Field(min_length=1, max_length=128)
    confirmation: str = Field(min_length=1, max_length=32)


class AccountExportResponse(BaseModel):
    """Portable GDPR/DPDP JSON export returned by GET /api/v1/me/export."""

    exported_at: datetime
    user: dict[str, Any]
    preferences: dict[str, Any] | None
    resumes: list[dict[str, Any]]
    profiles: list[dict[str, Any]]
    job_statuses: list[dict[str, Any]]
    matches: list[dict[str, Any]]
    notifications: list[dict[str, Any]]
    captured_jobs: list[dict[str, Any]] = Field(default_factory=list)
    application_answers: dict[str, Any] | None = None
    applications: list[dict[str, Any]] = Field(default_factory=list)
    application_approval_logs: list[dict[str, Any]] = Field(default_factory=list)
    application_email_dispatches: list[dict[str, Any]] = Field(default_factory=list)
    saved_searches: list[dict[str, Any]] = Field(default_factory=list)
    tailored_documents: list[dict[str, Any]] = Field(default_factory=list)
    stage_events: list[dict[str, Any]] = Field(default_factory=list)
    interview_preps: list[dict[str, Any]] = Field(default_factory=list)
