"""Daily pipeline runner, hourly notification tick, startup sweep, and operator report."""

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.logging import get_logger
from app.db.locks import acquire_pipeline_advisory_lock
from app.db.models.job import JobSource, PipelineRun
from app.db.models.profile import LLMCall
from app.db.repositories.job_repo import JobRepository
from app.db.repositories.match_repo import MatchRepository
from app.db.repositories.notification_repo import NotificationRepository
from app.jobs.http import redact_sensitive_text
from app.notifications.dispatcher import DispatchSummary, NotificationDispatcher
from app.notifications.rules import RulesEvaluationSummary, run_notification_rules
from app.search.alerts import run_saved_search_alerts
from app.services.job_enrichment_service import JobEnrichmentService
from app.services.job_ingestion_service import JobIngestionService
from app.services.match_service import MatchService
from app.services.retention_service import RetentionService

logger = get_logger(__name__)

_DURATION_RE = re.compile(r"^\s*(\d+)\s*([dDhHmM])\s*$")


@dataclass(slots=True)
class DailyPipelineSummary:
    """Aggregate execution record across daily ingest -> enrich -> match -> notify -> dispatch."""

    status: str = "running"
    dry_run: bool = False
    lock_acquired: bool = True
    run_id: UUID | None = None
    ingest_status: str | None = None
    enrich_status: str | None = None
    match_users_total: int = 0
    match_users_failed: int = 0
    notify_queued: int = 0
    dispatch_sent: int = 0
    dispatch_failed: int = 0
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_stats_dict(self) -> dict[str, Any]:
        """Serialize aggregate summary cleanly into pipeline_runs.stats_json."""
        return {
            "dry_run": self.dry_run,
            "lock_acquired": self.lock_acquired,
            "ingest_status": self.ingest_status,
            "enrich_status": self.enrich_status,
            "match_users_total": self.match_users_total,
            "match_users_failed": self.match_users_failed,
            "notify_queued": self.notify_queued,
            "dispatch_sent": self.dispatch_sent,
            "dispatch_failed": self.dispatch_failed,
            "warnings": list(self.warnings),
            "errors": list(self.errors),
        }


@dataclass(slots=True)
class NotifyTickSummary:
    """Summary returned by hourly notification evaluation and dispatch tick."""

    status: str = "success"
    dry_run: bool = False
    lock_acquired: bool = True
    rules: RulesEvaluationSummary | None = None
    dispatch: DispatchSummary | None = None


@dataclass(slots=True)
class OperatorReport:
    """Aggregated non-PII telemetry summary rendered by `python -m app.cli report`."""

    window_label: str
    since_utc: datetime
    pipeline_runs: list[tuple[str, str, int]]
    source_errors: list[tuple[str, str]]
    llm_calls: list[tuple[str, str, int, int, int, Decimal]]
    notifications: list[tuple[str, str, str, int]]


def parse_report_window(raw: str) -> timedelta:
    """Parse duration flags such as '7d', '24h', or '30m' into a positive timedelta."""
    match = _DURATION_RE.match(raw)
    if not match:
        raise ValueError("Duration must look like '7d', '24h', or '30m'.")
    value = int(match.group(1))
    unit = match.group(2).lower()
    if value <= 0:
        raise ValueError("Duration must be positive.")
    if unit == "d":
        return timedelta(days=value)
    if unit == "h":
        return timedelta(hours=value)
    return timedelta(minutes=value)


async def recover_stuck_pipeline_runs_on_startup(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    stale_minutes: int = 120,
) -> int:
    """Mark stale 'running' pipeline_runs as 'failed' after unclean worker exits."""
    now_utc = datetime.now(UTC)
    cutoff = now_utc - timedelta(minutes=max(1, stale_minutes))
    async with session_factory() as db, db.begin():
        stmt = (
            update(PipelineRun)
            .where(PipelineRun.status == "running", PipelineRun.started_at < cutoff)
            .values(
                status="failed",
                finished_at=now_utc,
                stats_json={"reason": "pipeline_run_interrupted_recovered_on_startup"},
            )
            .returning(PipelineRun.id)
        )
        rows = (await db.execute(stmt)).all()
    return len(rows)


async def build_operator_report(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    window: timedelta,
) -> OperatorReport:
    """Collect aggregate non-PII pipeline, source, LLM, and notification metrics."""
    now_utc = datetime.now(UTC)
    since_utc = now_utc - window
    hours = int(window.total_seconds() // 3600)
    window_label = f"{hours // 24}d" if hours >= 24 and hours % 24 == 0 else f"{hours}h"

    async with session_factory() as db:
        run_rows = (
            await db.execute(
                select(PipelineRun.kind, PipelineRun.status, func.count(PipelineRun.id))
                .where(PipelineRun.started_at >= since_utc)
                .group_by(PipelineRun.kind, PipelineRun.status)
                .order_by(PipelineRun.kind, PipelineRun.status)
            )
        ).all()
        pipeline_runs = [(str(k), str(s), int(c)) for k, s, c in run_rows]

        src_rows = (
            await db.execute(
                select(JobSource.name, JobSource.last_error)
                .where(JobSource.enabled.is_(True), JobSource.last_error.is_not(None))
                .order_by(JobSource.name)
            )
        ).all()
        source_errors = [(str(name), str(err)) for name, err in src_rows if err]

        llm_rows = (
            await db.execute(
                select(
                    LLMCall.purpose,
                    LLMCall.provider,
                    func.count(LLMCall.id),
                    func.coalesce(func.sum(LLMCall.input_tokens), 0),
                    func.coalesce(func.sum(LLMCall.output_tokens), 0),
                    func.coalesce(func.sum(LLMCall.estimated_cost_usd), Decimal("0")),
                )
                .where(LLMCall.created_at >= since_utc)
                .group_by(LLMCall.purpose, LLMCall.provider)
                .order_by(LLMCall.purpose, LLMCall.provider)
            )
        ).all()
        llm_calls = [
            (str(p), str(prov), int(cnt), int(inp), int(out), Decimal(str(cost)))
            for p, prov, cnt, inp, out, cost in llm_rows
        ]

        notifications = await NotificationRepository(db).summarize_window(since_utc=since_utc)

    return OperatorReport(
        window_label=window_label,
        since_utc=since_utc,
        pipeline_runs=pipeline_runs,
        source_errors=source_errors,
        llm_calls=llm_calls,
        notifications=notifications,
    )


class DailyPipelineRunner:
    """Coordinate full daily pipeline and lightweight hourly notification ticks."""

    def __init__(
        self,
        *,
        engine: AsyncEngine,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
    ) -> None:
        self.engine = engine
        self.session_factory = session_factory
        self.settings = settings

    def _secrets(self) -> tuple[str, ...]:
        secrets: list[str] = []
        for s in (
            self.settings.groq_api_key.get_secret_value().strip(),
            self.settings.gemini_api_key.get_secret_value().strip(),
            self.settings.adzuna_app_key.get_secret_value().strip(),
            self.settings.smtp_password.get_secret_value().strip(),
        ):
            if s:
                secrets.append(s)
        return tuple(secrets)

    async def run_daily(
        self,
        *,
        skip_ingest: bool = False,
        skip_enrich: bool = False,
        skip_match: bool = False,
        skip_notify: bool = False,
        include_test_users: bool = False,
        dry_run: bool = False,
    ) -> DailyPipelineSummary:
        """Run ingest -> enrich -> match -> notify -> dispatch under session advisory lock."""
        summary = DailyPipelineSummary(dry_run=dry_run)
        now_utc = datetime.now(UTC)

        async with acquire_pipeline_advisory_lock(
            self.engine, "getswydd:daily_pipeline"
        ) as acquired:
            if not acquired:
                summary.lock_acquired = False
                summary.status = "skipped_locked"
                if not dry_run:
                    async with self.session_factory() as db, db.begin():
                        repo = JobRepository(db)
                        run = await repo.create_pipeline_run(
                            kind="daily", status="running", started_at=now_utc
                        )
                        summary.run_id = run.id
                        await repo.finish_pipeline_run(
                            run_id=run.id,
                            status="skipped_locked",
                            finished_at=datetime.now(UTC),
                            stats_json=summary.to_stats_dict(),
                        )
                return summary

            run_id: UUID | None = None
            if not dry_run:
                async with self.session_factory() as db, db.begin():
                    run = await JobRepository(db).create_pipeline_run(
                        kind="daily", status="running", started_at=now_utc
                    )
                    run_id = run.id
                    summary.run_id = run_id

            # Stage 1: Ingest
            if not skip_ingest:
                try:
                    ingest_svc = JobIngestionService(
                        engine=self.engine,
                        session_factory=self.session_factory,
                        settings=self.settings,
                    )
                    ingest_res = await ingest_svc.run_ingest(source="all", dry_run=dry_run)
                    summary.ingest_status = ingest_res.status
                    if ingest_res.status in {"partial_success", "failed", "skipped_locked"}:
                        summary.warnings.append(f"ingest:{ingest_res.status}")
                except Exception as exc:
                    safe = redact_sensitive_text(str(exc), self._secrets())
                    summary.ingest_status = "failed"
                    summary.errors.append(f"ingest:{type(exc).__name__}:{safe[:180]}")

            # Stage 2: Enrich & Embed (priority order within free-tier TPD cap)
            if not skip_enrich:
                try:
                    enrich_svc = JobEnrichmentService(
                        engine=self.engine,
                        session_factory=self.session_factory,
                        settings=self.settings,
                    )
                    enrich_res = await enrich_svc.run_enrich(dry_run=dry_run)
                    summary.enrich_status = enrich_res.status
                    if not dry_run:
                        await enrich_svc.populate_deterministic_skills(dry_run=False)
                    if enrich_res.status in {"partial_success", "failed", "skipped_locked"}:
                        summary.warnings.append(f"enrich:{enrich_res.status}")
                except Exception as exc:
                    safe = redact_sensitive_text(str(exc), self._secrets())
                    summary.enrich_status = "failed"
                    summary.errors.append(f"enrich:{type(exc).__name__}:{safe[:180]}")

            # Stage 3: Match active confirmed users (skipping test domains in non-prod)
            if not skip_match:
                try:
                    skip_domains = (
                        set()
                        if (include_test_users or self.settings.app_env == "production")
                        else self.settings.match_skip_test_email_domains
                    )
                    async with self.session_factory() as db:
                        target_user_ids = await MatchRepository(db).list_active_confirmed_user_ids(
                            skip_email_domains=skip_domains
                        )
                    summary.match_users_total = len(target_user_ids)
                    if not dry_run:
                        match_svc = MatchService(
                            engine=self.engine,
                            session_factory=self.session_factory,
                            settings=self.settings,
                        )
                        for uid in target_user_ids:
                            try:
                                mres = await match_svc.execute_match_run(
                                    user_id=uid,
                                    trigger="daily_cron",
                                )
                                if mres.status == "failed":
                                    summary.match_users_failed += 1
                            except Exception as exc:
                                summary.match_users_failed += 1
                                safe = redact_sensitive_text(str(exc), self._secrets())
                                summary.errors.append(
                                    f"match:{uid}:{type(exc).__name__}:{safe[:120]}"
                                )
                except Exception as exc:
                    safe = redact_sensitive_text(str(exc), self._secrets())
                    summary.errors.append(f"match_init:{type(exc).__name__}:{safe[:180]}")

            # Stage 4 & 5: Notify rules + dispatch
            if not skip_notify:
                try:
                    rules_res = await run_notification_rules(
                        self.session_factory,
                        settings=self.settings,
                        dry_run=dry_run,
                    )
                    saved_search_res = await run_saved_search_alerts(
                        self.session_factory,
                        settings=self.settings,
                        now_utc=datetime.now(UTC),
                        include_test_users=include_test_users,
                        dry_run=dry_run,
                    )
                    summary.notify_queued = rules_res.queued_total + saved_search_res.queued_total
                    dispatch_res = await NotificationDispatcher(
                        session_factory=self.session_factory,
                        settings=self.settings,
                    ).dispatch_due(dry_run=dry_run)
                    summary.dispatch_sent = dispatch_res.sent
                    summary.dispatch_failed = dispatch_res.failed
                except Exception as exc:
                    safe = redact_sensitive_text(str(exc), self._secrets())
                    summary.errors.append(f"notify:{type(exc).__name__}:{safe[:180]}")

            # Stage 6: Automated data-retention sweep (disabled until operator enables flag)
            if self.settings.enable_daily_retention_cleanup:
                try:
                    await RetentionService(
                        session_factory=self.session_factory,
                        settings=self.settings,
                    ).cleanup_retention(dry_run=dry_run)
                except Exception as exc:
                    safe = redact_sensitive_text(str(exc), self._secrets())
                    summary.warnings.append(f"retention:{type(exc).__name__}:{safe[:120]}")

            if summary.errors or summary.match_users_failed > 0 or summary.dispatch_failed > 0:
                summary.status = (
                    "failed"
                    if summary.ingest_status == "failed"
                    and summary.enrich_status == "failed"
                    and summary.dispatch_sent == 0
                    else "partial_success"
                )
            elif summary.warnings:
                summary.status = "partial_success"
            else:
                summary.status = "success"

            if run_id is not None:
                async with self.session_factory() as db, db.begin():
                    await JobRepository(db).finish_pipeline_run(
                        run_id=run_id,
                        status=summary.status,
                        finished_at=datetime.now(UTC),
                        stats_json=summary.to_stats_dict(),
                    )

            logger.info("Daily pipeline completed", extra={"extra_fields": summary.to_stats_dict()})
            return summary

    async def run_hourly_notification_tick(self, *, dry_run: bool = False) -> NotifyTickSummary:
        """Evaluate due digests/reminders and dispatch pending notifications under lock."""
        async with acquire_pipeline_advisory_lock(self.engine, "getswydd:notify_tick") as acquired:
            if not acquired:
                return NotifyTickSummary(
                    status="skipped_locked", dry_run=dry_run, lock_acquired=False
                )
            rules_res = await run_notification_rules(
                self.session_factory,
                settings=self.settings,
                dry_run=dry_run,
            )
            dispatch_res = await NotificationDispatcher(
                session_factory=self.session_factory,
                settings=self.settings,
            ).dispatch_due(dry_run=dry_run)
            status = "partial_success" if dispatch_res.failed > 0 else "success"
            logger.info(
                "Hourly notification tick finished",
                extra={
                    "extra_fields": {
                        "status": status,
                        "dry_run": dry_run,
                        "queued": rules_res.queued_total,
                        "sent": dispatch_res.sent,
                        "failed": dispatch_res.failed,
                    }
                },
            )
            return NotifyTickSummary(
                status=status,
                dry_run=dry_run,
                lock_acquired=True,
                rules=rules_res,
                dispatch=dispatch_res,
            )
