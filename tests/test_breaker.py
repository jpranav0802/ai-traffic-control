"""Check that the breaker pauses a failing model, and brings it back when it recovers."""
import pytest

from gateway.breaker import FAILURES_ALLOWED, PAUSE, Breaker


class PretendClock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return PretendClock()


@pytest.fixture
def paused(clock):
    breaker = Breaker(clock)
    for _ in range(FAILURES_ALLOWED):
        assert breaker.allows()
        breaker.failed()
    return breaker


def test_pauses_after_too_many_failures(paused, clock):
    assert not paused.allows()
    clock.now = PAUSE - 1
    assert not paused.allows()


def test_only_failures_in_a_row_count(clock):
    breaker = Breaker(clock)
    for _ in range(10):
        breaker.failed()
        breaker.worked()
    assert breaker.allows()


def test_only_one_question_tests_the_model(paused, clock):
    clock.now = PAUSE
    assert [paused.allows() for _ in range(5)] == [True, False, False, False, False]


def test_comes_back_when_the_test_works(paused, clock):
    clock.now = PAUSE
    paused.allows()
    assert paused.worked()
    assert paused.allows() and paused.allows()


def test_pauses_again_when_the_test_fails(paused, clock):
    clock.now = PAUSE
    paused.allows()
    clock.now += 5
    assert paused.failed()
    clock.now += PAUSE - 1
    assert not paused.allows()
    clock.now += 1
    assert paused.allows()


def test_a_lost_test_does_not_block_the_model_forever(paused, clock):
    clock.now = PAUSE
    paused.allows()  # we never hear back
    clock.now += PAUSE
    assert paused.allows()
