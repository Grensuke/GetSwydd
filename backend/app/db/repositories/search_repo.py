"""PostgreSQL repository for fast job search execution and saved_searches CRUD."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.db.models.job import Job
from app.db.models.match import UserJobStatus
from app.db.models.preference import Preference
from app.db.models.profile import Profile, ProfileSkill
from app.db.models.search import SavedSearch
from app.db.models.user import AuditEvent, User
from app.db.repositories.job_scope import visible_jobs_filter
from app.schemas.match import JobActionStatus
from app.schemas.search import SearchFilters


@dataclass(frozen=True, slots=True)
class UserSearchContext:
    """Loaded confirmed profile, skills, preferences, and job statuses for ranking."""

    profile: Profile | None
    profile_skills: list[ProfileSkill]
    profile_skill_names: list[str]
    profile_embedding: list[float] | None
    graduation_year: int | None
    preference: Preference | None
    statuses_by_job_id: dict[UUID, JobActionStatus]


@dataclass(frozen=True, slots=True)
class ActiveSavedSearchRecord:
    """Active saved search paired with owner user context and optional preference."""

    saved_search: SavedSearch
    user: User
    preference: Preference | None


class SearchRepository:
    """Scoped SQL queries for natural-language search, saved searches, and alert runs."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def count_active_visible_jobs(self, user_id: UUID) -> int:
        """Count active shared + owner-private jobs visible to user_id."""
        stmt = select(func.count(Job.id)).where(
            visible_jobs_filter(user_id),
            Job.is_active.is_(True),
        )
        return int((await self.session.execute(stmt)).scalar_one() or 0)

    async def load_user_search_context(self, user_id: UUID) -> UserSearchContext:
        """Load active confirmed profile (if any), preferences, and user_job_status map."""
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
        skill_names: list[str] = []
        profile_embedding: list[float] | None = None
        grad_year: int | None = None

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
            skill_names = [
                (sk.normalized_name or sk.raw_name or "").strip()
                for sk in skills
                if (sk.normalized_name or sk.raw_name or "").strip()
            ]
            if profile.embedding is not None:
                profile_embedding = [float(x) for x in profile.embedding]
            raw_grad = (profile.profile_json or {}).get("graduation_year")
            if isinstance(raw_grad, int):
                grad_year = raw_grad

        preference = (
            await self.session.execute(select(Preference).where(Preference.user_id == user_id))
        ).scalar_one_or_none()

        status_rows = (
            await self.session.execute(
                select(UserJobStatus.job_id, UserJobStatus.status).where(
                    UserJobStatus.user_id == user_id
                )
            )
        ).all()
        statuses: dict[UUID, JobActionStatus] = {
            jid: cast(JobActionStatus, st)
            for jid, st in status_rows
            if st in {"new", "saved", "dismissed", "applied"}
        }
        return UserSearchContext(
            profile=profile,
            profile_skills=skills,
            profile_skill_names=skill_names,
            profile_embedding=profile_embedding,
            graduation_year=grad_year,
            preference=preference,
            statuses_by_job_id=statuses,
        )

    async def list_searchable_jobs(
        self,
        *,
        user_id: UUID,
        filters: SearchFilters,
        profile_embedding: Sequence[float] | None,
        first_seen_after: datetime | None = None,
    ) -> list[tuple[Job, float | None]]:
        """Query lightweight job columns + SQL pgvector cosine distance cleanly."""
        if profile_embedding is not None:
            sem_expr = case(
                (
                    Job.embedding.is_not(None),
                    1.0 - Job.embedding.cosine_distance(profile_embedding),
                ),
                else_=None,
            ).label("sem_cos")
        else:
            sem_expr = case((Job.id.is_(None), 0.0), else_=None).label("sem_cos")

        stmt = (
            select(Job, sem_expr)
            .options(
                load_only(
                    Job.id,
                    Job.title,
                    Job.company,
                    Job.location,
                    Job.location_raw,
                    Job.country,
                    Job.is_remote,
                    Job.opportunity_type,
                    Job.description_text,
                    Job.description_truncated,
                    Job.apply_url,
                    Job.source_attribution,
                    Job.origin,
                    Job.source_label,
                    Job.visibility,
                    Job.posted_at,
                    Job.first_seen_at,
                    Job.deadline,
                    Job.deadline_source,
                    Job.deadline_confidence,
                    Job.stipend_min,
                    Job.stipend_max,
                    Job.salary_min,
                    Job.salary_max,
                    Job.currency,
                    Job.compensation_period,
                    Job.required_skills,
                    Job.preferred_skills,
                )
            )
            .where(visible_jobs_filter(user_id), Job.is_active.is_(True))
        )

        if filters.opportunity_type is not None:
            stmt = stmt.where(Job.opportunity_type == filters.opportunity_type)
        if filters.remote_only is True:
            stmt = stmt.where(Job.is_remote.is_(True))
        elif filters.remote_only is False:
            stmt = stmt.where(Job.is_remote.is_(False))
        if first_seen_after is not None:
            stmt = stmt.where(Job.first_seen_at > first_seen_after)

        stmt = stmt.order_by(Job.posted_at.desc().nullslast(), Job.first_seen_at.desc())
        rows = (await self.session.execute(stmt)).all()
        return [(job, float(cos) if cos is not None else None) for job, cos in rows]

    async def count_recent_search_parse_tokens(self, *, since_utc: datetime) -> int:
        """Sum tokens logged for anonymous search parse within rolling 24h window."""
        from app.db.models.profile import LLMCall

        token_total = LLMCall.input_tokens + LLMCall.output_tokens
        stmt = select(func.coalesce(func.sum(token_total), 0)).where(
            LLMCall.purpose == "nl_search_parse",
            LLMCall.created_at >= since_utc,
        )
        return int((await self.session.execute(stmt)).scalar_one() or 0)

    # --- Saved searches CRUD (strictly owner-scoped) ---

    async def list_saved_searches(self, user_id: UUID) -> list[SavedSearch]:
        """Return saved searches owned by user_id ordered newest first."""
        stmt = (
            select(SavedSearch)
            .where(SavedSearch.user_id == user_id)
            .order_by(SavedSearch.created_at.desc())
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def count_saved_searches(self, user_id: UUID) -> int:
        """Count total saved searches owned by user_id."""
        stmt = select(func.count(SavedSearch.id)).where(SavedSearch.user_id == user_id)
        return int((await self.session.execute(stmt)).scalar_one() or 0)

    async def create_saved_search(
        self,
        *,
        user_id: UUID,
        name: str,
        query_text: str,
        filters_json: dict[str, Any],
        last_run_at: datetime,
    ) -> SavedSearch:
        """Insert a new active saved search owned by user_id."""
        row = SavedSearch(
            user_id=user_id,
            name=name,
            query_text=query_text,
            filters_json=filters_json,
            is_active=True,
            last_run_at=last_run_at,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def get_saved_search(self, *, user_id: UUID, search_id: UUID) -> SavedSearch | None:
        """Fetch one saved search strictly scoped to user_id (None on IDOR)."""
        stmt = select(SavedSearch).where(
            SavedSearch.id == search_id,
            SavedSearch.user_id == user_id,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def delete_saved_search(self, *, user_id: UUID, search_id: UUID) -> bool:
        """Delete one saved search strictly owned by user_id."""
        res = await self.session.execute(
            delete(SavedSearch)
            .where(SavedSearch.id == search_id, SavedSearch.user_id == user_id)
            .returning(SavedSearch.id)
        )
        return res.scalar_one_or_none() is not None

    async def list_active_saved_searches_with_users(
        self,
        *,
        user_id: UUID | None = None,
    ) -> list[ActiveSavedSearchRecord]:
        """List active saved searches paired with active User owners & optional Preference."""
        stmt = (
            select(SavedSearch, User, Preference)
            .join(User, User.id == SavedSearch.user_id)
            .outerjoin(Preference, Preference.user_id == User.id)
            .where(SavedSearch.is_active.is_(True), User.is_active.is_(True))
            .order_by(SavedSearch.user_id.asc(), SavedSearch.created_at.asc())
        )
        if user_id is not None:
            stmt = stmt.where(SavedSearch.user_id == user_id)
        rows = (await self.session.execute(stmt)).all()
        return [
            ActiveSavedSearchRecord(saved_search=ss, user=u, preference=pref)
            for ss, u, pref in rows
        ]

    async def mark_saved_search_run(self, *, search_id: UUID, run_at: datetime) -> None:
        """Advance last_run_at checkpoint on a saved search."""
        await self.session.execute(
            update(SavedSearch).where(SavedSearch.id == search_id).values(last_run_at=run_at)
        )

    async def add_audit_event(
        self,
        *,
        user_id: UUID,
        event: str,
        meta_json: dict[str, Any] | None = None,
    ) -> None:
        """Persist non-PII search/saved-search audit event."""
        self.session.add(AuditEvent(user_id=user_id, event=event, meta_json=meta_json or {}))
        await self.session.flush()
