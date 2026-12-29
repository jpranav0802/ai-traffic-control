"""Teams, and the keys that prove who is asking."""
import hashlib
import secrets

from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel


class Team(BaseModel):
    id: int
    name: str


def scramble(key: str) -> str:
    """One-way: we can check a key against this, but nobody can turn it back into the key."""
    return hashlib.sha256(key.encode()).hexdigest()


async def add_team(pool: AsyncConnectionPool, name: str) -> str:
    """Returns the new team's key. This is the only time anyone can see it."""
    key = f"atc_{secrets.token_urlsafe(32)}"
    async with pool.connection() as database:
        await database.execute("INSERT INTO teams (name, key_hash) VALUES (%s, %s)", (name, scramble(key)))
    return key


async def find_team(pool: AsyncConnectionPool, key: str) -> Team | None:
    async with pool.connection() as database:
        found = await database.execute("SELECT id, name FROM teams WHERE key_hash = %s", (scramble(key),))
        row = await found.fetchone()
    return Team(id=row[0], name=row[1]) if row else None
