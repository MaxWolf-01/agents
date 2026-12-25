"""When a message typed into a session's pane goes, what it waits for, and what is said where it does not go. The session,
its terminal and what ends each wait are stand-ins. Run: make test, or pytest on this file."""

import os
import signal
from contextlib import nullcontext
from pathlib import Path

import pytest

import typed_message
from base_harness import DEADLINE, NO_WAY, SENT
from typed_message import Place, ends, typed

CLOSED = Place("", "its process has ended", closed=True)


class Terminal:
    """The panes of `drafts` hold something of the user's."""

    typing = nullcontext()
    during = staticmethod(lambda: None)  # what happens between the paste and its Enter

    def __init__(self, drafts: set[str]) -> None:
        self.drafts, self.sent = drafts, []

    def tmux(self, *_: str) -> None:
        raise AssertionError("no pane is listened to")

    def holds_nothing(self, pane: str) -> bool:
        return pane not in self.drafts

    def paste(self, pane: str, text: str) -> str:
        self.during()
        self.sent.append((pane, text))
        return ""


@pytest.fixture
def listened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The pane listened to at each look."""
    panes: list[str] = []
    monkeypatch.setattr(typed_message.Wake, "listen", lambda self, pane: panes.append(pane))
    return panes


# Each is where the session is at each look, one more as each wait ends, until the deadline ends the last; and how the message went.
WENT = {
    "at once": ([Place("%7")], (SENT, "%7")),
    "closed, then resumed in another pane": ([CLOSED, CLOSED, Place("%9")], (SENT, "%9")),
    "closed over a draft, then resumed in another pane": ([Place("%1"), CLOSED, Place("%9")], (SENT, "%9")),
    "resumed over a draft": ([CLOSED, Place("%1")], (DEADLINE, "the input box in tmux pane %1 held something for 40s")),
    "still starting as it is resumed": ([CLOSED, Place("%9", takes=False), Place("%9")], (SENT, "%9")),
    "never resumed": ([CLOSED, CLOSED], (NO_WAY, "its process has ended; waited 40s for it to come back")),
    "runs, in no pane": ([Place("", "no pane holds it")], (NO_WAY, "no pane holds it")),
}


@pytest.mark.parametrize("places, went", WENT.values(), ids=WENT)
def test_a_message_goes_once_the_session_is_in_a_pane_and_nothing_is_in_its_way(
        own_home: Path, monkeypatch: pytest.MonkeyPatch, listened: list[str], places: list[Place], went: tuple[int, str]) -> None:
    left, terminal = iter(places), Terminal({"%1"})
    waits = iter([True] * (len(places) - 1))
    monkeypatch.setattr(typed_message.Wake, "wait", lambda self: next(waits, False))
    assert typed("Job build ended.", lambda: next(left), terminal, 40) == went
    assert terminal.sent == ([(went[1], "Job build ended.")] if went[0] == SENT else [])
    assert list(left) == [], "it looked again after each wait"
    assert listened == [place.pane for place in places if place.pane or place.closed]


@pytest.mark.parametrize("stop", [signal.SIGTERM, signal.SIGHUP])
def test_a_stop_waits_until_the_message_is_sent(own_home: Path, listened: list[str], stop: signal.Signals) -> None:
    """Half typed, it would wait for the user's next Enter."""
    terminal, seen = Terminal(set()), []
    terminal.during = lambda: os.kill(os.getpid(), stop)
    before = signal.signal(stop, lambda *_: seen.append(list(terminal.sent)))
    try:
        assert typed("Job build ended.", lambda: Place("%7"), terminal, 0) == (SENT, "%7")
    finally:
        signal.signal(stop, before)
    assert seen == [[("%7", "Job build ended.")]]


def test_a_process_that_runs_on_is_no_session_that_closes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(typed_message, "CLOSING", 0)
    assert not ends(os.getpid())
    assert ends(2**22 + 1)  # past the highest pid Linux gives
