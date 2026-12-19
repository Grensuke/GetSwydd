"""Operator CLI for GetSwydd pipelines and diagnostics."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

import typer
import uvicorn
from sqlalchemy import delete, func, select, text

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.core.loop import selector_loop_factory
from app.db.models.job import Job
from app.db.models.notification import Notification
from app.db.models.user import User
from app.db.repositories.match_repo import MatchRepository
from app.db.session import get_engine, get_session_factory
from app.jobs.url_verifier import verify_active_apply_urls
from app.notifications.channels.email import EmailChannel
from app.notifications.dispatcher import NotificationDispatcher
from app.notifications.rules import run_notification_rules
from app.resume.taxonomy_seed import seed_taxonomy
from app.scheduler.pipeline import (
    DailyPipelineRunner,
    build_operator_report,
    parse_report_window,
)
from app.services.job_enrichment_service import JobEnrichmentService
from app.services.job_ingestion_service import JobIngestionService
from app.services.match_service import MatchService
from app.services.profile_embedding_rebuild import rebuild_profile_embeddings
from app.services.retention_service import RetentionService

cli = typer.Typer(name="getswydd", help="GetSwydd operator CLI.", no_args_is_help=True)
logger = get_logger(__name__)


@cli.command()
def serve(
    host: Annotated[str, typer.Option(help="Bind host")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Bind port")] = 8000,
    reload: Annotated[bool, typer.Option(help="Enable auto-reload")] = True,
) -> None:
    """Run FastAPI dev server with Windows-compatible SelectorEventLoop."""
    uvicorn.run(
        "app.main:app",
        host=host,
        port=port,
        reload=reload,
        loop="app.core.loop:selector_loop_factory",
    )


@cli.command()
def check_db() -> None:
    """Verify PostgreSQL connectivity and pgvector extension availability."""
    settings = get_settings()
    configure_logging(settings.log_level)

    async def _check() -> None:
        engine = get_engine()
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            ext = await conn.execute(
                text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
            )
            has_vector = ext.scalar_one_or_none() is not None
        await engine.dispose()
        typer.echo(f"PostgreSQL reachable. pgvector={has_vector}")

    asyncio.run(_check(), loop_factory=selector_loop_factory)


@cli.command(name="seed-taxonomy")
def seed_taxonomy_cmd() -> None:
    """Idempotently seed canonical skills from data/skills_taxonomy.json."""
    settings = get_settings()
    configure_logging(settings.log_level)

    async def _seed() -> None:
        factory = get_session_factory()
        async with factory() as session:
            count = await seed_taxonomy(session)
        await get_engine().dispose()
        typer.echo(f"Seeded {count} canonical skills.")

    asyncio.run(_seed(), loop_factory=selector_loop_factory)


@cli.command()
def info(
    verbose: Annotated[bool, typer.Option("--verbose", help="Show non-secret settings")] = False,
) -> None:
    """Print active non-secret provider and runtime configuration."""
    settings = get_settings()
    typer.echo(
        f"env={settings.app_env} tz={settings.default_timezone} "
        f"primary={settings.llm_primary_provider}:{settings.llm_primary_model_fast} "
        f"fallback={settings.llm_fallback_provider or 'disabled'} "
        f"gemini_tier={settings.gemini_tier}"
    )
    if verbose:
        typer.echo(
            f"embed={settings.embedding_model}({settings.embedding_dim}) "
            f"groq_limits={settings.groq_rpm_limit}rpm/{settings.groq_tpm_limit}tpm"
        )


@cli.command()
def ingest(
    source: Annotated[
        str,
        typer.Option(
            help="Target source name (e.g. adzuna_in, greenhouse:stripe) or kind "
            "(all, adzuna, greenhouse, lever, manual_csv)"
        ),
    ] = "all",
    csv: Annotated[
        Path | None,
        typer.Option(help="Local CSV file path for manual_csv ingestion"),
    ] = None,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Run without committing any database writes"),
    ] = False,
    force_stale_sweep: Annotated[
        bool,
        typer.Option(
            "--force-stale-sweep",
            help="Override empty/>50%-drop safeguard and run audited stale deactivation",
        ),
    ] = False,
    force_retire_sources: Annotated[
        bool,
        typer.Option(
            "--force-retire-sources",
            help="Allow retiring >=2 active sources exceeding max retire ratio",
        ),
    ] = False,
) -> None:
    """Ingest jobs from configured sources."""
    """Ingest job postings into PostgreSQL with source isolation and deduplication."""
    settings = get_settings()
    configure_logging(settings.log_level)
    if dry_run:
        typer.echo(
            "DRY RUN: no database writes will be committed. "
            "Note: live Adzuna API requests made during this run still count against your quota."
        )

    async def _run() -> None:
        engine = get_engine()
        factory = get_session_factory()
        service = JobIngestionService(engine=engine, session_factory=factory, settings=settings)
        try:
            result = await service.run_ingest(
                source=source,
                csv_path=csv,
                dry_run=dry_run,
                force_stale_sweep=force_stale_sweep,
                force_retire_sources=force_retire_sources,
            )
        finally:
            await engine.dispose()

        totals = {
            "fetched": sum(s.fetched for s in result.sources),
            "inserted": sum(s.inserted for s in result.sources),
            "updated": sum(s.updated for s in result.sources),
            "unchanged": sum(s.unchanged for s in result.sources),
            "deduped": sum(s.deduped_cross_source for s in result.sources),
            "stale": sum(s.deactivated_stale for s in result.sources),
            "expired": sum(s.deactivated_expired for s in result.sources),
            "record_errors": sum(s.record_errors for s in result.sources),
            "errors": sum(len(s.errors) for s in result.sources),
        }
        typer.echo(
            f"ingest status={result.status} dry_run={result.dry_run} "
            f"sources={len(result.sources)} {totals}"
        )

    asyncio.run(_run(), loop_factory=selector_loop_factory)


@cli.command(name="enable-source")
def enable_source_cmd(
    source: Annotated[
        str,
        typer.Option(help="Source name (e.g. adzuna_in) or kind to explicitly re-enable"),
    ],
) -> None:
    """Explicitly unlock a previously purged or disabled job source."""
    settings = get_settings()
    configure_logging(settings.log_level)

    async def _enable() -> None:
        engine = get_engine()
        factory = get_session_factory()
        service = JobIngestionService(engine=engine, session_factory=factory, settings=settings)
        try:
            names = await service.enable_source(source=source)
        finally:
            await engine.dispose()
        typer.echo(f"Enabled job source(s): {', '.join(names)}")

    asyncio.run(_enable(), loop_factory=selector_loop_factory)


@cli.command(name="purge-source")
def purge_source_cmd(
    source: Annotated[
        str,
        typer.Option(help="Source name (e.g. adzuna_in) or kind to delete cached jobs for"),
    ],
    yes: Annotated[
        bool,
        typer.Option("--yes", help="Confirm hard-deleting cached postings for the source"),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Preview matching row count without deleting anything"),
    ] = False,
) -> None:
    """Hard-delete cached jobs for a source (for Adzuna ToS termination cleanup)."""
    settings = get_settings()
    configure_logging(settings.log_level)
    if dry_run:
        typer.echo(
            "DRY RUN: no database writes or source purges will be committed. "
            "Adzuna API quota is unaffected by purge-source."
        )
    elif not yes:
        typer.echo("Refusing to purge cached jobs without --yes confirmation.")
        raise typer.Exit(code=2)

    async def _purge() -> None:
        engine = get_engine()
        factory = get_session_factory()
        service = JobIngestionService(engine=engine, session_factory=factory, settings=settings)
        try:
            names, count = await service.purge_source(source=source, dry_run=dry_run)
        finally:
            await engine.dispose()
        verb = "Would purge" if dry_run else "Purged"
        typer.echo(f"{verb} {count} cached job(s) for source(s): {', '.join(names)}")

    asyncio.run(_purge(), loop_factory=selector_loop_factory)


@cli.command()
def enrich(
    limit: Annotated[
        int | None,
        typer.Option(help="Max pending active jobs to enrich this run"),
    ] = None,
    embed_limit: Annotated[
        int | None,
        typer.Option(help="Max active jobs to embed this run"),
    ] = None,
    skip_embed: Annotated[
        bool,
        typer.Option("--skip-embed", help="Skip job embedding generation stage"),
    ] = False,
    embed_only: Annotated[
        bool,
        typer.Option("--embed-only", help="Run only batch embedding stage"),
    ] = False,
    job_id: Annotated[
        UUID | None,
        typer.Option(help="Optional single job UUID to re-enrich and/or embed"),
    ] = None,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Count eligible jobs and estimate token/USD cost without DB writes or LLM calls",
        ),
    ] = False,
) -> None:
    """Enrich active job postings (deterministic-first + LLM) and generate 1536-dim embeddings."""
    settings = get_settings()
    configure_logging(settings.log_level)
    if dry_run:
        typer.echo(
            "DRY RUN: estimating candidates and token/USD budget with zero DB writes or LLM calls."
        )

    async def _enrich() -> None:
        engine = get_engine()
        factory = get_session_factory()
        service = JobEnrichmentService(engine=engine, session_factory=factory, settings=settings)
        try:
            result = await service.run_enrich(
                limit=limit,
                embed_limit=embed_limit,
                skip_embed=skip_embed,
                embed_only=embed_only,
                job_id=job_id,
                dry_run=dry_run,
            )
        finally:
            await engine.dispose()
        typer.echo(
            f"enrich status={result.status} dry_run={result.dry_run} "
            f"candidates_enrich={result.candidates_enrich} det={result.enriched_deterministic} "
            f"llm={result.enriched_llm} expired={result.expired_on_enrich} "
            f"candidates_embed={result.candidates_embed} embedded={result.embedded_total} "
            f"llm_tokens={result.llm_tokens_used} embed_tokens={result.embed_tokens_used} "
            f"est_cost_usd=${result.estimated_cost_usd} errors={result.enrich_errors}"
        )
        tpd_pct = (result.groq_tpd_used / max(1, result.groq_tpd_limit)) * 100.0
        typer.echo(
            f"groq_tpd_report used_today={result.groq_tpd_used}/{result.groq_tpd_limit} "
            f"({tpd_pct:.1f}%) run_est_or_used={result.llm_tokens_used} "
            f"remaining_after={result.groq_tpd_remaining}"
        )

    asyncio.run(_enrich(), loop_factory=selector_loop_factory)


@cli.command("backfill-deterministic-skills")
def backfill_deterministic_skills(
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Preview count only")] = False,
) -> None:
    """Populate deterministic skills and experience metadata on unenriched active survivors."""
    settings = get_settings()
    configure_logging(settings.log_level)

    async def _run() -> None:
        engine = get_engine()
        service = JobEnrichmentService(
            engine=engine, session_factory=get_session_factory(), settings=settings
        )
        try:
            stats = await service.populate_deterministic_skills(dry_run=dry_run)
        finally:
            await engine.dispose()
        typer.echo(
            f"backfill-deterministic-skills dry_run={dry_run} "
            f"candidates={stats['candidates']} updated={stats['updated']} "
            f"excluded_skipped={stats['excluded_skipped']}"
        )

    asyncio.run(_run(), loop_factory=selector_loop_factory)


@cli.command("rebuild-profile-embeddings")
def rebuild_profile_embeddings_cmd(
    user_id: Annotated[UUID | None, typer.Option(help="Optional user UUID filter")] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Preview count only")] = False,
) -> None:
    """Re-embed active confirmed profiles under RETRIEVAL_QUERY honoring GEMINI_TIER privacy."""
    settings = get_settings()
    configure_logging(settings.log_level)

    async def _run() -> None:
        engine = get_engine()
        try:
            summary = await rebuild_profile_embeddings(
                get_session_factory(),
                settings=settings,
                user_id=user_id,
                dry_run=dry_run,
            )
        finally:
            await engine.dispose()
        typer.echo(
            f"rebuild-profile-embeddings dry_run={dry_run} candidates={summary.candidates} "
            f"rebuilt={summary.rebuilt} skipped_privacy={summary.skipped_privacy} "
            f"failed={summary.failed}"
        )

    asyncio.run(_run(), loop_factory=selector_loop_factory)


@cli.command("verify-apply-urls")
def verify_apply_urls_cmd(
    limit: Annotated[int, typer.Option(help="Max active jobs to inspect")] = 100,
    source: Annotated[str | None, typer.Option(help="Optional job_source name filter")] = None,
    rps: Annotated[float, typer.Option(help="Max requests per second per host")] = 1.0,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Check URLs without DB writes")
    ] = False,
) -> None:
    """Politely verify active job apply_urls honoring robots.txt and host rate limits."""
    settings = get_settings()
    configure_logging(settings.log_level)

    async def _run() -> None:
        engine = get_engine()
        try:
            summary = await verify_active_apply_urls(
                get_session_factory(),
                settings=settings,
                limit=limit,
                source_name=source,
                dry_run=dry_run,
                requests_per_second=rps,
            )
        finally:
            await engine.dispose()
        typer.echo(
            f"verify-apply-urls dry_run={dry_run} checked={summary.checked} alive={summary.alive} "
            f"deactivated={summary.deactivated} skipped_robots={summary.skipped_robots} "
            f"skipped_transient={summary.skipped_transient} errors={len(summary.errors)}"
        )

    asyncio.run(_run(), loop_factory=selector_loop_factory)


@cli.command("match")
def match_cmd(
    user_id: Annotated[UUID | None, typer.Option(help="Run matching for one user UUID")] = None,
    top_n: Annotated[int | None, typer.Option(help="Override top-N LLM re-rank limit")] = None,
    skip_llm: Annotated[bool, typer.Option("--skip-llm", help="Deterministic Tier-2 only")] = False,
    include_test_users: Annotated[
        bool,
        typer.Option(
            "--include-test-users",
            help="Include synthetic test email domains (e.g. example.edu/example.com) in non-prod",
        ),
    ] = False,
) -> None:
    """Compute M7 job matches for one user or all active confirmed users."""
    settings = get_settings()
    configure_logging(settings.log_level)

    async def _run() -> None:
        engine = get_engine()
        factory = get_session_factory()
        svc = MatchService(engine=engine, session_factory=factory, settings=settings)
        try:
            if user_id is not None:
                target_ids = [user_id]
            else:
                skip_domains = (
                    set()
                    if (include_test_users or settings.app_env == "production")
                    else settings.match_skip_test_email_domains
                )
                async with factory() as db:
                    target_ids = await MatchRepository(db).list_active_confirmed_user_ids(
                        skip_email_domains=skip_domains
                    )
            for uid in target_ids:
                res = await svc.execute_match_run(
                    user_id=uid,
                    trigger="cli",
                    top_n_override=top_n,
                    skip_llm=skip_llm,
                )
                typer.echo(
                    f"match user={uid} status={res.status} passed={res.passed_filter} "
                    f"isolated={res.unembedded_isolated_count} reranked={res.reranked_count} "
                    f"tokens={res.llm_tokens_used} unavailable={res.llm_unavailable_reason}"
                )
        finally:
            await engine.dispose()

    asyncio.run(_run(), loop_factory=selector_loop_factory)


@cli.command("notify")
def notify_cmd(
    user_id: Annotated[
        UUID | None, typer.Option(help="Evaluate/dispatch notifications for one user UUID")
    ] = None,
    dispatch_only: Annotated[
        bool, typer.Option("--dispatch-only", help="Skip rules evaluation and dispatch pending")
    ] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Preview notifications without DB/SMTP writes")
    ] = False,
    preview: Annotated[
        bool,
        typer.Option(
            "--preview",
            help="Send sample emails for all 3 notification kinds to Mailpit (no DB writes)",
        ),
    ] = False,
    preview_to: Annotated[
        str, typer.Option(help="Synthetic recipient address for --preview emails")
    ] = "preview@getswydd.local",
) -> None:
    """Evaluate M8 notification rules and dispatch due in-app and email notifications."""
    settings = get_settings()
    configure_logging(settings.log_level)

    async def _send_preview_emails() -> None:
        now_utc = datetime.now(UTC)
        sample_user = User(
            id=uuid4(),
            email=preview_to,
            password_hash="preview",
            full_name="Aarav Student",
            timezone=settings.default_timezone,
            email_verified=True,
            consent_version="preview",
            consent_at=now_utc,
            is_active=True,
        )
        samples = [
            Notification(
                id=uuid4(),
                user_id=sample_user.id,
                job_id=uuid4(),
                kind="new_strong_match",
                channel="email",
                dedupe_key=f"preview-strong-{uuid4()}",
                payload_json={
                    "title": "Software Engineer Intern (Backend)",
                    "company": "Razorpay",
                    "location": "Bengaluru",
                    "is_remote": False,
                    "final_score": 65.4,
                    "priority": "good_fit",
                    "reasons": [
                        "Matches your Python, FastAPI, and PostgreSQL experience.",
                        "Secondary fit: Bengaluru matches your preferred locations.",
                    ],
                    "apply_url": "https://razorpay.com/jobs/example",
                },
                status="pending",
            ),
            Notification(
                id=uuid4(),
                user_id=sample_user.id,
                job_id=uuid4(),
                kind="deadline_reminder",
                channel="email",
                dedupe_key=f"preview-dl-{uuid4()}",
                payload_json={
                    "title": "SDE Intern - Summer 2027",
                    "company": "Atlassian",
                    "location": "Bengaluru",
                    "is_remote": True,
                    "deadline": (now_utc + timedelta(days=3)).date().isoformat(),
                    "days_left": 3,
                    "apply_url": "https://www.atlassian.com/company/careers/example",
                },
                status="pending",
            ),
            Notification(
                id=uuid4(),
                user_id=sample_user.id,
                job_id=None,
                kind="daily_digest",
                channel="email",
                dedupe_key=f"preview-digest-{uuid4()}",
                payload_json={
                    "digest_date": now_utc.date().isoformat(),
                    "new_matches_count": 2,
                    "upcoming_deadlines_count": 1,
                    "matches": [
                        {
                            "job_id": str(uuid4()),
                            "title": "Full Stack Developer Intern",
                            "company": "Zerodha",
                            "final_score": 63.0,
                        },
                        {
                            "job_id": str(uuid4()),
                            "title": "Platform Engineering Intern",
                            "company": "Groww",
                            "final_score": 60.5,
                        },
                    ],
                    "deadlines": [
                        {
                            "job_id": str(uuid4()),
                            "title": "Cloud Engineering Trainee",
                            "company": "BrowserStack",
                            "deadline": (now_utc + timedelta(days=1)).date().isoformat(),
                            "days_left": 1,
                        }
                    ],
                },
                status="pending",
            ),
        ]
        email_channel = EmailChannel(settings)
        for sample in samples:
            res = await email_channel.send(sample, sample_user)
            typer.echo(f"preview kind={sample.kind} status={res.status} err={res.error}")
        typer.echo("Open Mailpit UI at http://localhost:8025 to inspect the 3 rendered emails.")

    async def _run() -> None:
        if preview:
            await _send_preview_emails()
            return
        engine = get_engine()
        factory = get_session_factory()
        try:
            if not dispatch_only:
                rules_res = await run_notification_rules(
                    factory,
                    settings=settings,
                    user_id=user_id,
                    dry_run=dry_run,
                )
                typer.echo(
                    f"notify-rules dry_run={dry_run} users={rules_res.users_evaluated} "
                    f"baselines={rules_res.baselines_initialized} queued={rules_res.queued_total} "
                    f"unverified={rules_res.skipped_unverified_users} "
                    f"capped={rules_res.capped_strong_match_emails} "
                    f"breakdown={rules_res.queued_by_kind_channel}"
                )
            dispatch_res = await NotificationDispatcher(
                session_factory=factory, settings=settings
            ).dispatch_due(user_id=user_id, dry_run=dry_run)
            typer.echo(
                f"notify-dispatch dry_run={dry_run} claimed={dispatch_res.claimed} "
                f"sent={dispatch_res.sent} retried={dispatch_res.retried} "
                f"failed={dispatch_res.failed} skipped={dispatch_res.skipped} "
                f"channels={dispatch_res.sent_by_channel}"
            )
        finally:
            await engine.dispose()

    asyncio.run(_run(), loop_factory=selector_loop_factory)


@cli.command("run-daily")
def run_daily_cmd(
    skip_ingest: Annotated[
        bool, typer.Option("--skip-ingest", help="Skip ingestion stage")
    ] = False,
    skip_enrich: Annotated[
        bool, typer.Option("--skip-enrich", help="Skip enrichment/embedding stage")
    ] = False,
    skip_match: Annotated[bool, typer.Option("--skip-match", help="Skip matching stage")] = False,
    skip_notify: Annotated[
        bool, typer.Option("--skip-notify", help="Skip rules and dispatch stages")
    ] = False,
    include_test_users: Annotated[
        bool,
        typer.Option(
            "--include-test-users",
            help="Include synthetic test email domains (e.g. example.edu/example.com) in non-prod",
        ),
    ] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Run non-destructively without DB/SMTP mutations")
    ] = False,
) -> None:
    """Run the full daily pipeline (ingest -> enrich -> match -> notify -> dispatch)."""
    settings = get_settings()
    configure_logging(settings.log_level)

    async def _run() -> None:
        engine = get_engine()
        factory = get_session_factory()
        runner = DailyPipelineRunner(engine=engine, session_factory=factory, settings=settings)
        try:
            summary = await runner.run_daily(
                skip_ingest=skip_ingest,
                skip_enrich=skip_enrich,
                skip_match=skip_match,
                skip_notify=skip_notify,
                include_test_users=include_test_users,
                dry_run=dry_run,
            )
        finally:
            await engine.dispose()
        typer.echo(
            f"run-daily status={summary.status} dry_run={summary.dry_run} "
            f"lock={summary.lock_acquired} ingest={summary.ingest_status} "
            f"enrich={summary.enrich_status} matched_users={summary.match_users_total} "
            f"notify_queued={summary.notify_queued} sent={summary.dispatch_sent} "
            f"failed={summary.dispatch_failed} errors={len(summary.errors)}"
        )

    asyncio.run(_run(), loop_factory=selector_loop_factory)


@cli.command("report")
def report_cmd(
    last: Annotated[str, typer.Option(help="Lookback window e.g. 7d, 24h")] = "7d",
) -> None:
    """Print non-PII pipeline, source, LLM, and notification metrics for the recent window."""
    settings = get_settings()
    configure_logging(settings.log_level)
    try:
        window = parse_report_window(last)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc

    async def _run() -> None:
        engine = get_engine()
        factory = get_session_factory()
        try:
            report = await build_operator_report(factory, window=window)
        finally:
            await engine.dispose()

        typer.echo(f"=== GetSwydd Operator Report (last {report.window_label}) ===")
        typer.echo("Pipeline runs:")
        if not report.pipeline_runs:
            typer.echo("  (none)")
        for kind, status, count in report.pipeline_runs:
            typer.echo(f"  - {kind} [{status}]: {count}")

        typer.echo("Enabled sources with errors:")
        if not report.source_errors:
            typer.echo("  (none)")
        for name, err in report.source_errors:
            typer.echo(f"  - {name}: {err[:120]}")

        typer.echo("LLM calls:")
        if not report.llm_calls:
            typer.echo("  (none)")
        for purpose, provider, calls, inp, out, cost in report.llm_calls:
            typer.echo(f"  - {purpose} ({provider}): calls={calls} in={inp} out={out} cost=${cost}")

        typer.echo("Notifications:")
        if not report.notifications:
            typer.echo("  (none)")
        for kind, channel, status, count in report.notifications:
            typer.echo(f"  - {kind} [{channel}/{status}]: {count}")

    asyncio.run(_run(), loop_factory=selector_loop_factory)


@cli.command("cleanup-retention")
def cleanup_retention_cmd(
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Preview rows to be purged without committing changes")
    ] = False,
) -> None:
    """Purge expired unconfirmed resumes (30d) and aged unsaved matches (90d)."""
    settings = get_settings()
    configure_logging(settings.log_level)

    async def _run() -> None:
        engine = get_engine()
        factory = get_session_factory()
        try:
            res = await RetentionService(
                session_factory=factory, settings=settings
            ).cleanup_retention(dry_run=dry_run)
            typer.echo(
                f"cleanup-retention dry_run={res.dry_run} "
                f"resumes={res.unconfirmed_resumes_deleted} files={res.unconfirmed_files_removed} "
                f"matches={res.old_matches_deleted} notifications={res.old_notifications_deleted}"
            )
        finally:
            await engine.dispose()

    asyncio.run(_run(), loop_factory=selector_loop_factory)


@cli.command("seed-dev-notifications")
def seed_dev_notifications_cmd(
    email: Annotated[str, typer.Option(help="Verified/dev user email to populate inbox for")],
    clear: Annotated[
        bool, typer.Option("--clear", help="Remove previously seeded dev-seed notifications only")
    ] = False,
) -> None:
    """Insert or clear labeled sample in-app notifications for local UI testing (non-prod only)."""
    settings = get_settings()
    configure_logging(settings.log_level)
    if settings.app_env == "production":
        typer.echo("Refused: seed-dev-notifications cannot run in production.", err=True)
        raise typer.Exit(code=1)

    async def _run() -> None:
        engine = get_engine()
        factory = get_session_factory()
        try:
            async with factory() as db, db.begin():
                user = (
                    await db.execute(
                        select(User).where(func.lower(User.email) == email.strip().lower())
                    )
                ).scalar_one_or_none()
                if user is None:
                    typer.echo("User not found.", err=True)
                    raise typer.Exit(code=1)

                deleted_res = await db.execute(
                    delete(Notification)
                    .where(
                        Notification.user_id == user.id,
                        Notification.dedupe_key.like("dev-seed:%"),
                    )
                    .returning(Notification.id)
                )
                cleared_count = len(deleted_res.all())
                if clear:
                    typer.echo(f"seed-dev-notifications cleared={cleared_count} user_id={user.id}")
                    return

                active_jobs = list(
                    (await db.execute(select(Job).where(Job.is_active.is_(True)).limit(4)))
                    .scalars()
                    .all()
                )
                now = datetime.now(UTC)

                def _job_id(idx: int) -> UUID | None:
                    return active_jobs[idx].id if idx < len(active_jobs) else None

                def _job_title(idx: int, fallback: str) -> str:
                    return active_jobs[idx].title if idx < len(active_jobs) else fallback

                def _job_company(idx: int, fallback: str) -> str:
                    return active_jobs[idx].company if idx < len(active_jobs) else fallback

                def _job_url(idx: int, fallback: str) -> str:
                    if idx < len(active_jobs) and active_jobs[idx].apply_url:
                        return active_jobs[idx].apply_url or fallback
                    return fallback

                samples = [
                    Notification(
                        user_id=user.id,
                        job_id=_job_id(0),
                        kind="new_strong_match",
                        channel="inapp",
                        dedupe_key=f"dev-seed:{user.id}:strong-1",
                        payload_json={
                            "is_dev_seed": True,
                            "job_id": str(_job_id(0)) if _job_id(0) else None,
                            "title": _job_title(0, "Software Engineer Intern (Backend)"),
                            "company": _job_company(0, "Razorpay"),
                            "location": "Bengaluru",
                            "is_remote": False,
                            "final_score": 66.2,
                            "priority": "good_fit",
                            "reasons": [
                                "Matches your Python, FastAPI, and PostgreSQL skill evidence.",
                                "Secondary fit: Bengaluru aligns with your preferred cities.",
                            ],
                            "apply_url": _job_url(0, "https://razorpay.com/jobs/example"),
                        },
                        status="sent",
                        scheduled_for=now - timedelta(minutes=25),
                        sent_at=now - timedelta(minutes=25),
                        read_at=None,
                        created_at=now - timedelta(minutes=25),
                    ),
                    Notification(
                        user_id=user.id,
                        job_id=_job_id(1),
                        kind="deadline_reminder",
                        channel="inapp",
                        dedupe_key=f"dev-seed:{user.id}:deadline-t3",
                        payload_json={
                            "is_dev_seed": True,
                            "job_id": str(_job_id(1)) if _job_id(1) else None,
                            "title": _job_title(1, "SDE Intern — Cloud Platform"),
                            "company": _job_company(1, "Atlassian"),
                            "location": "Bengaluru",
                            "is_remote": True,
                            "deadline": (now + timedelta(days=3)).date().isoformat(),
                            "days_left": 3,
                            "apply_url": _job_url(
                                1, "https://www.atlassian.com/company/careers/example"
                            ),
                        },
                        status="sent",
                        scheduled_for=now - timedelta(hours=2),
                        sent_at=now - timedelta(hours=2),
                        read_at=None,
                        created_at=now - timedelta(hours=2),
                    ),
                    Notification(
                        user_id=user.id,
                        job_id=_job_id(2),
                        kind="new_strong_match",
                        channel="inapp",
                        dedupe_key=f"dev-seed:{user.id}:strong-2",
                        payload_json={
                            "is_dev_seed": True,
                            "job_id": str(_job_id(2)) if _job_id(2) else None,
                            "title": _job_title(2, "Full Stack Developer Intern"),
                            "company": _job_company(2, "Zerodha"),
                            "location": "Bengaluru",
                            "is_remote": False,
                            "final_score": 63.4,
                            "priority": "good_fit",
                            "reasons": [
                                "Strong TypeScript, React, and REST API overlap.",
                            ],
                            "apply_url": _job_url(2, "https://zerodha.com/careers/example"),
                        },
                        status="sent",
                        scheduled_for=now - timedelta(hours=4),
                        sent_at=now - timedelta(hours=4),
                        read_at=None,
                        created_at=now - timedelta(hours=4),
                    ),
                    Notification(
                        user_id=user.id,
                        job_id=None,
                        kind="daily_digest",
                        channel="inapp",
                        dedupe_key=f"dev-seed:{user.id}:digest-today",
                        payload_json={
                            "is_dev_seed": True,
                            "digest_date": now.date().isoformat(),
                            "new_matches_count": 2,
                            "upcoming_deadlines_count": 1,
                            "matches": [
                                {
                                    "job_id": str(_job_id(0)) if _job_id(0) else None,
                                    "title": _job_title(0, "Backend Engineer Intern"),
                                    "company": _job_company(0, "Razorpay"),
                                    "final_score": 66.2,
                                },
                                {
                                    "job_id": str(_job_id(3)) if _job_id(3) else None,
                                    "title": _job_title(3, "Platform Engineering Intern"),
                                    "company": _job_company(3, "Groww"),
                                    "final_score": 61.0,
                                },
                            ],
                            "deadlines": [
                                {
                                    "job_id": str(_job_id(1)) if _job_id(1) else None,
                                    "title": _job_title(1, "SDE Intern — Cloud Platform"),
                                    "company": _job_company(1, "Atlassian"),
                                    "deadline": (now + timedelta(days=3)).date().isoformat(),
                                    "days_left": 3,
                                }
                            ],
                        },
                        status="sent",
                        scheduled_for=now - timedelta(hours=6),
                        sent_at=now - timedelta(hours=6),
                        read_at=now - timedelta(hours=3),
                        created_at=now - timedelta(hours=6),
                    ),
                    Notification(
                        user_id=user.id,
                        job_id=_job_id(3),
                        kind="deadline_reminder",
                        channel="inapp",
                        dedupe_key=f"dev-seed:{user.id}:deadline-t1",
                        payload_json={
                            "is_dev_seed": True,
                            "job_id": str(_job_id(3)) if _job_id(3) else None,
                            "title": _job_title(3, "Graduate Engineer Trainee — Platform"),
                            "company": _job_company(3, "BrowserStack"),
                            "location": "Mumbai",
                            "is_remote": True,
                            "deadline": (now + timedelta(days=1)).date().isoformat(),
                            "days_left": 1,
                            "apply_url": _job_url(3, "https://www.browserstack.com/careers"),
                        },
                        status="sent",
                        scheduled_for=now - timedelta(days=1, hours=1),
                        sent_at=now - timedelta(days=1, hours=1),
                        read_at=now - timedelta(hours=20),
                        created_at=now - timedelta(days=1, hours=1),
                    ),
                    Notification(
                        user_id=user.id,
                        job_id=None,
                        kind="daily_digest",
                        channel="inapp",
                        dedupe_key=f"dev-seed:{user.id}:digest-yesterday",
                        payload_json={
                            "is_dev_seed": True,
                            "digest_date": (now - timedelta(days=1)).date().isoformat(),
                            "new_matches_count": 1,
                            "upcoming_deadlines_count": 0,
                            "matches": [
                                {
                                    "job_id": str(_job_id(2)) if _job_id(2) else None,
                                    "title": _job_title(2, "Full Stack Developer Intern"),
                                    "company": _job_company(2, "Zerodha"),
                                    "final_score": 63.4,
                                }
                            ],
                            "deadlines": [],
                        },
                        status="sent",
                        scheduled_for=now - timedelta(days=1, hours=4),
                        sent_at=now - timedelta(days=1, hours=4),
                        read_at=now - timedelta(days=1, hours=2),
                        created_at=now - timedelta(days=1, hours=4),
                    ),
                ]
                db.add_all(samples)
                typer.echo(
                    f"seed-dev-notifications cleared={cleared_count} seeded={len(samples)} "
                    f"user_id={user.id} (unread=3, read=3)"
                )
        finally:
            await engine.dispose()

    asyncio.run(_run(), loop_factory=selector_loop_factory)


@cli.command("fetch-embedding-model")
def fetch_embedding_model_cmd(
    model_name: Annotated[
        str | None,
        typer.Option(help="Approved local model name (defaults to LOCAL_EMBEDDING_MODEL)"),
    ] = None,
    revision: Annotated[
        str | None,
        typer.Option(help="Pinned Hugging Face commit SHA (defaults to spec/config revision)"),
    ] = None,
) -> None:
    """Download and verify a pinned local ONNX embedding model for offline runtime use."""
    from app.llm.local_embedder import (
        ensure_pinned_model_cached,
        resolve_local_model_spec,
    )

    settings = get_settings()
    target_model = model_name or settings.local_embedding_model
    spec = resolve_local_model_spec(target_model)
    effective_rev = revision or (
        settings.local_embedding_revision
        if target_model == settings.local_embedding_model
        else spec.default_revision
    )
    resolved_dir = ensure_pinned_model_cached(
        model_name=spec.model_name,
        cache_dir=settings.local_embedding_cache_dir,
        revision=effective_rev,
        local_files_only=False,
    )
    typer.echo(
        f"fetch-embedding-model model={spec.model_name} dim={spec.dimension} "
        f"license={spec.license_id} revision={effective_rev} path={resolved_dir}"
    )


@cli.command("tailor-prewarm")
def tailor_prewarm_cmd(
    user_id: Annotated[str, typer.Option("--user-id", help="Confirmed user UUID")],
    job_ids: Annotated[
        str,
        typer.Option("--job-ids", help="Comma-separated job UUIDs to pre-generate and cache"),
    ],
    live: Annotated[
        bool,
        typer.Option("--live", help="Force live Groq ZDR instead of TAILOR_USE_FAKE_IN_DEV"),
    ] = False,
) -> None:
    """Pre-generate and cache grounded tailored resumes & cover letters for demo pairs."""
    from app.services.tailoring_service import TailoringService

    settings = get_settings()
    if live:
        settings = settings.model_copy(update={"tailor_use_fake_in_dev": False})
    configure_logging(settings.log_level)

    uid = UUID(user_id.strip())
    parsed_jobs = [UUID(j.strip()) for j in job_ids.split(",") if j.strip()]
    if not parsed_jobs:
        typer.echo("tailor-prewarm requires at least one --job-ids UUID")
        raise typer.Exit(code=2)

    async def _run() -> None:
        engine = get_engine()
        sf = get_session_factory()
        svc = TailoringService(engine=engine, session_factory=sf, settings=settings)
        try:
            for jid in parsed_jobs:
                doc = await svc.generate_for_job(user_id=uid, job_id=jid)
                typer.echo(
                    f"tailor-prewarm job_id={jid} cached={doc.cached} "
                    f"literal={doc.matched_count_before}/{doc.total_keywords_count}->"
                    f"{doc.matched_count_after}/{doc.total_keywords_count} "
                    f"({doc.ats_before:.1f}%->{doc.ats_after:.1f}%) "
                    f"alias=({doc.ats_alias_before:.1f}%->{doc.ats_alias_after:.1f}%)"
                )
        finally:
            await engine.dispose()

    asyncio.run(_run(), loop_factory=selector_loop_factory)


@cli.command("seed-tracker-demo")
def seed_tracker_demo_cmd(
    email: Annotated[str, typer.Option("--email", help="Target synthetic/dev account email")],
    clear: Annotated[
        bool, typer.Option("--clear", help="Remove seeded tracker-demo rows before/without seeding")
    ] = False,
) -> None:
    """Seed synthetic multi-source tracker cards and stage history (non-production only)."""
    from datetime import UTC, datetime, timedelta
    from uuid import uuid4

    from sqlalchemy import delete, select

    from app.db.models.job import Job, JobSource
    from app.db.models.match import UserJobStatus
    from app.db.models.tracker import ApplicationStageEvent
    from app.db.models.user import User

    settings = get_settings()
    if settings.app_env == "production":
        typer.echo("Refusing to seed tracker demo data when APP_ENV=production.")
        raise typer.Exit(code=1)

    async def _run() -> None:
        engine = get_engine()
        sf = get_session_factory()
        try:
            async with sf() as db, db.begin():
                user = (
                    await db.execute(select(User).where(User.email == email.strip().lower()))
                ).scalar_one_or_none()
                if user is None:
                    typer.echo(f"User not found: {email}")
                    raise typer.Exit(code=1)

                demo_job_ids = list(
                    (await db.execute(select(Job.id).where(Job.external_id.like("tracker-demo-%"))))
                    .scalars()
                    .all()
                )
                if demo_job_ids:
                    await db.execute(
                        delete(ApplicationStageEvent).where(
                            ApplicationStageEvent.user_id == user.id,
                            ApplicationStageEvent.job_id.in_(demo_job_ids),
                        )
                    )
                    await db.execute(
                        delete(UserJobStatus).where(
                            UserJobStatus.user_id == user.id,
                            UserJobStatus.job_id.in_(demo_job_ids),
                        )
                    )
                    await db.execute(delete(Job).where(Job.id.in_(demo_job_ids)))

                if clear:
                    typer.echo(f"Cleared {len(demo_job_ids)} synthetic tracker demo jobs.")
                    return

                sources: dict[str, JobSource] = {}
                for kind, name, base_url in (
                    (
                        "greenhouse",
                        "tracker-demo-gh",
                        "https://boards-api.greenhouse.io/v1/boards/demo/jobs",
                    ),
                    ("lever", "tracker-demo-lever", "https://api.lever.co/v0/postings/demo"),
                    ("adzuna", "tracker-demo-adzuna", "https://api.adzuna.com/v1/api"),
                    ("manual_csv", "tracker-demo-csv", "https://example.edu/csv"),
                    ("user_capture", "tracker-demo-capture", "https://getswydd.local/capture"),
                ):
                    src = (
                        await db.execute(select(JobSource).where(JobSource.kind == kind).limit(1))
                    ).scalar_one_or_none()
                    if src is None:
                        src = JobSource(id=uuid4(), name=name, kind=kind, base_url=base_url)
                        db.add(src)
                        await db.flush()
                    sources[kind] = src

                now = datetime.now(UTC)
                samples = [
                    # Greenhouse: 2 applied -> 1 interview (50%)
                    (
                        "gh-1",
                        "greenhouse",
                        "Greenhouse",
                        "Backend Intern",
                        "Razorpay Demo",
                        "interview",
                        10,
                        None,
                    ),
                    (
                        "gh-2",
                        "greenhouse",
                        "Greenhouse",
                        "Platform Intern",
                        "Zerodha Demo",
                        "applied",
                        16,
                        7,
                    ),
                    # Lever: 2 applied -> 1 offer (50%)
                    (
                        "lv-1",
                        "lever",
                        "Lever",
                        "Full Stack Intern",
                        "Postman Demo",
                        "offer",
                        12,
                        None,
                    ),
                    (
                        "lv-2",
                        "lever",
                        "Lever",
                        "API Engineer Intern",
                        "BrowserStack Demo",
                        "saved",
                        3,
                        None,
                    ),
                    # Adzuna: 2 applied -> 1 rejected (50%)
                    (
                        "az-1",
                        "adzuna",
                        "Adzuna",
                        "Python Junior Dev",
                        "Kaveri Systems Demo",
                        "rejected",
                        9,
                        None,
                    ),
                    ("az-2", "adzuna", "Adzuna", "SDE Intern", "NilaCloud Demo", "applied", 4, 7),
                    # Unstop capture: 1 applied -> 1 interview
                    (
                        "un-1",
                        "user_capture",
                        "Unstop",
                        "Cloud Security Intern",
                        "FinShield Demo",
                        "interview",
                        8,
                        None,
                    ),
                    # Manual CSV: 1 applied -> still applied
                    (
                        "cs-1",
                        "manual_csv",
                        "Manual CSV",
                        "Campus SWE Trainee",
                        "Campus Placement Cell",
                        "applied",
                        2,
                        3,
                    ),
                ]
                created = 0
                for slug, skind, slabel, title, comp, target, days_ago, rem_days in samples:
                    is_priv = skind == "user_capture"
                    jid = uuid4()
                    db.add(
                        Job(
                            id=jid,
                            source_id=sources[skind].id,
                            external_id=f"tracker-demo-{slug}",
                            canonical_key=f"ck-tracker-demo-{slug}-{user.id.hex[:6]}",
                            title=title,
                            company=comp,
                            location="Bengaluru",
                            country="India",
                            is_remote=False,
                            opportunity_type="internship",
                            description_text=(
                                f"Synthetic demo posting for {title} using Python and SQL."
                            ),
                            required_skills=["Python", "SQL", "REST APIs"],
                            preferred_skills=["FastAPI", "Docker"],
                            apply_url=f"https://example.edu/jobs/tracker-demo-{slug}",
                            origin="user_capture"
                            if is_priv
                            else ("manual_csv" if skind == "manual_csv" else "official_api"),
                            visibility="private" if is_priv else "shared",
                            owner_user_id=user.id if is_priv else None,
                            source_label=slabel,
                            eligibility_json={"india_eligible": True},
                            content_hash=uuid4().hex,
                            is_active=True,
                        )
                    )
                    await db.flush()
                    base_at = now - timedelta(days=days_ago)
                    db.add(
                        UserJobStatus(
                            user_id=user.id,
                            job_id=jid,
                            status="saved" if target == "saved" else "applied",
                            tracker_stage=target,
                            tracker_updated_at=base_at,
                            reminder_interval_days=rem_days,
                            created_at=base_at,
                            updated_at=base_at,
                        )
                    )
                    if target == "saved":
                        db.add(
                            ApplicationStageEvent(
                                user_id=user.id,
                                job_id=jid,
                                from_stage=None,
                                to_stage="saved",
                                at=base_at,
                            )
                        )
                    else:
                        app_at = base_at - timedelta(days=1) if target != "applied" else base_at
                        db.add(
                            ApplicationStageEvent(
                                user_id=user.id,
                                job_id=jid,
                                from_stage="saved",
                                to_stage="applied",
                                at=app_at,
                            )
                        )
                        if target != "applied":
                            db.add(
                                ApplicationStageEvent(
                                    user_id=user.id,
                                    job_id=jid,
                                    from_stage="applied",
                                    to_stage=target,
                                    at=base_at,
                                )
                            )
                    created += 1
            typer.echo(f"Seeded {created} synthetic tracker demo cards for {email}.")
        finally:
            await engine.dispose()

    asyncio.run(_run(), loop_factory=selector_loop_factory)


@cli.command("seed-admin")
def seed_admin_cmd(
    email: Annotated[
        str | None,
        typer.Option("--email", help="Admin login email (defaults to ADMIN_EMAIL from .env)"),
    ] = None,
    password: Annotated[
        str | None,
        typer.Option("--password", help="Admin password (defaults to ADMIN_PASSWORD from .env)"),
    ] = None,
) -> None:
    """Create or promote an admin user from ADMIN_EMAIL / ADMIN_PASSWORD safely."""
    from app.services.admin_service import seed_admin_account

    settings = get_settings()
    raw_email = (email if email is not None else settings.admin_email).strip()
    raw_pw = password if password is not None else settings.admin_password.get_secret_value()

    async def _run() -> None:
        engine = get_engine()
        sf = get_session_factory()
        try:
            async with sf() as db, db.begin():
                user, created = await seed_admin_account(
                    db,
                    email=raw_email,
                    password=raw_pw,
                    settings=settings,
                )
            typer.echo(f"seed-admin user_id={user.id} role={user.role} created={created}")
        finally:
            await engine.dispose()

    asyncio.run(_run(), loop_factory=selector_loop_factory)


if __name__ == "__main__":
    cli()
