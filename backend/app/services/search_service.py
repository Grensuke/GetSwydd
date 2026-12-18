"""Application service orchestrating NL query parsing, ranked search, and saved searches."""

import time
from datetime import UTC, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import NotFoundError, ValidationDomainError
from app.db.models.search import SavedSearch
from app.db.repositories.profile_repo import ProfileRepository
from app.db.repositories.search_repo import SearchRepository
from app.llm.router import LLMRouter
from app.schemas.match import ApplyPriority
from app.schemas.search import (
    ParsedQuery,
    SavedSearchCreateRequest,
    SavedSearchListResponse,
    SavedSearchPublic,
    SavedSearchUpdateRequest,
    SearchExecuteRequest,
    SearchExecuteResponse,
    SearchFilters,
    SearchResultItem,
)
from app.search.engine import rank_search_candidates
from app.search.parser import get_default_query_parser

_SEARCH_OVERRIDE_NOTE = (
    "Showing results matching your search filters — saved feed preferences are "
    "overridden for this search without changing your settings."
)


def _to_saved_public(row: SavedSearch) -> SavedSearchPublic:
    return SavedSearchPublic(
        id=row.id,
        name=row.name,
        query_text=row.query_text,
        filters=SearchFilters.model_validate(row.filters_json or {}),
        is_active=row.is_active,
        last_run_at=row.last_run_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class SearchService:
    """Orchestrate NL search parse, sub-3s pgvector job ranking, and saved_searches CRUD."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        router_override: LLMRouter | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.router_override = router_override

    async def parse_query(self, *, user_id: UUID, query: str) -> ParsedQuery:
        """Parse NL query deterministically first, using anonymous LLM on unresolved spans."""
        del user_id  # Intentionally unused: anonymous parser sees zero user identifiers.
        async with self.session_factory() as db:
            p_repo = ProfileRepository(db)
            s_repo = SearchRepository(db)
            router = self.router_override or LLMRouter(self.settings, profile_repo=p_repo)
            parser = get_default_query_parser(self.settings, router=router)

            async def _check_db_budget(est_tokens: int) -> bool:
                since = datetime.now(UTC) - timedelta(hours=24)
                used = await s_repo.count_recent_search_parse_tokens(since_utc=since)
                return (used + est_tokens) <= self.settings.search_parse_daily_llm_tokens

            result = await parser.parse(query, allow_llm=True, token_budget_check=_check_db_budget)
            await db.commit()
            return result

    async def execute_search(
        self,
        *,
        user_id: UUID,
        payload: SearchExecuteRequest,
    ) -> SearchExecuteResponse:
        """Run filtered search ranked by personalized fit and deterministic query relevance."""
        t0 = time.perf_counter()
        tz = ZoneInfo(self.settings.default_timezone)
        today_ist = datetime.now(UTC).astimezone(tz).date()

        async with self.session_factory() as db:
            s_repo = SearchRepository(db)
            u_ctx = await s_repo.load_user_search_context(user_id)
            active_pool = await s_repo.count_active_visible_jobs(user_id)
            candidates = await s_repo.list_searchable_jobs(
                user_id=user_id,
                filters=payload.filters,
                profile_embedding=u_ctx.profile_embedding,
            )

        ranked = rank_search_candidates(
            candidates=candidates,
            filters=payload.filters,
            user_ctx=u_ctx,
            settings=self.settings,
            today_ist=today_ist,
            exclude_dismissed=True,
        )
        total = len(ranked)
        page = ranked[payload.offset : payload.offset + payload.limit]

        items = [
            SearchResultItem(
                job_id=r.job.id,
                title=r.job.title,
                company=r.job.company,
                location=r.job.location,
                location_raw=r.job.location_raw,
                is_remote=r.job.is_remote,
                opportunity_type=r.job.opportunity_type,
                stipend_min=r.job.stipend_min,
                stipend_max=r.job.stipend_max,
                salary_min=r.job.salary_min,
                salary_max=r.job.salary_max,
                currency=r.job.currency,
                compensation_period=r.job.compensation_period,
                apply_url=r.job.apply_url,
                source_attribution=r.job.source_attribution,
                origin=r.job.origin,
                source_label=r.job.source_label,
                visibility=r.job.visibility,
                deadline=r.job.deadline,
                deadline_source=r.job.deadline_source,
                posted_at=r.job.posted_at,
                match_score=r.match_score,
                skill_overlap_score=r.skill_overlap_score,
                semantic_score=r.semantic_score,
                query_relevance=r.query_relevance,
                priority=r.priority,
                reasons=r.reasons,
                matched_skills=r.matched_skills,
                missing_skills=r.missing_skills,
                red_flags=r.red_flags,
                user_status=u_ctx.statuses_by_job_id.get(r.job.id),
            )
            for r in page
        ]
        latency_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
        override_note = (
            _SEARCH_OVERRIDE_NOTE
            if u_ctx.profile is not None
            else (
                "Upload and confirm your resume profile in Onboarding/Profile for "
                "personalized fit scores. " + _SEARCH_OVERRIDE_NOTE
            )
        )
        return SearchExecuteResponse(
            items=items,
            total=total,
            active_job_pool_size=active_pool,
            has_confirmed_profile=u_ctx.profile is not None,
            overrides_preferences=True,
            override_note=override_note,
            latency_ms=latency_ms,
            filters=payload.filters,
        )

    async def list_saved_searches(self, *, user_id: UUID) -> SavedSearchListResponse:
        """List saved searches owned by user_id."""
        async with self.session_factory() as db:
            rows = await SearchRepository(db).list_saved_searches(user_id)
            return SavedSearchListResponse(
                items=[_to_saved_public(r) for r in rows],
                max_saved_searches=self.settings.saved_search_max_per_user,
            )

    async def create_saved_search(
        self,
        *,
        user_id: UUID,
        payload: SavedSearchCreateRequest,
    ) -> SavedSearchPublic:
        """Persist a new saved search enforcing per-user maximum cap."""
        now_utc = datetime.now(UTC)
        clean_name = payload.name.strip()
        if not clean_name:
            raise ValidationDomainError("Saved search name cannot be empty.")

        async with self.session_factory() as db, db.begin():
            repo = SearchRepository(db)
            current = await repo.count_saved_searches(user_id)
            cap = self.settings.saved_search_max_per_user
            if current >= cap:
                raise ValidationDomainError(
                    f"You can keep up to {cap} saved searches. Delete an older search first.",
                    code="SAVED_SEARCH_LIMIT_REACHED",
                )
            row = await repo.create_saved_search(
                user_id=user_id,
                name=clean_name,
                query_text=payload.query_text.strip(),
                filters_json=payload.filters.model_dump(mode="json"),
                last_run_at=now_utc,
            )
            await repo.add_audit_event(
                user_id=user_id,
                event="saved_search_created",
                meta_json={"saved_search_id": str(row.id)},
            )
            return _to_saved_public(row)

    async def update_saved_search(
        self,
        *,
        user_id: UUID,
        search_id: UUID,
        payload: SavedSearchUpdateRequest,
    ) -> SavedSearchPublic:
        """Update name, query/filters, or active flag strictly for owner user_id."""
        async with self.session_factory() as db, db.begin():
            repo = SearchRepository(db)
            row = await repo.get_saved_search(user_id=user_id, search_id=search_id)
            if row is None:
                raise NotFoundError("Saved search not found.")
            if payload.name is not None:
                cleaned = payload.name.strip()
                if not cleaned:
                    raise ValidationDomainError("Saved search name cannot be empty.")
                row.name = cleaned
            if payload.query_text is not None:
                row.query_text = payload.query_text.strip()
            if payload.filters is not None:
                row.filters_json = payload.filters.model_dump(mode="json")
            if payload.is_active is not None:
                row.is_active = payload.is_active
            await repo.add_audit_event(
                user_id=user_id,
                event="saved_search_updated",
                meta_json={"saved_search_id": str(row.id)},
            )
            await db.flush()
            await db.refresh(row)
            return _to_saved_public(row)

    async def delete_saved_search(self, *, user_id: UUID, search_id: UUID) -> None:
        """Delete a saved search strictly owned by user_id."""
        async with self.session_factory() as db, db.begin():
            repo = SearchRepository(db)
            deleted = await repo.delete_saved_search(user_id=user_id, search_id=search_id)
            if not deleted:
                raise NotFoundError("Saved search not found.")
            await repo.add_audit_event(
                user_id=user_id,
                event="saved_search_deleted",
                meta_json={"saved_search_id": str(search_id)},
            )


# Keep ApplyPriority imported for type-check clarity where schema coercion narrows Literal.
_PRIORITY_VALUES: tuple[ApplyPriority, ...] = ("apply_soon", "good_fit", "ok")
