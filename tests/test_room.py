"""`room`: when something heavy may start on a machine, what a reader is told meanwhile, and what the kernel does to a run that never
asked. What a worker relies on: its suite starts once there is room, in its turn, ends with the worker, and a command that took
too much says how to ask.

The rule is held by calls on a machine as data; the oracle is the ticket's page. The checks at the end drive the user's systemd,
on a list of their own.
"""

import contextlib
import fcntl
import json
import os
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from random import Random

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from check import BIN, bin_module
from versions import of_version, the_one_before

room = bin_module("room")
Machine, Heavy, Order = room.Machine, room.Heavy, room.Order
NOW = 1_800_000_000.0
# xmg19: its users may hold 22G together, of which an eighth, 2.75G, stays free.
XMG19 = Machine(most=22, free=20, running=3, threads=12)


def heavy(id: str, *, needs: float = 4, asked: float = NOW - 60, started: float | None = None, holds: float = 0, of: str = "", processes: int = 12) -> Heavy:
    return Heavy(id, "agent", "make test", "lamp", of or f"dispatch-lamp-{id}", needs, 2 * needs, processes, asked, started, "", holds)


def on(machine: Machine = XMG19, *runs: Heavy, first: tuple[str, ...] = (), held: dict[str, str] | None = None, **given: object) -> Machine:
    return replace(machine, heavy=runs, orders={"agent": Order(first, held or {})}, **given)


# --- whether there is room


@pytest.mark.parametrize(("why", "here", "needs", "processes"), [
    pytest.param(None, on(free=6.75), 4, 12, id="what it needs is free, and an eighth beside it"),
    pytest.param("3.9G is free for it, and it needs 4G", on(free=6.65), 4, 12, id="the eighth would be touched"),
    pytest.param(None, on(running=200), 4, 12, id="alone, a heavy run starts at any load"),
    pytest.param(None, on(XMG19, heavy("a", started=NOW - 600, holds=4), running=12), 4, 12, id="a second one at two processes a thread"),
    pytest.param("13 processes want the 12 threads already", on(XMG19, heavy("a", started=NOW - 600, holds=4), running=13), 4, 12, id="a second one past that"),
    pytest.param(None, on(XMG19, heavy("a", started=NOW - 600, holds=4), running=200), 0.6, 0, id="a light thing at any load"),
    pytest.param("work here waits for memory 26 % of the time", on(waits_for_memory=26), 0.6, 0, id="memory is waited for"),
    pytest.param("3.2G is free for it, and it needs 4G", on(XMG19, heavy("a", started=NOW - 30, holds=1), free=9), 4, 12, id="one just started counts with what it asked for"),
    pytest.param(None, on(XMG19, heavy("a", started=NOW - 130, holds=1), free=9), 4, 12, id="from two minutes on, with what it holds"),
    pytest.param("3.4G is free for it, and it needs 4G", on(free=7.35, workers=(NOW - 10, NOW - 20)), 4, 12, id="so does a worker that just started"),
])
def test_there_is_room_where_memory_is_free_and_a_heavy_run_beside_another_leaves_threads(why: str | None, here: Machine, needs: float, processes: int) -> None:
    assert room.no_room(here, NOW, needs, processes) == why


@pytest.mark.parametrize(("spare", "here"), [
    pytest.param(17.25, on(), id="what is free, less the eighth"),
    pytest.param(17.25, on(XMG19, heavy("a", needs=30)), id="one that waits for more than there is lets it past"),
    pytest.param(0, on(XMG19, heavy("a", needs=30), first=("dispatch-lamp-a",)), id="one that is first does not"),
    pytest.param(0, on(XMG19, heavy("a", started=NOW - 600, holds=4), running=13), id="the threads are taken"),
    pytest.param(0, on(waits_for_memory=26), id="memory is waited for"),
    pytest.param(8, on(by_word=True, share=room.Share("agentwork.slice", 8)), id="by word, no more than its slice may hold"),
    pytest.param(0, on(XMG19, heavy("a", started=NOW - 600, holds=4), by_word=True), id="by word, beside another"),
])
def test_a_machine_says_what_a_heavy_run_asked_for_now_would_start_with(spare: float, here: Machine) -> None:
    assert room.spare(here, NOW) == spare


def test_a_machine_gives_one_run_no_more_than_its_slice_holds_nor_the_eighth_that_stays_free() -> None:
    assert room.most_for_one(on()) == 19.25
    assert room.most_for_one(on(by_word=True, share=room.Share("agentwork.slice", 8))) == 8


# --- whose turn it is


STUCK = "; it finds no room while sessions and workers stay, so others go past it"


def clock(at: float) -> str:
    return time.strftime("%H:%M", time.localtime(at))


def test_heavy_runs_start_in_the_order_they_asked() -> None:
    here = on(XMG19, heavy("late", asked=NOW - 10), heavy("early", asked=NOW - 90))
    assert room.turns(here, NOW) == ("early", {"late": "after make test of lamp-early"})


def test_one_that_finds_no_room_lets_a_smaller_one_past() -> None:
    here = on(XMG19, heavy("large", needs=8, asked=NOW - 90), heavy("small", needs=2), free=7)
    assert room.turns(here, NOW) == ("small", {"large": f"4.2G is free for it, and it needs 8G{STUCK}"})


def test_one_put_first_goes_before_an_earlier_one_and_lets_nobody_past() -> None:
    runs = heavy("early", needs=2, asked=NOW - 90), heavy("release", needs=8)
    order = {"first": ("dispatch-lamp-release",)}
    assert room.turns(on(XMG19, *runs, **order), NOW)[0] == "release"
    assert room.turns(on(XMG19, *runs, **order, free=7), NOW) == (None, {
        "release": "4.2G is free for it, and it needs 8G; it finds no room while sessions and workers stay; "
                   "what comes free is kept for it", "early": "make test of lamp-release goes first"})


def test_a_held_one_waits_and_lets_the_others_past() -> None:
    here = on(XMG19, heavy("hub", asked=NOW - 90), heavy("other"), held={"dispatch-lamp-hub": "the training is over"})
    assert room.turns(here, NOW) == ("other", {"hub": "held until the training is over"})


def test_an_order_holds_the_runs_of_the_user_who_gave_it_alone() -> None:
    here = replace(on(XMG19, heavy("hub")), orders={"agent-hl": Order((), {"dispatch-lamp-hub": "for ever"})})
    assert room.turns(here, NOW)[0] == "hub"


LONG_AGO = NOW - 11 * 60


@pytest.mark.parametrize(("starts", "here"), [
    pytest.param("small", on(XMG19, heavy("large", needs=12, asked=NOW - 9 * 60), heavy("small", needs=2), heavy("a", started=NOW - 300, holds=8), free=11), id="before it has waited ten minutes"),
    pytest.param(None, on(XMG19, heavy("large", needs=12, asked=LONG_AGO), heavy("small", needs=2), heavy("a", started=NOW - 300, holds=8), free=11), id="from then on"),
    pytest.param("early", on(XMG19, heavy("early", needs=2, asked=LONG_AGO - 1), heavy("large", needs=12, asked=LONG_AGO), heavy("a", started=NOW - 300, holds=8), free=11), id="one before it goes on"),
    pytest.param("small", on(XMG19, heavy("large", needs=16, asked=LONG_AGO), heavy("small", needs=2), heavy("a", started=NOW - 300, holds=5), free=11), id="sessions and workers hold too much"),
    pytest.param(None, on(XMG19, heavy("huge", needs=19, asked=LONG_AGO - 1), heavy("large", needs=12, asked=LONG_AGO), heavy("small", needs=2), heavy("a", started=NOW - 300, holds=5), free=14),
                 id="for the next one, where they hold too much for the first"),
    pytest.param("small", on(XMG19, heavy("large", needs=12, asked=LONG_AGO), heavy("small", needs=2), heavy("a", started=NOW - 700, holds=8), free=11), id="what is in its way has run for longer than ten minutes"),
    pytest.param(None, on(XMG19, heavy("large", needs=12, asked=NOW - 1500), heavy("small", needs=2), heavy("a", started=NOW - 700, holds=8), free=11), id="but not half as long as it has waited"),
    pytest.param("small", on(XMG19, heavy("large", needs=4, asked=LONG_AGO, processes=24), heavy("small", needs=2, processes=2), heavy("a", started=NOW - 700, holds=4), running=12), id="the threads are taken for longer than ten minutes"),
    pytest.param(None, on(XMG19, heavy("large", needs=4, asked=LONG_AGO, processes=24), heavy("small", needs=2, processes=2), heavy("a", started=NOW - 300, holds=4), running=12), id="or come free"),
    pytest.param(None, on(XMG19, heavy("large", needs=4, asked=LONG_AGO), heavy("small", needs=2, processes=0), heavy("a", started=NOW - 300, holds=4), heavy("long", started=NOW - 7200, processes=1), running=58),
                 id="or are taken by more processes than the runs said they have"),
])
def test_what_comes_free_is_kept_for_a_run_that_was_passed_by_for_ten_minutes(starts: str | None, here: Machine) -> None:
    assert room.turns(here, NOW)[0] == starts


def test_each_that_waits_says_what_it_waits_behind_and_since_when_memory_is_kept_for_it() -> None:
    here = on(XMG19, heavy("large", needs=12, asked=LONG_AGO), heavy("small", needs=2), heavy("a", started=NOW - 300, holds=4), heavy("b", started=NOW - 200, holds=4),
              free=11, kept_since={"large": NOW - 60})
    since = clock(NOW - 60)
    assert room.turns(here, NOW)[1] == {
        "large": f"8.2G is free for it, and it needs 12G; it waits behind make test of lamp-a and make test of lamp-b; what comes free is kept for it since {since}",
        "small": f"what comes free is kept for make test of lamp-large since {since}"}
    here = on(XMG19, heavy("large", needs=12, asked=LONG_AGO), heavy("long", started=NOW - 7200, holds=8), free=11)
    assert room.turns(here, NOW)[1]["large"].endswith("; it finds no room while make test of lamp-long and sessions and workers stay, so others go past it")


def test_while_work_waits_for_memory_nobody_is_told_that_others_go_past() -> None:
    here = on(XMG19, heavy("a"), heavy("b", asked=NOW - 10), waits_for_memory=26)
    assert room.turns(here, NOW) == (None, dict.fromkeys("ab", "work here waits for memory 26 % of the time"))


def landing(id: str, **given: object) -> Heavy:
    """What mq runs, which belongs to no worker."""
    return replace(heavy(id, **given), of=None, project=id, landing=True)


AN_HOUR_AGO = NOW - 3601


def test_a_held_landing_changes_no_place_and_is_not_said_to_go_first() -> None:
    held = replace(landing("land"), of="dispatch-lamp-land")
    here = on(XMG19, heavy("a"), heavy("long", asked=AN_HOUR_AGO), held, first=("dispatch-lamp-a",), held={"dispatch-lamp-land": "noon"})
    assert room.turns(here, NOW)[0] == "a"
    assert [run["why"] for run in room.as_data(here, NOW)["next"] if run["landing"]] == ["held until noon"]


@pytest.mark.parametrize(("starts", "here"), [
    pytest.param("land", on(XMG19, heavy("a", asked=NOW - 1500), landing("land", asked=NOW - 5), heavy("b")), id="before those that asked earlier"),
    pytest.param("land", on(XMG19, heavy("a"), landing("land", asked=NOW - 5), first=("dispatch-lamp-a",)), id="before one that the order puts first"),
    pytest.param("early", on(XMG19, landing("land", asked=NOW - 5), landing("early", asked=NOW - 9), heavy("a")), id="in the order landings asked"),
    pytest.param(None, on(XMG19, heavy("small", needs=2), landing("land", needs=12, asked=NOW - 5), heavy("a", started=NOW - 7200, holds=8), free=11), id="a smaller one does not go past it, however long what is in its way has run"),
    pytest.param("small", on(XMG19, heavy("small", needs=2), landing("land", needs=16, asked=NOW - 5), heavy("a", started=NOW - 300, holds=5), free=11), id="unless sessions and workers leave it no room"),
    pytest.param("long", on(XMG19, heavy("long", asked=AN_HOUR_AGO), landing("land", asked=NOW - 3000)), id="after one that has waited for an hour"),
    pytest.param("long", on(XMG19, heavy("a"), heavy("long", asked=AN_HOUR_AGO), landing("land"), first=("dispatch-lamp-a",)), id="which goes next even where the order puts another first"),
    pytest.param("a", on(XMG19, heavy("a"), heavy("long", asked=AN_HOUR_AGO), first=("dispatch-lamp-a",)), id="but without a landing the order holds"),
])
def test_a_landing_is_the_next_to_start(starts: str | None, here: Machine) -> None:
    assert room.turns(here, NOW)[0] == starts


@pytest.mark.parametrize("first", [(), ("dispatch-lamp-new",)], ids=["any worker", "one that the order puts first"])
def test_while_a_landing_waits_for_memory_no_worker_starts_and_a_run_asked_for_now_would_wait(monkeypatch: pytest.MonkeyPatch, first: tuple[str, ...]) -> None:
    monkeypatch.setattr(room.getpass, "getuser", lambda: "agent")
    here = on(XMG19, landing("lamp", needs=12), heavy("a", started=NOW - 300, holds=8), free=11, first=first)
    assert room.no_worker(here, NOW, "dispatch-lamp-new") == "make test of lamp goes first, as a landing"
    assert room.spare(here, NOW) == 0


@settings(max_examples=60, deadline=None)
@given(asks=st.lists(st.tuples(st.integers(0, 1800), st.floats(1, 14)), min_size=1, max_size=5), longest=st.integers(1, 90), seed=st.integers(0, 2**32))
def test_workers_get_their_turns_while_landings_come_one_after_another(asks: list[tuple[int, float]], longest: int, seed: int) -> None:
    """Of two queues, each asks for its next landing as soon as the last one has ended."""
    draw, at = Random(seed), NOW
    waiting = {f"w{i}": heavy(f"w{i}", needs=needs, asked=NOW + after) for i, (after, needs) in enumerate(asks)}
    waiting |= {queue: landing(queue, needs=draw.uniform(1, 14), asked=NOW) for queue in ("q1", "q2")}
    under_way: dict[str, tuple[Heavy, float]] = {}
    while any(not run.landing for run in waiting.values()):
        for id in [id for id, (_, ends) in under_way.items() if ends <= at]:
            if under_way.pop(id)[0].landing:
                waiting[id] = landing(id, needs=draw.uniform(1, 14), asked=at)
        runs = [run for run, _ in under_way.values()]
        asked = [run for run in waiting.values() if run.asked <= at]
        starts, _ = room.turns(on(XMG19, *runs, *asked, free=22 - sum(run.holds for run in runs), running=sum(run.processes for run in runs)), at)
        if starts:
            run = waiting.pop(starts)
            under_way[starts] = replace(run, started=at, holds=run.needs), at + 60 * draw.randint(1, longest)
        else:
            at += 60
        for run in waiting.values():
            assert run.landing or at - run.asked <= max(3600, 2 * 60 * longest) + (len(asks) + 1) * (60 * longest + 60), f"{run.id} waits without end"


STEP = 60  # seconds between two looks of the model


@settings(max_examples=60, deadline=None)
@given(big=st.lists(st.tuples(st.integers(0, 3600), st.floats(6, 14)), min_size=1, max_size=4),
       stays=st.floats(0, 5), too_big=st.booleans(), load=st.integers(0, 30), longest=st.sampled_from([300, 900, 2700]), every=st.integers(60, 300), seed=st.integers(0, 2**32))
def test_over_any_order_of_runs_none_waits_without_end_and_nothing_stands_idle_past_the_bound(
        big: list[tuple[int, float]], stays: float, too_big: bool, load: int, longest: int, every: int, seed: int) -> None:
    """A machine of 22G, where sessions hold some of it and want threads, and small runs keep coming, one every <every> seconds, for as long as a big one waits."""
    draw = Random(seed)
    room_for_all = 22 - 22 / 8 - stays
    waiting = {f"big{i}": heavy(f"big{i}", needs=needs, asked=NOW + after) for i, (after, needs) in enumerate(big)}
    ahead, under_way, ends, last_start, at, coming = {}, [], {}, NOW, NOW, NOW
    would_start = set(waiting)
    if too_big:  # it waits until the sessions go
        waiting["too big"] = heavy("too big", needs=room_for_all + 1, asked=NOW)
    while would_start & waiting.keys():
        while coming <= at:
            waiting[f"small{coming}"] = heavy(f"small{coming}", needs=draw.uniform(0.5, 5), asked=coming, processes=draw.choice([1, 4, 12]))
            coming += every
        under_way = [run for run in under_way if ends[run.id] > at]
        asked = [run for run in waiting.values() if run.asked <= at]
        here = on(XMG19, *under_way, *asked, free=22 - stays - sum(run.holds for run in under_way), running=load + sum(run.processes for run in under_way))
        starts, why = room.turns(here, at)
        if starts:
            run = waiting.pop(starts)
            under_way.append(replace(run, started=at, holds=run.needs))
            ends[run.id], last_start = at + draw.uniform(STEP, longest), at
        elif any(room.no_room(here, at, run.needs, run.processes) is None for run in asked):
            waited = next(at - run.asked for run in asked if "is kept for it" in why[run.id])
            assert waited > 600, "one is passed by for ten minutes first"
            assert at - last_start <= max(600, waited / 2), "a run that fits waits, and nothing has started for longer than the bound"
        for place, run in enumerate(sorted(asked, key=lambda run: run.asked)):
            ahead.setdefault(run.id, place)
            if run.id != "too big" and run.id in waiting:
                assert at - run.asked <= max(600, 2 * longest) + (ahead[run.id] + 1) * (longest + STEP), f"{run.id} waits without end"
        at += 0 if starts else STEP


@given(st.lists(st.tuples(st.floats(0.5, 12), st.floats(0, 3600)), max_size=6), st.floats(0, 22), st.integers(0, 60), st.data())
def test_what_starts_leaves_the_eighth_free_and_everything_else_has_a_reason(asks: list, free: float, running: int, data: st.DataObject) -> None:
    runs = [heavy(str(i), needs=needs, asked=NOW - ago) for i, (needs, ago) in enumerate(asks)]
    ids = [f"dispatch-lamp-{i}" for i in range(len(runs))]
    held = dict.fromkeys(data.draw(st.sets(st.sampled_from(ids))) if ids else (), "later")
    here = on(XMG19, *runs, held=held, free=free, running=running)
    starts, why = room.turns(here, NOW)
    assert set(why) | ({starts} - {None}) == {run.id for run in runs} and starts not in why
    if starts:
        assert free - runs[int(starts)].needs >= 22 / 8 and f"dispatch-lamp-{starts}" not in held


# --- whether a worker may start


@pytest.mark.parametrize(("why", "here"), [
    pytest.param(None, on(XMG19, heavy("a")), id="while one heavy run waits"),
    pytest.param("2 heavy runs wait here already", on(XMG19, heavy("a"), heavy("b")), id="behind two it could not be moved any more"),
    pytest.param(None, on(XMG19, heavy("a"), heavy("b"), held={"dispatch-lamp-a": "x"}), id="a held one is no line"),
    pytest.param("make test of lamp-a goes first", on(XMG19, heavy("a"), first=("dispatch-lamp-a",)), id="one that is first waits"),
    pytest.param(None, on(XMG19, heavy("a"), heavy("b"), first=("dispatch-lamp-new",)), id="one that is first waits behind no line"),
    pytest.param("make test of lamp-a goes first", on(XMG19, heavy("a"), first=("dispatch-lamp-new", "dispatch-lamp-a")), id="but behind a run that is first"),
    pytest.param("held until noon", on(held={"dispatch-lamp-new": "noon"}), id="it is held itself"),
    pytest.param(None, replace(on(), orders={"agent-hl": Order((), {"dispatch-lamp-new": "noon"})}), id="another user's order holds it not"),
    pytest.param("it runs on battery", on(battery=True), id="on battery"),
    pytest.param("0.2G is free for it, and it needs 0.6G", on(free=3), id="no memory"),
    pytest.param("what comes free is kept for make test of lamp-a", on(XMG19, heavy("a", needs=12, asked=LONG_AGO), heavy("b", started=NOW - 300, holds=8), free=11), id="memory is kept for a run"),
    pytest.param(None, on(XMG19, heavy("a", needs=12, asked=LONG_AGO), heavy("b", started=NOW - 300, holds=8), free=11, first=("dispatch-lamp-new",)), id="one that is first takes of it"),
    pytest.param(None, on(XMG19, heavy("a", needs=12, asked=LONG_AGO), heavy("b", started=NOW - 300, holds=8), free=11, held={"dispatch-lamp-a": "x"}), id="none is kept for a held one"),
    pytest.param(None, on(XMG19, heavy("a", asked=LONG_AGO), heavy("b", started=NOW - 300, holds=4), running=13), id="a run that lacks threads alone holds up no worker"),
])
def test_a_worker_starts_where_there_is_room_and_no_line(monkeypatch: pytest.MonkeyPatch, why: str | None, here: Machine) -> None:
    monkeypatch.setattr(room.getpass, "getuser", lambda: "agent")
    assert room.no_worker(here, NOW, "dispatch-lamp-new") == why


# --- a machine that takes agents' work by word


@pytest.fixture
def desk(kept: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The list of a machine that takes agents' work only while it is open, on mains."""
    (kept / "by-word").touch()
    monkeypatch.setattr(room, "on_battery", lambda: False)
    return kept


@pytest.fixture
def says(in_process: Callable) -> Callable[[], tuple[bool, float | None]]:
    def says() -> tuple[bool, float | None]:
        said = json.loads(in_process(room.main, "list", "--json").stdout)
        return said["by_word"], said["open_until"]
    return says


@pytest.mark.parametrize(("clock", "then"), [("22:00", datetime(2026, 12, 30, 22)), ("9:30", datetime(2026, 12, 31, 9, 30)), ("20:15", datetime(2026, 12, 31, 20, 15))],
                         ids=["later today", "tomorrow", "the very minute is a day away"])
def test_a_time_is_the_next_one_the_clock_shows(clock: str, then: datetime) -> None:
    assert room.next_time(clock, datetime(2026, 12, 30, 20, 15)) == then


def test_a_machine_is_open_from_the_word_until_its_time(desk: Path, monkeypatch: pytest.MonkeyPatch, in_process: Callable, says: Callable) -> None:
    assert says() == (True, None) and "  closed for work" in in_process(room.main, "list").stdout
    said = in_process(room.main, "open", "--until", "22:00")
    until = says()[1]
    assert said.returncode == 0 and "is open for work until 22:00" in said.stdout and time.strftime("%H:%M", time.localtime(until)) == "22:00"
    assert "  open for work until 22:00" in in_process(room.main, "list").stdout
    now = time.time
    monkeypatch.setattr(room.time, "time", lambda: now() + 86400)
    assert says() == (True, None)


def test_a_word_closes_it_before_then(desk: Path, in_process: Callable, says: Callable) -> None:
    for _ in range(2):
        assert in_process(room.main, "open", "--until", "22:00").returncode == 0 and says()[1]
        assert in_process(room.main, "close").returncode == 0 and says() == (True, None)
        assert in_process(room.main, "close").returncode == 0, "closed already"


def test_on_battery_it_is_closed_and_does_not_open(desk: Path, monkeypatch: pytest.MonkeyPatch, in_process: Callable, says: Callable) -> None:
    in_process(room.main, "open", "--until", "22:00")
    monkeypatch.setattr(room, "on_battery", lambda: True)
    assert says() == (True, None)
    refused = in_process(room.main, "open", "--until", "22:00")
    assert refused.returncode == 3 and "it runs on battery" in refused.stderr


def test_a_time_that_is_none_opens_nothing_and_says_what_one_is(desk: Path, in_process: Callable, says: Callable) -> None:
    refused = in_process(room.main, "open", "--until", "22")
    assert refused.returncode == 2 and "takes a time as HH:MM, not 22" in refused.stderr and says() == (True, None)


def test_a_machine_that_takes_work_at_any_time_is_not_opened(kept: Path, in_process: Callable, says: Callable) -> None:
    assert in_process(room.main, "open", "--until", "22:00").returncode == 2 and says() == (False, None)
    assert in_process(room.main, "close").returncode == 2, "it would go on taking work"


@pytest.fixture
def others(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """What the other machines say, by name: `up` or `unreachable`. The desk itself always answers."""
    states = {"pc": "up", "xmg19": "unreachable"}
    said = lambda: json.dumps([{"host": name, "state": state} for name, state in [("desk", "up"), *states.items()]])  # noqa: E731
    monkeypatch.setattr(room.subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, 0, said() if command[1:] == ["--json"] else "", ""))
    monkeypatch.setattr(room.os, "uname", lambda: os.uname_result(("Linux", "desk", "", "", "")))
    return states


def test_whether_an_agents_heavy_command_may_run_here_and_why(desk: Path, others: dict[str, str], monkeypatch: pytest.MonkeyPatch, in_process: Callable) -> None:
    def asked() -> tuple[int, dict, str]:
        done = in_process(room.main, "may", "--json", "--as", "make test")
        return done.returncode, json.loads(done.stdout), done.stderr
    code, said, refusal = asked()
    assert (code, said) == (3, {"may": False, "why": "closed", "open_until": None, "others": ["pc"], "behind": None})
    assert refusal.startswith("Refused on desk: `make test` is a test suite") and "closed for agents' work while pc answers" in refusal
    plain = in_process(room.main, "may")
    assert (plain.returncode, plain.stdout) == (3, "") and plain.stderr.startswith("Refused on desk: this is a test suite")
    others["pc"] = "locked"
    assert asked()[0] == 3, "a machine whose home is locked answers"
    others["pc"] = "unreachable"
    assert asked() == (0, {"may": True, "why": "alone", "open_until": None, "others": [], "behind": None}, "")
    others["pc"] = "up"
    in_process(room.main, "open", "--until", "22:00")
    code, said, refusal = asked()
    assert (code, said["why"], refusal) == (0, "open", "") and time.strftime("%H:%M", time.localtime(said["open_until"])) == "22:00"
    (desk / "by-word").unlink()
    monkeypatch.setattr(room, "readings", lambda: pytest.fail("asked the others"))
    assert asked()[:2] == (0, {"may": True, "why": "always", "open_until": None, "others": [], "behind": None})


@pytest.mark.parametrize(("behind", "here"), [
    pytest.param(None, on(), id="nothing waits"),
    pytest.param("make test of lamp-a", on(XMG19, heavy("b", needs=2, asked=NOW - 30), heavy("a", needs=8), free=7), id="one that lacks memory, though another finds room"),
    pytest.param("make test of lamp-a", on(XMG19, heavy("a"), waits_for_memory=26), id="all work here waits for memory"),
    pytest.param(None, on(XMG19, heavy("b", started=NOW - 600, holds=4), heavy("a"), running=13), id="one that lacks threads alone"),
    pytest.param(None, on(XMG19, heavy("a", needs=8), free=7, held={"dispatch-lamp-a": "noon"}), id="one that is held"),
    pytest.param(None, on(XMG19, heavy("a", needs=8, asked=NOW - 3601), free=7), id="one that an hour without background work did not help"),
])
def test_background_work_gives_way_to_a_heavy_run_that_waits_for_memory(behind: str | None, here: Machine, kept: Path, monkeypatch: pytest.MonkeyPatch, in_process: Callable) -> None:
    monkeypatch.setattr(room, "machine", lambda: here)
    monkeypatch.setattr(room.time, "time", lambda: NOW)
    done = in_process(room.main, "may", "--background", "--json")
    assert (done.returncode, json.loads(done.stdout)["behind"]) == (3 if behind else 0, behind)
    assert not behind or f"gives way to {behind}, which waits here for memory" in done.stderr
    assert in_process(room.main, "may").returncode == 0, "a check is no background work"
    (kept / "lock").unlink()
    assert in_process(room.main, "may", "--background").returncode == 0, "nothing waits on a machine that keeps no list"


def test_where_nobody_can_say_who_answers_it_is_no_yes(desk: Path, monkeypatch: pytest.MonkeyPatch, in_process: Callable) -> None:
    monkeypatch.setattr(room.subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, 2, "", "hosts: no machines list"))
    done = in_process(room.main, "may", "--json")
    assert (done.returncode, done.stdout) == (2, "") and "no machines list" in done.stderr


def test_a_machine_that_takes_work_by_word_takes_one_heavy_run_at_a_time() -> None:
    here = replace(on(XMG19, heavy("a", started=NOW - 600, holds=4), heavy("b")), by_word=True)
    assert room.turns(here, NOW) == (None, {"b": "make test of lamp-a is under way, and this machine takes one heavy run at a time"})
    assert room.turns(replace(here, by_word=False), NOW)[0] == "b"


def test_its_heavy_runs_go_into_the_slice_it_names_and_ask_for_no_more_than_that_has(kept: Path, capsys: pytest.CaptureFixture) -> None:
    slice = lambda: next(word for word in room.in_scope(heavy("a"), Path("/none"), ["true"]) if word.startswith("--slice="))  # noqa: E731
    assert slice() == "--slice=room.slice"
    (kept / "by-word").write_text("agentwork.slice\n")
    assert slice() == "--slice=agentwork.slice"
    here = replace(XMG19, by_word=True, share=room.Share("agentwork.slice", 8))
    asked = lambda needs: room.asked_for(room.Run(needs), ["make", "test"], here, "lamp")  # noqa: E731
    assert (asked("3G").limit, asked("6G").limit) == (6, 8)
    room.remember("lamp: make test", 12)
    assert asked("3G").needs == 8, "though it once held more"
    with pytest.raises(SystemExit):
        asked("9G")
    assert "never has more than 8.0G for one run" in capsys.readouterr().err
    assert room.turns(on(here, heavy("a", needs=8)), NOW)[0] == "a", "one that takes the whole of it starts"


@pytest.mark.parametrize(("shown", "share"), [("8589934592\n", room.Share("work.slice", 8)), ("infinity\n", None), ("", None)],
                         ids=["8G", "it has no limit", "no systemd of the user's"])
def test_the_most_a_run_may_have_is_the_limit_of_the_slice(desk: Path, monkeypatch: pytest.MonkeyPatch, shown: str, share: room.Share | None) -> None:
    (desk / "by-word").write_text("work.slice")
    monkeypatch.setattr(room.subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, 0, shown))
    assert room.share() == share


def test_a_worker_is_let_in_only_where_the_machine_takes_agents_work(desk: Path, others: dict[str, str], in_process: Callable) -> None:
    refused = in_process(room.main, "admit", "dispatch-lamp-a")
    assert refused.returncode == 3 and refused.stderr.endswith("closed for agents' work while pc answers\n") and not room.machine().workers
    in_process(room.main, "open", "--until", "22:00")
    assert in_process(room.main, "admit", "dispatch-lamp-a").returncode == 0


def test_a_run_that_waited_is_refused_where_the_machine_closed_meanwhile(desk: Path, others: dict[str, str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, in_process: Callable) -> None:
    in_process(room.main, "open", "--until", "22:00")
    free = iter([3, 20, 3, 20])
    monkeypatch.setattr(room, "memory", lambda: (22, next(free)))
    monkeypatch.setattr(room.time, "sleep", lambda seconds: (desk / "open").unlink(missing_ok=True))
    mine = room.asked_for(room.Run(), ["make", "test"], XMG19, "lamp")
    with room.entered(mine) as entry, pytest.raises(SystemExit) as refused:
        room.wait_for_room(mine, entry, [], only_where_it_may=True)
    assert refused.value.code == 3 and "Refused on desk: `make test`" in capsys.readouterr().err
    with room.entered(mine) as entry:
        room.wait_for_room(mine, entry, [])
    assert "make test starts, after" in capsys.readouterr().err, "one a person asked for goes on"


def test_the_list_is_the_machines_else_the_users_own(tmp_path: Path) -> None:
    shared, env = tmp_path / "run", {"XDG_RUNTIME_DIR": str(tmp_path / "user")}
    assert room.list_of(env, shared) == shared
    (tmp_path / "user/room").mkdir(parents=True)
    (tmp_path / "user/room/lock").touch()
    assert room.list_of(env, shared) == tmp_path / "user/room" and room.list_of({**env, "ROOM_DIR": "/x"}, shared) == Path("/x")
    shared.mkdir()
    (shared / "lock").touch()
    assert room.list_of(env, shared) == shared


# --- what a run needs


@pytest.mark.parametrize(("needs", "last"), [
    pytest.param(4, [], id="the number beside its command, before any run"),
    pytest.param(3.5, [1.2, 3.1, 2.0], id="then the most its last runs held and a tenth, in half GiB"),
    pytest.param(19.25, [40], id="never more than the machine can give"),
])
def test_what_a_run_needs_is_corrected_by_what_its_last_runs_held(needs: float, last: list[float]) -> None:
    assert room.needs_now(4, last, 19.25) == needs


@pytest.fixture
def kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A machine's list in <tmp_path>/room, the runs measured there beside it, and the machine it stands on read as XMG19."""
    monkeypatch.setattr(room, "DIR", tmp_path / "room")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "room").mkdir()
    (tmp_path / "room/lock").touch()
    monkeypatch.setattr(room, "memory", lambda: (22, 20))
    monkeypatch.setattr(room, "wanting", lambda: 3)
    monkeypatch.setattr(room, "pressure", lambda of: 0)
    monkeypatch.setattr(room.time, "sleep", lambda seconds: pytest.fail("waited"))
    return tmp_path / "room"


def test_only_the_last_five_runs_of_the_same_command_count(kept: Path) -> None:
    for held in (9, 1, 1, 2, 1, 1):
        room.remember("lamp: make test", held)
    room.remember("barn: make test", 7)
    asked = lambda project: room.asked_for(room.Run(), ["make", "test"], XMG19, project)  # noqa: E731
    assert [(run.needs, run.limit) for run in (asked("lamp"), asked("barn"), asked("new"))] == [(2.5, 8), (8, 16), (4, 8)]


SUITE = {"": [7.6, 3], "view": [6], "tabs": [1], "board keys": [2], "keys tabs view": [3.5], "keys tabs many": [14.2]}


@pytest.mark.parametrize(("files", "ran", "needs"), [
    pytest.param("keys board", {"board keys": [4], "board keys tabs": [2]}, 4.5, id="what just these held, in whichever order they are named"),
    pytest.param("tabs", {"many tabs": [14.2]}, 9, id="unmeasured, right after a large run with them in it: no more than the number beside the command"),
    pytest.param("tabs board keys", SUITE, 4, id="unmeasured: what runs that have them all between them need together"),
    pytest.param("keys view", {"keys": [3], "view": [3], "keys tabs view": [4]}, 4.5, id="unmeasured: no more than one run with all of them in it"),
    pytest.param("tabs new", SUITE, 8.5, id="one file never ran: what the whole suite needs"),
    pytest.param("tabs new", {"tabs": [1]}, 9, id="one file never ran, nor did the whole suite: the number beside the command"),
    pytest.param("keys tabs many view", SUITE, 16, id="unmeasured: no less than some of them needed"),
    pytest.param("", {"tabs": [1]}, 9, id="the whole suite is known by no part of it"),
])
def test_a_run_of_some_files_asks_for_what_those_files_need(kept: Path, files: str, ran: dict[str, list[float]], needs: float) -> None:
    for of, last in ran.items():
        for held in last:
            room.remember(room.key_of("lamp: make test", frozenset(of.split())), held)
    room.remember(room.key_of("barn: make test", frozenset(files.split())), 1)
    assert room.asked_for(room.Run("9G", "make test", of=files), ["sh"], XMG19, "lamp").needs == needs


@pytest.mark.parametrize(("ran", "needs"), [({}, 7), ({"a": 2}, 2.5)], ids=["not measured", "measured"])
def test_a_run_of_some_files_is_not_refused_for_what_the_whole_command_needs(kept: Path, capsys: pytest.CaptureFixture, ran: dict[str, float], needs: float) -> None:
    pc = on(share=room.Share("agentwork.slice", 7))
    for of, held in ran.items():
        room.remember(room.key_of("lamp: make test", frozenset({of})), held)
    mine = room.asked_for(room.Run("8G", "make test", of="a"), ["sh"], pc, "lamp")
    assert (mine.needs, mine.limit) == (needs, 7)
    with pytest.raises(SystemExit):
        room.asked_for(room.Run("8G", "make test"), ["sh"], pc, "lamp")
    assert "never has more than 7.0G for one run" in capsys.readouterr().err


@pytest.mark.parametrize(("files", "label"), [("tests/a.py", "make test of tests/a.py"), ("a b", "make test of 2 files")])
def test_the_list_says_how_many_files_a_run_is_held_to(kept: Path, files: str, label: str) -> None:
    assert room.asked_for(room.Run(label="make test", of=files), ["sh"], XMG19, "lamp").label == label


@pytest.mark.parametrize(("needs", "says"), [("4", "--needs takes GiB, as in 4G, not 4"), ("20G", "never has more than 19.2G for one run")])
def test_a_run_that_could_never_start_is_refused(kept: Path, capsys: pytest.CaptureFixture, needs: str, says: str) -> None:
    with pytest.raises(SystemExit) as refused:
        room.asked_for(room.Run(needs), ["true"], XMG19, "lamp")
    assert refused.value.code == 2 and says in capsys.readouterr().err


def test_a_runs_scope_is_bound_to_the_workers_and_to_no_login() -> None:
    run = heavy("a")
    user = Path("/sys/fs/cgroup/user.slice/user-1002.slice")
    assert "--property=BindsTo=dispatch-lamp-a-a1-7.scope" in room.in_scope(run, user / "user@1002.service/app.slice/dispatch-lamp-a-a1-7.scope", ["true"])
    assert not any("BindsTo" in word for word in room.in_scope(run, user / "session-4.scope", ["true"])), "a login's is the system's, which the user's manager does not know"


def test_the_worker_a_run_belongs_to_is_named_as_its_session() -> None:
    assert room.worker({"MX_RUN": "dispatch-agents-the-hub-in-modules-1798419208"}) == "dispatch-agents-the-hub-in-modules"
    assert room.worker({"MX_RUN": "/w/lamp"}) is None and room.worker({}) is None


def test_a_command_meets_its_callers_environment_and_not_uvs() -> None:
    env = {"PATH": "/uv/env/bin:/usr/bin", "VIRTUAL_ENV": "/uv/env", "UV": "/bin/uv", "HOME": "/h"}
    room.leave_own_environment(env)
    assert env == {"PATH": "/usr/bin", "HOME": "/h"}


# --- the list, and the commands on it


def test_a_run_is_listed_while_its_process_holds_it_and_gone_once_none_does(kept: Path) -> None:
    run = replace(heavy("a"), user=room.getpass.getuser())
    with room.entered(run):
        assert list(room.entries()) == [run]
        left = room.listed("a").read_bytes()
    assert list(room.entries()) == []
    room.listed("a").write_bytes(left)
    assert list(room.entries()) == [] and not room.listed("a").exists(), "one whose process died without a word"


def test_a_run_that_waits_and_looks_no_more_holds_up_nobody(kept: Path) -> None:
    now = time.time()
    with room.entered(heavy("a")) as waits, room.entered(heavy("b", started=now)) as runs:
        for entry in (waits, runs):
            os.utime(entry, (now - room.GONE - 1,) * 2)
        assert [one.id for one in room.entries()] == ["b"]
        os.utime(waits)
        assert {one.id for one in room.entries()} == {"a", "b"}


def test_a_run_waits_for_its_turn_says_what_for_and_starts(kept: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    free = iter([3, 4, 4, 20])
    monkeypatch.setattr(room, "memory", lambda: (22, next(free)))
    waited = []
    monkeypatch.setattr(room.time, "sleep", waited.append)
    mine = room.asked_for(room.Run(), ["make", "test"], XMG19, "lamp")
    with room.entered(mine) as entry:
        room.wait_for_room(mine, entry, [])
        assert [run.started is not None for run in room.entries()] == [True]
    said = capsys.readouterr().err.splitlines()
    assert len(waited) == 3 and len(said) == 2, "one line as it begins to wait, one as it starts"
    assert said[0] == "room: make test waits for room: 0.2G is free for it, and it needs 4G" + STUCK + ". `room list` shows what runs heavy here and what comes next."
    assert said[1].startswith("room: make test starts, after ")


def test_the_list_says_since_when_memory_is_kept_for_a_run_until_it_is_no_more(kept: Path, monkeypatch: pytest.MonkeyPatch, in_process: Callable) -> None:
    free, now, seen = [11.0], time.time(), []
    monkeypatch.setattr(room, "memory", lambda: (22, free[0]))
    monkeypatch.setattr(room, "holds", lambda at: 8.0)
    mine = replace(room.asked_for(room.Run("12G"), ["make", "test"], XMG19, "lamp"), asked=now - 700)

    def look(_: float) -> None:
        said = json.loads(in_process(room.main, "list", "--json").stdout)["next"][0]["kept_since"]
        mark = room.kept_mark(mine.id)
        seen.append((said, mark.exists()))
        if len(seen) == 1:
            os.utime(mark, (now - 90,) * 2)
        elif len(seen) == 2:
            free[0] = 5  # sessions take it
        elif len(seen) == 3:
            free[0] = 11
        else:
            free[0] = 20

    monkeypatch.setattr(room.time, "sleep", look)
    with room.entered(replace(heavy("a", started=now - 300), scope="/a")), room.entered(mine) as entry:
        room.wait_for_room(mine, entry, [])
        assert not list(kept.glob("*.kept")), "it has started"
    assert [(since and since - int(now) >= -1, exists) for since, exists in (seen[0], seen[3])] == [(True, True)] * 2
    assert seen[1:3] == [(int(now - 90), True), (None, False)]


def test_a_mark_goes_with_the_run_it_was_made_for(kept: Path) -> None:
    room.listed("a").write_text("{}")
    room.kept_mark("a").touch()
    assert list(room.entries()) == [] and not room.kept_mark("a").exists()


@contextlib.contextmanager
def written(said: object, touched: float) -> Iterator[None]:
    """An entry that holds this, of a run that lives, last touched then."""
    path = room.listed("a")
    path.write_text(said if isinstance(said, str) else json.dumps(said))
    os.utime(path, (touched, touched))
    with path.open() as entry:
        fcntl.flock(entry, fcntl.LOCK_EX)
        yield


ENTRY = {"id": "a", "user": "agent", "label": "make test", "project": "lamp", "of": None, "needs": 12, "limit": 24.0, "processes": 12,
         "asked": 0.0, "started": 1.0, "scope": "/a", "holds": 0}


@pytest.mark.parametrize(("said", "called", "needs", "holds"), [
    pytest.param(ENTRY | {"later": {"a": 1}}, "make test of lamp", 12, 8, id="a field it does not know"),
    pytest.param({k: v for k, v in ENTRY.items() if k not in ("needs", "label")}, "a run of lamp", 0, 8, id="fields that are gone"),
    pytest.param(ENTRY | {"needs": {"memory": 12}, "scope": ["/a"]}, "make test of lamp", 0, 0, id="fields of another kind"),
    pytest.param({k: v for k, v in ENTRY.items() if k != "started"}, "make test of lamp", 12, 8, id="none that says whether it has started"),
    pytest.param([ENTRY], "a run of a project it does not name", 0, 0, id="another shape"),
    pytest.param("v2 make test", "a run of a project it does not name", 0, 0, id="no JSON"),
])
def test_a_run_whose_entry_is_not_read_whole_is_under_way_with_what_is_read_of_it(
        kept: Path, monkeypatch: pytest.MonkeyPatch, in_process: Callable, said: object, called: str, needs: float, holds: float) -> None:
    monkeypatch.setattr(room, "holds", lambda at: 8.0)
    touched = int(time.time()) - 700
    with written(said, touched):
        [one] = json.loads(in_process(room.main, "list", "--json").stdout)["now"]
        assert (f"{one['label']} of {one['project']}", one["needs"], one["holds"]) == (called, needs, holds)
        assert one["since"] == (1 if isinstance(said, dict) and "started" in said else touched)
        beside = replace(room.machine(), by_word=True)
        assert room.turns(replace(beside, heavy=(*beside.heavy, heavy("b"))), time.time())[0] is None, "no second one starts where one goes at a time"


def test_a_run_that_waits_with_a_field_of_a_newer_room_still_waits(kept: Path) -> None:
    with written(ENTRY | {"started": None, "later": 1}, time.time()):
        assert [run.id for run in room.machine().next(NOW)] == ["a"]


def test_two_runs_that_wait_do_not_wait_for_each_other_where_one_does_not_say_that_it_waits(kept: Path) -> None:
    with written({k: v for k, v in ENTRY.items() if k not in ("started", "scope")} | {"asked": NOW}, time.time()):
        here = room.machine()
        assert room.turns(replace(here, heavy=(*here.heavy, heavy("mine")), by_word=True), NOW)[0] == "mine"


def test_a_run_that_finds_room_at_once_says_nothing(kept: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    monkeypatch.setattr(room, "memory", lambda: (22, 20))
    mine = room.asked_for(room.Run(), ["make", "test"], XMG19, "lamp")
    with room.entered(mine) as entry:
        room.wait_for_room(mine, entry, [])
    assert capsys.readouterr().err == ""


def test_a_run_that_waits_holds_each_fifo_it_was_given_open_until_it_starts(
        kept: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    fifos = [str(tmp_path / name) for name in ("unread", "inner", "outer")]
    for fifo in fifos:
        os.mkfifo(fifo)
    readers = [os.open(fifo, os.O_RDONLY | os.O_NONBLOCK) for fifo in fifos[1:]]
    free = iter([3, 4, 20])  # it waits for another reason at the second look
    monkeypatch.setattr(room, "memory", lambda: (22, next(free)))
    seen = []

    def sleep(_: float) -> None:
        for reader in readers:
            with contextlib.suppress(BlockingIOError):  # raised where a writer has it open and no more to read
                seen.append(os.read(reader, 100))

    monkeypatch.setattr(room.time, "sleep", sleep)
    mine = room.asked_for(room.Run(), ["make", "test"], XMG19, "lamp")
    with room.entered(mine) as entry:
        room.wait_for_room(mine, entry, [str(tmp_path / "gone"), *fifos])
    assert seen == [b"waits\n"] * 2 and [os.read(reader, 100) for reader in readers] == [b""] * 2
    said = capsys.readouterr().err
    assert f"room: {tmp_path}/gone, named in ROOM_WAITS, is not told of the wait" in said and "unread" not in said
    for reader in readers:
        os.close(reader)


def test_the_list_says_what_runs_heavy_what_comes_next_and_why(kept: Path, monkeypatch: pytest.MonkeyPatch, in_process: Callable) -> None:
    now = time.time()
    monkeypatch.setattr(room, "entries", lambda: iter([
        heavy("hub", started=now - 180, holds=3.2), heavy("far", asked=now - 60, needs=30), replace(heavy("mine", asked=now - 30), of=None)]))
    text = in_process(room.main, "list").stdout
    assert text.splitlines()[1:] == [
        "  heavy now   make test of lamp-hub, for 3 min, 3.2G held of 4G asked for",
        "  heavy next  make test of lamp-far, for 60 s: 17.2G is free for it, and it needs 30G" + STUCK,
        "  heavy next  make test of lamp, for 30 s: it starts",
        "  no worker starts: 2 heavy runs wait here already"]
    said = json.loads(in_process(room.main, "list", "--json").stdout)
    assert [(run["of"], run["holds"]) for run in said["now"]] == [("dispatch-lamp-hub", 3.2)]
    assert [run["why"] for run in said["next"]] == ["17.2G is free for it, and it needs 30G" + STUCK, "it starts"]
    assert (said["worker"], said["most"], said["most_for_one"], said["order"]) == ("2 heavy runs wait here already", 22, 19.2, {"first": [], "held": {}})


def test_the_list_says_that_a_landing_goes_first_because_it_is_one(kept: Path, monkeypatch: pytest.MonkeyPatch, in_process: Callable) -> None:
    now = time.time()
    monkeypatch.setattr(room, "memory", lambda: (22, 11))
    monkeypatch.setattr(room, "entries", lambda: iter([heavy("hub", started=now - 180, holds=8), heavy("a", asked=now - 60), landing("barn", needs=12, asked=now - 30)]))
    why = ("8.2G is free for it, and it needs 12G; it waits behind make test of lamp-hub; what comes free is kept for it; "
           "it goes first because it is a landing, before all that has waited for less than 60 min")
    assert in_process(room.main, "list").stdout.splitlines()[2:4] == [
        f"  heavy next  make test of barn, for 30 s: {why}", "  heavy next  make test of lamp-a, for 60 s: make test of barn goes first, as a landing"]
    assert json.loads(in_process(room.main, "list", "--json").stdout)["next"][0]["why"] == why


def test_a_worker_is_let_in_counts_as_young_and_a_held_one_is_not(kept: Path, in_process: Callable) -> None:
    old = kept / f"{room.getpass.getuser()}.old.start"
    old.touch()
    os.utime(old, (1, 1))
    assert in_process(room.main, "admit", "dispatch-lamp-a").returncode == 0
    assert len(room.machine().workers) == 1 and not old.exists()
    assert in_process(room.main, "order", stdin='{"held": {"dispatch-lamp-b": "the training is over"}}').returncode == 0
    refused = in_process(room.main, "admit", "dispatch-lamp-b")
    assert refused.returncode == 3 and refused.stderr.endswith("held until the training is over\n")
    assert json.loads(in_process(room.main, "list", "--json").stdout)["order"] == {"first": [], "held": {"dispatch-lamp-b": "the training is over"}}
    # Nobody gave it again.
    given = next(room.DIR.glob("*.order"))
    os.utime(given, (time.time() - room.ORDER_LASTS - 1,) * 2)
    assert in_process(room.main, "admit", "dispatch-lamp-b").returncode == 0


@pytest.mark.parametrize("command", [["list"], ["admit", "dispatch-lamp-a"], ["order"], ["open", "--until", "22:00"], ["close"]])
def test_a_machine_without_a_list_says_so(command: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, in_process: Callable) -> None:
    monkeypatch.setattr(room, "DIR", tmp_path)
    assert in_process(room.main, *command, stdin="{}").returncode == 4


def test_run_needs_a_command(in_process: Callable) -> None:
    assert in_process(room.main, "run", "--needs", "4G").returncode == 2


def test_run_hands_on_what_stands_behind_the_dashes(monkeypatch: pytest.MonkeyPatch, in_process: Callable) -> None:
    monkeypatch.setattr(room, "heavy", lambda asked, command: 7 if (asked.label, command) == ("a", ["make", "--", "-n"]) else 1)
    assert in_process(room.main, "run", "--as", "a", "--", "make", "--", "-n").returncode == 7


# --- what is read off the kernel


@pytest.fixture
def kernel(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Path]:
    """A cgroup of <files>, which this process is in."""
    def cgroup(name: str, **files: str) -> Path:
        at = tmp_path / name
        at.mkdir(parents=True, exist_ok=True)
        for file, text in files.items():
            (at / file.replace("_", ".", 1)).write_text(f"{text}\n")
        monkeypatch.setattr(room, "own_cgroup", lambda: at)
        return at
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    (tmp_path / "run").mkdir()
    return cgroup


def test_how_to_ask_is_said_once_for_each_time_the_kernel_ended_something(kernel: Callable[..., Path], in_process: Callable) -> None:
    kernel("tmux-spawn-1.scope", memory_max=str(3 * 2**30))
    (at := room.own_cgroup() / "memory.events.local").write_text("oom 0\noom_kill 0\n")
    assert in_process(room.main, "over").stdout == ""
    at.write_text("oom 2\noom_kill 2\n")
    assert in_process(room.main, "over").stdout == (
        "room: the kernel ended 2 processes here: a command that did not ask for room may hold 3.0G. Ask for it: `room run --needs 5G -- <command>` "
        "waits until this machine has that much free, and `room list` shows what it waits behind.\n")
    assert in_process(room.main, "over").stdout == ""
    at.write_text("oom 3\noom_kill 3\n")
    assert "ended a process here" in in_process(room.main, "over").stdout


@pytest.mark.parametrize(("name", "limit", "events"), [
    ("room-1.scope", str(2**30), "oom 1\noom_kill 1"), ("dispatch-a.scope", "max", "oom 1\noom_kill 1"), ("dispatch-a.scope", str(2**30), "oom 0\noom_kill 1")],
    ids=["a heavy run says it itself", "no limit of its own", "it was the limit of all users that was reached"])
def test_nothing_is_said_where_asking_would_not_have_helped(name: str, limit: str, events: str, kernel: Callable[..., Path], in_process: Callable) -> None:
    (kernel(name, memory_max=limit) / "memory.events.local").write_text(events)
    assert in_process(room.main, "over").stdout == ""


def test_another_cgroup_is_told_of_by_its_own_events(kernel: Callable[..., Path], in_process: Callable) -> None:
    (job := kernel("job-1.scope", memory_max=str(2**30)) / "memory.events.local").write_text("oom 1\noom_kill 1\n")
    (kernel("tmux-spawn-1.scope", memory_max=str(3 * 2**30)) / "memory.events.local").write_text("oom 0\noom_kill 0\n")
    assert "ended a process here: a command that did not ask for room may hold 1.0G." in in_process(room.main, "over", "--cgroup", str(job.parent)).stdout


@pytest.mark.parametrize(("cgroup", "unit"), [
    ("user@1.service/app.slice/job-1.scope/command", "user@1.service/app.slice/job-1.scope"), ("user@1.service/app.slice/job-1.scope",) * 2,
    ("system.slice/a.service/part/of", "system.slice/a.service"), ("user.slice/user-1.slice",) * 2])
def test_a_part_of_a_units_cgroup_stands_for_the_unit(cgroup: str, unit: str) -> None:
    assert room.unit_of(Path("/sys/fs/cgroup") / cgroup) == Path("/sys/fs/cgroup") / unit


def test_what_a_cgroup_holds_leaves_out_file_cache(kernel: Callable[..., Path]) -> None:
    at = kernel("a.scope", memory_current=str(5 * 2**30), memory_stat=f"anon 1\ninactive_file {2**30}\nactive_file {2**30}")
    assert room.holds(at) == 3
    assert room.holds(at / "gone") == room.holds(None) == room.killed(at / "gone") == 0 and room.limit_of(at / "gone") is None


def test_the_memory_of_a_machine_is_what_its_users_may_hold_less_what_is_kept_for_max(kernel: Callable[..., Path], monkeypatch: pytest.MonkeyPatch) -> None:
    def slice(name: str, held: int, **files: str) -> Path:
        return kernel(name, memory_current=str(held), memory_stat="inactive_file 0\nactive_file 0", **files)
    users = slice("user.slice", 2**29, memory_max=str(2**30))
    slice("user.slice/user-1002.slice", 2**28, memory_low="max")
    monkeypatch.setattr(room, "USERS", users)
    for held, left in ((0, 0.25), (2**27, 0.375), (2**28, 0.5), (2**29, 0.5)):  # what max holds, of the quarter kept for max
        slice("user.slice/user-1000.slice", held, memory_low=str(2**28))
        assert room.memory() == (0.75, left)
    monkeypatch.setattr(room, "USERS", users / "none")
    most, free = room.memory()
    assert most > free > 0


def test_what_zfs_caches_counts_as_free_and_a_machine_without_zfs_has_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(room, "ARCSTATS", tmp_path / "arcstats")
    monkeypatch.setattr(room, "MEMINFO", tmp_path / "meminfo")
    monkeypatch.setattr(room, "USERS", tmp_path / "none")
    (tmp_path / "meminfo").write_text(f"MemTotal: {16 * 2**20} kB\nMemAvailable: {5 * 2**20} kB\n")
    assert room.memory() == (16, 5)
    (tmp_path / "arcstats").write_text(f"9 1 0x01 147 39984 5 6\nname type data\nhits 4 7\nc_max 4 {9 * 2**30}\nsize 4 {3 * 2**30}\n")
    assert room.memory() == (16, 8)


def test_a_machine_is_read_whole(kept: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()
    monkeypatch.setattr(room, "DIR", kept)
    monkeypatch.setattr(room.time, "sleep", lambda seconds: None)
    (kept / "agent.order").write_text("not json")
    here = room.machine()
    assert here.threads >= 1 and here.running >= 0 and 0 <= here.waits_for_memory <= 100 and here.battery in (True, False) and here.orders == {}
    assert room.pressure("nothing") == 0 and room.own_cgroup().is_relative_to("/sys/fs/cgroup")


# --- on the real thing


def systemd() -> bool:
    return bool(shutil.which("systemd-run")) and subprocess.run(["systemd-run", "--user", "--scope", "--quiet", "--collect", "--", "true"], capture_output=True).returncode == 0


ALLOCATE = "held = [bytearray(1 << 20) for _ in range({})]"


@pytest.fixture
def env(tmp_path: Path) -> Iterator[dict[str, str]]:
    if not systemd():
        pytest.skip("no user systemd manager here")
    (tmp_path / "room").mkdir()
    (tmp_path / "room/lock").touch()
    (tmp_path / "run").mkdir()
    # Without the secrets, as a failing test prints what it holds.
    yield {**{k: v for k, v in os.environ.items() if "TOKEN" not in k}, "ROOM_DIR": str(tmp_path / "room"),
           "XDG_STATE_HOME": str(tmp_path / "state"), "PATH": f"{BIN}:{os.environ['PATH']}", "MX_RUN": "dispatch-lamp-warm-1790000000"}


def limited(limit: str, *command: str) -> list[str]:
    """The command as it runs on a machine that limits what did not ask."""
    return ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--property=MemoryMax={limit}", "--property=MemorySwapMax=0",
            "--property=MemorySwapMax=0", "--property=OOMPolicy=continue", "--", *command]


@pytest.mark.full_path
@pytest.mark.user_systemd
@pytest.mark.starts_process
def test_a_heavy_run_is_listed_held_to_its_limit_and_asks_for_more_the_next_time(env: dict[str, str]) -> None:
    def run(needs: str, *command: str, of: str = "") -> subprocess.CompletedProcess:
        # In a scope of its own, as this may run inside a heavy run, where asking is over.
        return subprocess.run(["systemd-run", "--user", "--scope", "--quiet", "--collect", "--expand-environment=no", "--", "room", "run", "--needs", needs, "--as", "suite", "--of", of, "--", *command], env=env | {"ROOM_LANDING": "1"}, capture_output=True, text=True, timeout=120)
    # `room run` inside it is in it already, and waits for nothing.
    seen = run("0.1G", "sh", "-c", "room list --json; room run --needs 9999G -- cat /proc/self/cgroup; test -z \"$ROOM_LANDING\" && exit 7")
    listed, cgroup = seen.stdout.splitlines()
    assert seen.returncode == 7 and "/room.slice/room-" in cgroup
    assert [(one["label"], one["of"]) for one in json.loads(listed)["now"]] == [("suite", "dispatch-lamp-warm")]
    over = run("0.1G", "python3", "-c", ALLOCATE.format(2000))
    assert over.returncode == 128 + signal.SIGKILL and "room: the kernel ended 1 of its processes: it took more than 1G. Its next run asks for 1.5G" in over.stderr
    assert run("0.1G", "nosuch").returncode == 127
    needed = lambda of: json.loads(run("0.1G", "room", "list", "--json", of=of).stdout)["now"][0]["needs"]  # noqa: E731
    assert run("0.1G", "sh", "-c", "kill -TERM $$", of="a b").returncode == 128 + signal.SIGTERM
    assert needed("a b") == 0.1, "one cut short was not seen whole"
    assert needed("b a") == 0.5, "it has run"
    assert run("0.1G", "sh", "-c", 'x=inner; echo "${x} $$" | grep -c "^inner [0-9]"').stdout == "1\n", "systemd-run put its own words in"
    assert not list(Path(env["ROOM_DIR"]).glob("*.run"))


@pytest.mark.full_path
@pytest.mark.user_systemd
@pytest.mark.starts_process
def test_two_versions_count_each_others_heavy_runs(env: dict[str, str], tmp_path: Path) -> None:
    this, before = BIN / "room", of_version(the_one_before("mx/bin/room"), tmp_path / "before") / "bin/room"
    after = tmp_path / "after"  # as this one, with a field more
    text = this.read_text()
    after.write_text(text.replace("    holds: float = 0  #", "    later: str = 'x'\n    holds: float = 0  #"))
    after.chmod(0o755)
    assert after.read_text() != text
    for runs, lists in ((before, this), (this, before), (after, this)):
        seen = subprocess.run(["systemd-run", "--user", "--scope", "--quiet", "--collect", "--", runs, "run", "--needs", "0.1G", "--as", "suite", "--", lists, "list", "--json"],
                              env=env, capture_output=True, text=True, timeout=120, check=False)
        assert seen.returncode == 0, seen
        assert [(one["label"], one["of"], one["needs"]) for one in json.loads(seen.stdout)["now"]] == [("suite", "dispatch-lamp-warm", 0.1)], (runs, lists)
        shutil.rmtree(tmp_path / "state")  # what it was measured to hold


@pytest.mark.full_path
@pytest.mark.user_systemd
@pytest.mark.starts_process
def test_a_heavy_run_ends_with_the_worker_that_started_it(env: dict[str, str], tmp_path: Path) -> None:
    os.mkfifo(tmp_path / "up")
    unit = f"dispatch-roomtest-{os.getpid()}.scope"
    worker = subprocess.Popen(["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--unit={unit}", "--",
                               "room", "run", "--needs", "0.1G", "--", "sh", "-c", f"cat /proc/self/cgroup > {tmp_path}/up; exec sleep 600"], env=env)
    # Its own parent is the scope it was asked from, which is empty from then on but for uv.
    scope = (tmp_path / "up").read_text().rpartition("/")[2].strip()
    subprocess.run(["systemctl", "--user", "stop", unit], check=True)
    worker.wait(120)
    assert subprocess.run(["systemctl", "--user", "is-active", scope], capture_output=True, text=True).stdout.strip() == "inactive"


@pytest.mark.full_path
@pytest.mark.user_systemd
@pytest.mark.starts_process
def test_mq_counts_a_checks_wait_for_room_towards_a_limit_of_its_own(env: dict[str, str], tmp_path: Path) -> None:
    repo, another = tmp_path / "repo", tmp_path / "another"
    env |= {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "TMPDIR": str(tmp_path)} | {
        f"GIT_{who}_{what}": "t@t" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")}

    def order(**given: object) -> None:
        subprocess.run(["room", "order"], input=json.dumps(given), env=env, text=True, check=True)

    asks = "room run --needs 0.1G -- sh -c 'test -z \"$ROOM_WAITS\"'"
    commits = "git commit -q --allow-empty -m next"
    commits_further_in = f"cd {another} && {shlex.join(['mq', 'commit', '--into', 'master', '--needs', 'mem=1G', '--build', commits, '--check', asks])}"

    def mq(check: str, *limits: str, build: str = commits, **more: str) -> subprocess.Popen:
        # In a scope of its own, as this may run inside a heavy run, where asking is over.
        return subprocess.Popen(["systemd-run", "--user", "--scope", "--quiet", "--collect", "--", "mq", "commit", "--into", "master",
                                 "--needs", "mem=1G", "--build", build, "--check", check, *limits],
                                cwd=repo, env=env | more, stderr=subprocess.PIPE, text=True)

    for at in (repo, another):
        subprocess.run(["git", "init", "-q", "-b", "master", at], env=env, check=True)
        subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", "first"], cwd=at, env=env, check=True)
    order(held={"dispatch-lamp-warm": "the test lets it go"})

    # The check of a build's own mq waits, then a check that asks for nothing itself: run-checks asks for it.
    for build, check, may in ((commits, asks, "0"), (commits_further_in, "true", "0"), (commits, "echo ran", "1")):
        _, said = (refused := mq(check, "--room-wait", "1", build=build, ROOM_MAY=may)).communicate(timeout=120)
        assert refused.returncode == 1 and "had waited 1 s for room (--room-wait)" in said, said

    lands = mq(asks, ROOM_MAY="0")
    before = []
    for line in lands.stderr:
        before.append(line)
        if "waits for room: held until" in line:
            break
    listed = json.loads(subprocess.run(["room", "list", "--json"], env=env, capture_output=True, text=True, check=True).stdout)["next"]
    order()
    _, said = lands.communicate(timeout=120)
    assert lands.returncode == 0 and "waits for room no longer" in said, "".join(before) + said
    assert [run["landing"] for run in listed] == [True]


@pytest.mark.parametrize(("said", "answer"), [("room: the kernel ended a process here\n", "room: the kernel ended a process here"), ("", None)])
def test_the_hook_hands_its_agent_what_room_says_of_its_cgroup(
        monkeypatch: pytest.MonkeyPatch, in_process: Callable, said: str, answer: str | None) -> None:
    hook = bin_module("room_told.py", "room_told", BIN.parent / "hooks")
    monkeypatch.setattr(hook.subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, 0, said))
    event = {"hook_event_name": "PostToolBatch", "session_id": "s", "transcript_path": "/dev/null", "cwd": "/", "tool_calls": []}
    out = in_process(hook.main, stdin=json.dumps(event)).stdout
    assert (json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else None) == answer


@pytest.mark.full_path
@pytest.mark.user_systemd
@pytest.mark.starts_process
def test_a_job_and_an_agents_shell_that_did_not_ask_end_and_are_told_how(
        env: dict[str, str], tmp_path: Path, request: pytest.FixtureRequest) -> None:
    # Short, as a socket's path holds 107 characters.
    sockets = tempfile.TemporaryDirectory(dir="/tmp")
    request.addfinalizer(sockets.cleanup)
    # Without a bus tmux leaves its pane in this cgroup, which stands for the one a machine limits.
    held = env | {"TMUX_TMPDIR": sockets.name, "XDG_RUNTIME_DIR": str(tmp_path / "run"), "JOB_STATE_DIR": str(tmp_path / "jobs")}
    for gone in ("TMUX", "JOB_TMUX_SOCKET", "CLAUDE_CODE_SESSION_ID"):
        held.pop(gone, None)
    greedy = ALLOCATE.format(1000)
    script = (f"export DBUS_SESSION_BUS_ADDRESS=unix:path=/dev/null; job call big --no-window -- python3 -c '{greedy}'; printf '\\n== %s\\n' $?; "
              f"python3 -c '{greedy}'; {BIN.parent}/hooks/room_hook.sh < {tmp_path}/payload; {BIN.parent}/hooks/room_hook.sh < {tmp_path}/payload")
    (tmp_path / "payload").write_text(json.dumps({"hook_event_name": "PostToolBatch", "session_id": "s", "transcript_path": "/dev/null", "cwd": "/", "tool_calls": []}))
    done = subprocess.run([*limited("400M", "env", *(f"{k}={held[k]}" for k in ("XDG_RUNTIME_DIR",)), "bash", "-c", script)],
                          env=held | {"XDG_RUNTIME_DIR": os.environ["XDG_RUNTIME_DIR"]}, capture_output=True, text=True, timeout=240)
    job, ended, shell = done.stdout.partition("\n== 137\n")
    says = "a command that did not ask for room may hold 0.4G. Ask for it: `room run --needs 4G -- <command>`"
    assert ended and says in job, done.stdout + done.stderr
    told = shell.strip().splitlines()
    assert len(told) == 1 and says in json.loads(told[0])["hookSpecificOutput"]["additionalContext"], done.stdout + done.stderr


@pytest.mark.full_path
@pytest.mark.user_systemd
@pytest.mark.starts_process
def test_on_a_machine_that_takes_work_by_word_a_heavy_run_is_held_by_its_slice_and_an_agents_is_refused_once_closed(
        env: dict[str, str], tmp_path: Path, request: pytest.FixtureRequest) -> None:
    if room.on_battery():
        pytest.skip("this machine runs on battery")
    slice = f"roomtest{os.getpid()}.slice"
    subprocess.run(["systemctl", "--user", "set-property", "--runtime", slice, "MemoryMax=300M", "CPUQuota=50%"], check=True)
    request.addfinalizer(lambda: [subprocess.run(["systemctl", "--user", *words, slice], check=True, capture_output=True) for words in (["revert"], ["stop"])])
    (tmp_path / "room/by-word").write_text(slice)
    # One other machine, which is this one under another name and so answers.
    (tmp_path / "machines.json").write_text(json.dumps([{"name": "other", "workers": [{"user": "agent"}]}]))
    (tmp_path / "ssh").write_text('#!/bin/sh\nexec bash -s\n')
    (tmp_path / "ssh").chmod(0o755)
    held = env | {"MACHINES_FILE": str(tmp_path / "machines.json"), "PATH": f"{tmp_path}:{env['PATH']}"}

    def run(*command: str, **more: str) -> subprocess.CompletedProcess:
        return subprocess.run(["systemd-run", "--user", "--scope", "--quiet", "--collect", "--expand-environment=no", "--", "room", *command], env=held | more, capture_output=True, text=True, timeout=120)
    assert f"/{slice}/room-" in run("run", "--needs", "0.1G", "--", "cat", "/proc/self/cgroup").stdout, "a person's run goes whether it is open or not"
    refused = run("run", "--may", "--needs", "0.1G", "--", "echo", "ran", ROOM_WAITS="/nowhere")
    assert (refused.returncode, refused.stdout) == (3, "") and "while other answers" in refused.stderr
    assert "told of the wait" not in refused.stderr, "it never waited"
    assert run("open", "--until", time.strftime("%H:%M", time.localtime(time.time() + 3600))).returncode == 0
    assert run("run", "--needs", "0.1G", "--", "echo", "ran", ROOM_MAY="1").stdout == "ran\n"


@pytest.mark.full_path
@pytest.mark.starts_process
def test_without_a_list_a_heavy_run_is_its_command(tmp_path: Path) -> None:
    done = subprocess.run([BIN / "room", "run", "--", "sh", "-c", "echo ran; exit 3"], env=os.environ | {"ROOM_DIR": str(tmp_path)}, capture_output=True, text=True)
    assert (done.returncode, done.stdout, done.stderr) == (3, "ran\n", "")


@pytest.mark.full_path
@pytest.mark.starts_process
def test_make_asks_for_a_suite_by_the_files_it_names_and_from_within_another_target_too(tmp_path: Path) -> None:
    (tmp_path / "sh").write_text('#!/bin/sh\necho "$ROOM_NEEDS|$ROOM_AS|$ROOM_OF"\n')
    (tmp_path / "sh").chmod(0o755)
    light = [word for name in ("packages", "browsers", "node_modules", "hypervisor/extension/node_modules") for word in ("-o", name)]

    def asked(*named: str) -> str:
        suite = shlex.join(["make", "-s", *light, "test-full-path", *named, f"SHELL={tmp_path}/sh"])
        done = subprocess.run(["make", "-s", f"--eval=outer: ; @env -u MAKEFLAGS {suite}", "outer"], cwd=BIN.parent.parent, capture_output=True, text=True, timeout=120)
        assert done.returncode == 0, done.stderr
        return done.stdout.splitlines()[-1]
    assert asked("TESTS=b.py a.py") == "8G|make test-full-path|b.py a.py"
    assert asked() == "8G|make test-full-path|"
