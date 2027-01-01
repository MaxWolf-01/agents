"""The answers of child processes that the hub's reads take while newer ones are asked for (`Behind`), each ask held until the check lets it end."""

import threading
from collections.abc import Callable
from types import SimpleNamespace

import pytest

from hub.disk_watch import Behind, Disk

KEY = ("log", "/lamp")
ENDS_WITHIN = 60  # seconds, for an ask that hangs


@pytest.fixture
def behind() -> Behind:
    return Disk(SimpleNamespace(stamp=None, globbed=None, WILDCARD=None)).behind


class Asks:
    """Each ask for a stamp answers it in words; the one for `held` only once `ends` is set."""

    def __init__(self, held: int):
        self.held, self.ends, self.made = held, threading.Event(), []

    def __call__(self, stamp: int) -> Callable[[], str]:
        def ask() -> str:
            self.made.append(stamp)
            assert stamp != self.held or self.ends.wait(ENDS_WITHIN), "never let end"
            return f"as of {stamp}"
        return ask


@pytest.mark.parametrize(("then", "asked"), [((2, 3), [1, 3]), ((2, 1), [1])], ids=["the last is asked next", "the one under way is the last again"])
def test_of_the_gets_that_come_while_an_ask_runs_the_last_alone_is_asked(behind: Behind, then: tuple[int, ...], asked: list[int]) -> None:
    asks = Asks(held=1)
    for stamp in (1, *then):
        assert behind.get(KEY, stamp, asks(stamp), default="none yet") == "none yet"
    asks.ends.set()
    behind.settled(ENDS_WITHIN)
    assert asks.made == asked and behind.peek(KEY) == (then[-1], f"as of {then[-1]}")


def test_an_answer_that_comes_in_after_a_later_asks_is_dropped(behind: Behind) -> None:
    asks = Asks(held=1)
    behind.get(KEY, 1, asks(1))
    assert behind.get(KEY, 2, asks(2), wait=True) == "as of 2"
    asks.ends.set()
    behind.settled(ENDS_WITHIN)
    assert behind.peek(KEY) == (2, "as of 2")


def test_a_get_that_waits_takes_the_answer_of_the_ask_under_way(behind: Behind, monkeypatch: pytest.MonkeyPatch) -> None:
    asks, wait_for = Asks(held=1), behind.lock.wait_for
    behind.get(KEY, 1, asks(1))
    monkeypatch.setattr(behind.lock, "wait_for", lambda *until: (asks.ends.set(), wait_for(*until))[1])
    assert behind.get(KEY, 1, asks(1), wait=True) == "as of 1" and asks.made == [1]


def test_a_failure_is_over_once_the_stamp_is_back_at_the_answer_held(behind: Behind) -> None:
    def fails() -> str:
        raise OSError("a ticket caught mid-write")
    behind.get(KEY, 1, lambda: "as of 1", wait=True)
    assert behind.get(KEY, 2, fails, wait=True) == "as of 1" and behind.failure(KEY) == "a ticket caught mid-write"
    behind.take()
    assert behind.get(KEY, 1, fails) == "as of 1" and behind.failure(KEY) is None and behind.take() == {KEY}
