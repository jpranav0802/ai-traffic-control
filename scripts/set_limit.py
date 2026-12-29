"""Change how many questions a team can send per minute.

Run it with:  uv run python -m scripts.set_limit marketing 60
"""
import asyncio
import sys

from psycopg_pool import PoolTimeout

from gateway.database import create_tables, make_pool
from gateway.teams import set_limit


async def main(name: str, limit: int) -> None:
    async with make_pool() as pool:
        try:
            await create_tables(pool)
            found = await set_limit(pool, name, limit)
        except PoolTimeout:
            sys.exit("Can't reach Postgres. Start it with: docker compose up -d")
    if not found:
        sys.exit(f"There is no team called '{name}'")
    print(f"'{name}' can now send {limit:,} questions a minute")


if __name__ == "__main__":
    try:
        name, text = sys.argv[1:]
        limit = int(text)
        if not 1 <= limit <= 1_000_000:
            raise ValueError
    except ValueError:
        sys.exit("Use it like this:  uv run python -m scripts.set_limit marketing 60")
    asyncio.run(main(name, limit))
