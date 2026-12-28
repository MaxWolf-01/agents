"""Reads on a busy host answer at once from the last read, carry when that read began, keep the watch's pace, and never answer 404 while a read runs."""

import queue
import threading
import time

import pytest

import fakes
from fakes import InProcess, page
from hub_checks import ORCHESTRATOR, STRANGER, WORKER, transcript_of, written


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
    written(transcript_of(two, STRANGER), fakes.transcript(STRANGER, two.home))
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
        ended_code, ended = runs_within(lambda: hub.unit_answer(STRANGER))
        miss_code, miss = runs_within(lambda: hub.unit_answer("no-such-unit"))
        q: queue.Queue = queue.Queue()
        runs_within(lambda: hub.kept.join(q))
        assert code == 200 and {u["unit"] for u in index["units"]} == {ORCHESTRATOR, WORKER}
        assert index["read_at"] == hub.units.last_at and index["stale"] == {"at": hub.units.last_at}
        assert u_code == 200 and unit["unit"] == ORCHESTRATOR and unit["stale"] == {"at": hub.units.last_at}
        assert ended_code == 503 and ended.get("reading") is True
        assert miss_code == 503 and miss.get("reading") is True
        assert hub.disk.watch.asked.is_set()
    finally:
        hold.set()
        reader.join(2)
    # Once no read runs, an ended session from search is found (200) and a missing key is 404.
    found_code, found = hub.unit_answer(STRANGER)
    gone_code, _ = hub.unit_answer("no-such-unit")
    assert found_code == 200 and found["unit"] == STRANGER
    assert gone_code == 404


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


def test_a_write_leaves_the_snapshot_unpatched_returns_hub_time_and_makes_its_unit_due(two: InProcess) -> None:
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
    two.clock.tick(10)
    began_at = two.clock.now
    slow = threading.Thread(target=hub.units.read_hub, daemon=True)
    slow.start()
    assert started_slow.wait(2)
    try:
        two.clock.tick(5)
        write_at = two.clock.now
        code, pinned = hub.kept.mark("pin", {"unit": WORKER, "place": 1})
        assert code == 200 and pinned["at"] == write_at

        brand_new = page(two.home / "notes/stranger.html")
        code, opened = hub.serving.open_page({"target": str(brand_new), "session": STRANGER}, ("http://127.0.0.1:8377",), False)
        assert code == 200 and opened["at"] == write_at

        # The snapshot stays what the last read produced; no row is patched outside a read.
        _, idx = runs_within(hub.hub_answer)
        by_key = {u["unit"]: u for u in idx["units"]}
        assert idx["read_at"] < write_at and "stale" in idx
        assert by_key[WORKER]["pinned"] is None and STRANGER not in by_key

        # When the read that began before those writes finishes, its read_at is still earlier than write_at,
        # and the written units stay due for the next read.
        finish_slow.set()
        slow.join(2)
        _, after_slow = hub.hub_answer()
        assert after_slow["read_at"] == began_at and after_slow["read_at"] < write_at and "stale" in after_slow
        assert hub.disk.watch.has_pending()

        # The next read begins after write_at and brings both writes into the snapshot.
        hub.units.read_changed = real_read_changed
        two.clock.tick(5)
        hub.units.read_hub()
        _, fresh = hub.hub_answer()
        by_key = {u["unit"]: u for u in fresh["units"]}
        assert fresh["read_at"] >= write_at and "stale" not in fresh
        assert by_key[WORKER]["pinned"]["place"] == 1 and STRANGER in by_key
    finally:
        finish_slow.set()
        slow.join(2)
        hub.units.read_changed = real_read_changed
        hub.disk.watch.off("the test is done")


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
        for _ in range(3):
            hub.watch_step(longest=0.05)
        _, idx = hub.hub_answer()
        assert STRANGER in {u["unit"] for u in idx["units"]}
    finally:
        hub.disk.watch.off("the test is done")


def test_watch_step_keeps_pace_when_asked_while_the_disk_changes(two: InProcess) -> None:
    hub = two.hub
    hub.disk.PACE, hub.disk.SETTLE = 0.05, 0.01
    assert hub.disk.watch.start()
    q: queue.Queue = queue.Queue()
    hub.kept.seen_by[q] = hub.units.view_digest()
    hub.kept.join(q)
    rounds = 0
    real_round = hub.watch_round

    def counted(*args, **kwargs):
        nonlocal rounds
        rounds += 1
        return real_round(*args, **kwargs)

    hub.watch_round = counted
    stop = threading.Event()
    note = two.home / f"notes/{ORCHESTRATOR[:4]}.html"

    def churn() -> None:
        n = 0
        while not stop.is_set():
            n += 1
            note.write_text(f"<!doctype html><p>{n}</p>")
            hub.disk.watch.ask()
            time.sleep(0.002)

    t = threading.Thread(target=churn, daemon=True)
    try:
        t.start()
        start = time.monotonic()
        while time.monotonic() - start < 8 * hub.disk.PACE:
            hub.watch_step(longest=hub.disk.PACE)
        elapsed = time.monotonic() - start
    finally:
        stop.set()
        t.join(2)
        hub.disk.watch.off("the test is done")
    assert 2 <= rounds <= elapsed / hub.disk.PACE + 2, f"ran {rounds} rounds in {elapsed:.3f} s (PACE={hub.disk.PACE})"
