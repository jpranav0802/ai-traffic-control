"""The gateway: apps send every question here, and it finds a model that can answer.

Run it with:  uv run --env-file .env uvicorn gateway.app:app --port 8100
"""
import logging
import math
from contextlib import asynccontextmanager
from typing import Annotated

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg_pool import PoolTimeout

from gateway.database import create_tables, make_pool
from gateway.limits import seconds_to_wait
from gateway.messages import Question, as_reply
from gateway.models import MODELS
from gateway.providers import ProviderError
from gateway.switching import ask_with_backups
from gateway.teams import Team, find_team
from gateway.usage import BudgetReached, release, reserve, settle

log = logging.getLogger("gateway")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Connect to Postgres when the gateway starts, and disconnect when it stops."""
    async with make_pool() as pool:
        try:
            await create_tables(pool)
        except PoolTimeout:
            raise SystemExit("Can't reach Postgres. Start it with: docker compose up -d") from None
        app.state.pool = pool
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
async def chat(question: Question, team: Annotated[Team, Depends(current_team)], request: Request) -> dict:
    pool = request.app.state.pool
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
    # Name the model that really answered, because it may not be the one the app asked for.
    return as_reply(answer, model)
