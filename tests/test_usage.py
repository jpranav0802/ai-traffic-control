"""Check prices, and that every answer is charged to the right team."""
import os
from decimal import Decimal
from unittest.mock import AsyncMock

import psycopg
import pytest

from gateway.models import MODELS
from gateway.prices import PRICES, cost
from gateway.usage import spending_this_month


def ask(gateway, key: str, model: str, text: str = "Hello"):
    question = {"model": model, "messages": [{"role": "user", "content": text}]}
    return gateway.post("/v1/chat/completions", json=question, headers={"Authorization": f"Bearer {key}"})


@pytest.mark.parametrize(
    "model, tokens_in, tokens_out, dollars",
    [
        ("claude-haiku-5-5", 1_000_000 // 10, 0, "0.01"),  # exactly 100,000 is still the normal price
        ("claude-haiku-5-5", 100_001, 1000, "0.0525005"),  # one more, and everything costs more
        ("gemini-3.5-flash-lite", 1000, 1000, "0.0028"),
    ],
)
def test_prices(model, tokens_in, tokens_out, dollars):
    assert cost(model, tokens_in, tokens_out) == Decimal(dollars)


def test_every_model_has_a_price():
    assert set(MODELS) == set(PRICES)


def test_each_team_pays_for_its_own_questions(gateway, new_team, in_database):
    marketing, sales = new_team("marketing"), new_team("sales")
    ask(gateway, marketing, "fake")
    ask(gateway, marketing, "fake")
    ask(gateway, sales, "fake")
    # "Hello" is 1 token in and "You said: Hello" is 3 out, so each costs (1 x $1 + 3 x $5) / 1,000,000.
    each = Decimal("0.000016")
    assert in_database(spending_this_month) == [
        ("marketing", "fake", 2, 2, 6, 2 * each),
        ("sales", "fake", 1, 1, 3, each),
    ]


def test_the_model_that_answered_is_charged(gateway, new_team, in_database):
    ask(gateway, new_team("marketing"), "fake-overloaded")
    assert [row[1] for row in in_database(spending_this_month)] == ["fake"]


def test_no_answer_means_no_charge(gateway, new_team, in_database):
    ask(gateway, new_team("marketing"), "fake-bad-question")
    assert in_database(spending_this_month) == []


def test_last_month_is_not_counted(gateway, new_team, in_database):
    ask(gateway, new_team("marketing"), "fake")
    with psycopg.connect(os.environ["DATABASE_URL"]) as database:
        database.execute("UPDATE usage SET created_at = date_trunc('month', now(), 'UTC') - interval '1 second'")
    assert in_database(spending_this_month) == []


def test_the_question_is_never_saved(gateway, new_team):
    ask(gateway, new_team("marketing"), "fake", "my secret plan")
    with psycopg.connect(os.environ["DATABASE_URL"]) as database:
        assert "secret" not in str(database.execute("SELECT * FROM usage").fetchall())


def test_the_team_still_gets_its_answer_when_saving_fails(gateway, new_team, monkeypatch):
    monkeypatch.setattr("gateway.app.settle", AsyncMock(side_effect=psycopg.OperationalError))
    assert ask(gateway, new_team("marketing"), "fake").status_code == 200
