"""The connection to Postgres, and the tables we keep there."""
import os

from psycopg_pool import AsyncConnectionPool

LOCAL = "postgresql://gateway:local-only@127.0.0.1:5433/gateway"

TABLES = """
CREATE TABLE IF NOT EXISTS teams (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name       text NOT NULL UNIQUE,
    key_hash   text NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now()
)
"""


def make_pool() -> AsyncConnectionPool:
    """A few open connections that all questions share, because opening a new one each time is slow."""
    return AsyncConnectionPool(
        os.environ.get("DATABASE_URL", LOCAL),
        open=False,
        min_size=1,
        max_size=10,
        timeout=5,
        # Test each connection before using it, so we recover by ourselves if Postgres restarts.
        check=AsyncConnectionPool.check_connection,
    )


async def create_tables(pool: AsyncConnectionPool) -> None:
    async with pool.connection() as database:
        await database.execute(TABLES)
