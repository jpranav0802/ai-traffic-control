"""Measure how much time the gateway itself adds: checking the key, limit, cache and budget, and saving the cost.

It asks the fake model, which answers instantly, so almost all the time is the gateway's. Allow enough questions first:
    uv run python -m scripts.set_limit my-team 100000
Then, with the gateway running:
    uv run --env-file .env python scripts/speed.py
"""
import os
import statistics
import sys
import time

import httpx2

HOW_MANY = 1000

headers = {"Authorization": f"Bearer {os.environ.get('GATEWAY_KEY', 'none')}"}
run = time.time()  # makes every question new, so none gets a saved answer
times = []
with httpx2.Client(base_url="http://127.0.0.1:8100", headers=headers, timeout=60) as gateway:
    for number in range(HOW_MANY + 50):
        question = {"model": "fake", "messages": [{"role": "user", "content": f"{run} {number}"}]}
        start = time.perf_counter()
        try:
            reply = gateway.post("/v1/chat/completions", json=question)
        except httpx2.ConnectError:
            sys.exit("Can't reach the gateway. Is it running in the other terminal?")
        times.append((time.perf_counter() - start) * 1000)
        if reply.status_code != 200:
            sys.exit(f"The gateway said no ({reply.status_code}): {reply.json()['detail']}")

times = times[50:]  # the first few are slower, while everything warms up
print(f"{HOW_MANY:,} questions, one after another")
print(f"Typical:     {statistics.median(times):.1f} ms")
print(f"Slowest 1%:  {statistics.quantiles(times, n=100)[98]:.1f} ms or more")
