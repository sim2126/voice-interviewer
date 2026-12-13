from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool


def make_pool(database_url: str, *, max_size: int = 6) -> AsyncConnectionPool:
    return AsyncConnectionPool(
        database_url,
        min_size=0,
        max_size=max_size,
        timeout=5,
        open=False,
        kwargs={"row_factory": dict_row, "connect_timeout": 5},
    )
