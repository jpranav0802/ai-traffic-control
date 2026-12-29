"""Check that a team can never spend more than its budget. Needs Postgres: docker compose up -d"""
import asyncio
import os
from decimal import Decimal

import psycopg
import pytest

from gateway.messages import Message, Question
from gateway.teams import Team, set_budget
from gateway.usage import BudgetReached, budgets, most_it_could_cost, reserve


def question(model: str = "fake", text: str = "Hello", max_tokens: int = 500) -> Question:
    return Question(model=model, messages=[Message(role="user", content=text)], max_tokens=max_tokens)


def ask(gateway, key: str, model: str = "fake"):
    headers = {"Authorization": f"Bearer {key}"}
    return gateway.post("/v1/chat/completions", json=question(model).model_dump(), headers=headers)


def test_blocked_when_the_question_could_cost_too_much(gateway, new_team, in_database):
    key = new_team("marketing")
    enough = most_it_could_cost(question())
    in_database(set_budget, "marketing", enough - Decimal("0.000001"))
    assert ask(gateway, key).status_code == 402
    in_database(set_budget, "marketing", enough)
    assert ask(gateway, key).status_code == 200


def test_only_the_real_cost_is_kept(gateway, new_team, in_database):
    ask(gateway, new_team("marketing"))
    assert in_database(budgets) == [("marketing", Decimal("0.000016"), Decimal(1), 0, 0)]


@pytest.mark.parametrize("model", ["fake-bad-question", "both-down"])
def test_money_is_given_back_when_nobody_answers(gateway, new_team, in_database, monkeypatch, model):
    from gateway.models import MODELS
    from gateway.prices import PRETEND, PRICES
    from gateway.providers import FakeProvider

    monkeypatch.setitem(MODELS, "both-down", FakeProvider(fail_with=529))
    monkeypatch.setitem(PRICES, "both-down", PRETEND)
    assert ask(gateway, new_team("marketing"), model).status_code in (400, 502)
    assert in_database(budgets)[0][1] == 0


def test_one_team_cannot_use_another_teams_budget(gateway, new_team, in_database):
    marketing, sales = new_team("marketing"), new_team("sales")
    in_database(set_budget, "marketing", Decimal(0))
    assert ask(gateway, marketing).status_code == 402
    assert ask(gateway, sales).status_code == 200


def test_many_questions_at_once_cannot_overspend(gateway, new_team, in_database):
    new_team("marketing")
    with psycopg.connect(os.environ["DATABASE_URL"]) as database:
        (id,) = database.execute("SELECT id FROM teams").fetchone()
    in_database(set_budget, "marketing", 3 * most_it_could_cost(question()))

    async def fifty_at_once(pool):
        team = Team(id=id, name="marketing")
        return await asyncio.gather(*(reserve(pool, team, question()) for _ in range(50)), return_exceptions=True)

    results = in_database(fifty_at_once)
    assert sum(isinstance(result, int) for result in results) == 3
    assert sum(isinstance(result, BudgetReached) for result in results) == 47


def test_worst_case_includes_a_more_expensive_backup():
    # Claude is cheaper, but Gemini may have to answer.
    assert most_it_could_cost(question("claude-haiku-5-5")) == most_it_could_cost(question("gemini-3.5-flash-lite"))


def test_worst_case_counts_long_words_and_other_languages():
    assert most_it_could_cost(question(text="नमस्ते", max_tokens=1)) == Decimal("0.000043")
