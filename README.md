# AI Traffic Control

**One address for many AI models. When one fails, another answers, and no team can overspend.**

Companies often have many apps calling AI models like Claude and Gemini. This gateway sits between the apps and the models. It checks who is asking, picks a model that works, keeps every team within its budget, and shows it all on a live dashboard. Tools like this are usually called LLM gateways.

![The live dashboard, showing questions per minute by how they ended, budget used by three teams, which models are being skipped, and how long answers take.](docs/dashboard.png)

*This is a test with three made-up teams and fake models that fail on purpose.*

## Results

I simulated an hour with one question every second. The main model stopped answering for 10 minutes, and both models also failed 2% of the time at random.

| Setup | Answered | Waited more than 10 s |
| --- | --- | --- |
| One model, no gateway | 82.1% | 600 people |
| Gateway with a backup model | 99.8% | 600 people |
| Gateway with a backup and a circuit breaker | **99.8%** | **46 people** |

The backup gets people an answer, and the circuit breaker gets it to them quickly. This runs the gateway's real switching code with fake models and a simulated clock. **The numbers depend on the outage I chose**, so they aren't a promise about real uptime. Try your own: `uv run python -m scripts.chaos`

I also tested it with the real companies. With a wrong Claude key, a question for Claude was answered by Gemini.

## How it works

```mermaid
flowchart LR
    A[App] --> K[Key and<br>rate limit] --> C{Asked<br>before?}
    C -- yes --> S[Saved answer]
    C -- no --> B[Budget] --> M[Main model]
    M -- fails --> N[Backup model]
    M --> R[Answer]
    N --> R
```

- **Works with existing tools.** It uses the same format as OpenAI's API, so an app only has to change its address and key.
- **Switches only when it helps.** It tries the backup if a model is overloaded, too slow or down. It doesn't if the question itself is wrong, because that would hide a bug in the app.
- **Skips broken models.** After 3 failures in a row, a model is paused for 30 seconds. Then one question tests whether it's back.
- **Budgets hold when many questions arrive together.** The gateway sets aside the most a question could cost *before* asking, one question at a time for each team. In a test with money for 3 questions, 50 arrive at once and exactly 3 get in.
- **Rate limits.** Each team can send 60 questions a minute by default.
- **Saved answers.** An exact repeat within an hour is free. Teams never see each other's answers.
- **Private.** Questions are never saved. Answers are kept in memory for up to an hour. Team keys are stored only as hashes.

If Redis stops, everything works except saved answers. If Postgres stops, nobody gets in, because the gateway can't check keys or budgets.

## Limits

- Switching sends the question to a different company. Teams can't turn that off yet, and some would need to.
- Budgets assume the worst case, so a team that has almost no money left can be refused a question it could really afford.
- If a model times out, its company may still charge for it. The gateway never sees that cost.
- Failure counts are kept in memory. If you ran several copies of the gateway, each would have to notice an outage by itself.
- It doesn't support streaming, images or tools yet.
- `/metrics` and the dashboard have no login. Everything is set up to run on your own computer only.

## Run it

You need [uv](https://docs.astral.sh/uv/) and Docker. You can try everything with the fake models, without any AI keys.

1. Start Postgres, Redis, Prometheus and Grafana, and add a team:

   ```bash
   docker compose up -d
   uv run python -m scripts.add_team my-team
   ```

2. Copy `.env.example` to `.env`, and put the team's key after `GATEWAY_KEY=`. To use the real models, add your Claude and Gemini keys too.

3. Start the gateway:

   ```bash
   uv run --env-file .env uvicorn gateway.app:app --port 8100
   ```

4. In a second terminal, ask a model that always fails, and see the backup answer:

   ```bash
   uv run --env-file .env python scripts/ask.py fake-overloaded "Hello"
   ```

5. Send a few minutes of questions, and watch the dashboard at http://127.0.0.1:3000:

   ```bash
   uv run --env-file .env python scripts/traffic.py 3
   ```

Run the 95 tests with `uv run pytest`. They need Docker running, but no AI keys.

## Useful commands

| Command | What it does |
| --- | --- |
| `uv run python -m scripts.spending` | Shows what every team spent this month |
| `uv run python -m scripts.set_budget my-team 5` | Lets a team spend $5 a month |
| `uv run python -m scripts.set_limit my-team 60` | Lets a team send 60 questions a minute |
| `uv run python -m scripts.new_key my-team` | Replaces a team's key |
| `uv run --env-file .env python scripts/speed.py` | Measures how much time the gateway adds |

## What's in `gateway`

| File | What it does |
| --- | --- |
| `app.py` | Receives questions and runs every step in order |
| `messages.py` | The format of a question and an answer |
| `providers.py`, `models.py` | How to talk to Claude, Gemini and the fake models, and who backs up whom |
| `switching.py`, `breaker.py` | Moves to a backup, and skips models that keep failing |
| `teams.py`, `limits.py` | Team keys and rate limits |
| `usage.py`, `prices.py` | Budgets, and what every question costs |
| `cache.py` | Saved answers |
| `metrics.py`, `database.py` | Numbers for the dashboard, and the Postgres tables |
