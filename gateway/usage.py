"""Budgets, and what each question cost. We never save the question or the answer, only the numbers.

Every question goes through two steps:
1. reserve: before asking a model, set aside the most the question could cost.
2. settle:  once we have the answer, replace that with the real cost.
"""
from decimal import Decimal

from psycopg_pool import AsyncConnectionPool

from gateway.messages import Answer, Question
from gateway.models import BACKUPS
from gateway.prices import cost
from gateway.teams import Team

# Months start at midnight UTC.
THIS_MONTH = "usage.created_at >= date_trunc('month', now(), 'UTC')"


class BudgetReached(Exception):
    """The team can't afford this question."""


def most_it_could_cost(question: Question) -> Decimal:
    """We don't know the real cost before we ask, so we assume the worst."""
    # A token is at least one byte, so there can't be more tokens than bytes. Add some for the message format.
    tokens_in = sum(len(message.content.encode()) + 20 for message in question.messages)
    # A backup may answer instead, and it may be more expensive.
    models = [question.model, *BACKUPS.get(question.model, [])]
    return max(cost(model, tokens_in, question.max_tokens) for model in models)


async def reserve(pool: AsyncConnectionPool, team: Team, question: Question) -> int:
    """Set aside money for this question. Returns the number to settle or release later."""
    price = most_it_could_cost(question)
    async with pool.connection() as database:
        # FOR UPDATE makes this team's other questions wait here for a moment. Otherwise, many questions
        # at the same time would all see the same money left, and all spend it.
        found = await database.execute("SELECT monthly_budget FROM teams WHERE id = %s FOR UPDATE", (team.id,))
        (budget,) = await found.fetchone()
        found = await database.execute(
            f"SELECT coalesce(sum(cost), 0) FROM usage WHERE team_id = %s AND {THIS_MONTH}", (team.id,)
        )
        (spent,) = await found.fetchone()
        if spent + price > budget:
            raise BudgetReached(
                f"{team.name} has used ${spent:.6f} of its ${budget:.6f} budget this month, "
                f"and this question could cost up to ${price:.6f}"
            )
        added = await database.execute(
            "INSERT INTO usage (team_id, asked_for, answered_by, tokens_in, tokens_out, cost, waiting)"
            " VALUES (%s, %s, %s, 0, 0, %s, true) RETURNING id",
            (team.id, question.model, question.model, price),
        )
        (reservation,) = await added.fetchone()
    return reservation


async def settle(pool: AsyncConnectionPool, reservation: int, answered_by: str, answer: Answer) -> None:
    """The team pays the price of the model that answered, which may not be the one it asked for."""
    async with pool.connection() as database:
        await database.execute(
            "UPDATE usage SET answered_by = %s, tokens_in = %s, tokens_out = %s, cost = %s, waiting = false"
            " WHERE id = %s",
            (
                answered_by,
                answer.tokens_in,
                answer.tokens_out,
                cost(answered_by, answer.tokens_in, answer.tokens_out),
                reservation,
            ),
        )


async def release(pool: AsyncConnectionPool, reservation: int) -> None:
    """Nobody answered, so give the money back."""
    async with pool.connection() as database:
        await database.execute("DELETE FROM usage WHERE id = %s", (reservation,))


async def record_saved(pool: AsyncConnectionPool, team: Team, model: str, answer: Answer) -> None:
    """A saved answer costs nothing, but remember how much money it saved."""
    async with pool.connection() as database:
        await database.execute(
            "INSERT INTO usage (team_id, asked_for, answered_by, tokens_in, tokens_out, cost, saved)"
            " VALUES (%s, %s, %s, 0, 0, 0, %s)",
            (team.id, model, model, cost(model, answer.tokens_in, answer.tokens_out)),
        )


async def spending_this_month(pool: AsyncConnectionPool) -> list[tuple]:
    """Team, model, questions, tokens in, tokens out and cost."""
    async with pool.connection() as database:
        found = await database.execute(
            f"""
            SELECT teams.name, answered_by, count(*), sum(tokens_in), sum(tokens_out), sum(cost)
            FROM usage JOIN teams ON teams.id = usage.team_id
            WHERE {THIS_MONTH} AND NOT waiting
            GROUP BY teams.name, answered_by
            ORDER BY teams.name, sum(cost) DESC
            """
        )
        return await found.fetchall()


async def budgets(pool: AsyncConnectionPool) -> list[tuple]:
    """Team, money used (including money set aside right now), monthly budget, saved answers and money saved."""
    async with pool.connection() as database:
        found = await database.execute(
            f"""
            SELECT teams.name, coalesce(sum(cost), 0), monthly_budget, count(saved), coalesce(sum(saved), 0)
            FROM teams LEFT JOIN usage ON teams.id = usage.team_id AND {THIS_MONTH}
            GROUP BY teams.id
            ORDER BY teams.name
            """
        )
        return await found.fetchall()
