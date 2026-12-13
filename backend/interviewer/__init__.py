import asyncio
import sys

if sys.platform == "win32":
    # Psycopg's async connections require a selector loop on Windows.
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
