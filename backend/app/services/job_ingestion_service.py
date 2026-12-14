"""Global job ingestion orchestration, isolation, stale/deadline sweeps, and purging."""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import PolicyViolationError
from app.core.logging import get_logger
from app.db.locks import acquire_pipeline_advisory_lock
from app.db.models.job import JobSource as JobSourceModel
from app.db.repositories.job_repo import JobRepository
from app.jobs.dedupe import dedupe_raw_jobs_by_external_id
from app.jobs.http import HostRateLimiterRegistry, redact_sensitive_text
from app.jobs.models import RawJob, SourceRunStats
from app.jobs.normalize import should_drop_by_seniority
from app.jobs.policy import SourcePolicy
from app.jobs.sources import (
    AdzunaSource,
    GreenhouseSource,
    JobSource,
    LeverSource,
    ManualCsvSource,
)

logger = get_logger(__name__)
BACKEND_ROOT = Path(__file__).resolve().parents[2]
_METHOD_BY_KIND: dict[str, str] = {
    "adzuna": "official_api",
    "greenhouse": "official_api",
    "lever": "official_api",
    "manual_csv": "manual_csv",
}
_AUTOMATED_KINDS = frozenset({"adzuna", "greenhouse", "lever", "manual_csv"})


@dataclass(slots=True)
class IngestionRunResult:
    """Aggregate summary returned by an ingestion pipeline execution."""

    status: str
    dry_run: bool
    lock_acquired: bool
    sources: list[SourceRunStats]
    warnings: list[str] = field(default_factory=list)
    policy_violations: list[dict[str, Any]] = field(default_factory=list)

    def to_stats_dict(self) -> dict[str, Any]:
        """Serialize aggregate and per-source ingestion stats cleanly."""
        data: dict[str, Any] = {
            "dry_run": self.dry_run,
            "lock_acquired": self.lock_acquired,
            "sources": [s.to_dict() for s in self.sources],
        }
        if self.warnings:
            data["warnings"] = list(self.warnings)
        if self.policy_violations:
            data["policy_violations"] = list(self.policy_violations)
        return data


def _source_clean_ok(stats: SourceRunStats) -> bool:
    """Return True when a source completed without errors, skips, breakers, or budget aborts."""
    if stats.errors or stats.circuit_open or stats.skipped_reason is not None:
        return False
    if "adzuna_call_budget_reached" in stats.warnings:
        return False
    if stats.fetch_complete:
        return True
    return stats.kind == "adzuna"


def load_job_boards_config(settings: Settings) -> dict[str, Any]:
    """Load job_boards.json relative to backend root or absolute configured path."""
    cfg_path = Path(settings.job_boards_config_path)
    if not cfg_path.is_absolute():
        cfg_path = BACKEND_ROOT / cfg_path
    if not cfg_path.exists():
        raise FileNotFoundError(f"Job boards config file not found: {cfg_path}")
    loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("job_boards.json must be a JSON object")
    return loaded


def _parse_board_entry(entry: Any, defaults: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Normalize string slug or object override entry from job_boards.json."""
    if isinstance(entry, str):
        return entry.strip(), dict(defaults)
    if isinstance(entry, dict):
        slug = str(entry.get("slug") or entry.get("name") or "").strip()
        merged = dict(defaults)
        merged.update({k: v for k, v in entry.items() if k not in {"slug", "name"}})
        return slug, merged
    raise ValueError(f"Unsupported board entry: {entry!r}")


async def sync_configured_sources(
    repo: JobRepository,
    *,
    settings: Settings,
    boards_config: dict[str, Any],
    force_retire_sources: bool = False,
    warnings_out: list[str] | None = None,
) -> list[JobSourceModel]:
    """Ensure every configured board/source exists in job_sources with its defaults."""
    defaults = dict(boards_config.get("defaults") or {})
    defaults.setdefault("stale_days", settings.job_stale_days)
    synced: list[JobSourceModel] = []

    adzuna_cfg = dict(defaults)
    adzuna_cfg.update(boards_config.get("adzuna") or {})
    adzuna_cfg.setdefault("stale_days", settings.adzuna_stale_days)
    adzuna_name = str(adzuna_cfg.pop("name", "adzuna_in"))
    adzuna_enabled = bool(adzuna_cfg.pop("enabled", True))
    adzuna_country = str(adzuna_cfg.get("country", settings.adzuna_country))
    synced.append(
        await repo.ensure_job_source(
            name=adzuna_name,
            kind="adzuna",
            base_url=f"https://api.adzuna.com/v1/api/jobs/{adzuna_country}/search",
            enabled=adzuna_enabled,
            config_json=adzuna_cfg,
        )
    )

    csv_cfg = dict(defaults)
    csv_cfg.update(boards_config.get("manual_csv") or {})
    csv_name = str(csv_cfg.pop("name", "manual_csv"))
    csv_enabled = bool(csv_cfg.pop("enabled", True))
    synced.append(
        await repo.ensure_job_source(
            name=csv_name,
            kind="manual_csv",
            base_url="local://manual_csv",
            enabled=csv_enabled,
            config_json=csv_cfg,
        )
    )

    for entry in boards_config.get("greenhouse_boards") or []:
        slug, cfg = _parse_board_entry(entry, defaults)
        if not slug:
            continue
        enabled = bool(cfg.pop("enabled", True))
        cfg["board_token"] = slug
        synced.append(
            await repo.ensure_job_source(
                name=f"greenhouse:{slug}",
                kind="greenhouse",
                base_url=f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",
                enabled=enabled,
                config_json=cfg,
            )
        )

    for entry in boards_config.get("lever_sites") or []:
        slug, cfg = _parse_board_entry(entry, defaults)
        if not slug:
            continue
        enabled = bool(cfg.pop("enabled", True))
        cfg["site"] = slug
        synced.append(
            await repo.ensure_job_source(
                name=f"lever:{slug}",
                kind="lever",
                base_url=f"https://api.lever.co/v0/postings/{slug}",
                enabled=enabled,
                config_json=cfg,
            )
        )

    _, blocked = await repo.retire_missing_sources(
        {row.name for row in synced},
        max_retire_ratio=settings.job_source_retire_max_ratio,
        force_retire=force_retire_sources,
    )
    if blocked:
        preview = ", ".join(blocked[:5])
        suffix = "..." if len(blocked) > 5 else ""
        msg = (
            f"mass_source_retire_blocked: refused to retire {len(blocked)} active sources "
            f"({preview}{suffix}); pass --force-retire-sources to confirm"
        )
        logger.warning(msg)
        if warnings_out is not None:
            warnings_out.append(msg)
    return synced


class JobIngestionService:
    """Orchestrates multi-source job ingestion with advisory locking and source isolation."""

    def __init__(
        self,
        *,
        engine: AsyncEngine,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        http_client: httpx.AsyncClient | None = None,
        boards_config: dict[str, Any] | None = None,
        source_policy: SourcePolicy | None = None,
    ) -> None:
        self.engine = engine
        self.session_factory = session_factory
        self.settings = settings
        self.http_client = http_client
        self.boards_config = boards_config
        self.source_policy = (
            source_policy if source_policy is not None else SourcePolicy.load(settings)
        )

    def _build_adapter(
        self,
        source_row: JobSourceModel,
        *,
        client: httpx.AsyncClient,
        csv_path: Path | None,
        rate_limiter_registry: HostRateLimiterRegistry,
    ) -> JobSource:
        if source_row.kind == "user_capture":
            self.source_policy.require("user_capture", "public_fetch")
        method = _METHOD_BY_KIND.get(source_row.kind, "public_fetch")
        self.source_policy.require(source_row.kind, method)

        cfg = source_row.config_json or {}
        rps = float(cfg.get("requests_per_second", 2.0))
        if source_row.kind == "adzuna":
            country = str(cfg.get("country") or self.settings.adzuna_country)
            return AdzunaSource(
                client=client,
                source_name=source_row.name,
                country=country,
                app_id=self.settings.adzuna_app_id,
                app_key=self.settings.adzuna_app_key.get_secret_value(),
                queries=list(cfg.get("queries") or [{"what": "software intern"}]),
                results_per_page=self.settings.adzuna_results_per_page,
                max_pages=int(cfg.get("max_pages") or self.settings.adzuna_max_pages_per_query),
                max_days_old=int(cfg.get("max_days_old") or self.settings.adzuna_max_days_old),
                max_calls_per_run=self.settings.adzuna_max_calls_per_run,
                max_retries=self.settings.job_fetch_max_retries,
                circuit_breaker_failures=self.settings.job_source_circuit_breaker_failures,
                requests_per_second=rps,
                rate_limiter=rate_limiter_registry.get_limiter(
                    f"https://api.adzuna.com/v1/api/jobs/{country}/search/1",
                    requests_per_second=rps,
                ),
                max_raw_bytes=self.settings.job_raw_json_max_bytes,
                max_description_chars=self.settings.job_max_description_chars,
                target_timezone=self.settings.default_timezone,
                source_policy=self.source_policy,
            )
        if source_row.kind == "greenhouse":
            board_token = str(cfg.get("board_token") or source_row.name.split(":", 1)[-1])
            return GreenhouseSource(
                client=client,
                board_token=board_token,
                max_retries=self.settings.job_fetch_max_retries,
                circuit_breaker_failures=self.settings.job_source_circuit_breaker_failures,
                requests_per_second=rps,
                rate_limiter=rate_limiter_registry.get_limiter(
                    f"https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs",
                    requests_per_second=rps,
                ),
                max_detail_fetches=self.settings.greenhouse_max_detail_fetches_per_board,
                max_raw_bytes=self.settings.job_raw_json_max_bytes,
                max_description_chars=self.settings.job_max_description_chars,
                target_timezone=self.settings.default_timezone,
                source_policy=self.source_policy,
            )
        if source_row.kind == "lever":
            site = str(cfg.get("site") or source_row.name.split(":", 1)[-1])
            company_name = cfg.get("company_name")
            return LeverSource(
                client=client,
                site=site,
                company_name=str(company_name) if company_name else None,
                max_retries=self.settings.job_fetch_max_retries,
                circuit_breaker_failures=self.settings.job_source_circuit_breaker_failures,
                requests_per_second=rps,
                rate_limiter=rate_limiter_registry.get_limiter(
                    f"https://api.lever.co/v0/postings/{site}",
                    requests_per_second=rps,
                ),
                max_raw_bytes=self.settings.job_raw_json_max_bytes,
                max_description_chars=self.settings.job_max_description_chars,
                target_timezone=self.settings.default_timezone,
                source_policy=self.source_policy,
            )
        if source_row.kind == "manual_csv":
            return ManualCsvSource(
                csv_path=csv_path,
                source_name=source_row.name,
                max_raw_bytes=self.settings.job_raw_json_max_bytes,
                max_description_chars=self.settings.job_max_description_chars,
                target_timezone=self.settings.default_timezone,
                source_policy=self.source_policy,
            )
        raise PolicyViolationError(
            f"Unsupported job source kind '{source_row.kind}'.",
            details={"source": source_row.kind, "method": method, "reason": "unlisted_source"},
        )

    async def _resolve_targets(
        self,
        repo: JobRepository,
        *,
        source_selector: str,
        csv_path: Path | None,
    ) -> list[JobSourceModel]:
        selector = source_selector.strip()
        if not selector or selector == "all":
            rows = await repo.list_sources(enabled_only=True)
            filtered = [row for row in rows if row.kind != "user_capture"]
            if csv_path is None:
                return [row for row in filtered if row.kind != "manual_csv"]
            return filtered

        norm_selector = selector.lower()
        if norm_selector == "user_capture" or (
            norm_selector not in _AUTOMATED_KINDS
            and self.source_policy.get(norm_selector) is not None
            and not any(
                norm_selector.startswith(f"{k}:") or norm_selector == "adzuna_in"
                for k in _AUTOMATED_KINDS
            )
        ):
            self.source_policy.require(norm_selector, "public_fetch")

        if norm_selector in _AUTOMATED_KINDS:
            rows = await repo.list_sources(kind=norm_selector, enabled_only=True)
        else:
            row = await repo.get_source_by_name(selector)
            if row is not None and row.kind == "user_capture":
                self.source_policy.require("user_capture", "public_fetch")
            if row is not None and not row.enabled:
                raise ValueError(
                    f"Job source '{selector}' is disabled/purged. "
                    f"Run 'python -m app.cli enable-source --source {selector}' to re-enable."
                )
            rows = [row] if row is not None else []

        if not rows:
            raise ValueError(f"No matching enabled job source found for '{source_selector}'")
        return rows

    async def _ingest_one_source(
        self,
        session: AsyncSession,
        source_row: JobSourceModel,
        adapter: JobSource,
        *,
        now_utc: datetime,
        force_stale_sweep: bool = False,
    ) -> SourceRunStats:
        repo = JobRepository(session)
        stats = SourceRunStats(source_name=source_row.name, kind=source_row.kind)
        cfg = source_row.config_json or {}
        require_geo = bool(
            cfg.get("require_india_or_apac_eligible", source_row.kind in {"greenhouse", "lever"})
        )
        enable_seniority = bool(
            cfg.get("enable_seniority_prefilter", source_row.kind != "manual_csv")
        )
        blocked_terms = cfg.get("blocked_seniority_terms")
        app_key_secret = self.settings.adzuna_app_key.get_secret_value().strip()
        secrets = (app_key_secret,) if app_key_secret else ()
        today_ist = now_utc.astimezone(ZoneInfo(self.settings.default_timezone)).date()
        prev_active_count = await repo.count_active_jobs_for_source(source_row.id)

        raw_items: list[RawJob] = []
        async for raw_item in adapter.fetch():
            raw_items.append(raw_item)

        raw_items = dedupe_raw_jobs_by_external_id(raw_items)
        stats.fetched = len(raw_items)
        stats.fetch_complete = adapter.last_fetch_complete
        stats.warnings.extend(adapter.last_fetch_warnings)
        stats.errors.extend(adapter.last_fetch_errors)

        breaker = getattr(adapter, "circuit_breaker", None)
        stats.circuit_open = bool(breaker and breaker.opened)

        if len(adapter.last_fetch_warnings) == 1 and adapter.last_fetch_warnings[0].startswith(
            "skipped_unconfigured:"
        ):
            stats.skipped_reason = adapter.last_fetch_warnings[0]

        for raw_item in raw_items:
            try:
                normalized = adapter.normalize(raw_item, extra_secrets=secrets)
            except Exception as exc:
                stats.record_errors += 1
                stats.errors.append(
                    redact_sensitive_text(
                        f"{raw_item.external_id or 'unknown'}: {exc}",
                        secrets,
                    )
                )
                continue

            if require_geo and not normalized.india_eligible:
                stats.filtered_geo += 1
                continue

            if should_drop_by_seniority(
                normalized.title,
                enabled=enable_seniority,
                blocked_terms=blocked_terms if isinstance(blocked_terms, list) else None,
            ):
                stats.filtered_seniority += 1
                continue

            try:
                outcome = await repo.upsert_job(
                    source_id=source_row.id,
                    source_kind=source_row.kind,
                    payload=normalized,
                    seen_at=now_utc,
                    today_ist=today_ist,
                    high_conf_threshold=self.settings.deadline_high_confidence_threshold,
                )
            except Exception as exc:
                stats.record_errors += 1
                stats.errors.append(
                    redact_sensitive_text(
                        f"upsert {normalized.external_id}: {exc}",
                        secrets,
                    )
                )
                continue

            if outcome == "inserted":
                stats.inserted += 1
            elif outcome == "updated":
                stats.updated += 1
            elif outcome == "unchanged":
                stats.unchanged += 1
            else:
                stats.deduped_cross_source += 1

        # Expiry deactivation runs after upserts for high-confidence/source deadlines
        stats.deactivated_expired = await repo.deactivate_expired_for_source(
            source_row.id,
            today_ist=today_ist,
            high_conf_threshold=self.settings.deadline_high_confidence_threshold,
        )

        # Stale deactivation guard:
        # - Non-sliding sources require fetch_complete=True and zero errors
        # - Adzuna sliding queries still age unseen rows after extended stale_days when
        #   all configured queries ran cleanly without upstream errors and fetched > 0
        # - Genuine >50% drops recover via consecutive non-zero confirmations or --force-stale-sweep
        stale_days_val = cfg.get("stale_days", self.settings.job_stale_days)
        adzuna_sliding_clean = (
            source_row.kind == "adzuna"
            and not getattr(adapter, "had_upstream_errors", False)
            and not stats.circuit_open
            and "adzuna_call_budget_reached" not in stats.warnings
            and stats.fetched > 0
        )
        eligible_for_stale = stale_days_val is not None and (
            (stats.fetch_complete and not stats.errors) or adzuna_sliding_clean
        )
        if eligible_for_stale and stale_days_val is not None:
            drop_threshold = float(
                cfg.get(
                    "stale_drop_ratio_threshold",
                    self.settings.job_stale_drop_ratio_threshold,
                )
            )
            suspicious_zero = prev_active_count > 0 and stats.fetched == 0
            suspicious_drop = (
                prev_active_count > 0
                and ((prev_active_count - stats.fetched) / prev_active_count) > drop_threshold
            )
            required_confs = max(1, self.settings.job_stale_consecutive_drop_confirmations)
            cutoff = now_utc - timedelta(days=max(1, int(stale_days_val)))

            if force_stale_sweep:
                stats.forced_stale_sweep = True
                stats.warnings.append("forced_stale_sweep: operator override applied")
                await repo.set_consecutive_drop_count(source_row.id, 0)
                stats.consecutive_drop_count = 0
                stats.deactivated_stale = await repo.deactivate_stale_for_source(
                    source_row.id, cutoff
                )
            elif suspicious_zero or suspicious_drop:
                new_drops = source_row.consecutive_drop_count + 1
                if not suspicious_zero and new_drops >= required_confs:
                    stats.warnings.append(
                        f"stale_drop_confirmed_after_{new_drops}_runs: "
                        f"fetched={stats.fetched} prev_active={prev_active_count}"
                    )
                    await repo.set_consecutive_drop_count(source_row.id, 0)
                    stats.consecutive_drop_count = 0
                    stats.deactivated_stale = await repo.deactivate_stale_for_source(
                        source_row.id, cutoff
                    )
                else:
                    await repo.set_consecutive_drop_count(source_row.id, new_drops)
                    stats.consecutive_drop_count = new_drops
                    stats.suspicious_empty_feed = True
                    reason = (
                        f"suspicious_empty_feed: fetched={stats.fetched} "
                        f"prev_active={prev_active_count} drops={new_drops}"
                    )
                    stats.warnings.append(reason)
                    logger.warning(
                        "Skipping stale deactivation due to suspicious feed drop",
                        extra={
                            "extra_fields": {
                                "source": source_row.name,
                                "fetched": stats.fetched,
                                "prev_active": prev_active_count,
                                "consecutive_drops": new_drops,
                            }
                        },
                    )
            else:
                if source_row.consecutive_drop_count > 0:
                    await repo.set_consecutive_drop_count(source_row.id, 0)
                stats.consecutive_drop_count = 0
                stats.deactivated_stale = await repo.deactivate_stale_for_source(
                    source_row.id, cutoff
                )

        source_clean_ok = (
            not stats.errors
            and not getattr(adapter, "had_upstream_errors", False)
            and not stats.circuit_open
            and stats.skipped_reason is None
            and "adzuna_call_budget_reached" not in stats.warnings
            and (stats.fetch_complete or source_row.kind == "adzuna")
        )
        if stats.errors:
            await repo.record_source_error(
                source_row.id,
                redact_sensitive_text("; ".join(stats.errors[:3]), secrets),
            )
        elif source_clean_ok:
            await repo.record_source_success(source_row.id, now_utc)

        return stats

    async def run_ingest(
        self,
        *,
        source: str = "all",
        csv_path: Path | None = None,
        dry_run: bool = False,
        force_stale_sweep: bool = False,
        force_retire_sources: bool = False,
    ) -> IngestionRunResult:
        """Execute job ingestion across selected sources under a dedicated session advisory lock."""
        boards_cfg = (
            self.boards_config
            if self.boards_config is not None
            else load_job_boards_config(self.settings)
        )
        now_utc = datetime.now(UTC)
        app_key_secret = self.settings.adzuna_app_key.get_secret_value().strip()
        secrets = (app_key_secret,) if app_key_secret else ()

        async with acquire_pipeline_advisory_lock(self.engine, "pipeline:ingest") as acquired:
            if not acquired:
                if not dry_run:
                    async with self.session_factory() as run_session, run_session.begin():
                        repo = JobRepository(run_session)
                        run = await repo.create_pipeline_run(
                            kind="ingest",
                            status="running",
                            started_at=now_utc,
                        )
                        await repo.finish_pipeline_run(
                            run_id=run.id,
                            status="skipped_locked",
                            finished_at=datetime.now(UTC),
                            stats_json={"reason": "advisory_lock_busy"},
                        )
                return IngestionRunResult(
                    status="skipped_locked",
                    dry_run=dry_run,
                    lock_acquired=False,
                    sources=[],
                )

            source_stats_list: list[SourceRunStats] = []
            run_warnings: list[str] = []
            policy_violations: list[dict[str, Any]] = []
            run_id = None
            rate_limiter_registry = HostRateLimiterRegistry()

            def _record_policy_violation(
                *,
                source_name: str,
                source_kind: str,
                exc: PolicyViolationError,
            ) -> SourceRunStats:
                details = exc.details if isinstance(exc.details, dict) else {}
                reason = str(details.get("reason") or "policy_violation")
                safe_err = redact_sensitive_text(str(exc), secrets)
                logger.warning(
                    "Ingestion blocked by source policy",
                    extra={
                        "extra_fields": {
                            "source": source_name,
                            "kind": source_kind,
                            "reason": reason,
                        }
                    },
                )
                policy_violations.append(
                    {
                        "source": source_name,
                        "kind": source_kind,
                        "method": details.get("method"),
                        "reason": reason,
                    }
                )
                return SourceRunStats(
                    source_name=source_name,
                    kind=source_kind,
                    skipped_reason=f"policy_violation:{reason}",
                    errors=[safe_err],
                )

            own_client = self.http_client is None
            client = (
                self.http_client
                if self.http_client is not None
                else httpx.AsyncClient(
                    timeout=self.settings.job_fetch_timeout_seconds,
                    headers={"User-Agent": self.settings.job_fetch_user_agent},
                    follow_redirects=True,
                )
            )
            try:
                if dry_run:
                    async with self.session_factory() as dry_session:
                        await dry_session.begin()
                        try:
                            repo = JobRepository(dry_session)
                            await sync_configured_sources(
                                repo,
                                settings=self.settings,
                                boards_config=boards_cfg,
                                force_retire_sources=force_retire_sources,
                                warnings_out=run_warnings,
                            )
                            targets = await self._resolve_targets(
                                repo, source_selector=source, csv_path=csv_path
                            )
                            for target in targets:
                                try:
                                    adapter = self._build_adapter(
                                        target,
                                        client=client,
                                        csv_path=csv_path,
                                        rate_limiter_registry=rate_limiter_registry,
                                    )
                                    async with dry_session.begin_nested():
                                        st = await self._ingest_one_source(
                                            dry_session,
                                            target,
                                            adapter,
                                            now_utc=now_utc,
                                            force_stale_sweep=force_stale_sweep,
                                        )
                                        source_stats_list.append(st)
                                except PolicyViolationError as exc:
                                    source_stats_list.append(
                                        _record_policy_violation(
                                            source_name=target.name,
                                            source_kind=target.kind,
                                            exc=exc,
                                        )
                                    )
                                except Exception as exc:
                                    source_stats_list.append(
                                        SourceRunStats(
                                            source_name=target.name,
                                            kind=target.kind,
                                            errors=[redact_sensitive_text(str(exc), secrets)],
                                        )
                                    )
                        finally:
                            await dry_session.rollback()
                else:
                    setup_policy_exc: PolicyViolationError | None = None
                    async with self.session_factory() as setup_session, setup_session.begin():
                        repo = JobRepository(setup_session)
                        run_row = await repo.create_pipeline_run(
                            kind="ingest",
                            status="running",
                            started_at=now_utc,
                        )
                        run_id = run_row.id
                        try:
                            await sync_configured_sources(
                                repo,
                                settings=self.settings,
                                boards_config=boards_cfg,
                                force_retire_sources=force_retire_sources,
                                warnings_out=run_warnings,
                            )
                            targets = await self._resolve_targets(
                                repo, source_selector=source, csv_path=csv_path
                            )
                        except PolicyViolationError as exc:
                            setup_policy_exc = exc
                            _record_policy_violation(
                                source_name=source.strip() or "unknown",
                                source_kind=source.strip().lower() or "unknown",
                                exc=exc,
                            )
                            await repo.finish_pipeline_run(
                                run_id=run_id,
                                status="failed",
                                finished_at=datetime.now(UTC),
                                stats_json={
                                    "dry_run": False,
                                    "lock_acquired": True,
                                    "sources": [],
                                    "policy_violations": list(policy_violations),
                                },
                            )
                    if setup_policy_exc is not None:
                        raise setup_policy_exc

                    for target in targets:
                        async with self.session_factory() as src_session:
                            try:
                                async with src_session.begin():
                                    repo = JobRepository(src_session)
                                    reloaded = await repo.get_source_by_name(target.name)
                                    if reloaded is None:
                                        continue
                                    adapter = self._build_adapter(
                                        reloaded,
                                        client=client,
                                        csv_path=csv_path,
                                        rate_limiter_registry=rate_limiter_registry,
                                    )
                                    st = await self._ingest_one_source(
                                        src_session,
                                        reloaded,
                                        adapter,
                                        now_utc=now_utc,
                                        force_stale_sweep=force_stale_sweep,
                                    )
                                    source_stats_list.append(st)
                            except PolicyViolationError as exc:
                                st_pv = _record_policy_violation(
                                    source_name=target.name,
                                    source_kind=target.kind,
                                    exc=exc,
                                )
                                source_stats_list.append(st_pv)
                                async with (
                                    self.session_factory() as err_session,
                                    err_session.begin(),
                                ):
                                    err_repo = JobRepository(err_session)
                                    await err_repo.record_source_error(target.id, st_pv.errors[0])
                            except Exception as exc:
                                safe_err = redact_sensitive_text(str(exc), secrets)
                                source_stats_list.append(
                                    SourceRunStats(
                                        source_name=target.name,
                                        kind=target.kind,
                                        errors=[safe_err],
                                    )
                                )
                                async with (
                                    self.session_factory() as err_session,
                                    err_session.begin(),
                                ):
                                    err_repo = JobRepository(err_session)
                                    await err_repo.record_source_error(target.id, safe_err)

                any_issue = any(not _source_clean_ok(s) for s in source_stats_list) or bool(
                    run_warnings
                )
                any_ok = any(_source_clean_ok(s) for s in source_stats_list)
                if not source_stats_list and not run_warnings:
                    final_status = "success"
                elif any_issue and any_ok:
                    final_status = "partial_success"
                elif any_issue:
                    real_errs = any(bool(s.errors) for s in source_stats_list)
                    final_status = "failed" if real_errs else "partial_success"
                else:
                    final_status = "success"

                result = IngestionRunResult(
                    status=final_status,
                    dry_run=dry_run,
                    lock_acquired=True,
                    sources=source_stats_list,
                    warnings=run_warnings,
                    policy_violations=policy_violations,
                )
                if not dry_run and run_id is not None:
                    ist_today = now_utc.astimezone(ZoneInfo(self.settings.default_timezone)).date()
                    async with self.session_factory() as fin_session, fin_session.begin():
                        fin_repo = JobRepository(fin_session)
                        await fin_repo.deactivate_expired_captured_jobs(
                            today_ist=ist_today,
                            high_conf_threshold=self.settings.deadline_high_confidence_threshold,
                        )
                        await fin_repo.finish_pipeline_run(
                            run_id=run_id,
                            status=final_status,
                            finished_at=datetime.now(UTC),
                            stats_json=result.to_stats_dict(),
                        )
                return result
            finally:
                if own_client:
                    await client.aclose()

    async def purge_source(self, *, source: str, dry_run: bool = False) -> tuple[list[str], int]:
        """Delete cached jobs for a named source or kind (or preview count under --dry-run)."""
        selector = source.strip()
        async with self.session_factory() as session, session.begin():
            repo = JobRepository(session)
            if selector in {"adzuna", "greenhouse", "lever", "manual_csv", "user_capture"}:
                rows = await repo.list_sources(kind=selector, enabled_only=False)
            else:
                row = await repo.get_source_by_name(selector)
                rows = [row] if row is not None else []

            if not rows:
                raise ValueError(f"Unknown job source: '{source}'")

            names = [r.name for r in rows]
            if dry_run:
                planned = 0
                for row in rows:
                    planned += await repo.count_jobs_for_source(row.id)
                return names, planned

            deleted = 0
            purged_ts = datetime.now(UTC)
            for row in rows:
                deleted += await repo.purge_source_jobs(row.id, purged_at=purged_ts)
            return names, deleted

    async def enable_source(self, *, source: str) -> list[str]:
        """Explicitly unlock and re-enable a purged or disabled source or kind."""
        selector = source.strip()
        async with self.session_factory() as session, session.begin():
            repo = JobRepository(session)
            if selector in {"adzuna", "greenhouse", "lever", "manual_csv", "user_capture"}:
                rows = await repo.list_sources(kind=selector, enabled_only=False)
            else:
                row = await repo.get_source_by_name(selector)
                rows = [row] if row is not None else []
            if not rows:
                raise ValueError(f"Unknown job source: '{source}'")
            enabled_names: list[str] = []
            for row in rows:
                updated = await repo.enable_source(row.name)
                if updated is not None:
                    enabled_names.append(updated.name)
            return enabled_names
