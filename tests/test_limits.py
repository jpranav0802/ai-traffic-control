"""Check that a team can't send too many questions. Needs Postgres: docker compose up -d"""
import asyncio
import os

import psycopg
import pytest

from gateway.limits import seconds_to_wait
from gateway.teams import Team, set_limit


def ask(gateway, key: str):
    question = {"model": "fake", "messages": [{"role": "user", "content": "Hello"}]}
    return gateway.post("/v1/chat/completions", json=question, headers={"Authorization": f"Bearer {key}"})


def pretend_time_passed(seconds: float) -> None:
    with psycopg.connect(os.environ["DATABASE_URL"]) as database:
        database.execute("UPDATE teams SET tickets_at = tickets_at - make_interval(secs => %s)", (seconds,))


def test_stops_after_the_limit_and_says_how_long_to_wait(gateway, new_team, in_database):
    key = new_team("marketing")
    in_database(set_limit, "marketing", 3)
    assert [ask(gateway, key).status_code for _ in range(5)] == [200, 200, 200, 429, 429]
    # 3 a minute means a new ticket every 20 seconds.
    assert 18 <= int(ask(gateway, key).headers["Retry-After"]) <= 20


@pytest.mark.parametrize("seconds, answered", [(19, 0), (20, 1), (41, 2), (3600, 3)])
def test_tickets_come_back_with_time_but_never_overflow(gateway, new_team, in_database, seconds, answered):
    key = new_team("marketing")
    in_database(set_limit, "marketing", 3)
    for _ in range(3):
        ask(gateway, key)
    pretend_time_passed(seconds)
    assert [ask(gateway, key).status_code for _ in range(5)].count(200) == answered


def test_one_busy_team_does_not_slow_down_another(gateway, new_team, in_database):
    marketing, sales = new_team("marketing"), new_team("sales")
    in_database(set_limit, "marketing", 1)
    assert [ask(gateway, marketing).status_code for _ in range(2)] == [200, 429]
    assert ask(gateway, sales).status_code == 200


def test_many_questions_at_once_cannot_share_a_ticket(gateway, new_team, in_database):
    new_team("marketing")
    in_database(set_limit, "marketing", 5)
    with psycopg.connect(os.environ["DATABASE_URL"]) as database:
        (id,) = database.execute("SELECT id FROM teams").fetchone()

    async def fifty_at_once(pool):
        return await asyncio.gather(*(seconds_to_wait(pool, Team(id=id, name="marketing")) for _ in range(50)))

    assert in_database(fifty_at_once).count(0) == 5
