"""Check saved answers. Needs Postgres and Redis: docker compose up -d"""
from decimal import Decimal

import pytest
import redis

from gateway.cache import KEEP_FOR, LOCAL
from gateway.models import MODELS
from gateway.providers import FakeProvider
from gateway.teams import set_budget
from gateway.usage import budgets

TEST_REDIS = f"{LOCAL}/15"  # a separate space, so tests never touch your real saved answers


@pytest.fixture
def saved_answers(monkeypatch):
    """Turn the cache on. This must come before `gateway` in a test's list."""
    store = redis.from_url(TEST_REDIS)
    try:
        store.flushdb()
    except redis.ConnectionError:
        pytest.skip("Redis isn't running")
    monkeypatch.setenv("TEST_REDIS_URL", TEST_REDIS)
    yield store
    store.flushdb()
    store.close()


def ask(gateway, key: str, text: str = "Hello", model: str = "fake", headers: dict = {}, **settings):
    question = {"model": model, "messages": [{"role": "user", "content": text}], **settings}
    return gateway.post("/v1/chat/completions", json=question, headers={"Authorization": f"Bearer {key}", **headers})


def cache(reply) -> str:
    assert reply.status_code == 200
    return reply.headers["X-Cache"]


def test_the_same_question_is_free_the_second_time(saved_answers, gateway, new_team, in_database):
    key = new_team("marketing")
    first, second = ask(gateway, key), ask(gateway, key)
    assert (cache(first), cache(second)) == ("miss", "hit")
    assert first.json()["choices"] == second.json()["choices"]
    each = Decimal("0.000016")
    assert in_database(budgets) == [("marketing", each, Decimal(1), 1, each)]


def test_teams_never_share_answers(saved_answers, gateway, new_team):
    marketing, sales = new_team("marketing"), new_team("sales")
    ask(gateway, marketing)
    assert cache(ask(gateway, sales)) == "miss"


def test_any_difference_is_a_new_question(saved_answers, gateway, new_team):
    key = new_team("marketing")
    ask(gateway, key)
    assert cache(ask(gateway, key, text="hello")) == "miss"
    assert cache(ask(gateway, key, max_tokens=100)) == "miss"


def test_apps_can_ask_for_a_new_answer(saved_answers, gateway, new_team):
    key = new_team("marketing")
    ask(gateway, key)
    assert cache(ask(gateway, key, headers={"Cache-Control": "no-cache"})) == "miss"


def test_answers_from_backups_are_not_saved(saved_answers, gateway, new_team):
    key = new_team("marketing")
    assert [cache(ask(gateway, key, model="fake-overloaded")) for _ in range(2)] == ["miss", "miss"]


def test_answers_that_were_cut_off_are_not_saved(saved_answers, gateway, new_team):
    key = new_team("marketing")
    assert [cache(ask(gateway, key, max_tokens=1)) for _ in range(2)] == ["miss", "miss"]


def test_saved_answers_work_without_money_or_a_model(saved_answers, gateway, new_team, in_database, monkeypatch):
    key = new_team("marketing")
    ask(gateway, key)
    in_database(set_budget, "marketing", Decimal(0))
    monkeypatch.setitem(MODELS, "fake", FakeProvider(fail_with=529))
    assert cache(ask(gateway, key)) == "hit"


def test_answers_disappear_after_an_hour(saved_answers, gateway, new_team):
    ask(gateway, new_team("marketing"))
    (name,) = saved_answers.keys()
    assert KEEP_FOR - 5 <= saved_answers.ttl(name) <= KEEP_FOR


def test_everything_still_works_without_redis(gateway, new_team):
    key = new_team("marketing")
    assert [cache(ask(gateway, key)) for _ in range(2)] == ["miss", "miss"]
