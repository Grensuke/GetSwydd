"""GetSwydd backend package."""

import asyncio
import sys

# Psycopg 3 async requires SelectorEventLoop on Windows instead of ProactorEventLoop
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
