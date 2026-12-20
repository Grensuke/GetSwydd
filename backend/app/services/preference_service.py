"""Service layer for pure-read default hydration and upsert of user preferences."""

from uuid import UUID

from app.db.models.preference import Preference
from app.db.repositories.preference_repo import PreferenceRepository
from app.schemas.preference import (
    DEFAULT_DIGEST_TIME_STR,
    DEFAULT_NOTIFICATION_CHANNELS,
    DEFAULT_OPPORTUNITY_TYPES,
    DEFAULT_REMINDER_DAYS,
    NotificationChannel,
    OpportunityType,
    PreferencesPublic,
    PreferencesUpdate,
    UiLanguage,
    format_time_hhmm,
    parse_hhmm_to_time,
)


def _normalize_ui_lang(lang: str) -> UiLanguage:
    if lang == "te":
        return "te"
    if lang == "hi":
        return "hi"
    return "en"


def _row_to_public(row: Preference, *, ui_language: str = "en") -> PreferencesPublic:
    opp_types = [t for t in row.opportunity_types if t in ("internship", "job")]
    channels = [c for c in row.notification_channels if c in ("inapp", "email")]
    return PreferencesPublic(
        user_id=row.user_id,
        is_saved=True,
        opportunity_types=opp_types,
        desired_roles=list(row.desired_roles),
        locations=list(row.locations),
        remote_ok=row.remote_ok,
        min_stipend_inr=row.min_stipend_inr,
        min_salary_inr=row.min_salary_inr,
        graduation_year=row.graduation_year,
        notification_channels=channels,
        digest_time_local=format_time_hhmm(row.digest_time_local) or DEFAULT_DIGEST_TIME_STR,
        deadline_reminder_days=list(row.deadline_reminder_days),
        quiet_hours_start=format_time_hhmm(row.quiet_hours_start),
        quiet_hours_end=format_time_hhmm(row.quiet_hours_end),
        ui_language=_normalize_ui_lang(ui_language),
        updated_at=row.updated_at,
    )


class PreferenceService:
    """Manage candidate job matching and notification preferences."""

    def __init__(self, repo: PreferenceRepository) -> None:
        self.repo = repo

    async def get_preferences(self, user_id: UUID) -> PreferencesPublic:
        """Pure read: return saved preferences or hydrated defaults without writing to DB."""
        row = await self.repo.get_for_user(user_id)
        ui_language = await self.repo.get_user_ui_language(user_id)
        if row is not None:
            return _row_to_public(row, ui_language=ui_language)

        opp_types: list[OpportunityType] = list(DEFAULT_OPPORTUNITY_TYPES)
        channels: list[NotificationChannel] = list(DEFAULT_NOTIFICATION_CHANNELS)
        return PreferencesPublic(
            user_id=user_id,
            is_saved=False,
            opportunity_types=opp_types,
            desired_roles=[],
            locations=[],
            remote_ok=True,
            min_stipend_inr=None,
            min_salary_inr=None,
            graduation_year=None,
            notification_channels=channels,
            digest_time_local=DEFAULT_DIGEST_TIME_STR,
            deadline_reminder_days=list(DEFAULT_REMINDER_DAYS),
            quiet_hours_start=None,
            quiet_hours_end=None,
            ui_language=_normalize_ui_lang(ui_language),
            updated_at=None,
        )

    async def update_preferences(
        self,
        *,
        user_id: UUID,
        payload: PreferencesUpdate,
    ) -> PreferencesPublic:
        """Validate, canonicalize cities, and upsert preferences atomically."""
        digest_time = parse_hhmm_to_time(payload.digest_time_local)
        assert digest_time is not None  # guaranteed by Pydantic validator

        row = await self.repo.upsert_for_user(
            user_id=user_id,
            opportunity_types=list(payload.opportunity_types),
            desired_roles=list(payload.desired_roles),
            locations=list(payload.locations),
            remote_ok=payload.remote_ok,
            min_stipend_inr=payload.min_stipend_inr,
            min_salary_inr=payload.min_salary_inr,
            graduation_year=payload.graduation_year,
            notification_channels=list(payload.notification_channels),
            digest_time_local=digest_time,
            deadline_reminder_days=list(payload.deadline_reminder_days),
            quiet_hours_start=parse_hhmm_to_time(payload.quiet_hours_start),
            quiet_hours_end=parse_hhmm_to_time(payload.quiet_hours_end),
        )
        if payload.ui_language is not None:
            await self.repo.update_user_ui_language(user_id, payload.ui_language)
            effective_lang: UiLanguage = payload.ui_language
        else:
            effective_lang = _normalize_ui_lang(await self.repo.get_user_ui_language(user_id))
        await self.repo.add_audit_event(
            user_id=user_id,
            event="preferences_update",
            meta_json={
                "opportunity_types": list(payload.opportunity_types),
                "location_count": len(payload.locations),
                "role_count": len(payload.desired_roles),
                "remote_ok": payload.remote_ok,
                "ui_language": effective_lang,
            },
        )
        await self.repo.session.commit()
        return _row_to_public(row, ui_language=effective_lang)
