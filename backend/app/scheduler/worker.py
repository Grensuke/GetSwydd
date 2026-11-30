"""Worker process entrypoint (APScheduler pipeline added in M8)."""

import asyncio
import contextlib
import signal

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger

logger = get_logger(__name__)


async def run_worker() -> None:
    """Keep the worker process alive cleanly until SIGTERM/SIGINT."""
    settings = get_settings()
    configure_logging(settings.log_level)
    stop_event = asyncio.Event()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop_event.set)

    logger.info(
        "GetSwydd worker started (M0 standby)",
        extra={"extra_fields": {"timezone": settings.default_timezone}},
    )
    try:
        await stop_event.wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        logger.info("GetSwydd worker stopped")


if __name__ == "__main__":
    asyncio.run(run_worker())
