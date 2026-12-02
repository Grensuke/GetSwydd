"""Database repository for versioned candidate profiles, normalized skills, and LLM telemetry."""

from datetime import UTC, datetime, time
from decimal import Decimal
from uuid import UUID

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.profile import LLMCall, Profile, ProfileSkill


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
        stmt = select(Profile.id).where(
            Profile.resume_id == resume_id,
            Profile.confirmed_by_user.is_(True),
        ).limit(1)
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

    async def get_active_or_latest_for_user(
        self, user_id: UUID
    ) -> tuple[Profile, list[ProfileSkill]] | None:
        """Fetch active confirmed profile, or newest draft if none active yet."""
        active_stmt = select(Profile).where(
            Profile.user_id == user_id,
            Profile.is_active.is_(True),
        )
        profile = (await self.session.execute(active_stmt)).scalar_one_or_none()
        if profile is None:
            latest_stmt = (
                select(Profile)
                .where(Profile.user_id == user_id)
                .order_by(Profile.version_number.desc())
                .limit(1)
            )
            profile = (await self.session.execute(latest_stmt)).scalar_one_or_none()
        if profile is None:
            return None
        skills_stmt = (
            select(ProfileSkill)
            .where(ProfileSkill.profile_id == profile.id)
            .order_by(ProfileSkill.confidence.desc(), ProfileSkill.raw_name.asc())
        )
        skills = list((await self.session.execute(skills_stmt)).scalars().all())
        return profile, skills

    async def get_by_id_for_user(
        self, profile_id: UUID, user_id: UUID
    ) -> tuple[Profile, list[ProfileSkill]] | None:
        """Fetch an owned profile by ID (IDOR-safe)."""
        stmt = select(Profile).where(Profile.id == profile_id, Profile.user_id == user_id)
        profile = (await self.session.execute(stmt)).scalar_one_or_none()
        if profile is None:
            return None
        skills_stmt = (
            select(ProfileSkill)
            .where(ProfileSkill.profile_id == profile.id)
            .order_by(ProfileSkill.confidence.desc(), ProfileSkill.raw_name.asc())
        )
        skills = list((await self.session.execute(skills_stmt)).scalars().all())
        return profile, skills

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
