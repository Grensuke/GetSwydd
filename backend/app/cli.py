"""Operator CLI for GetSwydd pipelines and diagnostics."""

import asyncio
from typing import Annotated

import typer
import uvicorn
from sqlalchemy import text

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.core.loop import selector_loop_factory
from app.db.session import get_engine, get_session_factory
from app.resume.taxonomy_seed import seed_taxonomy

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


if __name__ == "__main__":
    cli()
