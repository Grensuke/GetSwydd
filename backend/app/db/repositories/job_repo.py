"""Database repository for job sources, global jobs, and pipeline runs."""

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    CursorResult,
    Integer,
    case,
    cast,
    delete,
    func,
    or_,
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession

if TYPE_CHECKING:
    from app.jobs.enrich import JobEnrichmentOutcome

from app.db.models.job import Job, JobSource, PipelineRun
from app.db.models.match import Match, UserJobStatus
from app.db.models.notification import Notification
from app.db.models.profile import LLMCall
from app.db.models.user import AuditEvent
from app.db.repositories.job_scope import visible_jobs_filter
from app.jobs.experience import HARD_EXCLUDE_MIN_EXPERIENCE_YEARS
from app.jobs.models import NormalizedJob, get_source_priority

UpsertOutcome = Literal["inserted", "updated", "unchanged", "deduped_cross_source"]


def compute_normalized_richness(job: NormalizedJob) -> int:
    """Compute deterministic richness score for a normalized incoming job."""
    score = min(len(job.description_text), 8000) // 400
    if job.stipend_min is not None or job.salary_min is not None:
        score += 20 if not job.is_estimated else 5
    if job.deadline is not None and job.deadline_source == "source_field":
        score += 15
    if job.posted_at is not None:
        score += 5
    if job.location is not None:
        score += 5
    return score


def compute_db_job_richness(job: Job) -> int:
    """Compute deterministic richness score for an existing persisted Job row."""
    score = min(len(job.description_text), 8000) // 400
    if job.stipend_min is not None or job.salary_min is not None:
        score += 20 if not job.is_estimated else 5
    if job.deadline is not None and job.deadline_source == "source_field":
        score += 15
    if job.posted_at is not None:
        score += 5
    if job.location is not None:
        score += 5
    return score


def _is_immediately_expired(
    *,
    deadline: date | None,
    deadline_source: str,
    deadline_confidence: float | None,
    today_ist: date,
    high_conf_threshold: float,
) -> bool:
    if deadline is None or deadline >= today_ist:
        return False
    if deadline_source in {"source_field", "user_provided"}:
        return True
    return deadline_confidence is not None and deadline_confidence >= high_conf_threshold


class JobRepository:
    """Encapsulates parameterized queries for job ingestion tables."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def ensure_job_source(
        self,
        *,
        name: str,
        kind: str,
        base_url: str,
        enabled: bool = True,
        config_json: dict[str, Any] | None = None,
    ) -> JobSource:
        """Create or sync a job_sources registry row while preserving runtime status."""
        stmt = select(JobSource).where(JobSource.name == name)
        existing = (await self.session.execute(stmt)).scalar_one_or_none()
        cfg = dict(config_json or {})
        if existing is None:
            source = JobSource(
                name=name,
                kind=kind,
                base_url=base_url,
                enabled=enabled,
                config_json=cfg,
            )
            self.session.add(source)
            await self.session.flush()
            return source

        existing.kind = kind
        existing.base_url = base_url
        merged_cfg = dict(cfg)
        merged_cfg.pop("_retired", None)
        existing.config_json = merged_cfg
        # Purged sources stay disabled until explicitly unlocked via enable_source()
        if existing.purged_at is None:
            existing.enabled = enabled
        else:
            existing.enabled = False
        await self.session.flush()
        return existing

    async def retire_missing_sources(
        self,
        active_config_names: set[str],
        *,
        max_retire_ratio: float = 0.50,
        force_retire: bool = False,
    ) -> tuple[list[str], list[str]]:
        """Disable registered sources no longer present in active configuration.

        Guards against accidental mass retirement when a config file is emptied or
        severely truncated: refuses to disable ``>= 2`` sources exceeding
        ``max_retire_ratio`` (or 100% of multiple active sources) unless
        ``force_retire=True``. Returns ``(retired_names, blocked_names)``.
        """
        stmt = select(JobSource).where(
            JobSource.enabled.is_(True),
            JobSource.kind != "user_capture",
        )
        rows = list((await self.session.execute(stmt)).scalars().all())
        missing = [row for row in rows if row.name not in active_config_names]
        if not missing:
            return [], []

        active_count = len(rows)
        missing_count = len(missing)
        exceeds_ratio = missing_count >= 2 and (
            (missing_count / active_count) > max_retire_ratio or missing_count == active_count
        )
        if exceeds_ratio and not force_retire:
            return [], sorted(row.name for row in missing)

        retired: list[str] = []
        for row in missing:
            row.enabled = False
            new_cfg = dict(row.config_json or {})
            new_cfg["_retired"] = True
            row.config_json = new_cfg
            retired.append(row.name)
        await self.session.flush()
        return retired, []

    async def enable_source(self, name: str) -> JobSource | None:
        """Explicitly clear purge lock / retirement and re-enable a job source."""
        source = await self.get_source_by_name(name)
        if source is None:
            return None
        source.purged_at = None
        source.enabled = True
        cfg = dict(source.config_json or {})
        cfg.pop("_retired", None)
        source.config_json = cfg
        await self.session.flush()
        return source

    async def set_consecutive_drop_count(self, source_id: UUID, count: int) -> None:
        """Persist consecutive suspicious drop run counter for safe stale recovery."""
        await self.session.execute(
            update(JobSource)
            .where(JobSource.id == source_id)
            .values(consecutive_drop_count=max(0, count), updated_at=func.now())
        )

    async def list_sources(
        self,
        *,
        kind: str | None = None,
        name: str | None = None,
        enabled_only: bool = True,
    ) -> list[JobSource]:
        """List registered job sources ordered deterministically by kind then name."""
        stmt = select(JobSource)
        if enabled_only:
            stmt = stmt.where(JobSource.enabled.is_(True))
        if kind is not None:
            stmt = stmt.where(JobSource.kind == kind)
        if name is not None:
            stmt = stmt.where(JobSource.name == name)
        stmt = stmt.order_by(JobSource.kind.asc(), JobSource.name.asc())
        return list((await self.session.execute(stmt)).scalars().all())

    async def get_source_by_name(self, name: str) -> JobSource | None:
        """Fetch a single job_sources row by unique name."""
        stmt = select(JobSource).where(JobSource.name == name)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def record_source_success(self, source_id: UUID, finished_at: datetime) -> None:
        """Update last_success_at and clear last_error after a clean board fetch."""
        await self.session.execute(
            update(JobSource)
            .where(JobSource.id == source_id)
            .values(last_success_at=finished_at, last_error=None, updated_at=func.now())
        )

    async def record_source_error(self, source_id: UUID, error_message: str) -> None:
        """Record sanitized failure text on job_sources.last_error."""
        await self.session.execute(
            update(JobSource)
            .where(JobSource.id == source_id)
            .values(last_error=error_message[:2000], updated_at=func.now())
        )

    async def count_active_jobs_for_source(self, source_id: UUID) -> int:
        """Return count of currently active jobs belonging to source_id."""
        stmt = (
            select(func.count())
            .select_from(Job)
            .where(Job.source_id == source_id, Job.is_active.is_(True))
        )
        return int((await self.session.execute(stmt)).scalar_one())

    async def create_pipeline_run(
        self,
        *,
        kind: str,
        status: str,
        started_at: datetime,
        stats_json: dict[str, Any] | None = None,
    ) -> PipelineRun:
        """Insert a pipeline_runs audit record and flush for its generated UUID."""
        run = PipelineRun(
            kind=kind,
            status=status,
            started_at=started_at,
            stats_json=dict(stats_json or {}),
        )
        self.session.add(run)
        await self.session.flush()
        return run

    async def finish_pipeline_run(
        self,
        *,
        run_id: UUID,
        status: str,
        finished_at: datetime,
        stats_json: dict[str, Any],
    ) -> None:
        """Finalize an existing pipeline_runs row with final status and redacted stats."""
        await self.session.execute(
            update(PipelineRun)
            .where(PipelineRun.id == run_id)
            .values(
                status=status,
                finished_at=finished_at,
                stats_json=stats_json,
            )
        )

    async def upsert_job(
        self,
        *,
        source_id: UUID,
        source_kind: str,
        payload: NormalizedJob,
        seen_at: datetime,
        today_ist: date,
        high_conf_threshold: float,
    ) -> UpsertOutcome:
        """Atomically upsert one job within a per-job savepoint, enforcing cross-source dedupe."""
        async with self.session.begin_nested():
            own_stmt = (
                select(Job)
                .where(Job.source_id == source_id, Job.external_id == payload.external_id)
                .with_for_update()
            )
            existing_own = (await self.session.execute(own_stmt)).scalar_one_or_none()

            cross_stmt = (
                select(Job, JobSource.kind)
                .join(JobSource, JobSource.id == Job.source_id)
                .where(
                    visible_jobs_filter(None),
                    Job.canonical_key == payload.canonical_key,
                    Job.source_id != source_id,
                    Job.is_active.is_(True),
                )
                .with_for_update(of=Job)
            )
            cross_rows = list((await self.session.execute(cross_stmt)).all())

            incoming_rank = (
                compute_normalized_richness(payload),
                get_source_priority(source_kind),
            )
            ranked_cross = [
                (
                    row_job,
                    (compute_db_job_richness(row_job), get_source_priority(row_kind)),
                )
                for row_job, row_kind in cross_rows
            ]
            best_cross = max(ranked_cross, key=lambda item: item[1]) if ranked_cross else None

            immediately_expired = _is_immediately_expired(
                deadline=payload.deadline,
                deadline_source=payload.deadline_source,
                deadline_confidence=payload.deadline_confidence,
                today_ist=today_ist,
                high_conf_threshold=high_conf_threshold,
            )

            # Keep active cross-source winner when its rank >= incoming_rank
            if best_cross is not None and best_cross[1] >= incoming_rank:
                if existing_own is not None:
                    existing_own.last_seen_at = seen_at
                    existing_own.is_active = False
                    existing_own.deactivation_reason = "superseded"
                    await self.session.flush()
                return "deduped_cross_source"

            # ADR-023: A previously superseded row does not flip-flop while any cross-source
            # candidate was checked above (none beat incoming_rank here, so superseding was lifted
            # ONLY if winner deactivated/disappeared or incoming improved strictly above winner).
            if ranked_cross:
                for cross_job, _ in ranked_cross:
                    cross_job.is_active = False
                    cross_job.deactivation_reason = "superseded"

            if existing_own is not None:
                content_unchanged = existing_own.content_hash == payload.content_hash
                preserved_llm_expired = (
                    content_unchanged
                    and existing_own.deadline_source == "llm_extracted"
                    and _is_immediately_expired(
                        deadline=existing_own.deadline,
                        deadline_source=existing_own.deadline_source,
                        deadline_confidence=existing_own.deadline_confidence,
                        today_ist=today_ist,
                        high_conf_threshold=high_conf_threshold,
                    )
                )
                effective_expired = immediately_expired or preserved_llm_expired

                reactivated = False
                if not existing_own.is_active and existing_own.deactivation_reason in {
                    "stale",
                    "expired",
                    "superseded",
                }:
                    if effective_expired:
                        existing_own.is_active = False
                        existing_own.deactivation_reason = "expired"
                    else:
                        existing_own.is_active = True
                        existing_own.deactivation_reason = None
                        reactivated = True
                elif existing_own.is_active and effective_expired:
                    existing_own.is_active = False
                    existing_own.deactivation_reason = "expired"

                existing_own.last_seen_at = seen_at
                if content_unchanged:
                    await self.session.flush()
                    return "updated" if reactivated else "unchanged"

                self._apply_payload(existing_own, payload)
                existing_own.embedding = None
                existing_own.embedding_model = None
                existing_own.embedding_content_hash = None
                existing_own.embedding_dim = None
                existing_own.required_skills = []
                existing_own.preferred_skills = []
                existing_own.eligibility_json = {}
                existing_own.enrichment_content_hash = None
                existing_own.enriched_at = None
                existing_own.enrichment_model = None
                existing_own.enrichment_prompt_version = None
                existing_own.enrichment_attempts = 0
                existing_own.enrichment_error = None
                await self.session.flush()
                return "updated"

            new_job = Job(
                source_id=source_id,
                external_id=payload.external_id,
                canonical_key=payload.canonical_key,
                title=payload.title,
                company=payload.company,
                location=payload.location,
                location_raw=payload.location_raw,
                country=payload.country,
                is_remote=payload.is_remote,
                opportunity_type=payload.opportunity_type,
                description_text=payload.description_text,
                description_truncated=payload.description_truncated,
                apply_url=payload.apply_url,
                source_attribution=payload.source_attribution,
                origin=payload.origin,
                source_label=payload.source_label,
                posted_at=payload.posted_at,
                deadline=payload.deadline,
                deadline_source=payload.deadline_source,
                deadline_confidence=payload.deadline_confidence,
                stipend_min=payload.stipend_min,
                stipend_max=payload.stipend_max,
                salary_min=payload.salary_min,
                salary_max=payload.salary_max,
                currency=payload.currency,
                compensation_period=payload.compensation_period,
                is_estimated=payload.is_estimated,
                raw_json=payload.raw_json,
                content_hash=payload.content_hash,
                first_seen_at=seen_at,
                last_seen_at=seen_at,
                is_active=not immediately_expired,
                deactivation_reason="expired" if immediately_expired else None,
            )
            self.session.add(new_job)
            await self.session.flush()
            return "inserted"

    @staticmethod
    def _apply_payload(job: Job, payload: NormalizedJob) -> None:
        job.canonical_key = payload.canonical_key
        job.title = payload.title
        job.company = payload.company
        job.location = payload.location
        job.location_raw = payload.location_raw
        job.country = payload.country
        job.is_remote = payload.is_remote
        job.opportunity_type = payload.opportunity_type
        job.description_text = payload.description_text
        job.description_truncated = payload.description_truncated
        job.apply_url = payload.apply_url
        job.source_attribution = payload.source_attribution
        job.origin = payload.origin
        job.source_label = payload.source_label
        job.posted_at = payload.posted_at
        job.deadline = payload.deadline
        job.deadline_source = payload.deadline_source
        job.deadline_confidence = payload.deadline_confidence
        job.stipend_min = payload.stipend_min
        job.stipend_max = payload.stipend_max
        job.salary_min = payload.salary_min
        job.salary_max = payload.salary_max
        job.currency = payload.currency
        job.compensation_period = payload.compensation_period
        job.is_estimated = payload.is_estimated
        job.raw_json = payload.raw_json
        job.content_hash = payload.content_hash

    async def deactivate_stale_for_source(self, source_id: UUID, cutoff: datetime) -> int:
        """Mark unseen non-captured active jobs from source_id older than cutoff as stale."""
        result = await self.session.execute(
            update(Job)
            .where(
                visible_jobs_filter(None),
                Job.source_id == source_id,
                Job.is_active.is_(True),
                Job.origin != "user_capture",
                Job.last_seen_at < cutoff,
            )
            .values(
                is_active=False,
                deactivation_reason="stale",
                updated_at=func.now(),
            )
        )
        return int(result.rowcount) if isinstance(result, CursorResult) else 0

    async def deactivate_expired_for_source(
        self,
        source_id: UUID,
        *,
        today_ist: date,
        high_conf_threshold: float,
    ) -> int:
        """Mark verified/high-confidence past-deadline shared jobs as deactivated ('expired')."""
        result = await self.session.execute(
            update(Job)
            .where(
                visible_jobs_filter(None),
                Job.source_id == source_id,
                Job.is_active.is_(True),
                Job.deadline.is_not(None),
                Job.deadline < today_ist,
                Job.deadline_source.in_(("source_field", "user_provided"))
                | (
                    Job.deadline_confidence.is_not(None)
                    & (Job.deadline_confidence >= high_conf_threshold)
                ),
            )
            .values(
                is_active=False,
                deactivation_reason="expired",
                updated_at=func.now(),
            )
        )
        return int(result.rowcount) if isinstance(result, CursorResult) else 0

    async def deactivate_expired_captured_jobs(
        self,
        *,
        today_ist: date,
        high_conf_threshold: float,
    ) -> int:
        """Expire user-captured private jobs only when verified/user-provided deadlines pass."""
        result = await self.session.execute(
            update(Job)
            .where(
                Job.visibility == "private",
                Job.origin == "user_capture",
                Job.is_active.is_(True),
                Job.deadline.is_not(None),
                Job.deadline < today_ist,
                Job.deadline_source.in_(("source_field", "user_provided"))
                | (
                    Job.deadline_confidence.is_not(None)
                    & (Job.deadline_confidence >= high_conf_threshold)
                ),
            )
            .values(
                is_active=False,
                deactivation_reason="expired",
                updated_at=func.now(),
            )
        )
        return int(result.rowcount) if isinstance(result, CursorResult) else 0

    async def find_shared_duplicate(
        self,
        *,
        apply_url_candidates: Sequence[str],
        canonical_keys: Sequence[str],
    ) -> Job | None:
        """Look up an active shared job matching URL or canonical key (never inspects private)."""
        clauses: list[ColumnElement[bool]] = []
        clean_urls = [u for u in apply_url_candidates if u]
        clean_keys = [k for k in canonical_keys if k]
        if clean_urls:
            clauses.append(Job.apply_url.in_(clean_urls))
        if clean_keys:
            clauses.append(Job.canonical_key.in_(clean_keys))
        if not clauses:
            return None
        stmt = (
            select(Job)
            .where(
                visible_jobs_filter(None),
                Job.is_active.is_(True),
                or_(*clauses),
            )
            .order_by(Job.updated_at.desc())
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def find_owner_private_duplicate(
        self,
        *,
        user_id: UUID,
        apply_url_candidates: Sequence[str],
        canonical_keys: Sequence[str],
        external_id: str | None = None,
    ) -> Job | None:
        """Look up an active private job already captured by the same owner."""
        clauses: list[ColumnElement[bool]] = []
        clean_urls = [u for u in apply_url_candidates if u]
        clean_keys = [k for k in canonical_keys if k]
        if clean_urls:
            clauses.append(Job.apply_url.in_(clean_urls))
        if clean_keys:
            clauses.append(Job.canonical_key.in_(clean_keys))
        if external_id:
            clauses.append(Job.external_id == external_id)
        if not clauses:
            return None
        stmt = (
            select(Job)
            .where(
                Job.visibility == "private",
                Job.owner_user_id == user_id,
                Job.is_active.is_(True),
                or_(*clauses),
            )
            .order_by(Job.created_at.desc())
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def delete_private_captured_job(self, *, user_id: UUID, job_id: UUID) -> bool:
        """Delete a private captured job iff owned by user_id; returns True when removed."""
        owned = (
            await self.session.execute(
                select(Job.id).where(
                    Job.id == job_id,
                    Job.visibility == "private",
                    Job.owner_user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if owned is None:
            return False
        await self.session.execute(
            delete(Notification).where(
                Notification.job_id == job_id, Notification.user_id == user_id
            )
        )
        await self.session.execute(
            delete(UserJobStatus).where(
                UserJobStatus.job_id == job_id, UserJobStatus.user_id == user_id
            )
        )
        await self.session.execute(
            delete(Match).where(Match.job_id == job_id, Match.user_id == user_id)
        )
        del_res = await self.session.execute(
            delete(Job).where(
                Job.id == job_id,
                Job.visibility == "private",
                Job.owner_user_id == user_id,
            )
        )
        await self.session.flush()
        return isinstance(del_res, CursorResult) and int(del_res.rowcount or 0) > 0

    async def count_jobs_for_source(self, source_id: UUID) -> int:
        """Return total persisted jobs count (active or inactive) for source_id."""
        stmt = select(func.count()).select_from(Job).where(Job.source_id == source_id)
        return int((await self.session.execute(stmt)).scalar_one())

    async def purge_source_jobs(self, source_id: UUID, *, purged_at: datetime | None = None) -> int:
        """Delete cached jobs for source_id and lock the source disabled until re-enabled."""
        del_res = await self.session.execute(delete(Job).where(Job.source_id == source_id))
        stamp = purged_at if purged_at is not None else func.now()
        await self.session.execute(
            update(JobSource)
            .where(JobSource.id == source_id)
            .values(
                enabled=False,
                purged_at=stamp,
                last_success_at=None,
                last_error=None,
                consecutive_drop_count=0,
                updated_at=func.now(),
            )
        )
        return int(del_res.rowcount) if isinstance(del_res, CursorResult) else 0

    async def list_jobs_pending_enrichment(
        self,
        *,
        prompt_version: str,
        max_attempts: int,
        limit: int | None = None,
        job_id: UUID | None = None,
    ) -> list[Job]:
        """Select active jobs needing enrichment (hash/prompt stale or unenriched) cleanly."""
        stmt = select(Job).join(JobSource, JobSource.id == Job.source_id)
        if job_id is not None:
            stmt = stmt.where(Job.id == job_id)
        else:
            stmt = stmt.where(
                visible_jobs_filter(None),
                Job.is_active.is_(True),
                Job.enrichment_attempts < max_attempts,
                (
                    Job.enrichment_content_hash.is_distinct_from(Job.content_hash)
                    | Job.enrichment_prompt_version.is_distinct_from(prompt_version)
                ),
            )
        opp_priority = case((Job.opportunity_type == "internship", 0), else_=1)
        source_priority = case((JobSource.kind == "adzuna", 0), else_=1)
        stmt = stmt.order_by(
            opp_priority.asc(),
            source_priority.asc(),
            Job.posted_at.desc().nulls_last(),
            Job.first_seen_at.desc(),
        )
        if limit is not None:
            stmt = stmt.limit(max(1, limit))
        return list((await self.session.execute(stmt)).scalars().all())

    async def save_job_enrichment_result(
        self,
        job_id: UUID,
        *,
        content_hash: str,
        outcome: "JobEnrichmentOutcome",
        enriched_at: datetime,
        today_ist: date,
        high_conf_threshold: float,
    ) -> bool:
        """Persist verified enrichment fields cleanly and apply reversible IST deadline expiry."""
        job = (await self.session.execute(select(Job).where(Job.id == job_id))).scalar_one()
        job.opportunity_type = outcome.opportunity_type
        job.is_remote = outcome.is_remote
        job.deadline = outcome.deadline
        job.deadline_source = outcome.deadline_source
        job.deadline_confidence = outcome.deadline_confidence
        job.required_skills = list(outcome.required_skills)
        job.preferred_skills = list(outcome.preferred_skills)
        job.eligibility_json = dict(outcome.eligibility_json)
        job.stipend_min = outcome.stipend_min
        job.stipend_max = outcome.stipend_max
        job.salary_min = outcome.salary_min
        job.salary_max = outcome.salary_max
        job.currency = outcome.currency
        job.compensation_period = outcome.compensation_period
        job.is_estimated = outcome.is_estimated
        job.enrichment_content_hash = content_hash
        job.enriched_at = enriched_at
        job.enrichment_model = outcome.enrichment_model
        job.enrichment_prompt_version = outcome.enrichment_prompt_version
        job.enrichment_attempts = 0
        job.enrichment_error = None

        expired_now = _is_immediately_expired(
            deadline=outcome.deadline,
            deadline_source=outcome.deadline_source,
            deadline_confidence=outcome.deadline_confidence,
            today_ist=today_ist,
            high_conf_threshold=high_conf_threshold,
        )
        if expired_now:
            job.is_active = False
            job.deactivation_reason = "expired"
        elif not job.is_active and job.deactivation_reason == "expired":
            job.is_active = True
            job.deactivation_reason = None

        await self.session.flush()
        return expired_now

    async def record_job_enrichment_error(self, job_id: UUID, *, error_message: str) -> int:
        """Increment enrichment_attempts and store redacted last error without marking enriched."""
        job = (await self.session.execute(select(Job).where(Job.id == job_id))).scalar_one()
        job.enrichment_attempts = int(job.enrichment_attempts) + 1
        job.enrichment_error = error_message[:1000]
        await self.session.flush()
        return int(job.enrichment_attempts)

    async def list_jobs_pending_embedding(
        self,
        *,
        embedding_model: str,
        embedding_dim: int,
        limit: int,
        job_id: UUID | None = None,
    ) -> list[Job]:
        """Select active surviving jobs missing embeddings cleanly."""
        stmt = select(Job)
        if job_id is not None:
            stmt = stmt.where(Job.id == job_id)
        else:
            min_exp_text = Job.eligibility_json.op("->>")("min_experience_years")
            stmt = stmt.where(
                visible_jobs_filter(None),
                Job.is_active.is_(True),
                (
                    Job.embedding.is_(None)
                    | Job.embedding_content_hash.is_distinct_from(Job.content_hash)
                    | Job.embedding_model.is_distinct_from(embedding_model)
                    | Job.embedding_dim.is_distinct_from(embedding_dim)
                ),
                or_(
                    Job.opportunity_type == "internship",
                    min_exp_text.is_(None),
                    cast(min_exp_text, Integer) < HARD_EXCLUDE_MIN_EXPERIENCE_YEARS,
                ),
            )
        opp_priority = case((Job.opportunity_type == "internship", 0), else_=1)
        enriched_first = case((Job.enrichment_content_hash.is_not(None), 0), else_=1)
        stmt = stmt.order_by(
            opp_priority.asc(),
            enriched_first.asc(),
            Job.posted_at.desc().nulls_last(),
            Job.first_seen_at.desc(),
        ).limit(max(1, limit))
        return list((await self.session.execute(stmt)).scalars().all())

    async def save_job_embeddings_batch(
        self,
        updates: list[tuple[UUID, str, list[float], str, int]],
    ) -> int:
        """Persist a batch of job embeddings and their content/model/dim metadata."""
        updated = 0
        for j_id, c_hash, vec, model_name, dim in updates:
            res = await self.session.execute(
                update(Job)
                .where(Job.id == j_id)
                .values(
                    embedding=vec,
                    embedding_content_hash=c_hash,
                    embedding_model=model_name,
                    embedding_dim=dim,
                    updated_at=func.now(),
                )
            )
            if isinstance(res, CursorResult) and res.rowcount:
                updated += int(res.rowcount)
        await self.session.flush()
        return updated

    async def list_jobs_for_labeling_sheet(self, *, limit: int = 50) -> list[tuple[Job, str]]:
        """Sample diverse recent active postings across sources for Hero's hand labeling sheet."""
        stmt = (
            select(Job, JobSource.name)
            .join(JobSource, JobSource.id == Job.source_id)
            .where(visible_jobs_filter(None), Job.is_active.is_(True))
            .order_by(Job.posted_at.desc().nulls_last(), Job.first_seen_at.desc())
            .limit(max(1, limit))
        )
        return [(row[0], str(row[1])) for row in (await self.session.execute(stmt)).all()]

    async def get_provider_daily_tokens(
        self,
        *,
        provider: str,
        utc_day: date,
    ) -> tuple[int, int]:
        """Return summed (total_tokens, call_count) logged for provider on utc_day."""
        day_start = datetime.combine(utc_day, datetime.min.time(), tzinfo=UTC)
        day_end = day_start + timedelta(days=1)
        stmt = select(
            func.coalesce(func.sum(LLMCall.input_tokens + LLMCall.output_tokens), 0),
            func.count(),
        ).where(
            LLMCall.provider == provider,
            LLMCall.created_at >= day_start,
            LLMCall.created_at < day_end,
        )
        row = (await self.session.execute(stmt)).one()
        return int(row[0] or 0), int(row[1] or 0)

    async def get_purpose_rolling_24h_tokens(
        self,
        *,
        purpose: str,
        now: datetime | None = None,
        provider: str | None = None,
    ) -> int:
        """Return rolling-24h tokens consumed by a specific LLMCall.purpose."""
        ref_now = now or datetime.now(UTC)
        window_start = ref_now - timedelta(hours=24)
        filters = [
            LLMCall.purpose == purpose,
            LLMCall.success.is_(True),
            LLMCall.created_at >= window_start,
        ]
        if provider:
            filters.append(LLMCall.provider == provider)
        stmt = select(
            func.coalesce(func.sum(LLMCall.input_tokens + LLMCall.output_tokens), 0)
        ).where(*filters)
        return int((await self.session.execute(stmt)).scalar_one() or 0)

    async def count_user_audit_events_since(
        self,
        *,
        user_id: UUID,
        event: str,
        since_utc: datetime,
    ) -> int:
        """Count non-PII user audit events since since_utc for daily quota enforcement."""
        stmt = select(func.count(AuditEvent.id)).where(
            AuditEvent.user_id == user_id,
            AuditEvent.event == event,
            AuditEvent.created_at >= since_utc,
        )
        return int((await self.session.execute(stmt)).scalar_one() or 0)

    async def add_audit_event(
        self,
        *,
        user_id: UUID,
        event: str,
        meta_json: dict[str, Any] | None = None,
    ) -> None:
        """Append non-PII lifecycle event row inside active transaction."""
        self.session.add(AuditEvent(user_id=user_id, event=event, meta_json=meta_json or {}))
        await self.session.flush()
