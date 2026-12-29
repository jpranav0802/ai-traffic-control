"""Every model the gateway knows, and which one takes over when it fails."""
from gateway.providers import ClaudeProvider, FakeProvider, GeminiProvider, Provider

# Which provider answers for each model name.
MODELS: dict[str, Provider] = {
    "fake": FakeProvider(),
    "fake-overloaded": FakeProvider(fail_with=529),
    "fake-slow": FakeProvider(hang_for=3),
    "fake-bad-question": FakeProvider(fail_with=400),
    "claude-haiku-5-5": ClaudeProvider(),
    "gemini-3.5-flash-lite": GeminiProvider(),
}

# Who to ask next, in order. A backup should come from a different company,
# because when one company is down, all its models often are.
BACKUPS: dict[str, list[str]] = {
    "fake-overloaded": ["fake"],
    "fake-slow": ["fake"],
    "fake-bad-question": ["fake"],
    "claude-haiku-5-5": ["gemini-3.5-flash-lite"],
    "gemini-3.5-flash-lite": ["claude-haiku-5-5"],
}
