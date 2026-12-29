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
);

CREATE TABLE IF NOT EXISTS usage (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    team_id     bigint NOT NULL REFERENCES teams,
    asked_for   text NOT NULL,
    answered_by text NOT NULL,
    tokens_in   integer NOT NULL,
    tokens_out  integer NOT NULL,
    cost        numeric NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- Lets Postgres find one team's month quickly, without reading everyone's questions.
CREATE INDEX IF NOT EXISTS usage_by_team ON usage (team_id, created_at);

-- Added later, for budgets. "waiting" means the money is set aside, but we don't have the answer yet.
ALTER TABLE teams ADD COLUMN IF NOT EXISTS monthly_budget numeric NOT NULL DEFAULT 1 CHECK (monthly_budget >= 0);
ALTER TABLE usage ADD COLUMN IF NOT EXISTS waiting boolean NOT NULL DEFAULT false;

-- Added later, for rate limits. See limits.py.
ALTER TABLE teams ADD COLUMN IF NOT EXISTS questions_per_minute integer NOT NULL DEFAULT 60
    CHECK (questions_per_minute > 0);
ALTER TABLE teams ADD COLUMN IF NOT EXISTS tickets double precision;  -- empty means a full bucket
ALTER TABLE teams ADD COLUMN IF NOT EXISTS tickets_at timestamptz NOT NULL DEFAULT now();

-- Added later, for saved answers: what the question would have cost. Empty if a model answered it.
ALTER TABLE usage ADD COLUMN IF NOT EXISTS saved numeric;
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
