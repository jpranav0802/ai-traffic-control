"""Check the numbers behind the dashboard. Needs Postgres: docker compose up -d"""
import re
from decimal import Decimal

import pytest

from gateway.switching import BREAKERS
from gateway.teams import set_budget


@pytest.fixture
def number(gateway):
    """Read one number from /metrics."""

    def number(name: str) -> float:
        found = re.search(rf"^{re.escape(name)} (\S+)$", gateway.get("/metrics").text, re.MULTILINE)
        return float(found[1]) if found else 0

    return number


def ask(gateway, key: str, model: str = "fake"):
    question = {"model": model, "messages": [{"role": "user", "content": "Hello"}]}
    return gateway.post("/v1/chat/completions", json=question, headers={"Authorization": f"Bearer {key}"})


@pytest.mark.parametrize("model, result", [("fake", "answered"), ("fake-bad-question", "bad question"), ("x", "unknown model")])
def test_questions_are_counted_by_how_they_ended(gateway, new_team, number, model, result):
    name = f'gateway_questions_total{{result="{result}",team="marketing"}}'
    before = number(name)
    ask(gateway, new_team("marketing"), model)
    assert number(name) == before + 1


def test_switches_failures_and_pauses(gateway, new_team, number):
    BREAKERS.clear()
    key = new_team("marketing")
    switches = 'gateway_switches_total{answered_by="fake",asked_for="fake-overloaded"}'
    failures = 'gateway_model_failures_total{model="fake-overloaded"}'
    paused = 'gateway_model_paused{model="fake-overloaded"}'
    before = number(switches), number(failures)
    for _ in range(5):
        ask(gateway, key, "fake-overloaded")
    # All 5 were rescued, but the model was only asked 3 times before the breaker paused it.
    assert (number(switches), number(failures)) == (before[0] + 5, before[1] + 3)
    assert number(paused) == 1


def test_budgets_are_shown(gateway, new_team, in_database, number):
    ask(gateway, new_team("marketing"))
    in_database(set_budget, "marketing", Decimal("2.5"))
    assert number('gateway_budget_dollars{team="marketing"}') == 2.5
    assert number('gateway_budget_used_dollars{team="marketing"}') == 0.000016


def test_keys_and_questions_never_appear(gateway, new_team):
    key = new_team("marketing")
    ask(gateway, key)
    text = gateway.get("/metrics").text
    assert key not in text and "Hello" not in text
