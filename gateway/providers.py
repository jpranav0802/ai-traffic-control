"""The AI providers the gateway can talk to."""
import os
from typing import Protocol

import httpx2

from gateway.messages import Answer, Question


class ProviderError(Exception):
    """The provider couldn't answer. The message is safe to show, and never contains a key."""


class Provider(Protocol):
    """Every provider must have this one method, so the gateway can treat them all the same."""

    async def ask(self, question: Question) -> Answer: ...


class FakeProvider:
    """Repeats the last message back. It is free, instant, and always gives the same answer."""

    async def ask(self, question: Question) -> Answer:
        words = f"You said: {question.messages[-1].content}".split()
        kept = words[: question.max_tokens]
        return Answer(
            text=" ".join(kept),
            # Real providers count tokens (pieces of words). Counting words is close enough here.
            tokens_in=sum(len(message.content.split()) for message in question.messages),
            tokens_out=len(kept),
            finish_reason="stop" if len(kept) == len(words) else "length",
        )


class ClaudeProvider:
    """Translates our format into Claude's format, and Claude's answer back into ours."""

    # Claude has its own words for why an answer ended.
    FINISH_REASONS = {
        "end_turn": "stop",
        "max_tokens": "length",
        "model_context_window_exceeded": "length",
        "refusal": "content_filter",
    }

    def __init__(self, url: str = "https://api.anthropic.com") -> None:
        self.client = httpx2.AsyncClient(base_url=url, timeout=60)

    async def ask(self, question: Question) -> Answer:
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise ProviderError("No Claude key found. Put it in .env and add --env-file .env to the command.")

        body = {
            "model": question.model,
            "max_tokens": question.max_tokens,
            # Thinking uses up max_tokens and costs money, so we keep it off.
            "thinking": {"type": "disabled"},
            "messages": [message.model_dump() for message in question.messages if message.role != "system"],
        }
        # Claude wants system messages in their own field, not in the list with the others.
        system = "\n\n".join(message.content for message in question.messages if message.role == "system")
        if system:
            body["system"] = system

        try:
            reply = await self.client.post(
                "/v1/messages",
                json=body,
                headers={"Authorization": f"Bearer {key}", "anthropic-version": "2026-10-21"},
            )
        except httpx2.TimeoutException:
            raise ProviderError("Claude took too long to answer") from None
        except httpx2.RequestError:
            raise ProviderError("Couldn't reach Claude") from None
        if reply.status_code != 200:
            raise ProviderError(f"Claude returned error {reply.status_code}: {explain(reply)}")

        result = reply.json()
        reason = result["stop_reason"]
        if reason not in self.FINISH_REASONS:
            raise ProviderError(f"Claude stopped for a reason we don't handle: {reason}")
        return Answer(
            text="".join(block["text"] for block in result["content"] if block["type"] == "text"),
            tokens_in=result["usage"]["input_tokens"],
            tokens_out=result["usage"]["output_tokens"],
            finish_reason=self.FINISH_REASONS[reason],
        )


def explain(reply: httpx2.Response) -> str:
    """Get the provider's own explanation out of an error reply."""
    try:
        return reply.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        return "no explanation given"
