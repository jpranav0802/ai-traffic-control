"""Check that only teams with a real key get in. Needs Postgres: docker compose up -d"""
import os

import psycopg
import pytest
from psycopg.errors import UniqueViolation

from gateway.teams import replace_key

QUESTION = {"model": "fake", "messages": [{"role": "user", "content": "Hello"}]}


def ask(gateway, key: str | None) -> int:
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    return gateway.post("/v1/chat/completions", json=QUESTION, headers=headers).status_code


def test_real_key_gets_in(gateway, new_team):
    assert ask(gateway, new_team("marketing")) == 200


@pytest.mark.parametrize("key", [None, "wrong", "atc_" + "x" * 43, "' OR 1=1 --"])
def test_no_key_or_wrong_key_does_not(gateway, new_team, key):
    new_team("marketing")
    assert ask(gateway, key) == 401


def test_the_key_itself_is_never_stored(gateway, new_team):
    key = new_team("marketing")
    with psycopg.connect(os.environ["DATABASE_URL"]) as database:
        assert key not in str(database.execute("SELECT * FROM teams").fetchall())


def test_two_teams_cannot_share_a_name(gateway, new_team):
    new_team("marketing")
    with pytest.raises(UniqueViolation):
        new_team("marketing")


def test_new_key_replaces_the_old_one(gateway, new_team, in_database):
    old = new_team("marketing")
    new = in_database(replace_key, "marketing")
    assert ask(gateway, old) == 401
    assert ask(gateway, new) == 200
    assert in_database(replace_key, "nobody") is None
