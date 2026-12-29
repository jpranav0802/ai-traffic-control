"""Change how much a team may spend each month, in dollars.

Run it with:  uv run python -m scripts.set_budget marketing 2.50
"""
import asyncio
import sys
from decimal import Decimal, InvalidOperation

from psycopg_pool import PoolTimeout

from gateway.database import create_tables, make_pool
from gateway.teams import set_budget


async def main(name: str, dollars: Decimal) -> None:
    async with make_pool() as pool:
        try:
            await create_tables(pool)
            found = await set_budget(pool, name, dollars)
        except PoolTimeout:
            sys.exit("Can't reach Postgres. Start it with: docker compose up -d")
    if not found:
        sys.exit(f"There is no team called '{name}'")
    print(f"'{name}' can now spend ${dollars} a month")


if __name__ == "__main__":
    try:
        name, text = sys.argv[1:]
        dollars = Decimal(text)
        if not dollars.is_finite() or dollars < 0:
            raise ValueError
    except (ValueError, InvalidOperation):
        sys.exit("Use it like this:  uv run python -m scripts.set_budget marketing 2.50")
    asyncio.run(main(name, dollars))
