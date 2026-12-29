"""Check that every kind of failure is sorted correctly. No internet or keys needed.

Run it with:  uv run pytest
"""
import asyncio

import httpx2
import pytest

from gateway.messages import Message, Question
from gateway.providers import ClaudeProvider, GeminiProvider, ProviderError

QUESTION = Question(model="any", messages=[Message(role="user", content="Hello")])


@pytest.fixture(params=[ClaudeProvider, GeminiProvider])
def provider(request, monkeypatch):
    provider = request.param()
    monkeypatch.setenv(provider.key_name, "secret-key")
    return provider


def failure(provider, respond) -> ProviderError:
    """Ask a question, but let `respond` play the part of the real company."""
    provider.client = httpx2.AsyncClient(base_url=provider.url, transport=httpx2.MockTransport(respond))
    with pytest.raises(ProviderError) as caught:
        asyncio.run(provider.ask(QUESTION))
    assert "secret-key" not in str(caught.value)
    return caught.value


@pytest.mark.parametrize("status", [401, 402, 403, 404, 429, 500, 503, 504, 529])
def test_provider_problems_try_another(provider, status):
    assert failure(provider, lambda request: httpx2.Response(status)).try_another


@pytest.mark.parametrize("status", [400, 413, 422])
def test_wrong_questions_do_not(provider, status):
    assert not failure(provider, lambda request: httpx2.Response(status)).try_another


@pytest.mark.parametrize("error", [httpx2.ReadTimeout, httpx2.ConnectError])
def test_no_answer_tries_another(provider, error):
    def respond(request):
        raise error("no answer")

    assert failure(provider, respond).try_another


def test_strange_reply_tries_another(provider):
    assert failure(provider, lambda request: httpx2.Response(200, json={"hello": 1})).try_another


def test_missing_key_tries_another(provider, monkeypatch):
    monkeypatch.delenv(provider.key_name)
    assert failure(provider, lambda request: httpx2.Response(200)).try_another
