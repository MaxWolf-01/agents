"""The life items while lifelog cannot read one of its sources, and once it can again. What becomes of a row that was read is queue.test's."""

import json
import subprocess
from types import SimpleNamespace

import pytest

from fakes import InProcess
from hub.server import ROUTES
from hub.user_queue.ranking import LIFE_EVERY

DAY = 86400.0
RENT, TAX, THESIS = "followup:Pay the rent", "followup:File the tax", "calendar:moodle:Thesis due"


class Lifelog:
    """lifelog, each view's rows the test's: those its query lists, and whether it holds others, past or done. A view that is None is refused, and one that is "slow" runs out of time."""

    def __init__(self, w: InProcess):
        self.w, self.told = w, []
        due = w.clock.now + 3 * DAY
        self.calendar = [{"calendar": "moodle", "title": "Thesis due", "start": due}]
        self.followups = [{"title": "Pay the rent", "due": due}, {"title": "File the tax", "due": due}]
        self.others = True
        w.hub.queue.lifelog = ("lifelog",)
        w.hub.kept.broadcast = self.told.append

    def run(self, args: list[str], timeout: float, **_) -> subprocess.CompletedProcess:
        view = next(v for v in ("calendar", "followups") if f"FROM {v} " in args[-1])
        rows = getattr(self, view)
        if rows is None:
            return subprocess.CompletedProcess(args, 1, "", f"no {view}")
        if rows == "slow":
            raise subprocess.TimeoutExpired(args, timeout)
        if "WHERE" not in args[-1]:
            rows = rows or [{"held": 1}] * self.others
        return subprocess.CompletedProcess(args, 0, json.dumps(rows), "")

    def asked(self, hub=None) -> dict:
        """The life items after lifelog was asked once more, a while after the last time."""
        queue = (hub or self.w.hub).queue
        self.w.clock.tick(LIFE_EVERY + 1)
        queue.life_asking.acquire()
        queue.refresh_life(self.run)
        return queue.life


def ids(life: dict) -> list[str]:
    return [i["id"].removesuffix(f":{i['due']:.0f}") for i in life["items"]]


def failed(life: dict) -> list[tuple]:
    return [(f["source"], f["read"]) for f in life["failed"]]


@pytest.fixture
def lifelog(w: InProcess) -> Lifelog:
    return Lifelog(w)


def test_a_source_that_fails_keeps_its_items_and_says_since_when_until_it_is_read_again(lifelog: Lifelog) -> None:
    read_at = lifelog.asked()["at"]
    lifelog.followups, lifelog.calendar = None, []
    for _ in range(2):
        life = lifelog.asked()
        assert (ids(life), failed(life)) == ([RENT, TAX], [("followup", read_at)]), "what is gone from the source that was read is gone"
    assert lifelog.told == [{"type": "life"}] * 2, "the second failure in a row changes nothing"
    lifelog.followups = [{"title": "File the tax", "due": None}]
    life = lifelog.asked()
    assert ([i["id"] for i in life["items"]], life["failed"]) == ([TAX], [])


def test_a_hub_started_anew_knows_when_a_source_that_fails_was_last_read_though_nothing_had_changed(lifelog: Lifelog, w: InProcess) -> None:
    w.rail()
    asked, w.hub.queue.life_asked = [], lambda: asked.append(w.hub.units.keep_read(asked[-1] if asked else None))
    lifelog.asked()
    read_at = lifelog.asked()["at"]
    lifelog.followups = "slow"
    hub = w.loaded(w.hub.kept.state)
    hub.queue.lifelog = ("lifelog",)
    hub.units.take_up()
    assert failed(lifelog.asked(hub)) == [("followup", read_at)]


def test_a_source_failing_since_a_hub_that_dropped_its_items_says_no_time_and_is_read_again(lifelog: Lifelog, w: InProcess) -> None:
    w.hub.queue.life.update(items=[], failed=[{"source": "followup", "why": "timed out"}], at=w.clock.now)
    followups, lifelog.followups = lifelog.followups, None
    assert failed(lifelog.asked()) == [("followup", None)]
    lifelog.followups = followups
    assert ids(lifelog.asked()) == [THESIS, RENT, TAX]


def test_a_source_never_read_lists_nothing_and_says_so(lifelog: Lifelog) -> None:
    lifelog.followups = None
    for _ in range(2):
        life = lifelog.asked()
        assert (ids(life), failed(life)) == ([THESIS], [("followup", None)])


def test_a_source_read_empty_is_told_from_one_whose_data_is_lost(lifelog: Lifelog) -> None:
    read_at = lifelog.asked()["at"]
    lifelog.followups, lifelog.others = [], False
    life = lifelog.asked()
    assert (ids(life), failed(life)) == ([THESIS, RENT, TAX], [("followup", read_at)])
    assert "view is empty" in life["failed"][0]["why"]
    lifelog.others = True
    life = lifelog.asked()
    assert (ids(life), life["failed"]) == ([THESIS], []), "with done ones in it, none is pending"


def test_the_last_item_of_a_source_goes_though_its_view_is_empty_then(lifelog: Lifelog) -> None:
    lifelog.followups.pop()
    lifelog.asked()
    lifelog.followups, lifelog.others = [], False
    life = lifelog.asked()
    assert (ids(life), life["failed"]) == ([THESIS], [])


def test_the_index_has_no_life_items_rather_than_none_waiting_until_lifelog_was_asked(lifelog: Lifelog, w: InProcess) -> None:
    index = next(r for r in ROUTES if r.address == "/api/hub")
    with w.hub.queue.life_asking:  # so that the read sets no asking going
        assert index.answer(SimpleNamespace(hub=w.hub))[1]["life"] is None
    life = lifelog.asked()
    assert index.answer(SimpleNamespace(hub=w.hub))[1]["life"] == life


def test_the_tabs_are_told_of_lifelogs_first_answer_though_it_lists_nothing(lifelog: Lifelog) -> None:
    lifelog.calendar, lifelog.followups = [], []
    lifelog.asked()
    assert lifelog.told == [{"type": "life"}], "work that was set aside is listed from then on"
    lifelog.asked()
    assert len(lifelog.told) == 1
