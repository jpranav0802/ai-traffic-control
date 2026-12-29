"""The AI providers the gateway can talk to."""
import asyncio
import os
from typing import Protocol

import httpx2

from gateway.messages import Answer, Question


class ProviderError(Exception):
    """The provider couldn't answer. The message is safe to show, and never contains a key."""

    def __init__(self, message: str, try_another: bool = True) -> None:
        super().__init__(message)
        self.try_another = try_another  # could a different provider answer this question?


# These mean the question itself is wrong or too long, so another provider would probably refuse it too.
# Everything else (overloaded, broken, too many requests, a bad key) is the provider's problem or ours.
QUESTION_IS_WRONG = {400, 413, 422}


def error_from(name: str, status: int, explanation: str) -> ProviderError:
    return ProviderError(f"{name} returned error {status}: {explanation}", try_another=status not in QUESTION_IS_WRONG)


class Provider(Protocol):
    """Every provider must have this one method, so the gateway can treat them all the same."""

    async def ask(self, question: Question) -> Answer: ...


class FakeProvider:
    """Repeats the last message back for free. It can also fail on purpose, so we can test what happens."""

    def __init__(self, fail_with: int | None = None, hang_for: float = 0) -> None:
        self.fail_with = fail_with  # an error number, such as 529
        self.hang_for = hang_for  # seconds to wait before giving up

    async def ask(self, question: Question) -> Answer:
        if self.hang_for:
            await asyncio.sleep(self.hang_for)
            raise ProviderError("Fake took too long to answer")
        if self.fail_with:
            raise error_from("Fake", self.fail_with, "failing on purpose")
        words = f"You said: {question.messages[-1].content}".split()
        kept = words[: question.max_tokens]
        return Answer(
            text=" ".join(kept),
            # Real providers count tokens (pieces of words). Counting words is close enough here.
            tokens_in=sum(len(message.content.split()) for message in question.messages),
            tokens_out=len(kept),
            finish_reason="stop" if len(kept) == len(words) else "length",
        )


class RealProvider:
    """Sends questions over the internet. Each company below only has to describe its own format."""

    name: str
    key_name: str  # where the key is kept in .env
    url: str
    path: str

    def __init__(self, url: str | None = None) -> None:
        self.client = httpx2.AsyncClient(base_url=url or self.url, timeout=30)

    def headers(self, key: str) -> dict:
        raise NotImplementedError

    def translate(self, question: Question) -> dict:
        """Turn our question into this company's format."""
        raise NotImplementedError

    def read(self, result: dict) -> Answer:
        """Turn this company's reply into our answer."""
        raise NotImplementedError

    async def ask(self, question: Question) -> Answer:
        key = os.environ.get(self.key_name)
        if not key:
            raise ProviderError(f"No {self.key_name} found. Put it in .env and add --env-file .env to the command.")
        try:
            reply = await self.client.post(self.path, json=self.translate(question), headers=self.headers(key))
        except httpx2.TimeoutException:
            raise ProviderError(f"{self.name} took too long to answer") from None
        except httpx2.RequestError:
            raise ProviderError(f"Couldn't reach {self.name}") from None
        if reply.status_code != 200:
            raise error_from(self.name, reply.status_code, explain(reply))
        try:
            return self.read(reply.json())
        except (ValueError, KeyError, TypeError):
            raise ProviderError(f"{self.name} sent a reply we don't understand") from None


class ClaudeProvider(RealProvider):
    name = "Claude"
    key_name = "ANTHROPIC_API_KEY"
    url = "https://api.anthropic.com"
    path = "/v1/messages"

    # Claude has its own words for why an answer ended.
    FINISH_REASONS = {
        "end_turn": "stop",
        "max_tokens": "length",
        "model_context_window_exceeded": "length",
        "refusal": "content_filter",
    }

    def headers(self, key: str) -> dict:
        return {"Authorization": f"Bearer {key}", "anthropic-version": "2026-10-21"}

    def translate(self, question: Question) -> dict:
        body = {
            "model": question.model,
            "max_tokens": question.max_tokens,
            # Thinking uses up max_tokens and costs money, so we keep it off.
            "thinking": {"type": "disabled"},
            "messages": [message.model_dump() for message in question.messages if message.role != "system"],
        }
        # Claude wants system messages in their own field, not in the list with the others.
        if system := system_text(question):
            body["system"] = system
        return body

    def read(self, result: dict) -> Answer:
        reason = result["stop_reason"]
        if reason not in self.FINISH_REASONS:
            raise ProviderError(f"Claude stopped for a reason we don't handle: {reason}")
        return Answer(
            text="".join(block["text"] for block in result["content"] if block["type"] == "text"),
            tokens_in=result["usage"]["input_tokens"],
            tokens_out=result["usage"]["output_tokens"],
            finish_reason=self.FINISH_REASONS[reason],
        )


class GeminiProvider(RealProvider):
    name = "Gemini"
    key_name = "GEMINI_API_KEY"
    url = "https://generativelanguage.googleapis.com"
    path = "/v1beta/interactions"

    STEP_TYPES = {"user": "user_input", "assistant": "model_output"}
    FINISH_REASONS = {"completed": "stop", "incomplete": "length"}

    def headers(self, key: str) -> dict:
        return {"x-goog-api-key": key}

    def translate(self, question: Question) -> dict:
        body = {
            "model": question.model,
            "store": False,  # by default, Google keeps a copy of every conversation
            # Gemini calls each message a "step".
            "input": [
                {"type": self.STEP_TYPES[message.role], "content": [{"type": "text", "text": message.content}]}
                for message in question.messages
                if message.role != "system"
            ],
            # This model can't turn thinking off, so we ask for as little as possible.
            "generation_config": {"max_output_tokens": question.max_tokens, "thinking_level": "minimal"},
        }
        if system := system_text(question):
            body["system_instruction"] = system
        return body

    def read(self, result: dict) -> Answer:
        status = result["status"]
        if status not in self.FINISH_REASONS:
            raise ProviderError(f"Gemini didn't finish its answer (status: {status})")
        usage = result["usage"]
        return Answer(
            text="".join(
                part["text"]
                for step in result.get("steps", [])
                if step["type"] == "model_output"
                for part in step["content"]
                if part["type"] == "text"
            ),
            tokens_in=usage["total_input_tokens"],
            # Google counts thinking separately, but charges for it like the answer.
            tokens_out=usage["total_output_tokens"] + usage.get("total_thought_tokens", 0),
            finish_reason=self.FINISH_REASONS[status],
        )


def system_text(question: Question) -> str:
    return "\n\n".join(message.content for message in question.messages if message.role == "system")


def explain(reply: httpx2.Response) -> str:
    """Get the provider's own explanation out of an error reply."""
    try:
        return reply.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        return "no explanation given"
