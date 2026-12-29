"""The shape of a question and an answer.

We use the same format as OpenAI's API, because many AI tools already know how to speak it.
"""
import time
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Message(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class Question(BaseModel):
    # Refuse settings we don't support yet, instead of quietly ignoring them.
    model_config = ConfigDict(extra="forbid")

    model: str
    messages: list[Message] = Field(min_length=1)
    max_tokens: int = Field(default=500, ge=1, le=4000)


class Answer(BaseModel):
    """What every provider gives back to the gateway, whatever its own format is."""

    text: str
    tokens_in: int
    tokens_out: int
    # "length" means it was cut off, and "content_filter" means the model refused.
    finish_reason: Literal["stop", "length", "content_filter"] = "stop"


def as_reply(answer: Answer, model: str) -> dict:
    """Turn an answer into the reply that the app receives."""
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": answer.text},
                "finish_reason": answer.finish_reason,
            }
        ],
        "usage": {
            "prompt_tokens": answer.tokens_in,
            "completion_tokens": answer.tokens_out,
            "total_tokens": answer.tokens_in + answer.tokens_out,
        },
    }
