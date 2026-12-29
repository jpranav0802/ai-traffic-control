"""Show what every team spent this month, and how much of its budget that is.

Run it with:  uv run python -m scripts.spending
"""
import asyncio
import sys

from psycopg_pool import PoolTimeout

from gateway.database import create_tables, make_pool
from gateway.usage import budgets, spending_this_month


async def main() -> None:
    async with make_pool() as pool:
        try:
            await create_tables(pool)
            rows = await spending_this_month(pool)
            teams = await budgets(pool)
        except PoolTimeout:
            sys.exit("Can't reach Postgres. Start it with: docker compose up -d")
    if not teams:
        sys.exit("There are no teams yet. Add one with: uv run python -m scripts.add_team my-team")
    print(f"{'Team':<16} {'Answered by':<24} {'Questions':>9} {'Tokens in':>10} {'Tokens out':>10} {'Cost':>12}")
    for team, model, questions, tokens_in, tokens_out, cost in rows:
        print(f"{team:<16} {model:<24} {questions:>9,} {tokens_in:>10,} {tokens_out:>10,} {f'${cost:.6f}':>12}")
    print()
    for team, spent, budget, answers, saved in teams:
        print(f"{team} has used ${spent:.6f} of its ${budget:.2f} budget")
        if answers:
            print(f"  Free answers from the cache: {answers:,} (saved ${saved:.6f})")


if __name__ == "__main__":
    asyncio.run(main())
