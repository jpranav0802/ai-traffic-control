"""What each model costs, in US dollars per million tokens. Checked on December 29, 2026.

Claude: https://platform.claude.com/docs/en/about-claude/pricing
Gemini: https://ai.google.dev/gemini-api/docs/pricing
"""
from decimal import Decimal
from typing import NamedTuple


class Price(NamedTuple):
    tokens_in: Decimal
    tokens_out: Decimal


# We use Decimal because ordinary numbers make tiny mistakes with money: 0.1 + 0.2 isn't exactly 0.3.
PRETEND = Price(Decimal("1"), Decimal("5"))  # fake models are free, but this lets us test budgets

PRICES: dict[str, Price] = {
    "fake": PRETEND,
    "fake-overloaded": PRETEND,
    "fake-slow": PRETEND,
    "fake-bad-question": PRETEND,
    "claude-haiku-5-5": Price(Decimal("0.10"), Decimal("0.50")),
    "gemini-3.5-flash-lite": Price(Decimal("0.30"), Decimal("2.50")),
}

# Some models charge more for the whole question when it is very long.
LONG_QUESTION = {"claude-haiku-5-5": (100_000, Price(Decimal("0.50"), Decimal("2.50")))}


def cost(model: str, tokens_in: int, tokens_out: int) -> Decimal:
    price = PRICES[model]
    if model in LONG_QUESTION:
        limit, long_price = LONG_QUESTION[model]
        if tokens_in > limit:
            price = long_price
    return (tokens_in * price.tokens_in + tokens_out * price.tokens_out) / 1_000_000
