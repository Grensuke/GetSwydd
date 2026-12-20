"""Pydantic v2 schemas and defaults for GET/PUT /api/v1/preferences."""

from datetime import datetime, time
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.locations import normalize_city_list

OpportunityType = Literal["internship", "job"]
NotificationChannel = Literal["inapp", "email"]
UiLanguage = Literal["en", "te", "hi"]
ALLOWED_REMINDER_DAYS = frozenset({1, 2, 3, 5, 7})

DEFAULT_OPPORTUNITY_TYPES: list[OpportunityType] = ["internship", "job"]
DEFAULT_NOTIFICATION_CHANNELS: list[NotificationChannel] = ["inapp", "email"]
DEFAULT_DIGEST_TIME_STR = "08:00"
DEFAULT_REMINDER_DAYS: list[int] = [3, 1]


def _parse_hhmm(value: str) -> str:
    stripped = value.strip()
    parts = stripped.split(":")
    if len(parts) not in (2, 3):
        raise ValueError("Time must use HH:MM format (e.g. '08:00').")
    try:
        hour = int(parts[0])
        minute = int(parts[1])
    except ValueError as exc:
        raise ValueError("Time must use numeric HH:MM values.") from exc
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("Hour must be 00–23 and minute 00–59.")
    return f"{hour:02d}:{minute:02d}"


def format_time_hhmm(value: time | None) -> str | None:
    """Format SQLAlchemy Time object as HH:MM string."""
    if value is None:
        return None
    return f"{value.hour:02d}:{value.minute:02d}"


def parse_hhmm_to_time(value: str | None) -> time | None:
    """Convert validated HH:MM string into Python time object."""
    if value is None:
        return None
    hhmm = _parse_hhmm(value)
    hour_str, min_str = hhmm.split(":")
    return time(hour=int(hour_str), minute=int(min_str))


def _dedupe_clean_strings(items: list[str], *, max_items: int, max_len: int) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw in items:
        clean = " ".join(raw.split()).strip()
        if not clean:
            continue
        key = clean.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(clean[:max_len])
        if len(result) >= max_items:
            break
    return result


class PreferencesPublic(BaseModel):
    """Hydrated candidate preferences returned by GET/PUT /api/v1/preferences."""

    user_id: UUID
    is_saved: bool
    opportunity_types: list[OpportunityType]
    desired_roles: list[str]
    locations: list[str]
    remote_ok: bool
    min_stipend_inr: int | None
    min_salary_inr: int | None
    graduation_year: int | None
    notification_channels: list[NotificationChannel]
    digest_time_local: str
    deadline_reminder_days: list[int]
    quiet_hours_start: str | None
    quiet_hours_end: str | None
    ui_language: UiLanguage = "en"
    updated_at: datetime | None


class PreferencesUpdate(BaseModel):
    """Validated user preference payload accepted by PUT /api/v1/preferences."""

    model_config = ConfigDict(extra="forbid")

    opportunity_types: list[OpportunityType] = Field(min_length=1, max_length=2)
    desired_roles: list[str] = Field(default_factory=list, max_length=20)
    locations: list[str] = Field(default_factory=list, max_length=20)
    remote_ok: bool = True
    min_stipend_inr: int | None = Field(default=None, ge=0, le=5_000_000)
    min_salary_inr: int | None = Field(default=None, ge=0, le=100_000_000)
    graduation_year: int | None = Field(default=None, ge=2000, le=2045)
    notification_channels: list[NotificationChannel] = Field(default_factory=list, max_length=2)
    digest_time_local: str = Field(default=DEFAULT_DIGEST_TIME_STR)
    deadline_reminder_days: list[int] = Field(default_factory=lambda: [3, 1], max_length=5)
    quiet_hours_start: str | None = None
    quiet_hours_end: str | None = None
    ui_language: UiLanguage | None = None

    @field_validator("opportunity_types")
    @classmethod
    def validate_opportunity_types(cls, value: list[OpportunityType]) -> list[OpportunityType]:
        deduped: list[OpportunityType] = []
        for item in value:
            if item not in deduped:
                deduped.append(item)
        if not deduped:
            raise ValueError("Choose at least one opportunity type (internship or job).")
        return deduped

    @field_validator("desired_roles")
    @classmethod
    def validate_desired_roles(cls, value: list[str]) -> list[str]:
        return _dedupe_clean_strings(value, max_items=15, max_len=80)

    @field_validator("locations")
    @classmethod
    def validate_locations(cls, value: list[str]) -> list[str]:
        return normalize_city_list(value, max_items=15)

    @field_validator("notification_channels")
    @classmethod
    def validate_channels(cls, value: list[NotificationChannel]) -> list[NotificationChannel]:
        deduped: list[NotificationChannel] = []
        for item in value:
            if item not in deduped:
                deduped.append(item)
        return deduped

    @field_validator("digest_time_local")
    @classmethod
    def validate_digest_time(cls, value: str) -> str:
        return _parse_hhmm(value)

    @field_validator("deadline_reminder_days")
    @classmethod
    def validate_reminder_days(cls, value: list[int]) -> list[int]:
        invalid = [d for d in value if d not in ALLOWED_REMINDER_DAYS]
        if invalid:
            raise ValueError("Reminder days must be chosen from 1, 2, 3, 5, or 7 days before.")
        return sorted(set(value), reverse=True)

    @field_validator("quiet_hours_start", "quiet_hours_end")
    @classmethod
    def validate_quiet_hour(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return _parse_hhmm(value)

    @model_validator(mode="after")
    def validate_quiet_hours_pair(self) -> "PreferencesUpdate":
        if (self.quiet_hours_start is None) != (self.quiet_hours_end is None):
            raise ValueError("Provide both quiet hours start and end times, or clear both.")
        return self
