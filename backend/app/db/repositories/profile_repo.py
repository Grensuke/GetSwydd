"""Database repository for versioned candidate profiles, normalized skills, and LLM telemetry."""

from dataclasses import dataclass
from datetime import UTC, datetime, time
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.db.models.profile import LLMCall, Profile, ProfileSkill
from app.db.models.resume import Resume
from app.db.models.user import AuditEvent


@dataclass(frozen=True)
class ProfileVersionRow:
    """Version summary tuple combining Profile metadata with linked Resume info."""

    profile: Profile
    resume_filename: str
    resume_version_number: int
    skill_count: int


class ProfileRepository:
    """User-scoped profile queries, monotonic versioning lock, deletion guards, and telemetry."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def acquire_user_profile_lock(self, user_id: UUID) -> None:
        """Serialize per-user profile version allocation with an advisory transaction lock."""
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
            {"lock_key": f"profile:{user_id}"},
        )

    async def next_version_number(self, user_id: UUID) -> int:
        """Return next sequential profile version number for user_id."""
        stmt = select(func.coalesce(func.max(Profile.version_number), 0)).where(
            Profile.user_id == user_id
        )
        current_max = int((await self.session.execute(stmt)).scalar_one())
        return current_max + 1

    async def get_by_generation_key(self, user_id: UUID, generation_key: str) -> Profile | None:
        """Look up existing profile by user_id and idempotency generation_key."""
        stmt = select(Profile).where(
            Profile.user_id == user_id,
            Profile.generation_key == generation_key,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def has_confirmed_profile_for_resume(self, resume_id: UUID) -> bool:
        """Return True if any confirmed profile references resume_id."""
        stmt = (
            select(Profile.id)
            .where(
                Profile.resume_id == resume_id,
                Profile.confirmed_by_user.is_(True),
            )
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none() is not None

    async def delete_unconfirmed_profiles_for_resume(self, resume_id: UUID, user_id: UUID) -> int:
        """Explicitly delete unconfirmed drafts referencing resume_id before deleting the resume."""
        stmt = delete(Profile).where(
            Profile.resume_id == resume_id,
            Profile.user_id == user_id,
            Profile.confirmed_by_user.is_(False),
        )
        res = await self.session.execute(stmt)
        await self.session.flush()
        return int(getattr(res, "rowcount", 0) or 0)

    async def delete_all_for_user(self, user_id: UUID) -> int:
        """Delete all profiles for user_id prior to deleting resumes during account erasure."""
        stmt = delete(Profile).where(Profile.user_id == user_id)
        res = await self.session.execute(stmt)
        await self.session.flush()
        return int(getattr(res, "rowcount", 0) or 0)

    async def create_profile_with_skills(
        self,
        profile: Profile,
        skills: list[ProfileSkill],
    ) -> Profile:
        """Persist a Profile row together with its normalized ProfileSkill rows."""
        self.session.add(profile)
        await self.session.flush()
        for item in skills:
            item.profile_id = profile.id
            self.session.add(item)
        await self.session.flush()
        return profile

    async def _load_skills(self, profile_id: UUID) -> list[ProfileSkill]:
        stmt = (
            select(ProfileSkill)
            .where(ProfileSkill.profile_id == profile_id)
            .order_by(ProfileSkill.confidence.desc(), ProfileSkill.raw_name.asc())
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def get_resume_text_map(self, resume_ids: set[UUID]) -> dict[UUID, str | None]:
        """Fetch extracted_text keyed by resume_id for computing skill evidence offsets."""
        if not resume_ids:
            return {}
        stmt = select(Resume.id, Resume.extracted_text).where(Resume.id.in_(resume_ids))
        rows = (await self.session.execute(stmt)).all()
        return {row[0]: row[1] for row in rows}

    async def get_owned_resume(self, resume_id: UUID, user_id: UUID) -> Resume | None:
        """Fetch Resume owned by user_id."""
        stmt = select(Resume).where(Resume.id == resume_id, Resume.user_id == user_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def replace_profile_skills(
        self,
        profile_id: UUID,
        skills: list[ProfileSkill],
    ) -> list[ProfileSkill]:
        """Replace all ProfileSkill rows belonging to profile_id cleanly."""
        await self.session.execute(
            delete(ProfileSkill).where(ProfileSkill.profile_id == profile_id)
        )
        await self.session.flush()
        for item in skills:
            item.profile_id = profile_id
            self.session.add(item)
        await self.session.flush()
        return await self._load_skills(profile_id)

    async def mark_skills_confirmed(
        self,
        profile_id: UUID,
        accepted_skill_ids: list[UUID],
    ) -> list[ProfileSkill]:
        """Mark only explicitly accepted ProfileSkill rows as user_confirmed=True."""
        if accepted_skill_ids:
            await self.session.execute(
                update(ProfileSkill)
                .where(
                    ProfileSkill.profile_id == profile_id,
                    ProfileSkill.id.in_(accepted_skill_ids),
                )
                .values(user_confirmed=True)
            )
            await self.session.flush()
        return await self._load_skills(profile_id)

    async def delete_profile_version(self, *, profile: Profile, user_id: UUID) -> None:
        """Delete a non-active profile version & its skills, preserving its source resume."""
        resume_id = profile.resume_id
        await self.session.execute(
            delete(ProfileSkill).where(ProfileSkill.profile_id == profile.id)
        )
        await self.session.delete(profile)
        await self.session.flush()

        remaining = (
            await self.session.execute(
                select(Profile.id).where(Profile.resume_id == resume_id).limit(1)
            )
        ).scalar_one_or_none()
        if remaining is None:
            await self.session.execute(
                update(Resume)
                .where(
                    Resume.id == resume_id,
                    Resume.user_id == user_id,
                    Resume.status.in_(("needs_review", "confirmed")),
                )
                .values(status="parsed")
            )
            await self.session.flush()

    async def list_versions_for_user(self, user_id: UUID) -> list[ProfileVersionRow]:
        """List all profile versions for user_id newest-first with resume metadata & counts."""
        skill_counts = (
            select(
                ProfileSkill.profile_id,
                func.count(ProfileSkill.id).label("skill_count"),
            )
            .group_by(ProfileSkill.profile_id)
            .subquery()
        )
        stmt = (
            select(
                Profile,
                Resume.original_filename,
                Resume.version_number,
                func.coalesce(skill_counts.c.skill_count, 0),
            )
            .join(Resume, Resume.id == Profile.resume_id)
            .outerjoin(skill_counts, skill_counts.c.profile_id == Profile.id)
            .where(Profile.user_id == user_id)
            .order_by(Profile.version_number.desc())
        )
        rows = (await self.session.execute(stmt)).all()
        return [
            ProfileVersionRow(
                profile=row[0],
                resume_filename=row[1],
                resume_version_number=row[2],
                skill_count=int(row[3] or 0),
            )
            for row in rows
        ]

    async def add_audit_event(
        self,
        *,
        user_id: UUID | None,
        event: str,
        meta_json: dict[str, Any] | None = None,
    ) -> None:
        """Insert a non-PII operational audit event."""
        self.session.add(AuditEvent(user_id=user_id, event=event, meta_json=meta_json or {}))
        await self.session.flush()

    async def get_active_for_user(self, user_id: UUID) -> tuple[Profile, list[ProfileSkill]] | None:
        """Fetch the active confirmed profile for user_id, or None."""
        stmt = select(Profile).where(
            Profile.user_id == user_id,
            Profile.is_active.is_(True),
        )
        profile = (await self.session.execute(stmt)).scalar_one_or_none()
        if profile is None:
            return None
        return profile, await self._load_skills(profile.id)

    async def get_latest_draft_for_user(
        self, user_id: UUID
    ) -> tuple[Profile, list[ProfileSkill]] | None:
        """Fetch newest pending unconfirmed draft strictly newer than active (if active exists)."""
        active_ver_stmt = select(Profile.version_number).where(
            Profile.user_id == user_id,
            Profile.is_active.is_(True),
        )
        active_ver = (await self.session.execute(active_ver_stmt)).scalar_one_or_none()

        draft_stmt = select(Profile).where(
            Profile.user_id == user_id,
            Profile.confirmed_by_user.is_(False),
            Profile.is_active.is_(False),
        )
        if active_ver is not None:
            draft_stmt = draft_stmt.where(Profile.version_number > active_ver)
        draft_stmt = draft_stmt.order_by(Profile.version_number.desc()).limit(1)
        draft = (await self.session.execute(draft_stmt)).scalar_one_or_none()
        if draft is None:
            return None
        return draft, await self._load_skills(draft.id)

    async def get_profile_workspace_state(
        self, user_id: UUID
    ) -> tuple[
        tuple[Profile, list[ProfileSkill]] | None,
        tuple[Profile, list[ProfileSkill]] | None,
    ]:
        """Return (active_confirmed, latest_pending_draft) distinctly for user_id."""
        active = await self.get_active_for_user(user_id)
        draft = await self.get_latest_draft_for_user(user_id)
        return active, draft

    async def get_active_or_latest_for_user(
        self, user_id: UUID
    ) -> tuple[Profile, list[ProfileSkill]] | None:
        """Fetch active confirmed profile, or newest draft if none active yet."""
        active = await self.get_active_for_user(user_id)
        if active is not None:
            return active
        latest_stmt = (
            select(Profile)
            .where(Profile.user_id == user_id)
            .order_by(Profile.version_number.desc())
            .limit(1)
        )
        profile = (await self.session.execute(latest_stmt)).scalar_one_or_none()
        if profile is None:
            return None
        return profile, await self._load_skills(profile.id)

    async def get_by_id_for_user(
        self, profile_id: UUID, user_id: UUID
    ) -> tuple[Profile, list[ProfileSkill]] | None:
        """Fetch an owned profile by ID (IDOR-safe)."""
        stmt = select(Profile).where(Profile.id == profile_id, Profile.user_id == user_id)
        profile = (await self.session.execute(stmt)).scalar_one_or_none()
        if profile is None:
            return None
        return profile, await self._load_skills(profile.id)

    async def activate_confirmed_profile(self, *, user_id: UUID, profile_id: UUID) -> Profile:
        """Atomically activate a confirmed profile for user_id and deactivate prior active rows."""
        await self.acquire_user_profile_lock(user_id)
        stmt = select(Profile).where(Profile.id == profile_id, Profile.user_id == user_id)
        target = (await self.session.execute(stmt)).scalar_one_or_none()
        if target is None:
            raise NotFoundError("Profile not found.", code="PROFILE_NOT_FOUND")
        if not target.confirmed_by_user:
            raise ConflictError(
                "Only confirmed profiles can be activated.",
                code="PROFILE_UNCONFIRMED",
            )
        await self.session.execute(
            update(Profile)
            .where(
                Profile.user_id == user_id,
                Profile.id != profile_id,
                Profile.is_active.is_(True),
            )
            .values(is_active=False)
        )
        await self.session.flush()
        target.is_active = True
        await self.session.flush()
        return target

    async def record_llm_call(
        self,
        *,
        purpose: str,
        provider: str,
        model: str,
        prompt_version: str,
        input_tokens: int,
        output_tokens: int,
        latency_ms: int,
        estimated_cost_usd: Decimal,
        success: bool,
        error_type: str | None = None,
    ) -> None:
        """Insert a non-PII LLMCall telemetry record."""
        row = LLMCall(
            purpose=purpose,
            provider=provider,
            model=model,
            prompt_version=prompt_version,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=latency_ms,
            estimated_cost_usd=estimated_cost_usd,
            success=success,
            error_type=error_type,
        )
        self.session.add(row)
        await self.session.flush()

    async def sum_daily_cost_usd(self, provider: str) -> Decimal:
        """Return total estimated UTC-day spend for provider across logged LLM calls."""
        utc_day_start = datetime.combine(datetime.now(UTC).date(), time.min, tzinfo=UTC)
        stmt = select(func.coalesce(func.sum(LLMCall.estimated_cost_usd), Decimal("0"))).where(
            LLMCall.provider == provider,
            LLMCall.created_at >= utc_day_start,
        )
        total = (await self.session.execute(stmt)).scalar_one()
        return Decimal(total)
