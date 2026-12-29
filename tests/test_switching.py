"""Check that the gateway switches to a backup when it should, and only then."""
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from gateway.app import app, current_team
from gateway.models import BACKUPS, MODELS
from gateway.providers import FakeProvider
from gateway.switching import BREAKERS
from gateway.teams import Team


class CountingProvider(FakeProvider):
    """A fake provider that remembers which questions it received."""

    def __init__(self, **settings) -> None:
        super().__init__(**settings)
        self.received = []

    async def ask(self, question):
        self.received.append(question)
        return await super().ask(question)


@pytest.fixture
def ask(monkeypatch):
    """Ask 'main', which has 'backup' as its backup."""
    BREAKERS.clear()  # forget failures from other tests
    # These tests are about switching, so skip the key, the limits, the cache and the bookkeeping.
    monkeypatch.setitem(app.dependency_overrides, current_team, lambda: Team(id=1, name="test"))
    for step in ("reserve", "settle", "release"):
        monkeypatch.setattr(f"gateway.app.{step}", AsyncMock())
    monkeypatch.setattr("gateway.app.seconds_to_wait", AsyncMock(return_value=0))
    monkeypatch.setattr("gateway.app.find_answer", AsyncMock(return_value=None))
    monkeypatch.setattr("gateway.app.save_answer", AsyncMock())
    monkeypatch.setattr(app.state, "pool", None, raising=False)
    monkeypatch.setattr(app.state, "cache", None, raising=False)

    def ask(main: FakeProvider, backup: FakeProvider):
        monkeypatch.setitem(MODELS, "main", main)
        monkeypatch.setitem(MODELS, "backup", backup)
        monkeypatch.setitem(BACKUPS, "main", ["backup"])
        question = {"model": "main", "messages": [{"role": "user", "content": "Hello"}]}
        return TestClient(app).post("/v1/chat/completions", json=question)

    return ask


def test_no_switch_when_the_main_model_works(ask):
    backup = CountingProvider()
    reply = ask(FakeProvider(), backup)
    assert reply.json()["model"] == "main"
    assert backup.received == []  # an extra question would cost money


@pytest.mark.parametrize("problem", [{"fail_with": 529}, {"fail_with": 429}, {"hang_for": 0.01}])
def test_backup_answers_and_is_named(ask, problem):
    backup = CountingProvider()
    reply = ask(FakeProvider(**problem), backup)
    assert reply.status_code == 200
    assert reply.json()["model"] == "backup"
    assert reply.json()["choices"][0]["message"]["content"] == "You said: Hello"
    assert backup.received[0].model == "backup"  # a company only knows its own model names


def test_wrong_question_does_not_switch(ask):
    backup = CountingProvider()
    assert ask(FakeProvider(fail_with=400), backup).status_code == 400
    assert backup.received == []


def test_everything_failed(ask):
    reply = ask(FakeProvider(fail_with=529), FakeProvider(fail_with=503))
    assert reply.status_code == 502
    assert "529" in reply.json()["detail"] and "503" in reply.json()["detail"]


def test_failing_model_is_skipped(ask):
    main = CountingProvider(fail_with=529)
    for _ in range(10):
        assert ask(main, FakeProvider()).json()["model"] == "backup"
    assert len(main.received) == 3


def test_wrong_questions_never_pause_a_model(ask):
    main = CountingProvider(fail_with=400)
    for _ in range(10):
        assert ask(main, FakeProvider()).status_code == 400
    assert len(main.received) == 10


def test_every_backup_exists():
    for model, backups in BACKUPS.items():
        assert model in MODELS and model not in backups
        assert set(backups) <= set(MODELS)
