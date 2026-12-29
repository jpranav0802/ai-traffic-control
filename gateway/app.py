"""The gateway: apps send every question here, and it finds the right provider.

Run it with:  uv run --env-file .env uvicorn gateway.app:app --port 8100
"""
from fastapi import FastAPI, HTTPException

from gateway.messages import Question, as_reply
from gateway.providers import ClaudeProvider, FakeProvider, GeminiProvider, Provider, ProviderError

app = FastAPI(title="AI Traffic Control")

# Which provider answers for each model name.
MODELS: dict[str, Provider] = {
    "fake": FakeProvider(),
    "fake-overloaded": FakeProvider(fail_with=529),
    "fake-slow": FakeProvider(hang_for=3),
    "fake-bad-question": FakeProvider(fail_with=400),
    "claude-haiku-5-5": ClaudeProvider(),
    "gemini-3.5-flash-lite": GeminiProvider(),
}


@app.post("/v1/chat/completions")
async def chat(question: Question) -> dict:
    provider = MODELS.get(question.model)
    if provider is None:
        raise HTTPException(404, f"Unknown model '{question.model}'. Available: {', '.join(MODELS)}")
    try:
        answer = await provider.ask(question)
    except ProviderError as problem:
        # 502 means the provider behind us failed. 400 means the app should fix its question.
        raise HTTPException(502 if problem.try_another else 400, str(problem)) from None
    return as_reply(answer, question.model)
