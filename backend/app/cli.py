"""Operator CLI for GetSwydd pipelines and diagnostics."""

import asyncio
from pathlib import Path
from typing import Annotated
from uuid import UUID

import typer
import uvicorn
from sqlalchemy import text

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.core.loop import selector_loop_factory
from app.db.repositories.match_repo import MatchRepository
from app.db.session import get_engine, get_session_factory
from app.jobs.url_verifier import verify_active_apply_urls
from app.resume.taxonomy_seed import seed_taxonomy
from app.services.job_enrichment_service import JobEnrichmentService
from app.services.job_ingestion_service import JobIngestionService
from app.services.match_service import MatchService
from app.services.profile_embedding_rebuild import rebuild_profile_embeddings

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
                async with factory() as db:
                    target_ids = await MatchRepository(db).list_active_confirmed_user_ids()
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


if __name__ == "__main__":
    cli()
