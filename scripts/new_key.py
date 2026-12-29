"""Give a team a new key, for example because the old one leaked. The old one stops working at once.

Run it with:  uv run python -m scripts.new_key marketing
"""
import asyncio
import sys

from psycopg_pool import PoolTimeout

from gateway.database import make_pool
from gateway.teams import replace_key


async def main(name: str) -> None:
    async with make_pool() as pool:
        try:
            key = await replace_key(pool, name)
        except PoolTimeout:
            sys.exit("Can't reach Postgres. Start it with: docker compose up -d")
    if key is None:
        sys.exit(f"There is no team called '{name}'")
    print(f"New key for '{name}', shown only this once:\n{key}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Use it like this:  uv run python -m scripts.new_key marketing")
    asyncio.run(main(sys.argv[1].strip()))
