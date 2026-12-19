"""PostgreSQL repository for cached grounded tailored documents and daily quota tracking."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.job import Job
from app.db.models.profile import Profile, ProfileSkill
from app.db.models.resume import Resume
from app.db.models.tailoring import TailoredDocument
from app.db.models.user import AuditEvent, User
from app.db.repositories.job_scope import visible_jobs_filter


class TailoringRepository:
    """User-scoped queries and upsert cache storage for TailoredDocument rows."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_visible_job(self, *, user_id: UUID, job_id: UUID) -> Job | None:
        """Fetch an active or saved job visible to user_id via visible_jobs_filter."""
        stmt = select(Job).where(Job.id == job_id, visible_jobs_filter(user_id))
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_user(self, user_id: UUID) -> User | None:
        """Fetch User row for synthetic privacy resolution & contact header assembly."""
        stmt = select(User).where(User.id == user_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_active_confirmed_profile(
        self, user_id: UUID
    ) -> tuple[Profile, list[ProfileSkill], Resume | None] | None:
        """Load the user's active confirmed profile, confirmed skills, and linked resume."""
        prof = (
            await self.session.execute(
                select(Profile).where(
                    Profile.user_id == user_id,
                    Profile.is_active.is_(True),
                    Profile.confirmed_by_user.is_(True),
                )
            )
        ).scalar_one_or_none()
        if prof is None:
            return None

        skills = list(
            (
                await self.session.execute(
                    select(ProfileSkill)
                    .where(
                        ProfileSkill.profile_id == prof.id,
                        ProfileSkill.user_confirmed.is_(True),
                    )
                    .order_by(ProfileSkill.confidence.desc(), ProfileSkill.raw_name.asc())
                )
            )
            .scalars()
            .all()
        )
        resume = (
            await self.session.execute(
                select(Resume).where(Resume.id == prof.resume_id, Resume.user_id == user_id)
            )
        ).scalar_one_or_none()
        return prof, skills, resume

    async def get_cached_document(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        profile_hash: str,
        job_hash: str,
        prompt_version: str,
    ) -> TailoredDocument | None:
        """Lookup cached TailoredDocument matching exact profile & job hashes."""
        stmt = select(TailoredDocument).where(
            TailoredDocument.user_id == user_id,
            TailoredDocument.job_id == job_id,
            TailoredDocument.profile_hash == profile_hash,
            TailoredDocument.job_hash == job_hash,
            TailoredDocument.prompt_version == prompt_version,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def upsert_cached_document(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        profile_id: UUID,
        profile_hash: str,
        job_hash: str,
        prompt_version: str,
        model: str,
        provider: str,
        resume_lines_json: list[dict[str, object]],
        cover_letter_lines_json: list[dict[str, object]],
        blocked_lines_json: list[dict[str, object]],
        facts_json: list[dict[str, object]],
        cover_letter_greeting: str,
        cover_letter_closing: str,
        ats_before: float,
        ats_after: float,
        matched_keywords_before: list[str],
        missing_keywords_before: list[str],
        matched_keywords_after: list[str],
        missing_keywords_after: list[str],
        missing_required_after: list[str],
        missing_preferred_after: list[str],
        input_tokens: int,
        output_tokens: int,
        used_fallback: bool,
        fallback_reason: str | None,
        structured_resume_json: dict[str, object] | None,
        no_improvement_possible: bool,
        status_message: str | None,
        first_pass_failure_rate: float,
        ats_alias_before: float,
        ats_alias_after: float,
        matched_count_before: int,
        matched_count_after: int,
        total_keywords_count: int,
        alias_matched_count_before: int,
        alias_matched_count_after: int,
        newly_matched_keywords: list[str],
        alias_matched_before: list[str],
        alias_matched_after: list[str],
        alias_missing_after: list[str],
    ) -> TailoredDocument:
        """Insert or update cached TailoredDocument row on unique key conflict."""
        now = datetime.now(UTC)
        stmt = pg_insert(TailoredDocument).values(
            user_id=user_id,
            job_id=job_id,
            profile_id=profile_id,
            profile_hash=profile_hash,
            job_hash=job_hash,
            prompt_version=prompt_version,
            model=model,
            provider=provider,
            resume_lines_json=resume_lines_json,
            cover_letter_lines_json=cover_letter_lines_json,
            blocked_lines_json=blocked_lines_json,
            facts_json=facts_json,
            cover_letter_greeting=cover_letter_greeting,
            cover_letter_closing=cover_letter_closing,
            ats_before=ats_before,
            ats_after=ats_after,
            matched_keywords_before=matched_keywords_before,
            missing_keywords_before=missing_keywords_before,
            matched_keywords_after=matched_keywords_after,
            missing_keywords_after=missing_keywords_after,
            missing_required_after=missing_required_after,
            missing_preferred_after=missing_preferred_after,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            used_fallback=used_fallback,
            fallback_reason=fallback_reason,
            structured_resume_json=structured_resume_json,
            no_improvement_possible=no_improvement_possible,
            status_message=status_message,
            first_pass_failure_rate=first_pass_failure_rate,
            ats_alias_before=ats_alias_before,
            ats_alias_after=ats_alias_after,
            matched_count_before=matched_count_before,
            matched_count_after=matched_count_after,
            total_keywords_count=total_keywords_count,
            alias_matched_count_before=alias_matched_count_before,
            alias_matched_count_after=alias_matched_count_after,
            newly_matched_keywords=newly_matched_keywords,
            alias_matched_before=alias_matched_before,
            alias_matched_after=alias_matched_after,
            alias_missing_after=alias_missing_after,
            updated_at=now,
        )
        upsert = stmt.on_conflict_do_update(
            constraint="uq_tailored_docs_cache_key",
            set_={
                "profile_id": profile_id,
                "model": model,
                "provider": provider,
                "resume_lines_json": resume_lines_json,
                "cover_letter_lines_json": cover_letter_lines_json,
                "blocked_lines_json": blocked_lines_json,
                "facts_json": facts_json,
                "cover_letter_greeting": cover_letter_greeting,
                "cover_letter_closing": cover_letter_closing,
                "ats_before": ats_before,
                "ats_after": ats_after,
                "matched_keywords_before": matched_keywords_before,
                "missing_keywords_before": missing_keywords_before,
                "matched_keywords_after": matched_keywords_after,
                "missing_keywords_after": missing_keywords_after,
                "missing_required_after": missing_required_after,
                "missing_preferred_after": missing_preferred_after,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "used_fallback": used_fallback,
                "fallback_reason": fallback_reason,
                "structured_resume_json": structured_resume_json,
                "no_improvement_possible": no_improvement_possible,
                "status_message": status_message,
                "first_pass_failure_rate": first_pass_failure_rate,
                "ats_alias_before": ats_alias_before,
                "ats_alias_after": ats_alias_after,
                "matched_count_before": matched_count_before,
                "matched_count_after": matched_count_after,
                "total_keywords_count": total_keywords_count,
                "alias_matched_count_before": alias_matched_count_before,
                "alias_matched_count_after": alias_matched_count_after,
                "newly_matched_keywords": newly_matched_keywords,
                "alias_matched_before": alias_matched_before,
                "alias_matched_after": alias_matched_after,
                "alias_missing_after": alias_missing_after,
                "updated_at": now,
            },
        ).returning(TailoredDocument)
        row = (
            await self.session.execute(
                upsert,
                execution_options={"populate_existing": True},
            )
        ).scalar_one()
        await self.session.flush()
        return row

    async def count_daily_tailor_generations(self, user_id: UUID) -> int:
        """Count non-cached tailoring generations for user_id in trailing 24 hours."""
        cutoff = datetime.now(UTC) - timedelta(hours=24)
        stmt = select(func.count(AuditEvent.id)).where(
            AuditEvent.user_id == user_id,
            AuditEvent.event == "tailoring_generated",
            AuditEvent.created_at >= cutoff,
        )
        return int((await self.session.execute(stmt)).scalar_one() or 0)

    async def record_tailor_audit_event(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        blocked_count: int,
        used_fallback: bool,
    ) -> None:
        """Append non-PII audit_events entry for per-user rate limit & audit trail."""
        self.session.add(
            AuditEvent(
                user_id=user_id,
                event="tailoring_generated",
                meta_json={
                    "job_id": str(job_id),
                    "blocked_count": int(blocked_count),
                    "used_fallback": bool(used_fallback),
                },
            )
        )
        await self.session.flush()

    async def delete_for_user_job(self, *, user_id: UUID, job_id: UUID) -> int:
        """Optional helper removing tailored docs for one job."""
        res = await self.session.execute(
            delete(TailoredDocument).where(
                TailoredDocument.user_id == user_id,
                TailoredDocument.job_id == job_id,
            )
        )
        await self.session.flush()
        return int(getattr(res, "rowcount", 0) or 0)
