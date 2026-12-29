"""Send one question through the gateway.

Start the gateway first, then run:  uv run --env-file .env python scripts/ask.py fake "Hello there"
"""
import os
import sys

import httpx2

if len(sys.argv) != 3:
    sys.exit('Use it like this:  uv run --env-file .env python scripts/ask.py fake "Hello there"')
model, text = sys.argv[1:]

try:
    reply = httpx2.post(
        "http://127.0.0.1:8100/v1/chat/completions",
        headers={"Authorization": f"Bearer {os.environ.get('GATEWAY_KEY', 'none')}"},
        json={"model": model, "messages": [{"role": "user", "content": text}]},
        timeout=90,  # long enough for a slow model and its backup
    )
except httpx2.ConnectError:
    sys.exit("Can't reach the gateway. Is it running in the other terminal?")
if reply.status_code != 200:
    sys.exit(f"The gateway said no ({reply.status_code}): {reply.json()['detail']}")

answer = reply.json()
note = "" if answer["model"] == model else f"  (backup, because {model} failed)"
if reply.headers.get("X-Cache") == "hit":
    note = "  (saved answer, free)"
print(f"Model:   {answer['model']}{note}")
print(f"Answer:  {answer['choices'][0]['message']['content']}")
print(f"Tokens:  {answer['usage']['prompt_tokens']} in, {answer['usage']['completion_tokens']} out")
