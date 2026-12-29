"""Simulate an hour of questions while the main model breaks down, and measure what the gateway saves.

It uses the gateway's real switching and breaker code, but fake models and a pretend clock that skips
the waiting. So an hour takes about a second, and costs nothing.

Run it with:  uv run python -m scripts.chaos
"""
import asyncio
import logging
import random

from gateway.breaker import Breaker
from gateway.messages import Answer, Message, Question
from gateway.models import BACKUPS, MODELS
from gateway.providers import ProviderError, error_from
from gateway.switching import BREAKERS, ask_with_backups

# What we pretend. The results depend on these, so change them and see.
QUESTIONS = 3600  # one every second, for an hour
OUTAGE = (1200, 1800)  # the main model stops answering for 10 minutes
RANDOM_FAILURES = 0.02  # both models also fail 2% of the time, all hour long
ANSWER_TIME = 1  # seconds
GIVE_UP_AFTER = 30  # seconds, the same as the real providers


class PretendTime(asyncio.SelectorEventLoop):
    """When everyone is waiting, jump straight to the moment the next wait ends."""

    now = 0.0

    def time(self) -> float:
        return self.now

    def _run_once(self) -> None:
        if not self._ready and self._scheduled:
            self.now = max(self.now, self._scheduled[0].when())
        super()._run_once()


class ShakyProvider:
    def __init__(self, name: str, outage: tuple[int, int] = (0, 0)) -> None:
        self.name = name
        self.outage = outage

    async def ask(self, question: Question) -> Answer:
        if self.outage[0] <= asyncio.get_running_loop().time() < self.outage[1]:
            await asyncio.sleep(GIVE_UP_AFTER)
            raise ProviderError(f"{self.name} took too long to answer")
        await asyncio.sleep(ANSWER_TIME)
        # Chosen by the question's number, so the same questions fail in every setup. That keeps it fair.
        if random.Random(f"{self.name} {question.messages[0].content}").random() < RANDOM_FAILURES:
            raise error_from(self.name, 529, "failing on purpose")
        return Answer(text="ok", tokens_in=1, tokens_out=1)


class NeverPauses(Breaker):
    def allows(self) -> bool:
        return True


async def ask_one(number: int) -> tuple[bool, float]:
    """Ask at second `number`. Returns whether we got an answer, and how long it took."""
    await asyncio.sleep(number)
    clock = asyncio.get_running_loop().time
    start = clock()
    try:
        await ask_with_backups(Question(model="main", messages=[Message(role="user", content=str(number))]))
        return True, clock() - start
    except ProviderError:
        return False, clock() - start


async def an_hour(backup: bool, breaker: bool) -> list[tuple[bool, float]]:
    clock = asyncio.get_running_loop().time
    MODELS["main"] = ShakyProvider("main", OUTAGE)
    MODELS["backup"] = ShakyProvider("backup")
    BACKUPS["main"] = ["backup"] if backup else []
    for model in ("main", "backup"):
        BREAKERS[model] = Breaker(clock) if breaker else NeverPauses(clock)
    return await asyncio.gather(*(ask_one(number) for number in range(QUESTIONS)))


def show(name: str, results: list[tuple[bool, float]]) -> None:
    answered = sum(ok for ok, _ in results)
    waited_long = sum(seconds > 10 for _, seconds in results)
    print(f"{name:<26} {answered:>6,} ({answered / len(results):.1%}) {len(results) - answered:>7,} {waited_long:>13,}")


if __name__ == "__main__":
    logging.disable()
    minutes = (OUTAGE[1] - OUTAGE[0]) // 60
    print(f"{QUESTIONS:,} questions in an hour. The main model is down for {minutes} minutes.\n")
    print(f"{'':<26} {'Answered':>14} {'Failed':>7} {'Waited > 10 s':>13}")
    for name, backup, breaker in [
        ("One model, no gateway", False, False),
        ("Gateway, backup only", True, False),
        ("Gateway, backup + breaker", True, True),
    ]:
        with asyncio.Runner(loop_factory=PretendTime) as runner:
            show(name, runner.run(an_hour(backup, breaker)))
