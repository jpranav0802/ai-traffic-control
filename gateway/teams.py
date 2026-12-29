"""Teams, and the keys that prove who is asking."""
import hashlib
import secrets
from decimal import Decimal

from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel


class Team(BaseModel):
    id: int
    name: str


def scramble(key: str) -> str:
    """One-way: we can check a key against this, but nobody can turn it back into the key."""
    return hashlib.sha256(key.encode()).hexdigest()


def make_key() -> str:
    return f"atc_{secrets.token_urlsafe(32)}"


async def add_team(pool: AsyncConnectionPool, name: str) -> str:
    """Returns the new team's key. This is the only time anyone can see it."""
    key = make_key()
    async with pool.connection() as database:
        await database.execute("INSERT INTO teams (name, key_hash) VALUES (%s, %s)", (name, scramble(key)))
    return key


async def replace_key(pool: AsyncConnectionPool, name: str) -> str | None:
    """Returns the new key, or None if there is no such team. The old key stops working at once."""
    key = make_key()
    async with pool.connection() as database:
        changed = await database.execute("UPDATE teams SET key_hash = %s WHERE name = %s", (scramble(key), name))
    return key if changed.rowcount else None


async def set_budget(pool: AsyncConnectionPool, name: str, dollars: Decimal) -> bool:
    """Returns False if there is no such team."""
    async with pool.connection() as database:
        changed = await database.execute("UPDATE teams SET monthly_budget = %s WHERE name = %s", (dollars, name))
    return changed.rowcount == 1


async def set_limit(pool: AsyncConnectionPool, name: str, questions_per_minute: int) -> bool:
    """Also fills the bucket. Returns False if there is no such team."""
    async with pool.connection() as database:
        changed = await database.execute(
            "UPDATE teams SET questions_per_minute = %s, tickets = NULL WHERE name = %s", (questions_per_minute, name)
        )
    return changed.rowcount == 1


async def find_team(pool: AsyncConnectionPool, key: str) -> Team | None:
    async with pool.connection() as database:
        found = await database.execute("SELECT id, name FROM teams WHERE key_hash = %s", (scramble(key),))
        row = await found.fetchone()
    return Team(id=row[0], name=row[1]) if row else None
