"""Database repository for match_runs, matches, user_job_status, and rolling 24h usage."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import CursorResult, and_, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.db.models.job import Job
from app.db.models.match import Match, MatchRun, UserJobStatus
from app.db.models.preference import Preference
from app.db.models.profile import LLMCall, Profile, ProfileSkill
from app.db.models.user import User
from app.db.repositories.job_scope import visible_jobs_filter


@dataclass(frozen=True, slots=True)
class MatchWriteRecord:
    """Normalized match row payload ready for upsert into matches."""

    job_id: UUID
    skill_overlap_score: float
    semantic_score: float | None
    candidate_score: float
    llm_fit_score: float | None
    final_score: float
    llm_reranked: bool
    llm_unavailable_reason: str | None
    matched_skills: list[str]
    missing_skills: list[str]
    reasons: list[str]
    red_flags: list[str]
    priority: str
    rerank_cache_key: str | None
    rerank_provider: str | None
    rerank_model: str | None


class MatchRepository:
    """Async PostgreSQL repository for M7 matching state scoped cleanly by user_id."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def recover_stuck_match_runs(self, *, now: datetime) -> int:
        """Mark stale queued or running match_runs as failed on backend startup."""
        res = await self.session.execute(
            update(MatchRun)
            .where(MatchRun.status.in_(["queued", "running"]))
            .values(
                status="failed",
                error_code="MATCH_RUN_INTERRUPTED",
                error_message="Match run interrupted by server restart.",
                finished_at=now,
                updated_at=now,
            )
        )
        await self.session.flush()
        return int(res.rowcount or 0) if isinstance(res, CursorResult) else 0

    async def get_provider_rolling_24h_tokens(
        self,
        *,
        provider: str,
        now: datetime | None = None,
    ) -> tuple[int, int]:
        """Return summed (total_tokens, call_count) logged for provider over rolling 24h."""
        ref_now = now or datetime.now(UTC)
        window_start = ref_now - timedelta(hours=24)
        stmt = select(
            func.coalesce(func.sum(LLMCall.input_tokens + LLMCall.output_tokens), 0),
            func.count(LLMCall.id),
        ).where(
            LLMCall.provider == provider,
            LLMCall.success.is_(True),
            LLMCall.created_at >= window_start,
        )
        row = (await self.session.execute(stmt)).one()
        return int(row[0] or 0), int(row[1] or 0)

    async def get_user_daily_rerank_usage(
        self,
        *,
        user_id: UUID,
        since_utc: datetime,
    ) -> tuple[int, int]:
        """Return (reranked_calls_count, llm_tokens_used) for user since window start."""
        stmt = select(
            func.coalesce(func.sum(MatchRun.reranked_count), 0),
            func.coalesce(func.sum(MatchRun.llm_tokens_used), 0),
        ).where(
            MatchRun.user_id == user_id,
            MatchRun.started_at >= since_utc,
        )
        row = (await self.session.execute(stmt)).one()
        return int(row[0] or 0), int(row[1] or 0)

    async def create_match_run(
        self,
        *,
        user_id: UUID,
        profile_id: UUID | None,
        trigger: str,
        status: str = "queued",
        started_at: datetime | None = None,
    ) -> MatchRun:
        """Insert a new match_runs ledger entry."""
        now = started_at or datetime.now(UTC)
        row = MatchRun(
            user_id=user_id,
            profile_id=profile_id,
            trigger=trigger,
            status=status,
            started_at=now,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def get_match_run_for_user(self, *, run_id: UUID, user_id: UUID) -> MatchRun | None:
        """Fetch a single match_runs row scoped strictly by user_id."""
        stmt = select(MatchRun).where(MatchRun.id == run_id, MatchRun.user_id == user_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_latest_match_run_for_user(self, *, user_id: UUID) -> MatchRun | None:
        """Fetch the most recent match_runs entry for the authenticated user."""
        stmt = (
            select(MatchRun)
            .where(MatchRun.user_id == user_id)
            .order_by(MatchRun.started_at.desc(), MatchRun.created_at.desc())
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def update_match_run(
        self,
        *,
        run_id: UUID,
        values: dict[str, Any],
    ) -> None:
        """Update stats/status on a match_runs ledger row."""
        await self.session.execute(
            update(MatchRun)
            .where(MatchRun.id == run_id)
            .values(**values, updated_at=datetime.now(UTC))
        )
        await self.session.flush()

    async def load_user_matching_context(
        self, *, user_id: UUID
    ) -> tuple[User | None, Profile | None, list[ProfileSkill], Preference | None]:
        """Load user, active confirmed profile, skills, and preferences."""
        user = (
            await self.session.execute(select(User).where(User.id == user_id))
        ).scalar_one_or_none()
        profile = (
            await self.session.execute(
                select(Profile).where(
                    Profile.user_id == user_id,
                    Profile.is_active.is_(True),
                    Profile.confirmed_by_user.is_(True),
                )
            )
        ).scalar_one_or_none()
        skills: list[ProfileSkill] = []
        if profile is not None:
            skills = list(
                (
                    await self.session.execute(
                        select(ProfileSkill).where(ProfileSkill.profile_id == profile.id)
                    )
                )
                .scalars()
                .all()
            )
        pref = (
            await self.session.execute(select(Preference).where(Preference.user_id == user_id))
        ).scalar_one_or_none()
        return user, profile, skills, pref

    async def list_active_jobs(self, *, user_id: UUID | None = None) -> list[Job]:
        """Load currently active job postings visible strictly to user_id."""
        stmt = select(Job).where(Job.is_active.is_(True), visible_jobs_filter(user_id))
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_user_job_statuses_map(self, *, user_id: UUID) -> dict[UUID, str]:
        """Return {job_id: status} map for the authenticated user."""
        rows = (
            await self.session.execute(
                select(UserJobStatus.job_id, UserJobStatus.status).where(
                    UserJobStatus.user_id == user_id
                )
            )
        ).all()
        return {row[0]: str(row[1]) for row in rows}

    async def get_cached_reranks_for_profile(
        self,
        *,
        user_id: UUID,
        profile_id: UUID,
    ) -> dict[str, Match]:
        """Return {rerank_cache_key: Match} for previously LLM-reranked rows of this profile."""
        stmt = select(Match).where(
            Match.user_id == user_id,
            Match.profile_id == profile_id,
            Match.llm_reranked.is_(True),
            Match.rerank_cache_key.is_not(None),
        )
        rows = (await self.session.execute(stmt)).scalars().all()
        return {row.rerank_cache_key: row for row in rows if row.rerank_cache_key}

    async def sync_profile_matches(
        self,
        *,
        user_id: UUID,
        profile_id: UUID,
        run_id: UUID,
        records: Sequence[MatchWriteRecord],
    ) -> int:
        """Upsert passing match rows on (profile_id, job_id) and prune non-passing/inactive rows."""
        now = datetime.now(UTC)
        if records:
            payloads = [
                {
                    "user_id": user_id,
                    "profile_id": profile_id,
                    "job_id": rec.job_id,
                    "run_id": run_id,
                    "skill_overlap_score": rec.skill_overlap_score,
                    "semantic_score": rec.semantic_score,
                    "candidate_score": rec.candidate_score,
                    "llm_fit_score": rec.llm_fit_score,
                    "final_score": rec.final_score,
                    "llm_reranked": rec.llm_reranked,
                    "llm_unavailable_reason": rec.llm_unavailable_reason,
                    "matched_skills": list(rec.matched_skills),
                    "missing_skills": list(rec.missing_skills),
                    "reasons": list(rec.reasons),
                    "red_flags": list(rec.red_flags),
                    "priority": rec.priority,
                    "rerank_cache_key": rec.rerank_cache_key,
                    "rerank_provider": rec.rerank_provider,
                    "rerank_model": rec.rerank_model,
                    "updated_at": now,
                }
                for rec in records
            ]
            insert_stmt = pg_insert(Match).values(payloads)
            upsert_stmt = insert_stmt.on_conflict_do_update(
                constraint="uq_matches_profile_job",
                set_={
                    "run_id": insert_stmt.excluded.run_id,
                    "skill_overlap_score": insert_stmt.excluded.skill_overlap_score,
                    "semantic_score": insert_stmt.excluded.semantic_score,
                    "candidate_score": insert_stmt.excluded.candidate_score,
                    "llm_fit_score": insert_stmt.excluded.llm_fit_score,
                    "final_score": insert_stmt.excluded.final_score,
                    "llm_reranked": insert_stmt.excluded.llm_reranked,
                    "llm_unavailable_reason": insert_stmt.excluded.llm_unavailable_reason,
                    "matched_skills": insert_stmt.excluded.matched_skills,
                    "missing_skills": insert_stmt.excluded.missing_skills,
                    "reasons": insert_stmt.excluded.reasons,
                    "red_flags": insert_stmt.excluded.red_flags,
                    "priority": insert_stmt.excluded.priority,
                    "rerank_cache_key": insert_stmt.excluded.rerank_cache_key,
                    "rerank_provider": insert_stmt.excluded.rerank_provider,
                    "rerank_model": insert_stmt.excluded.rerank_model,
                    "updated_at": now,
                },
            )
            await self.session.execute(upsert_stmt)

        passing_ids = [rec.job_id for rec in records]
        del_stmt = delete(Match).where(
            Match.user_id == user_id,
            Match.profile_id == profile_id,
        )
        if passing_ids:
            del_stmt = del_stmt.where(Match.job_id.notin_(passing_ids))
        await self.session.execute(del_stmt)
        await self.session.flush()
        return len(records)

    async def upsert_single_match(
        self,
        *,
        user_id: UUID,
        profile_id: UUID,
        rec: MatchWriteRecord,
        run_id: UUID | None = None,
    ) -> None:
        """Upsert one Match row on (profile_id, job_id) without pruning sibling matches."""
        now = datetime.now(UTC)
        payload = {
            "user_id": user_id,
            "profile_id": profile_id,
            "job_id": rec.job_id,
            "run_id": run_id,
            "skill_overlap_score": rec.skill_overlap_score,
            "semantic_score": rec.semantic_score,
            "candidate_score": rec.candidate_score,
            "llm_fit_score": rec.llm_fit_score,
            "final_score": rec.final_score,
            "llm_reranked": rec.llm_reranked,
            "llm_unavailable_reason": rec.llm_unavailable_reason,
            "matched_skills": list(rec.matched_skills),
            "missing_skills": list(rec.missing_skills),
            "reasons": list(rec.reasons),
            "red_flags": list(rec.red_flags),
            "priority": rec.priority,
            "rerank_cache_key": rec.rerank_cache_key,
            "rerank_provider": rec.rerank_provider,
            "rerank_model": rec.rerank_model,
            "updated_at": now,
        }
        insert_stmt = pg_insert(Match).values(payload)
        upsert_stmt = insert_stmt.on_conflict_do_update(
            constraint="uq_matches_profile_job",
            set_={
                "run_id": insert_stmt.excluded.run_id,
                "skill_overlap_score": insert_stmt.excluded.skill_overlap_score,
                "semantic_score": insert_stmt.excluded.semantic_score,
                "candidate_score": insert_stmt.excluded.candidate_score,
                "llm_fit_score": insert_stmt.excluded.llm_fit_score,
                "final_score": insert_stmt.excluded.final_score,
                "llm_reranked": insert_stmt.excluded.llm_reranked,
                "llm_unavailable_reason": insert_stmt.excluded.llm_unavailable_reason,
                "matched_skills": insert_stmt.excluded.matched_skills,
                "missing_skills": insert_stmt.excluded.missing_skills,
                "reasons": insert_stmt.excluded.reasons,
                "red_flags": insert_stmt.excluded.red_flags,
                "priority": insert_stmt.excluded.priority,
                "rerank_cache_key": insert_stmt.excluded.rerank_cache_key,
                "rerank_provider": insert_stmt.excluded.rerank_provider,
                "rerank_model": insert_stmt.excluded.rerank_model,
                "updated_at": now,
            },
        )
        await self.session.execute(upsert_stmt)
        await self.session.flush()

    async def list_matches_for_user(
        self,
        *,
        user_id: UUID,
        profile_id: UUID,
        limit: int = 20,
        offset: int = 0,
        priority: str | None = None,
        opportunity_type: str | None = None,
        min_score: float | None = None,
    ) -> tuple[list[tuple[Match, Job, str]], int]:
        """List ranked matches with non-mixed Tier 1 (llm_reranked) before Tier 2 ordering."""
        base_filters = [
            Match.user_id == user_id,
            Match.profile_id == profile_id,
            Job.is_active.is_(True),
            visible_jobs_filter(user_id),
            or_(
                UserJobStatus.status.is_(None),
                UserJobStatus.status.notin_(["dismissed", "applied"]),
            ),
        ]
        if priority:
            base_filters.append(Match.priority == priority)
        if opportunity_type:
            base_filters.append(Job.opportunity_type == opportunity_type)
        if min_score is not None:
            base_filters.append(Match.final_score >= min_score)

        join_cond = and_(
            UserJobStatus.job_id == Match.job_id,
            UserJobStatus.user_id == user_id,
        )
        count_stmt = (
            select(func.count(Match.id))
            .select_from(Match)
            .join(Job, Job.id == Match.job_id)
            .outerjoin(UserJobStatus, join_cond)
            .where(*base_filters)
        )
        total = int((await self.session.execute(count_stmt)).scalar_one() or 0)

        rows_stmt = (
            select(Match, Job, UserJobStatus.status)
            .join(Job, Job.id == Match.job_id)
            .outerjoin(UserJobStatus, join_cond)
            .where(*base_filters)
            .order_by(
                Match.llm_reranked.desc(),
                Match.final_score.desc(),
                Match.candidate_score.desc(),
                Job.posted_at.desc().nulls_last(),
                Match.job_id.asc(),
            )
            .limit(limit)
            .offset(offset)
        )
        raw_rows = (await self.session.execute(rows_stmt)).all()
        items = [(row[0], row[1], str(row[2] or "new")) for row in raw_rows]
        return items, total

    async def get_job_detail_for_user(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        active_profile_id: UUID | None,
    ) -> tuple[Job, str, Match | None] | None:
        """Fetch public job plus user-scoped status and active-profile match details."""
        job = (
            await self.session.execute(
                select(Job).where(Job.id == job_id, visible_jobs_filter(user_id))
            )
        ).scalar_one_or_none()
        if job is None:
            return None
        status_row = (
            await self.session.execute(
                select(UserJobStatus.status).where(
                    UserJobStatus.user_id == user_id,
                    UserJobStatus.job_id == job_id,
                )
            )
        ).scalar_one_or_none()
        match_row: Match | None = None
        if active_profile_id is not None:
            match_row = (
                await self.session.execute(
                    select(Match).where(
                        Match.user_id == user_id,
                        Match.profile_id == active_profile_id,
                        Match.job_id == job_id,
                    )
                )
            ).scalar_one_or_none()
        return job, str(status_row or "new"), match_row

    async def upsert_user_job_status(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        status: str,
    ) -> UserJobStatus:
        """Upsert persistent user job state (saved/dismissed/applied/new) cleanly."""
        visible_job_id = (
            await self.session.execute(
                select(Job.id).where(Job.id == job_id, visible_jobs_filter(user_id))
            )
        ).scalar_one_or_none()
        if visible_job_id is None:
            raise NotFoundError("Job posting not found.")
        now = datetime.now(UTC)
        stmt = (
            pg_insert(UserJobStatus)
            .values(
                user_id=user_id,
                job_id=job_id,
                status=status,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_update(
                index_elements=[UserJobStatus.user_id, UserJobStatus.job_id],
                set_={"status": status, "updated_at": now},
            )
        )
        await self.session.execute(stmt)
        if status in {"dismissed", "applied"}:
            await self.session.execute(
                delete(Match).where(Match.user_id == user_id, Match.job_id == job_id)
            )
        from app.db.repositories.tracker_repo import sync_tracker_stage_on_status_change

        await sync_tracker_stage_on_status_change(
            self.session,
            user_id=user_id,
            job_id=job_id,
            next_status=status,
            now=now,
            source_action="status_update",
        )
        row = (
            await self.session.execute(
                select(UserJobStatus).where(
                    UserJobStatus.user_id == user_id,
                    UserJobStatus.job_id == job_id,
                )
            )
        ).scalar_one()
        await self.session.flush()
        return row

    async def list_user_jobs_by_status(
        self,
        *,
        user_id: UUID,
        statuses: Sequence[str],
        active_profile_id: UUID | None,
    ) -> list[tuple[UserJobStatus, Job, Match | None]]:
        """Query /saved and Applied strictly from user_job_status JOIN jobs (+ optional Match)."""
        match_join = (
            and_(
                Match.job_id == UserJobStatus.job_id,
                Match.user_id == user_id,
                Match.profile_id == active_profile_id,
            )
            if active_profile_id is not None
            else and_(Match.job_id == UserJobStatus.job_id, Match.id.is_(None))
        )
        stmt = (
            select(UserJobStatus, Job, Match)
            .join(Job, Job.id == UserJobStatus.job_id)
            .outerjoin(Match, match_join)
            .where(
                UserJobStatus.user_id == user_id,
                UserJobStatus.status.in_(list(statuses)),
                visible_jobs_filter(user_id),
            )
            .order_by(UserJobStatus.updated_at.desc())
        )
        return [(row[0], row[1], row[2]) for row in (await self.session.execute(stmt)).all()]

    async def list_active_confirmed_user_ids(
        self,
        *,
        skip_email_domains: set[str] | None = None,
    ) -> list[UUID]:
        """Return active user IDs with an active confirmed profile, excluding dev test domains."""
        stmt = (
            select(Profile.user_id)
            .join(User, User.id == Profile.user_id)
            .where(
                User.is_active.is_(True),
                Profile.is_active.is_(True),
                Profile.confirmed_by_user.is_(True),
            )
            .distinct()
        )
        if skip_email_domains:
            normalized = [d.strip().lstrip("@").lower() for d in skip_email_domains if d.strip()]
            if normalized:
                stmt = stmt.where(~func.lower(func.split_part(User.email, "@", 2)).in_(normalized))
        return list((await self.session.execute(stmt)).scalars().all())
