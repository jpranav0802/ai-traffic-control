"""The gateway: apps send every question here, and it finds a model that can answer.

Run it with:  uv run --env-file .env uvicorn gateway.app:app --port 8100
"""
import logging
import math
import time
from contextlib import asynccontextmanager
from typing import Annotated

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from psycopg_pool import PoolTimeout

from gateway.cache import find_answer, make_cache, save_answer
from gateway.database import create_tables, make_pool
from gateway.limits import seconds_to_wait
from gateway.messages import Question, as_reply
from gateway.metrics import QUESTIONS, RESULTS, SECONDS, show_budgets
from gateway.models import MODELS
from gateway.providers import ProviderError
from gateway.switching import ask_with_backups
from gateway.teams import Team, find_team
from gateway.usage import BudgetReached, budgets, record_saved, release, reserve, settle

log = logging.getLogger("gateway")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Connect to Postgres and Redis when the gateway starts, and disconnect when it stops."""
    async with make_pool() as pool, make_cache() as cache:
        try:
            await create_tables(pool)
        except PoolTimeout:
            raise SystemExit("Can't reach Postgres. Start it with: docker compose up -d") from None
        app.state.pool = pool
        app.state.cache = cache
        yield


app = FastAPI(title="AI Traffic Control", lifespan=lifespan)


async def current_team(
    request: Request,
    header: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))],
) -> Team:
    """Find out which team is asking, from the key it sent."""
    if header is None:
        raise HTTPException(401, "Send your team's key in the Authorization header")
    try:
        team = await find_team(request.app.state.pool, header.credentials)
    except (PoolTimeout, psycopg.OperationalError):
        # If we can't check the key, nobody gets in.
        raise HTTPException(503, "Can't check keys right now. Try again soon") from None
    if team is None:
        raise HTTPException(401, "We don't know this key")
    return team


@app.post("/v1/chat/completions")
async def chat(
    question: Question, team: Annotated[Team, Depends(current_team)], request: Request, response: Response
) -> dict:
    """Answer the question, and count how it ended."""
    start = time.perf_counter()
    result = "gateway error"  # only stays like this if something unexpected goes wrong
    try:
        reply = await answer_question(question, team, request, response)
        result = "saved answer" if response.headers["X-Cache"] == "hit" else "answered"
        return reply
    except HTTPException as problem:
        result = RESULTS.get(problem.status_code, "gateway error")
        raise
    finally:
        QUESTIONS.labels(team.name, result).inc()
        SECONDS.labels(result).observe(time.perf_counter() - start)


@app.get("/metrics")
async def metrics(request: Request) -> Response:
    """The numbers that Prometheus collects."""
    try:
        show_budgets(await budgets(request.app.state.pool))
    except (PoolTimeout, psycopg.Error):
        log.warning("Can't read budgets for the dashboard")  # the other numbers still work
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


async def answer_question(question: Question, team: Team, request: Request, response: Response) -> dict:
    pool, cache = request.app.state.pool, request.app.state.cache
    try:
        wait = await seconds_to_wait(pool, team)
    except (PoolTimeout, psycopg.Error):
        raise HTTPException(503, "Can't check limits right now. Try again soon") from None
    if wait:
        seconds = math.ceil(wait)
        # Many AI tools read Retry-After, wait that long, and try again by themselves.
        raise HTTPException(429, f"Too many questions. Try again in {seconds} s", {"Retry-After": str(seconds)})

    if question.model not in MODELS:
        raise HTTPException(404, f"Unknown model '{question.model}'. Available: {', '.join(MODELS)}")
    # An app that wants a new answer can send "Cache-Control: no-cache", like browsers do when you force a refresh.
    if request.headers.get("Cache-Control") != "no-cache":
        saved = await find_answer(cache, team, question)
        if saved:
            try:
                await record_saved(pool, team, saved.model, saved.answer)
            except (PoolTimeout, psycopg.Error):
                log.exception("Couldn't record a saved answer for %s", team.name)
            response.headers["X-Cache"] = "hit"
            return as_reply(saved.answer, saved.model)
    response.headers["X-Cache"] = "miss"

    try:
        reservation = await reserve(pool, team, question)
    except BudgetReached as problem:
        raise HTTPException(402, str(problem)) from None
    except (PoolTimeout, psycopg.Error):
        raise HTTPException(503, "Can't check budgets right now. Try again soon") from None

    try:
        answer, model = await ask_with_backups(question)
    except ProviderError as problem:
        try:
            await release(pool, reservation)
        except (PoolTimeout, psycopg.Error):
            log.exception("Couldn't give %s its money back", team.name)
        # 502 means every provider we tried failed. 400 means the app should fix its question.
        raise HTTPException(502 if problem.try_another else 400, str(problem)) from None
    try:
        await settle(pool, reservation, model, answer)
    except (PoolTimeout, psycopg.Error):
        # The answer is already paid for, so the team should still get it. The money we set aside
        # stays set aside. That is a bit too much, which is safer for a budget than too little.
        log.exception("Couldn't save what %s just spent on %s", team.name, model)
    await save_answer(cache, team, question, model, answer)
    # Name the model that really answered, because it may not be the one the app asked for.
    return as_reply(answer, model)
