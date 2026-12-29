"""Check that only teams with a real key get in. Needs Postgres: docker compose up -d"""
import asyncio
import os
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.errors import UniqueViolation

from gateway.app import app
from gateway.database import LOCAL, make_pool
from gateway.teams import add_team

QUESTION = {"model": "fake", "messages": [{"role": "user", "content": "Hello"}]}


@pytest.fixture
def gateway(monkeypatch):
    """A running gateway with its own empty tables, so tests never touch your real teams."""
    url = os.environ.get("DATABASE_URL", LOCAL)
    space = f"test_{uuid.uuid4().hex}"
    try:
        database = psycopg.connect(url, autocommit=True, connect_timeout=2)
    except psycopg.OperationalError:
        pytest.skip("Postgres isn't running")
    with database:
        database.execute(f"CREATE SCHEMA {space}")
        try:
            monkeypatch.setenv("DATABASE_URL", f"{url}?options=-csearch_path%3D{space}")
            with TestClient(app) as client:
                yield client
        finally:
            database.execute(f"DROP SCHEMA {space} CASCADE")


def new_team(name: str) -> str:
    async def add():
        async with make_pool() as pool:
            return await add_team(pool, name)

    return asyncio.run(add())


def ask(gateway, key: str | None) -> int:
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    return gateway.post("/v1/chat/completions", json=QUESTION, headers=headers).status_code


def test_real_key_gets_in(gateway):
    assert ask(gateway, new_team("marketing")) == 200


@pytest.mark.parametrize("key", [None, "wrong", "atc_" + "x" * 43, "' OR 1=1 --"])
def test_no_key_or_wrong_key_does_not(gateway, key):
    new_team("marketing")
    assert ask(gateway, key) == 401


def test_the_key_itself_is_never_stored(gateway):
    key = new_team("marketing")
    with psycopg.connect(os.environ["DATABASE_URL"]) as database:
        assert key not in str(database.execute("SELECT * FROM teams").fetchall())


def test_two_teams_cannot_share_a_name(gateway):
    new_team("marketing")
    with pytest.raises(UniqueViolation):
        new_team("marketing")
