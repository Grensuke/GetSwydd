"""Custom uvicorn loop factory ensuring SelectorEventLoop on Windows for psycopg 3 async."""

import asyncio


def selector_loop_factory() -> asyncio.AbstractEventLoop:
    """Return a SelectorEventLoop instance compatible with psycopg 3 async on Windows."""
    return asyncio.SelectorEventLoop()
