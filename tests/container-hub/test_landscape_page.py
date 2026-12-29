"""The hub's landscape: when it is drawn, what the drawing is asked, what stands while one fails, and the view that pages and tools share.

The drawing itself is mx/landscape/test_landscape.py's, but for the full-path checks at the end, which run it.
The oracle is the ticket the-work-as-a-graph and what `container-hub --help` says of /landscape and /api/landscape.
"""

import json
import queue
import subprocess

import pytest

from fakes import InProcess, page
from hub.landscape import printed
from hub_checks import ORCHESTRATOR, TREE


class Drawings:
    """The hub's landscape, whose command each check lets end as it says; `asked` holds what each run was asked."""

    def __init__(self, w: InProcess):
        self.w, self.of, self.asked = w, w.hub.landscape, []
        self.of.run = self.run
        self.ends: queue.Queue = queue.Queue()
        self.heard: queue.Queue = queue.Queue()
        w.hub.kept.page_listeners.append(self.heard)

    def run(self, asked: bytes) -> bytes:
        self.asked.append(json.loads(asked))
        said = self.ends.get(timeout=30)
        if isinstance(said, Exception):
            raise said
        return said

    def told(self) -> dict:
        return self.heard.get(timeout=30)

    def drawn(self, says: bytes | Exception) -> dict:
        """A drawing made from its start to its end; what the pages are told last."""
        self.of.open()
        self.told()
        self.ends.put(says)
        return self.told()

    def later(self, seconds: float) -> None:
        """The hub's clock that long after the last drawing landed."""
        self.w.clock.now = self.of.drawn.stat().st_mtime + seconds


@pytest.fixture
def drawings(w: InProcess) -> Drawings:
    return Drawings(w)


def test_a_drawing_is_made_as_the_page_opens_and_the_pages_hear_of_its_start_and_its_end(drawings: Drawings) -> None:
    assert (drawings.of.state()["drawing"], drawings.asked) == (False, []), "a hub nobody opened it on draws nothing"
    assert drawings.of.open() == (200, {"drawing": True, "failed": "", "view": {}})
    assert drawings.told() == {"type": "landscape", "drawing": True, "failed": ""}
    drawings.of.open()  # a second page
    drawings.ends.put(b"one")
    assert drawings.told() == {"type": "landscape", "drawing": False, "failed": ""}
    assert (drawings.of.drawn.read_bytes(), len(drawings.asked)) == (b"one", 1)


def test_a_page_opened_within_a_minute_of_a_drawing_takes_that_one(drawings: Drawings) -> None:
    drawings.drawn(b"one")
    drawings.later(50)
    assert drawings.of.open()[1]["drawing"] is False
    drawings.later(70)
    drawings.drawn(b"two")
    assert (drawings.of.drawn.read_bytes(), len(drawings.asked)) == (b"two", 2)


def test_a_drawing_that_fails_says_why_and_the_last_one_stays_until_one_lands(drawings: Drawings) -> None:
    drawings.drawn(b"one")
    drawings.later(70)
    assert drawings.drawn(RuntimeError("no tracker at ~/lamp")) == {"type": "landscape", "drawing": False, "failed": "no tracker at ~/lamp"}
    assert (drawings.of.state()["failed"], drawings.of.drawn.read_bytes()) == ("no tracker at ~/lamp", b"one")
    assert drawings.drawn(b"two")["failed"] == "" == drawings.of.state()["failed"]


@pytest.mark.parametrize(("stderr", "why"), [(b"Traceback:\n  a line\ntracker.Refused: no such field\n", "tracker.Refused: no such field"), (b"", "it exited with 3")])
def test_a_run_that_failed_is_told_by_the_last_line_it_said(stderr: bytes, why: str) -> None:
    assert printed(subprocess.CompletedProcess([], 0, b"drawn", stderr)) == b"drawn"
    with pytest.raises(RuntimeError, match=f"^{why}$"):
        printed(subprocess.CompletedProcess([], 3, b"half", stderr))


def test_the_drawing_is_asked_with_the_units_their_session_pages_and_the_judgments(w: InProcess) -> None:
    agent = w.repo("alpha", TREE) / "agent"
    page(agent / "board.html")
    w.registered(ORCHESTRATOR)
    judgments = page(w.home / "judged.json", json.dumps({f"{ORCHESTRATOR}/Q1": {"urgent": 3, "important": 1}}))
    w.hub = w.loaded(w.hub.kept.state, judgments=judgments)
    drawings = Drawings(w)
    drawings.drawn(b"")
    kept = w.home / ".claude/session-pages" / ORCHESTRATOR
    w.turn_record(kept, 1, "Lamps", questions=("Q1",))
    page(kept / "index.html")
    w.opened(agent / "tickets/map-columns.md", ORCHESTRATOR)
    drawings.later(70)
    drawings.drawn(b"")
    [before], [after] = (asked["units"] for asked in drawings.asked)
    assert (before["page"], after["page"]) == ("", str(kept))
    assert (after["unit"], after["repo"], [a["handle"] for a in after["asks"]], after["board"]) == (ORCHESTRATOR, "alpha", ["Q1"], f"/f{agent}/board.html")
    assert drawings.asked[1]["judged"][f"{ORCHESTRATOR}/Q1"]["urgent"] == 3


def test_the_view_is_what_was_set_last_and_every_listener_hears_what_moved_and_by_whom(drawings: Drawings) -> None:
    drawings.of.look({"view": {"ask": "quiet", "selected": "alpha:map-columns"}, "by": "a page"})
    code, said = drawings.of.look({"view": {"selected": None, "show": ["alpha:csv-import"]}})
    assert (code, said["view"]) == (200, {"ask": "quiet", "show": ["alpha:csv-import"]})
    assert [drawings.told() for _ in range(2)] == [
        {"type": "landscape-view", "view": {"ask": "quiet", "selected": "alpha:map-columns"}, "by": "a page"},
        {"type": "landscape-view", "view": {"selected": None, "show": ["alpha:csv-import"]}, "by": None}]


@pytest.mark.parametrize("view", [{"zoom": "2"}, {"show": "alpha:csv-import"}, {"selected": 3}])
def test_a_view_no_address_can_hold_is_refused_and_moves_nothing(drawings: Drawings, view: dict) -> None:
    code, said = drawings.of.look({"view": {"ask": "quiet", **view}})
    assert (code, next(iter(view)) in said["error"]) == (400, True)
    assert (drawings.of.view, drawings.heard.empty()) == ({}, True)
