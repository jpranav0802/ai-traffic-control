"""Saved answers: when a team asks exactly the same question again, give it the same answer for free.

Answers live in Redis, in memory only, and disappear after an hour. Each team only ever sees its own.
"""
import hashlib
import logging
import os

import redis.asyncio as redis
from pydantic import BaseModel
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff

from gateway.messages import Answer, Question
from gateway.teams import Team

log = logging.getLogger("gateway")

LOCAL = "redis://127.0.0.1:6380"
KEEP_FOR = 3600  # seconds


class SavedAnswer(BaseModel):
    model: str
    answer: Answer


def make_cache() -> redis.Redis:
    # Give up quickly and don't try again. Asking the model is better than waiting for a broken cache.
    return redis.from_url(
        os.environ.get("REDIS_URL", LOCAL),
        socket_timeout=0.1,
        socket_connect_timeout=0.1,
        retry=Retry(NoBackoff(), 0),
    )


def name_for(team: Team, question: Question) -> str:
    """The team is part of the name, so one team can never find another team's answer."""
    # The model and max_tokens are part of the question too, because they change the answer.
    return f"answer:{team.id}:{hashlib.sha256(question.model_dump_json().encode()).hexdigest()}"


async def find_answer(cache: redis.Redis, team: Team, question: Question) -> SavedAnswer | None:
    try:
        found = await cache.get(name_for(team, question))
    except redis.RedisError as problem:
        log.warning("Can't read saved answers: %s", problem)
        return None
    return SavedAnswer.model_validate_json(found) if found else None


async def save_answer(cache: redis.Redis, team: Team, question: Question, model: str, answer: Answer) -> None:
    # Don't save a backup's answer, or the team would keep getting it after its own model is back.
    # Don't save an answer that was cut off or refused either. Next time may go better.
    if model != question.model or answer.finish_reason != "stop":
        return
    try:
        saved = SavedAnswer(model=model, answer=answer).model_dump_json()
        await cache.set(name_for(team, question), saved, ex=KEEP_FOR)
    except redis.RedisError as problem:
        log.warning("Can't save an answer: %s", problem)
