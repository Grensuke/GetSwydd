"""Pydantic v2 response schemas for M8 notifications API."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

NotificationKind = Literal[
    "new_strong_match",
    "deadline_reminder",
    "daily_digest",
    "saved_nudge",
    "saved_search_match",
    "application_followup",
]
NotificationChannelName = Literal["inapp", "email"]
NotificationStatusName = Literal["pending", "sent", "failed", "skipped"]


class NotificationPublic(BaseModel):
    """Single in-app notification item returned to authenticated user."""

    id: UUID
    job_id: UUID | None
    kind: NotificationKind
    channel: NotificationChannelName
    status: NotificationStatusName
    payload_json: dict[str, Any]
    scheduled_for: datetime
    sent_at: datetime | None
    read_at: datetime | None
    created_at: datetime


class NotificationListResponse(BaseModel):
    """Paginated notifications list plus unread inbox counter."""

    items: list[NotificationPublic]
    total: int
    unread_count: int
    limit: int
    offset: int
    has_more: bool


class NotificationReadResponse(BaseModel):
    """Response returned after marking a single notification read."""

    notification: NotificationPublic
    unread_count: int


class NotificationReadAllResponse(BaseModel):
    """Response returned after marking all unread in-app notifications read."""

    marked_count: int
    unread_count: int
