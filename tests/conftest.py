"""Things that more than one test file needs."""
import asyncio
import os
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient

from gateway.app import app
from gateway.database import LOCAL, make_pool
from gateway.teams import add_team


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
            # There is no Redis here, so nothing is saved between tests. test_cache.py turns it on.
            monkeypatch.setenv("REDIS_URL", os.environ.get("TEST_REDIS_URL", "redis://127.0.0.1:1"))
            monkeypatch.setenv("DATABASE_URL", f"{url}?options=-csearch_path%3D{space}")
            with TestClient(app) as client:
                yield client
        finally:
            database.execute(f"DROP SCHEMA {space} CASCADE")


@pytest.fixture
def in_database(gateway):
    """Run one of our database functions in the test's own tables."""

    def run(function, *values):
        async def connect_and_run():
            async with make_pool() as pool:
                return await function(pool, *values)

        return asyncio.run(connect_and_run())

    return run


@pytest.fixture
def new_team(in_database):
    """Add a team and get its key."""
    return lambda name: in_database(add_team, name)
