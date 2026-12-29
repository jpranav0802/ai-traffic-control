"""Rate limits: how many questions a team can send per minute.

Each team has a bucket of tickets, and every question uses one. The bucket fills up again all the time,
so a limit of 60 a minute gives back one ticket every second. No ticket means the question has to wait.
(Real name: a "token bucket". We say tickets, because "token" already means a piece of a word.)

The bucket is in Postgres, not in memory, so several copies of the gateway would share the same limit.
"""
from psycopg_pool import AsyncConnectionPool

from gateway.teams import Team

# Tickets in the bucket right now: what was left, plus what came back since then, but never more than full.
TICKETS = """
least(
    questions_per_minute,
    coalesce(tickets, questions_per_minute)
        + questions_per_minute / 60.0 * greatest(0, extract(epoch FROM clock_timestamp() - tickets_at))
)
"""


async def seconds_to_wait(pool: AsyncConnectionPool, team: Team) -> float:
    """Use one ticket. Returns 0 if there was one, or else how long until the next."""
    async with pool.connection() as database:
        # Checking and taking the ticket is one command, so two questions can't take the same ticket.
        taken = await database.execute(
            f"UPDATE teams SET tickets = {TICKETS} - 1, tickets_at = clock_timestamp()"
            f" WHERE id = %s AND {TICKETS} >= 1",
            (team.id,),
        )
        if taken.rowcount:
            return 0
        found = await database.execute(
            f"SELECT (1 - {TICKETS}) * 60.0 / questions_per_minute FROM teams WHERE id = %s", (team.id,)
        )
        (seconds,) = await found.fetchone()
    return max(0.001, float(seconds))
