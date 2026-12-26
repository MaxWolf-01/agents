"""When a message typed into a session's pane goes, what it waits for, and what is said where it does not go. The session,
its terminal and what ends each wait are stand-ins. Run: make test, or pytest on this file."""

import math
import os
import runpy
import signal
import time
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
def unheard(monkeypatch: pytest.MonkeyPatch) -> None:
    """No pane's output is listened to."""
    monkeypatch.setattr(typed_message.Wake, "listen", lambda self, pane: None)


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
        own_home: Path, monkeypatch: pytest.MonkeyPatch, unheard: None, places: list[Place], went: tuple[int, str]) -> None:
    left, terminal = iter(places), Terminal({"%1"})
    waits = iter([True] * (len(places) - 1))
    monkeypatch.setattr(typed_message.Wake, "wait", lambda self: next(waits, False))
    assert typed("Job build ended.", lambda: next(left), terminal, 40, time.monotonic() + 40) == went
    assert terminal.sent == ([(went[1], "Job build ended.")] if went[0] == SENT else [])
    assert list(left) == [], "it looked again after each wait"


@pytest.mark.parametrize("stop", [signal.SIGTERM, signal.SIGHUP])
def test_a_stop_amid_the_paste_neither_cuts_it_nor_calls_it_unsent(own_home: Path, unheard: None, stop: signal.Signals) -> None:
    """Half typed, it would wait for the user's next Enter; called unsent, it would be kept as well."""
    def stopped(*_: object) -> None:
        raise SystemExit("stopped")

    terminal = Terminal(set())
    terminal.during = lambda: signal.raise_signal(stop)
    before = signal.signal(stop, stopped)
    try:
        assert typed("Job build ended.", lambda: Place("%7"), terminal, 0, time.monotonic()) == (SENT, "%7")
        assert terminal.sent == [("%7", "Job build ended.")]
        with pytest.raises(SystemExit):
            signal.raise_signal(stop)  # one that comes later is heard
    finally:
        signal.signal(stop, before)


def test_a_process_that_runs_on_is_no_session_that_closes(monkeypatch: pytest.MonkeyPatch) -> None:
    assert not ends(os.getpid(), by=0)
    assert ends(2**22 + 1, by=0)  # past the highest pid Linux gives
    monkeypatch.setattr(typed_message, "CLOSING", 0)
    assert not ends(os.getpid(), by=math.inf)


def test_a_session_that_takes_a_minute_to_close_has_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(typed_message.select, "select", lambda reads, _writes, _others, seconds: (reads if seconds >= 60 else [], [], []))
    assert ends(os.getpid(), by=math.inf)


def test_a_second_stop_leaves_the_first_to_say_why(capsys: pytest.CaptureFixture) -> None:
    """tmux hangs up a closing session's processes as `job` ends them."""
    stopped = runpy.run_path(str(Path(__file__).with_name("session-message")))["stopped"]
    before = {stop: signal.signal(stop, stopped) for stop in (signal.SIGTERM, signal.SIGHUP)}
    try:
        with pytest.raises(SystemExit) as first:
            signal.raise_signal(signal.SIGHUP)
        signal.raise_signal(signal.SIGTERM)
    finally:
        for stop, handler in before.items():
            signal.signal(stop, handler)
    assert (first.value.code, capsys.readouterr().err) == (128 + signal.SIGHUP, "stopped before the session took it\n")
