import asyncio
import os
from pathlib import Path

from . import config  # noqa: F401 - loads the local environment
from .db import make_pool

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


async def migrate(database_url: str) -> None:
    async with make_pool(database_url, max_size=1) as pool, pool.connection() as conn:
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(576712830)")
            await conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations (version text PRIMARY KEY)"
            )
            cursor = await conn.execute("SELECT version FROM schema_migrations")
            installed = {row["version"] for row in await cursor.fetchall()}
            for path in sorted(MIGRATIONS.glob("*.sql")):
                if path.stem in installed:
                    continue
                await conn.execute(path.read_text(encoding="utf-8"), prepare=False)
                await conn.execute("INSERT INTO schema_migrations VALUES (%s)", (path.stem,))
                print(f"Applied migration {path.stem}", flush=True)


if __name__ == "__main__":
    asyncio.run(migrate(os.environ["DATABASE_URL"]))
