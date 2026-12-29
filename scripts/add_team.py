"""Add a team, and show its key once.

Start Postgres first, then run:  uv run python -m scripts.add_team marketing
"""
import asyncio
import sys

from psycopg.errors import UniqueViolation
from psycopg_pool import PoolTimeout

from gateway.database import create_tables, make_pool
from gateway.teams import add_team


async def main(name: str) -> None:
    async with make_pool() as pool:
        try:
            await create_tables(pool)
            key = await add_team(pool, name)
        except PoolTimeout:
            sys.exit("Can't reach Postgres. Start it with: docker compose up -d")
        except UniqueViolation:
            sys.exit(f"There is already a team called '{name}'")
    print(f"Added team '{name}'. Its key, shown only this once:\n{key}")


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].strip():
        sys.exit("Use it like this:  uv run python -m scripts.add_team marketing")
    asyncio.run(main(sys.argv[1].strip()))
