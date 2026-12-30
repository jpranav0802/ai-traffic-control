"""Send a few minutes of mixed questions, so the dashboard has something to show. Only free fake models.

Start the gateway first, then run:  uv run --env-file .env python scripts/traffic.py 3
"""
import asyncio
import os
import random
import sys

import httpx2

# Most questions are normal. Some go to models that fail on purpose.
MODELS = ["fake"] * 14 + ["fake-overloaded"] * 3 + ["fake-slow"] * 2 + ["fake-bad-question"]


async def ask(gateway: httpx2.AsyncClient) -> bool:
    """Returns False if the connection was lost."""
    text = f"Question number {random.randint(1, 60)}"  # few enough that some repeat, and get a saved answer
    question = {"model": random.choice(MODELS), "messages": [{"role": "user", "content": text}]}
    try:
        await gateway.post("/v1/chat/completions", json=question)
        return True
    except httpx2.TransportError:
        return False


async def main(minutes: float) -> None:
    headers = {"Authorization": f"Bearer {os.environ.get('GATEWAY_KEY', 'none')}"}
    # Drop idle connections after 2 seconds. The gateway drops them after 5, so we never use one it just closed.
    limits = httpx2.Limits(keepalive_expiry=2)
    async with httpx2.AsyncClient(
        base_url="http://127.0.0.1:8100", headers=headers, timeout=60, limits=limits
    ) as gateway:
        try:
            await gateway.get("/metrics")
        except httpx2.ConnectError:
            sys.exit("Can't reach the gateway. Is it running in the other terminal?")
        print(f"Sending questions for {minutes:g} minutes. Watch http://127.0.0.1:3000")
        tasks = []
        async with asyncio.TaskGroup() as group:
            for second in range(int(minutes * 60)):
                # Usually about 1 a second, with a burst of 40 every minute that goes over the limit.
                for _ in range(40 if second % 60 == 45 else random.choice([0, 1, 1, 2])):
                    tasks.append(group.create_task(ask(gateway)))
                await asyncio.sleep(1)
        lost = sum(not task.result() for task in tasks)
        print(f"Sent {len(tasks)} questions" + (f", and lost the connection {lost} times" if lost else ""))


if __name__ == "__main__":
    try:
        asyncio.run(main(float(sys.argv[1]) if len(sys.argv) == 2 else 3))
    except KeyboardInterrupt:
        print("\nStopped")
