"""Reads on a busy host answer at once from the last read, carry when it was read, and never lose a write the tab just made."""

import queue
import threading

import pytest

from fakes import InProcess, page
from hub_checks import ORCHESTRATOR, STRANGER, WORKER


def runs_within(fn, within: float = 0.5):
    """Run `fn` on a thread and return its answer, or fail if it waited past `within` seconds."""
    done: list = []
    err: list = []

    def target() -> None:
        try:
            done.append(fn())
        except BaseException as e:
            err.append(e)

    t = threading.Thread(target=target, daemon=True)
    t.start()
    t.join(within)
    if err:
        raise err[0]
    assert done, f"blocked past {within} s"
    return done[0]


@pytest.fixture
def two(w: InProcess) -> InProcess:
    for session in (ORCHESTRATOR, WORKER):
        w.opened(page(w.home / f"notes/{session[:4]}.html"), session)
        w.registered(session, cwd=w.home)
    w.hub.units.read_hub()
    return w


def test_reads_and_events_join_do_not_wait_on_a_read_under_way(two: InProcess) -> None:
    hub = two.hub
    hold, held = threading.Event(), threading.Event()

    def slow_read() -> None:
        with hub.disk.reading:
            hub.units.reading_now = True
            held.set()
            hold.wait(5)
            hub.units.reading_now = False

    reader = threading.Thread(target=slow_read, daemon=True)
    reader.start()
    assert held.wait(2)
    try:
        code, index = runs_within(hub.hub_answer)
        u_code, unit = runs_within(lambda: hub.unit_answer(ORCHESTRATOR))
        miss_code, _ = runs_within(lambda: hub.unit_answer("no-such-unit"))
        q: queue.Queue = queue.Queue()
        runs_within(lambda: hub.kept.join(q))
        assert code == 200 and {u["unit"] for u in index["units"]} == {ORCHESTRATOR, WORKER}
        assert index["read_at"] == hub.units.last_at and index["stale"] == {"at": hub.units.last_at}
        assert u_code == 200 and unit["unit"] == ORCHESTRATOR and unit["stale"] == {"at": hub.units.last_at}
        assert miss_code == 404
        assert hub.disk.watch.asked.is_set()
    finally:
        hold.set()
        reader.join(2)


def test_a_stale_answer_clears_once_the_read_finishes_even_when_nothing_changed(two: InProcess) -> None:
    hub = two.hub
    q: queue.Queue = queue.Queue()
    hub.kept.seen_by[q] = hub.units.last_digest
    hub.kept.join(q)
    hub.units.reading_now = True
    try:
        _, index = hub.hub_answer()
        assert "stale" in index
    finally:
        hub.units.reading_now = False
    hub.watch_round(frozenset())
    events = [q.get_nowait() for _ in range(q.qsize())]
    assert any(e.get("type") == "fresh" and e.get("read_at") == hub.units.last_at for e in events)
    _, fresh = hub.hub_answer()
    _, unit = hub.unit_answer(ORCHESTRATOR)
    assert "stale" not in fresh and "stale" not in unit


def test_a_tab_sees_its_own_marks_and_opens_while_a_slow_read_runs(two: InProcess) -> None:
    hub = two.hub
    assert hub.disk.watch.start()
    hub.units.read_hub()
    started_slow, finish_slow = threading.Event(), threading.Event()
    real_read_changed = hub.units.read_changed

    def delayed_read_changed(*args, **kwargs):
        out = real_read_changed(*args, **kwargs)
        started_slow.set()
        finish_slow.wait(5)
        return out

    hub.units.read_changed = delayed_read_changed
    hub.disk.watch.whole = True
    slow = threading.Thread(target=hub.units.read_hub, daemon=True)
    slow.start()
    assert started_slow.wait(2)
    try:
        # Writes arrive while a read that started before them is still running
        assert hub.kept.mark("pin", {"unit": WORKER, "place": 1})[0] == 200
        _, idx = runs_within(hub.hub_answer)
        by_key = {u["unit"]: u for u in idx["units"]}
        assert by_key[WORKER]["pinned"]["place"] == 1 and by_key[WORKER]["number"] == 1
        assert runs_within(lambda: hub.unit_answer(WORKER))[1]["pinned"]["place"] == 1

        # Pinning ORCHESTRATOR to place 1 unpins WORKER immediately
        assert hub.kept.mark("pin", {"unit": ORCHESTRATOR, "place": 1})[0] == 200
        _, idx = runs_within(hub.hub_answer)
        by_key = {u["unit"]: u for u in idx["units"]}
        assert by_key[ORCHESTRATOR]["pinned"]["place"] == 1 and by_key[WORKER]["pinned"] is None

        # Dismiss, unlist, relist, recall, visit, close
        assert hub.kept.mark("dismiss", {"unit": WORKER})[0] == 200
        assert runs_within(lambda: hub.unit_answer(WORKER))[1]["dismissed"] is True
        assert hub.kept.mark("unlist", {"unit": WORKER})[0] == 200
        assert runs_within(lambda: hub.unit_answer(WORKER))[1]["unlisted"] is True
        assert hub.kept.mark("relist", {"unit": WORKER})[0] == 200
        assert runs_within(lambda: hub.unit_answer(WORKER))[1]["unlisted"] is False
        assert hub.kept.mark("recall", {"unit": WORKER})[0] == 200
        assert runs_within(lambda: hub.unit_answer(WORKER))[1]["dismissed"] is False

        two.clock.tick(5)
        assert hub.kept.mark("visit", {"unit": WORKER})[0] == 200
        assert runs_within(lambda: hub.unit_answer(WORKER))[1]["visited"] == two.clock.now

        # Open a new page on WORKER and a brand-new unit for STRANGER
        extra = page(two.home / "notes/extra.html")
        code, opened = hub.open_page({"target": str(extra), "session": WORKER}, ("http://127.0.0.1:8377",), False)
        assert code == 200
        _, w_unit = runs_within(lambda: hub.unit_answer(WORKER))
        assert any(m["id"] == opened["id"] and not m["closed"] for m in w_unit["members"])
        assert hub.kept.mark("close", {"unit": WORKER, "id": opened["id"]})[0] == 200
        _, w_unit = runs_within(lambda: hub.unit_answer(WORKER))
        assert any(m["id"] == opened["id"] and m["closed"] for m in w_unit["members"])

        brand_new = page(two.home / "notes/stranger.html")
        code, _ = hub.open_page({"target": str(brand_new), "session": STRANGER}, ("http://127.0.0.1:8377",), False)
        assert code == 200
        _, idx = runs_within(hub.hub_answer)
        assert STRANGER in {u["unit"] for u in idx["units"]}
        assert runs_within(lambda: hub.unit_answer(STRANGER))[0] == 200

        # When the slow read that started before those writes finishes, none of the writes revert
        finish_slow.set()
        slow.join(2)
        _, idx = hub.hub_answer()
        by_key = {u["unit"]: u for u in idx["units"]}
        assert by_key[ORCHESTRATOR]["pinned"]["place"] == 1 and by_key[WORKER]["pinned"] is None
        assert STRANGER in by_key
        assert any(m["id"] == opened["id"] and m["closed"] for m in hub.unit_answer(WORKER)[1]["members"])
    finally:
        finish_slow.set()
        slow.join(2)
        hub.units.read_changed = real_read_changed
        hub.disk.watch.off("the test is done")


def test_a_launched_or_closed_session_is_visible_in_the_next_answer_at_once(two: InProcess) -> None:
    hub = two.hub
    hold, held = threading.Event(), threading.Event()

    def blocker() -> None:
        with hub.disk.reading:
            held.set()
            hold.wait(5)

    t = threading.Thread(target=blocker, daemon=True)
    t.start()
    assert held.wait(2)
    try:
        two.registered(STRANGER, cwd=two.home)
        hub.units.note_launched(STRANGER, old_session=ORCHESTRATOR)
        _, idx = runs_within(hub.hub_answer)
        by_key = {u["unit"]: u for u in idx["units"]}
        assert STRANGER in by_key and by_key[STRANGER]["state"] == "idle"
        assert runs_within(lambda: hub.unit_answer(STRANGER))[0] == 200

        two.ended(WORKER)
        hub.units.note_closed(WORKER)
        _, w_unit = runs_within(lambda: hub.unit_answer(WORKER))
        assert w_unit["state"] == "ended" and w_unit["pane"] is None
    finally:
        hold.set()
        t.join(2)


def test_watch_step_reads_when_asked_even_with_no_event_listeners(two: InProcess) -> None:
    hub = two.hub
    hub.disk.PACE, hub.disk.SETTLE = 0.01, 0.005
    assert hub.disk.watch.start()
    try:
        hub.units.read_hub()
        assert not hub.kept.listeners
        two.registered(STRANGER, cwd=two.home)
        _, idx = hub.hub_answer()
        assert "stale" in idx and hub.disk.watch.asked.is_set()
        hub.watch_step(longest=0.05)
        _, idx = hub.hub_answer()
        assert STRANGER in {u["unit"] for u in idx["units"]}
    finally:
        hub.disk.watch.off("the test is done")
