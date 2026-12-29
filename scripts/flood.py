"""Send many questions at the same moment, and count what happens. It uses the free fake model.

Start the gateway first, then run:  uv run --env-file .env python scripts/flood.py 100
"""
import asyncio
import os
import sys
from collections import Counter

import httpx2

MEANING = {200: "answered", 401: "unknown key", 402: "over budget", 429: "too many questions"}


async def main(how_many: int) -> None:
    question = {"model": "fake", "messages": [{"role": "user", "content": "Hello"}]}
    headers = {"Authorization": f"Bearer {os.environ.get('GATEWAY_KEY', 'none')}"}
    async with httpx2.AsyncClient(base_url="http://127.0.0.1:8100", headers=headers, timeout=60) as gateway:
        try:
            replies = await asyncio.gather(
                *(gateway.post("/v1/chat/completions", json=question) for _ in range(how_many))
            )
        except httpx2.ConnectError:
            sys.exit("Can't reach the gateway. Is it running in the other terminal?")
    for status, count in sorted(Counter(reply.status_code for reply in replies).items()):
        print(f"{count:>5}  {MEANING.get(status, 'something else')} ({status})")
    waits = [int(reply.headers["Retry-After"]) for reply in replies if reply.status_code == 429]
    if waits:
        print(f"The gateway said to try again in {min(waits)} s")


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) == 2 else 100))
