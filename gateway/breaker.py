"""A circuit breaker: stop asking a model that keeps failing, and check later if it is back."""
import time
from typing import Callable

FAILURES_ALLOWED = 3  # this many in a row, and the model is paused
PAUSE = 30  # seconds


class Breaker:
    """Each model has its own."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock  # tests use a pretend clock, so they don't have to wait
        self.failures = 0
        self.next_try: float | None = None  # None means the model is working normally

    def allows(self) -> bool:
        """Can we ask this model right now?"""
        if self.next_try is None:
            return True
        if self.clock() < self.next_try:
            return False
        # The pause is over. Let this one question test the model, and make the others keep waiting.
        self.next_try = self.clock() + PAUSE
        return True

    def worked(self) -> bool:
        """Returns True if the model had been paused, and is now back."""
        was_paused = self.next_try is not None
        self.failures = 0
        self.next_try = None
        return was_paused

    def failed(self) -> bool:
        """Returns True if the model is now paused."""
        self.failures += 1
        if self.failures < FAILURES_ALLOWED:
            return False
        self.next_try = self.clock() + PAUSE
        return True
