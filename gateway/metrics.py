"""Live numbers for the dashboard. Prometheus collects them from /metrics every few seconds.

A Counter only goes up. A Gauge can go up and down. A Histogram remembers how long things took.
"""
from prometheus_client import Counter, Gauge, Histogram

from gateway.models import MODELS

QUESTIONS = Counter("gateway_questions", "Questions, by how they ended", ["team", "result"])
SECONDS = Histogram(
    "gateway_seconds",
    "How long a question took",
    ["result"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 3, 5, 10, 30, 60),
)
SWITCHES = Counter("gateway_switches", "Answers that came from a backup", ["asked_for", "answered_by"])
FAILURES = Counter("gateway_model_failures", "Times a model couldn't answer", ["model"])
PAUSED = Gauge("gateway_model_paused", "1 while the breaker is skipping a model", ["model"])
BUDGET = Gauge("gateway_budget_dollars", "What a team may spend this month", ["team"])
USED = Gauge("gateway_budget_used_dollars", "What a team has used this month", ["team"])
SAVED = Gauge("gateway_saved_dollars", "What saved answers would have cost this month", ["team"])

# How a question ended, by the status code that the app received.
RESULTS = {
    200: "answered",
    400: "bad question",
    402: "over budget",
    404: "unknown model",
    429: "too many",
    502: "all models failed",
    503: "database down",
}

# Start every model at 0, so the dashboard shows the healthy ones too.
for model in MODELS:
    FAILURES.labels(model)
    PAUSED.labels(model).set(0)


def show_budgets(teams: list[tuple]) -> None:
    for team, used, budget, _, saved in teams:
        BUDGET.labels(team).set(budget)
        USED.labels(team).set(used)
        SAVED.labels(team).set(saved)
