"""Ask a model, and move on to its backups if it can't answer."""
import logging
from collections import defaultdict

from gateway.breaker import PAUSE, Breaker
from gateway.messages import Answer, Question
from gateway.metrics import FAILURES, PAUSED, SWITCHES
from gateway.models import BACKUPS, MODELS
from gateway.providers import ProviderError

log = logging.getLogger("gateway")

BREAKERS: defaultdict[str, Breaker] = defaultdict(Breaker)


async def ask_with_backups(question: Question) -> tuple[Answer, str]:
    """Returns the answer, and the name of the model that really gave it."""
    problems = []
    for model in [question.model, *BACKUPS.get(question.model, [])]:
        breaker = BREAKERS[model]
        if not breaker.allows():
            problems.append(f"{model}: paused, because it kept failing")
            continue
        try:
            answer = await MODELS[model].ask(question.model_copy(update={"model": model}))
        except ProviderError as problem:
            log.warning("%s failed: %s", model, problem)
            problems.append(f"{model}: {problem}")
            if not problem.try_another:
                breaker.worked()  # it refused this question, but it is up and answering
                PAUSED.labels(model).set(0)
                raise ProviderError(" | ".join(problems), try_another=False) from None
            FAILURES.labels(model).inc()
            if breaker.failed():
                PAUSED.labels(model).set(1)
                log.warning("%s is paused for %s seconds", model, PAUSE)
        else:
            if breaker.worked():
                PAUSED.labels(model).set(0)
                log.warning("%s is back", model)
            if model != question.model:
                SWITCHES.labels(question.model, model).inc()
            return answer, model
    raise ProviderError(" | ".join(problems))
