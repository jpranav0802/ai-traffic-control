"""The gateway: apps send every question here, and it finds a model that can answer.

Run it with:  uv run --env-file .env uvicorn gateway.app:app --port 8100
"""
from fastapi import FastAPI, HTTPException

from gateway.messages import Question, as_reply
from gateway.models import MODELS
from gateway.providers import ProviderError
from gateway.switching import ask_with_backups

app = FastAPI(title="AI Traffic Control")


@app.post("/v1/chat/completions")
async def chat(question: Question) -> dict:
    if question.model not in MODELS:
        raise HTTPException(404, f"Unknown model '{question.model}'. Available: {', '.join(MODELS)}")
    try:
        answer, model = await ask_with_backups(question)
    except ProviderError as problem:
        # 502 means every provider we tried failed. 400 means the app should fix its question.
        raise HTTPException(502 if problem.try_another else 400, str(problem)) from None
    # Name the model that really answered, because it may not be the one the app asked for.
    return as_reply(answer, model)
