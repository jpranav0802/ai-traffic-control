"""Ask a model, and move on to its backups if it can't answer."""
import logging

from gateway.messages import Answer, Question
from gateway.models import BACKUPS, MODELS
from gateway.providers import ProviderError

log = logging.getLogger("gateway")


async def ask_with_backups(question: Question) -> tuple[Answer, str]:
    """Returns the answer, and the name of the model that really gave it."""
    problems = []
    for model in [question.model, *BACKUPS.get(question.model, [])]:
        try:
            return await MODELS[model].ask(question.model_copy(update={"model": model})), model
        except ProviderError as problem:
            log.warning("%s failed: %s", model, problem)
            problems.append(f"{model}: {problem}")
            if not problem.try_another:
                raise ProviderError(" | ".join(problems), try_another=False) from None
    raise ProviderError(" | ".join(problems))
