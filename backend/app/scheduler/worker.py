"""Separate APScheduler 3.11.x worker process running daily pipeline and hourly notify ticks."""

import asyncio
import contextlib
import signal
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging, get_logger
from app.core.loop import selector_loop_factory
from app.db.session import get_engine, get_session_factory
from app.scheduler.pipeline import DailyPipelineRunner, recover_stuck_pipeline_runs_on_startup
from app.services.match_service import recover_stuck_match_runs_on_startup

logger = get_logger(__name__)


def build_worker_scheduler(
    *,
    runner: DailyPipelineRunner,
    settings: Settings,
) -> AsyncIOScheduler:
    """Create configured APScheduler AsyncIOScheduler with daily cron and hourly tick."""
    tz = ZoneInfo(settings.default_timezone)
    scheduler = AsyncIOScheduler(
        timezone=tz,
        job_defaults={
            "coalesce": True,
            "max_instances": 1,
        },
    )
    daily_trigger = CronTrigger.from_crontab(settings.daily_run_cron, timezone=tz)
    scheduler.add_job(
        runner.run_daily,
        trigger=daily_trigger,
        id="daily_pipeline",
        name="Daily ingest, enrich, match, notify pipeline",
        misfire_grace_time=settings.scheduler_daily_misfire_grace_seconds,
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
    hourly_trigger = CronTrigger(minute=0, timezone=tz)
    scheduler.add_job(
        runner.run_hourly_notification_tick,
        trigger=hourly_trigger,
        id="hourly_notification_tick",
        name="Hourly digest and quiet-hours notification dispatch",
        misfire_grace_time=settings.scheduler_hourly_misfire_grace_seconds,
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
    return scheduler


async def run_worker(*, stop_event: asyncio.Event | None = None) -> None:
    """Recover stale runs, start APScheduler jobs, and wait cleanly for termination signal."""
    settings = get_settings()
    configure_logging(settings.log_level)
    shutdown_event = stop_event or asyncio.Event()

    engine = get_engine()
    session_factory = get_session_factory()
    try:
        swept_pipeline = await recover_stuck_pipeline_runs_on_startup(
            session_factory,
            stale_minutes=settings.pipeline_stale_running_minutes,
        )
        swept_matches = await recover_stuck_match_runs_on_startup(session_factory)
        if swept_pipeline or swept_matches:
            logger.warning(
                "Recovered interrupted worker runs on startup",
                extra={
                    "extra_fields": {
                        "pipeline_runs": swept_pipeline,
                        "match_runs": swept_matches,
                    }
                },
            )
    except Exception as exc:
        logger.warning(
            "Startup recovery sweep skipped",
            extra={"extra_fields": {"err": type(exc).__name__}},
        )

    runner = DailyPipelineRunner(engine=engine, session_factory=session_factory, settings=settings)
    scheduler = build_worker_scheduler(runner=runner, settings=settings)

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, shutdown_event.set)

    scheduler.start()
    logger.info(
        "GetSwydd APScheduler worker started",
        extra={
            "extra_fields": {
                "timezone": settings.default_timezone,
                "daily_cron": settings.daily_run_cron,
                "jobs": [job.id for job in scheduler.get_jobs()],
            }
        },
    )
    try:
        await shutdown_event.wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        with contextlib.suppress(Exception):
            scheduler.shutdown(wait=False)
        await engine.dispose()
        logger.info("GetSwydd worker stopped")


if __name__ == "__main__":
    asyncio.run(run_worker(), loop_factory=selector_loop_factory)
