"""Database repository for per-user job & notification preferences."""

from datetime import UTC, datetime, time
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.preference import Preference
from app.db.models.user import AuditEvent, User


class PreferenceRepository:
    """Strictly user-scoped persistence for candidate preferences."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_for_user(self, user_id: UUID) -> Preference | None:
        """Pure read returning saved preferences for user_id, or None."""
        stmt = select(Preference).where(Preference.user_id == user_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_user_ui_language(self, user_id: UUID) -> str:
        """Return persisted UI language ('en'|'te'|'hi') for user_id."""
        stmt = select(User.ui_language).where(User.id == user_id)
        lang = (await self.session.execute(stmt)).scalar_one_or_none()
        return lang if lang in ("en", "te", "hi") else "en"

    async def update_user_ui_language(self, user_id: UUID, ui_language: str) -> None:
        """Persist validated UI language on users.ui_language."""
        stmt = update(User).where(User.id == user_id).values(ui_language=ui_language)
        await self.session.execute(stmt)

    async def upsert_for_user(
        self,
        *,
        user_id: UUID,
        opportunity_types: list[str],
        desired_roles: list[str],
        locations: list[str],
        remote_ok: bool,
        min_stipend_inr: int | None,
        min_salary_inr: int | None,
        graduation_year: int | None,
        notification_channels: list[str],
        digest_time_local: time,
        deadline_reminder_days: list[int],
        quiet_hours_start: time | None,
        quiet_hours_end: time | None,
    ) -> Preference:
        """Atomically insert or update preferences row for user_id."""
        now = datetime.now(UTC)
        stmt = (
            pg_insert(Preference)
            .values(
                user_id=user_id,
                opportunity_types=opportunity_types,
                desired_roles=desired_roles,
                locations=locations,
                remote_ok=remote_ok,
                min_stipend_inr=min_stipend_inr,
                min_salary_inr=min_salary_inr,
                graduation_year=graduation_year,
                notification_channels=notification_channels,
                digest_time_local=digest_time_local,
                deadline_reminder_days=deadline_reminder_days,
                quiet_hours_start=quiet_hours_start,
                quiet_hours_end=quiet_hours_end,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_update(
                index_elements=[Preference.user_id],
                set_={
                    "opportunity_types": opportunity_types,
                    "desired_roles": desired_roles,
                    "locations": locations,
                    "remote_ok": remote_ok,
                    "min_stipend_inr": min_stipend_inr,
                    "min_salary_inr": min_salary_inr,
                    "graduation_year": graduation_year,
                    "notification_channels": notification_channels,
                    "digest_time_local": digest_time_local,
                    "deadline_reminder_days": deadline_reminder_days,
                    "quiet_hours_start": quiet_hours_start,
                    "quiet_hours_end": quiet_hours_end,
                    "updated_at": now,
                },
            )
            .returning(Preference)
        )
        row = (await self.session.execute(stmt)).scalar_one()
        return row

    async def add_audit_event(
        self,
        *,
        user_id: UUID,
        event: str,
        meta_json: dict[str, Any] | None = None,
    ) -> None:
        """Record non-PII operational audit event."""
        self.session.add(AuditEvent(user_id=user_id, event=event, meta_json=meta_json or {}))
        await self.session.flush()
