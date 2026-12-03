"""Database repository for job sources, global jobs, and pipeline runs."""

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import CursorResult, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.job import Job, JobSource, PipelineRun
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
    if deadline_source == "source_field":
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
        stmt = select(JobSource).where(JobSource.enabled.is_(True))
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
                reactivated = False
                if not existing_own.is_active and existing_own.deactivation_reason in {
                    "stale",
                    "expired",
                    "superseded",
                }:
                    if immediately_expired:
                        existing_own.is_active = False
                        existing_own.deactivation_reason = "expired"
                    else:
                        existing_own.is_active = True
                        existing_own.deactivation_reason = None
                        reactivated = True
                elif existing_own.is_active and immediately_expired:
                    existing_own.is_active = False
                    existing_own.deactivation_reason = "expired"

                existing_own.last_seen_at = seen_at
                if existing_own.content_hash == payload.content_hash:
                    await self.session.flush()
                    return "updated" if reactivated else "unchanged"

                self._apply_payload(existing_own, payload)
                existing_own.embedding = None
                existing_own.embedding_model = None
                existing_own.required_skills = []
                existing_own.eligibility_json = {}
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
        """Mark unseen active jobs from source_id older than cutoff as deactivated ('stale')."""
        result = await self.session.execute(
            update(Job)
            .where(
                Job.source_id == source_id,
                Job.is_active.is_(True),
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
        """Mark verified/high-confidence past-deadline jobs as deactivated ('expired')."""
        result = await self.session.execute(
            update(Job)
            .where(
                Job.source_id == source_id,
                Job.is_active.is_(True),
                Job.deadline.is_not(None),
                Job.deadline < today_ist,
                (Job.deadline_source == "source_field")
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
