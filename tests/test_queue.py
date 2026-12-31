"""What waits in the queue, who starts next and where, and what is said of each that waits.

What an orchestrator relies on: a worker handed over starts once, on the first machine that has room, in the order it
came, whatever its own session does meanwhile, and `queue wait` says how that went. What each machine answers is given
here as `hosts` reads it; mx/bin/queue itself, driven as a command with a stand-in ssh, is the full-path check at the end.
"""

import json
import os
import pwd
import select
import shlex
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from check import BIN, bin_module
from versions import of_version, the_one_before

queue = bin_module("queue", "queue_command")  # `queue` is the standard library's
hosts = queue.hosts
HERE = hosts.here()
FAR = "max@laptop"
NO_ORDER = {"first": [], "held": {}}
LAMP = f"{HERE}:/w/lamp"  # the checkout `item` is asked for in


def reads(target: str, *, room: str | None = None, runs: tuple[str, ...] = (), state: str = "up", account: str | None = "personal",
          offers: tuple[str, ...] = (), pressure: float = 1, harnesses: dict[str, str | None] | None = None, **said: object):
    """A machine as `hosts` reads it; <room> is why it takes no worker now."""
    listed = {"worker": room, "first_worker": room, "now": [], "next": [], "running": 6, "threads": 12, "most": 24.0, "free": 14.0, "order": NO_ORDER, **said}
    return hosts.Reading(target, target.split("@")[1], account, True, state, None, None, list(offers), None, None, pressure, [], None, None,
                         list(runs), listed if state == "up" else None, harnesses or {})


def item(name: str, *, needs: tuple[str, ...] = (), source: str = HERE, at: str = "/w/lamp", command: tuple[str, ...] = ("start", "{}"), asked: float = 1000, harness: str = ""):
    return queue.Item(f"dispatch-lamp-{name}", asked, source, at, "", "personal", needs, command, ("/mx/bin/queue",), harness)


def waiting(*items, **moves) -> object:
    return queue.State(waiting=items, **moves)


PC, XMG = reads("agent@pc", pressure=9), reads("agent@xmg19")


# --- who starts next


@pytest.mark.parametrize(("items", "readings", "start", "why"), [
    pytest.param([item("a"), item("b")], [PC, XMG], ("a", "agent@xmg19"), {"a": "it starts", "b": "after the one before it"},
                 id="the first in the queue, on the machine `hosts place` would name first"),
    pytest.param([item("a", needs=("gpu",)), item("b")], [reads("agent@pc", offers=("gpu",), room="2 heavy runs wait here already"), XMG],
                 ("b", "agent@xmg19"), {"a": "pc: 2 heavy runs wait here already", "b": "it starts"},
                 id="one that finds no room lets the next one past"),
    pytest.param([item("a")], [reads("agent@pc", room="held"), reads("agent@xmg19", state="unreachable")], None,
                 {"a": "pc: held; xmg19: unreachable"}, id="each machine says why it takes none"),
    pytest.param([item("a", source=FAR), item("b")], [XMG, reads(FAR, account=None, state="unreachable")], ("b", "agent@xmg19"),
                 {"a": f"{FAR}, where it was asked from, does not answer", "b": "it starts"}, id="one asked for on a laptop that sleeps waits for the laptop"),
])
def test_the_next_worker_is_the_first_that_finds_room(items: list, readings: list, start: tuple[str, str] | None, why: dict[str, str]) -> None:
    now = queue.turns(waiting(*items), readings)
    assert now.start == (start and (next(one for one in items if one.name.endswith(f"-{start[0]}")), start[1]))
    assert {name.rpartition("-")[2]: said for name, said in now.why.items()} == why and now.never == ()


def test_a_worker_waits_for_a_full_machine_before_a_closed_laptop_until_that_is_opened_or_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hosts, "here", lambda: FAR)
    full = [reads("agent@pc", room="it is full"), reads("agent@xmg19", state="unreachable")]
    laptop = lambda until: reads(FAR, account=None, by_word=True, open_until=until)  # noqa: E731
    mine = item("a", source=FAR)
    closed = queue.turns(waiting(mine), [*full, laptop(None)])
    assert closed.start is None and closed.why[A] == "pc: it is full; xmg19: unreachable; laptop: closed for work while pc answers"
    assert queue.turns(waiting(mine), [*full, laptop(1798664400)]).start == (mine, FAR)
    assert queue.turns(waiting(item("b"), mine, starting={"dispatch-lamp-b": queue.Start(FAR, 1000)}), [*full, laptop(1798664400)]).start is None, "one starts there"
    assert queue.turns(waiting(mine), [reads("agent@pc", state="unreachable"), full[1], laptop(None)]).start == (mine, FAR)


def test_a_worker_no_machine_could_ever_take_is_told_from_one_that_waits() -> None:
    never, waits = item("a", needs=("gpu",)), item("b", needs=("gpu",))
    assert queue.turns(waiting(never), [PC, XMG]).never == (never,)
    assert queue.turns(waiting(waits), [PC, reads("agent@xmg19", state="unreachable")]).never == ()


NOT_ISOLATED, SIGNED_OUT = "~/HOST.md does not say isolated: true", "agy is not signed in"
NO_AGY, AGY = {"agy": SIGNED_OUT, "claude": None}, {"agy": None, "claude": None}


@pytest.mark.parametrize("moves", [{}, {"first": ("dispatch-lamp-a",)}], ids=["in its turn", "going first"])
def test_a_worker_waits_for_a_machine_that_can_run_its_base_harness_and_keeps_no_other_from_the_rest(moves: dict) -> None:
    gemini, opus = item("a", harness="agy"), item("b", harness="claude")
    full, signed_out = reads("agent@pc", room="it is full", harnesses=AGY), reads("agent@xmg19", harnesses=NO_AGY)
    now = queue.turns(waiting(gemini, opus, **moves), [full, signed_out])
    assert now.start == (opus, "agent@xmg19") and now.why[A] == f"pc: it is full; xmg19: {SIGNED_OUT}"
    assert queue.turns(waiting(gemini, **moves), [reads("agent@pc", pressure=9, harnesses=AGY), signed_out]).start == (gemini, "agent@pc")
    lost = queue.turns(waiting(gemini, **moves), [signed_out])
    assert (lost.start, lost.never, lost.why[A]) == (None, (), f"xmg19: {SIGNED_OUT}"), "a login that is gone may come back"


# --- in what order, once it was moved

A, B, C = (f"dispatch-lamp-{one}" for one in "abc")


@pytest.mark.parametrize(("moves", "readings", "start", "why"), [
    pytest.param({"first": (B,)}, [XMG], ("b", "agent@xmg19"), {"a": "after the one before it", "b": "it starts"}, id="one that goes first starts before those that came earlier"),
    pytest.param({"first": (B,)}, [reads("agent@xmg19", room="it is full"), reads("agent-hl@xmg19", account="helferline")], None,
                 {"b": "xmg19: it is full", "a": "xmg19: it is full"}, id="where nothing has room each says so"),
    pytest.param({"first": (A,), "only": {A: "pc"}}, [reads("agent@pc", room="it is full"), XMG], ("b", "agent@xmg19"),
                 {"a": "pc: it is full", "b": "it starts"}, id="one that goes first keeps only the machines it may go to"),
    pytest.param({"first": (B,)}, [reads("agent@xmg19", room="2 heavy runs wait here already", first_worker=None)], ("b", "agent@xmg19"),
                 {"a": "xmg19: 2 heavy runs wait here already", "b": "it starts"}, id="one that goes first starts past the heavy runs that wait there"),
    pytest.param({"held": {A: "dispatch-yapit-training"}}, [XMG], ("b", "agent@xmg19"), {"a": "held until yapit-training is over", "b": "it starts"},
                 id="one that is held lets the next one past"),
    pytest.param({"only": {A: "pc"}}, [PC, XMG], ("a", "agent@pc"), {"a": "it starts", "b": "after the one before it"}, id="one tied to a machine starts there, however busy it is"),
    pytest.param({"only": {A: "barn"}}, [XMG], ("b", "agent@xmg19"), {"a": "it may go to barn alone, which does not offer what it needs", "b": "it starts"},
                 id="one tied to a machine that cannot take it says so"),
])
def test_a_move_changes_who_starts_next_and_where(moves: dict, readings: list, start: tuple[str, str] | None, why: dict[str, str]) -> None:
    now = queue.turns(waiting(item("a"), item("b"), **moves), readings)
    assert (now.start and (now.start[0].name.rpartition("-")[2], now.start[1])) == start
    assert {name.rpartition("-")[2]: said for name, said in now.why.items()} == why


def test_a_machine_kept_for_the_one_that_goes_first_starts_nothing_else() -> None:
    gpu = item("a", needs=("gpu",))
    now = queue.turns(waiting(gpu, item("b"), first=(A,)), [reads("agent@xmg19", offers=("gpu",))], {"agent@xmg19": "it turned the last worker away"})
    assert now.start is None and now.why[B] == "xmg19: it turned the last worker away"
    kept = queue.turns(waiting(gpu, item("b"), first=(A,)), [reads("agent@xmg19", offers=("gpu",), room="it is full"), reads("max@xmg19")])
    assert kept.start is None and kept.why[B] == "xmg19: it is full; xmg19: lamp-a goes first"


RUNS_A = reads("agent@xmg19", runs=(A,))
SILENT = reads("agent@xmg19", state="unreachable")


@pytest.mark.parametrize(("before", "readings", "stands"), [
    pytest.param({"held": {B: A}}, [RUNS_A], True, id="what it waits for runs"),
    pytest.param({"held": {B: A}, "seen": {A: "agent@xmg19"}}, [XMG], False, id="what it waits for ran and does not any more"),
    pytest.param({"held": {B: A}, "seen": {A: "agent@xmg19"}}, [SILENT], True, id="nobody can say"),
    pytest.param({"held": {B: A}, "seen": {A: "agent@xmg19"}}, [XMG, reads("agent@pc", state="unreachable")], False, id="a machine it never ran on says nothing"),
    pytest.param({"held": {B: C}}, [XMG], True, id="what it waits for waits itself"),
    pytest.param({"held": {A: C}, "seen": {A: "agent@xmg19"}}, [XMG], False, id="the held one is over itself"),
    pytest.param({"held": {B: 500.0}}, [XMG], True, id="its time has not come"),
    pytest.param({"held": {B: 300.0}}, [XMG], False, id="its time has come"),
    pytest.param({"first": (A,)}, [RUNS_A], True, id="one that goes first runs"),
    pytest.param({"first": (A,), "seen": {A: "agent@xmg19"}}, [XMG], False, id="and once it is over does not"),
    pytest.param({"only": {B: "pc"}}, [XMG], True, id="one tied to a machine waits"),
    pytest.param({"only": {A: "pc"}}, [RUNS_A], False, id="and once it started is tied no more"),
])
def test_a_move_stands_until_what_it_names_is_over(before: dict, readings: list, stands: bool) -> None:
    after = queue.settled(waiting(item("b"), item("c"), **before), readings, 400)
    assert bool(after.first or after.held or after.only) == stands
    assert queue.settled(after, readings, 400) == after, "a second look finds nothing to change"


# --- what becomes of a start


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(queue, "DIR", tmp_path / "queue")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(queue, "at_work", lambda within=0: True)
    monkeypatch.setattr(hosts, "MACHINES", tmp_path / "none")
    monkeypatch.setattr(queue, "tell", lambda target, order: pytest.fail(f"told {target}, a machine there may be, and no `told` stands in"))
    monkeypatch.setattr(queue, "over_ssh", lambda to, words, *_, **__: pytest.fail(f"ran {words} on {to}, a machine there may be"))
    monkeypatch.setattr(queue, "ask", lambda target, start: pytest.fail(f"asked {target}, a machine there may be"))
    monkeypatch.setattr(queue, "highest_start", lambda target: None)
    monkeypatch.setattr(queue.leading, "DIR", tmp_path / "lead")
    return tmp_path


def put(*items, state=queue.State()) -> None:
    with queue.changing() as change:
        change.to(replace(state, waiting=items))


@pytest.fixture
def machines(monkeypatch: pytest.MonkeyPatch) -> Callable:
    """Sets what the machines answer, and what each start exits with; answers with the starts made."""
    def given(readings: list, *codes: int) -> list[tuple[str, str]]:
        starts, left = [], iter(codes)

        def start(one, target: str, number: str, lock: int) -> tuple[int, str]:
            begun = queue.load().starting[one.name]
            assert (begun.on, begun.number) == (target, int(number.split()[1])), "written down before it starts"
            starts.append((one.name.rpartition("-")[2], target))
            return next(left), "no such setup\n"
        monkeypatch.setattr(queue, "look", lambda: readings)
        monkeypatch.setattr(queue, "start", start)
        return starts
    return given


@pytest.fixture
def told(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict]]:
    """What each machine is told of the order."""
    told = []
    monkeypatch.setattr(queue, "tell", lambda target, order: told.append((target, order)))
    return told


def test_a_worker_leaves_the_queue_as_it_starts_and_its_wait_says_where(
        home: Path, machines: Callable, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    put(item("a"), item("b"))
    starts = machines([XMG], 0, 7)
    monkeypatch.setattr(queue, "ask", lambda target, start: "not")
    assert [queue.one_look() == queue.load() for _ in range(3)] == [False, False, True], "after a start the next look follows at once"
    assert starts == [("a", "agent@xmg19"), ("b", "agent@xmg19")] and queue.load().waiting == ()
    assert queue.Wait("a").run([]) == 0 and "lamp-a started on agent@xmg19, after " in capsys.readouterr().out
    assert queue.Wait("b").run([]) == 1 and capsys.readouterr().out == "lamp-b did not start on agent@xmg19, exit 7:\nno such setup\n\n"
    assert not (home / "queue/open").exists(), "nothing is left for the service to do"


def test_a_machine_that_turns_a_worker_away_is_asked_no_more_until_the_next_look(home: Path, machines: Callable) -> None:
    put(item("a"), item("b"))
    starts = machines([PC, XMG], queue.FULL, queue.FULL)
    assert queue.one_look() == queue.load()
    assert starts == [("a", "agent@xmg19"), ("a", "agent@pc")]
    assert [one.name for one in queue.load().waiting] == ["dispatch-lamp-a", "dispatch-lamp-b"] and queue.load().starting == {}
    assert (home / "queue/open").exists()


def test_a_laptop_that_falls_asleep_during_a_start_holds_up_nobody_else(home: Path, machines: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    put(item("a", source=FAR), item("c", source=FAR), item("b"))
    starts, asked = machines([XMG], 0), []
    monkeypatch.setattr(queue, "over_ssh", lambda to, words, *_, **__: asked.append((to, words[1:3])) or (queue.NO_SSH, ""))
    monkeypatch.setattr(hosts, "machines", lambda: [])
    queue.one_look()
    assert (asked, starts) == ([(FAR, ["start", A])], [("b", "agent@xmg19")]) and [one.name for one in queue.load().waiting] == [A, C]


def test_a_worker_no_machine_could_take_leaves_with_what_it_lacked(home: Path, machines: Callable, capsys: pytest.CaptureFixture[str]) -> None:
    put(item("a", needs=("gpu",)))
    machines([XMG])
    queue.one_look()
    assert queue.Wait("a").run([]) == 1
    assert capsys.readouterr().out == "lamp-a left the queue: no machine could ever take it: none on account personal offers gpu\n"


@pytest.mark.parametrize(("said", "starts_now", "left_waiting"), [
    pytest.param("started", ["b"], [], id="it started"),
    pytest.param("not", ["a"], [B], id="it did not, and starts"),
    pytest.param("starting", ["b"], [A], id="its spawn is still at it: the next one goes past"),
    pytest.param(None, ["b"], [A], id="its machine does not answer: the next one goes past"),
])
def test_a_start_that_was_cut_off_is_made_once(home: Path, machines: Callable, monkeypatch: pytest.MonkeyPatch, said: str | None, starts_now: list[str], left_waiting: list[str]) -> None:
    with queue.changing() as change:
        change.to(waiting(item("a"), item("b"), starting={A: queue.Start("agent@xmg19", time.time() - 100, 7)}, number=9))
    starts, asked = machines([PC], 0), []
    monkeypatch.setattr(queue, "ask", lambda *start: asked.append(start) or said)
    queue.one_look()
    assert [name for name, _ in starts] == starts_now and [one.name for one in queue.load().waiting] == left_waiting
    assert asked[0][0] == "agent@xmg19" and asked[0][1][:4] == [HERE, "7", "7", A] and 102 <= int(asked[0][1][4]) < 160


def test_each_start_has_a_higher_number_and_says_which_are_settled(home: Path, machines: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    given = []
    ahead = int(time.time()) + 1000  # as the clock said before it was set back
    put(item("a"), item("b"), item("c"))
    machines([PC])
    monkeypatch.setattr(queue, "start", lambda one, target, number, lock: given.append(number.split()) or (queue.NO_SSH if one.name == A else 0, ""))
    monkeypatch.setattr(queue, "ask", lambda *_: None)
    before = int(time.time())
    queue.one_look()
    first = int(given[0][1])
    assert before <= first <= time.time() and given[0] == [HERE, str(first), str(first)]
    with queue.changing() as change:
        change.to(replace(change.state, number=ahead))
    queue.one_look()
    assert given[1] == [HERE, str(ahead + 1), str(first)], "a's is not known yet"
    assert queue.Drop("a").run([]) == 0
    queue.one_look()
    assert given[2] == [HERE, str(ahead + 2), str(ahead + 2)]


# --- the commands


def test_a_worker_is_added_once_and_dropped_by_the_end_of_its_name(home: Path, machines: Callable, capsys: pytest.CaptureFixture[str]) -> None:
    machines([reads("agent@xmg19", offers=("gpu",))])
    add = queue.Add("dispatch-lamp-hub", needs=("gpu",))
    assert add.run(["start", "{}"]) == 0 and capsys.readouterr().out == "lamp-hub is number 1 in the queue; `queue` shows what it waits for\n"
    assert add.run(["start", "{}"]) == 1 and len(queue.load().waiting) == 1
    assert queue.Wait("hub", deadline=0).run([]) == 5
    assert queue.Drop("hub").run([]) == 0 and queue.Drop("hub").run([]) == 1
    assert queue.Wait("hub").run([]) == 1 and capsys.readouterr().out == "lamp-hub was taken out of the queue\n"
    assert queue.Wait("nosuch").run([]) == queue.Wait("hub", now=True).run([]) == 3
    assert add.run(["start", "{}"]) == 0, "one that left may come back"


@pytest.mark.parametrize(("asked", "readings", "says"), [
    pytest.param({"harness": "agy"}, [reads("agent@xmg19", harnesses=NO_AGY), reads(HERE, account=None, harnesses={"agy": NOT_ISOLATED})],
                 f"no machine can run a worker on agy: agent@xmg19: {SIGNED_OUT}; {HERE}: {NOT_ISOLATED}", id="its model runs nowhere"),
    pytest.param({"needs": ("gpu",)}, [XMG], "no machine could ever take it: none on account personal offers gpu", id="what it needs is nowhere"),
    pytest.param({"account": "work"}, [XMG], "no machine runs workers on account work (have: helferline personal)", id="its account is no machine's"),
    pytest.param({"harness": "agy"}, [reads("agent@xmg19", harnesses=NO_AGY), reads("agent@pc", state="unreachable")], None, id="one that is away may run it"),
])
def test_a_worker_no_machine_takes_is_refused_as_it_is_asked_for(
        listed: Callable, machines: Callable, capsys: pytest.CaptureFixture[str], asked: dict, readings: list, says: str | None) -> None:
    listed(workers=[{"user": "agent", "account": "personal"}, {"user": "hl", "account": "helferline"}, {"user": "max", "account": None}])
    machines(readings)
    code = queue.Add("dispatch-lamp-hub", **asked).run(["start", "{}"])
    assert (code, capsys.readouterr().err) == ((1, f"queue: lamp-hub is not taken: {says}\n") if says else (0, ""))
    assert [(one.name, one.harness) for one in queue.load().waiting] == ([] if says else [("dispatch-lamp-hub", "agy")])


def test_one_that_starts_is_not_dropped_and_a_name_that_fits_two_is_refused(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with queue.changing() as change:
        change.to(waiting(item("hub"), starting=(starting := {"dispatch-lamp-hub": queue.Start("agent@pc", 1100)})))
    with queue.starting_here():
        assert queue.Drop("hub").run([]) == 1 and "hub is starting" in capsys.readouterr().err
    with queue.changing() as change:
        change.to(replace(change.state, waiting=(*change.state.waiting, item("later"))))
    assert queue.Drop("later").run([]) == 0 and queue.load().starting == starting, "another that goes leaves its start alone"
    with pytest.raises(SystemExit):
        queue.known("hub", {"dispatch-lamp-hub", "dispatch-barn-hub"})
    assert "hub may be dispatch-barn-hub or dispatch-lamp-hub" in capsys.readouterr().err


def test_a_move_reaches_the_machines_and_is_taken_back_once_it_is_over(
        home: Path, machines: Callable, told: list, capsys: pytest.CaptureFixture[str]) -> None:
    training = reads("agent@pc", runs=("dispatch-yapit-training",))
    put(item("a"), item("b"))
    machines([training, XMG], 0)
    assert queue.Hold(("a", "b"), until="training").run([]) == 0
    assert capsys.readouterr().out == "hold   lamp-a until yapit-training is over\nhold   lamp-b until yapit-training is over\n"
    held = {"first": [], "held": {A: "yapit-training is over", B: "yapit-training is over"}}
    queue.one_look()
    assert sorted(told) == [("agent@pc", held), ("agent@xmg19", held)]

    told.clear()
    starts = machines([reads("agent@pc", order=held), XMG], 0)
    queue.one_look()
    assert starts == [("a", "agent@pc")]
    assert told == [("agent@pc", NO_ORDER)] and queue.load().held == {}


def test_a_worker_that_runs_can_go_first_and_be_let_go(home: Path, machines: Callable, told: list, capsys: pytest.CaptureFixture[str]) -> None:
    machines([RUNS_A, reads("agent@pc", runs=(B,))])
    assert queue.First(("b", "a")).run([]) == 0 and queue.load().first == (B, A) and (home / "queue/open").exists()
    assert queue.Hold(("a",), until="b").run([]) == 0 and queue.load().first == (B,)
    assert queue.First(("a",)).run([]) == 0 and (queue.load().first, queue.load().held) == ((A, B), {})
    capsys.readouterr()
    assert queue.Go(("a", "b")).run([]) == 0 and capsys.readouterr().out == "no move stands\n"
    assert queue.load() == queue.State(writes=queue.load().writes, led=queue.load().led) and not (home / "queue/open").exists()


def test_a_worker_that_started_first_goes_on_going_first(home: Path, machines: Callable, told: list) -> None:
    put(item("a"))
    machines([XMG])
    queue.First((A,)).run([])
    for readings, first in (([XMG], (A,)), ([RUNS_A], (A,)), ([XMG], ())):
        machines(readings, 0)
        queue.one_look()
        assert queue.load().first == first


@pytest.mark.parametrize(("move", "says"), [
    (queue.First(("nosuch",)), "no worker nosuch waits or runs (have: lamp-a lamp-b)"),
    (queue.Hold(("a",), until="nosuch"), "no worker nosuch waits or runs (have: lamp-a lamp-b)"),
    (queue.Hold(("a",), until="a"), "lamp-a would wait for itself"),
    (queue.Hold(("b",), until="a"), "lamp-b would wait for itself"),
    (queue.Hold(("a",), until="w/lamp"), "--until takes a worker or a time"),
    (queue.Hold(("w/barn",), until="b"), f"no worker was asked for in w/barn (have: {LAMP})"),
    (queue.Hold(("max@barn:/w/lamp",), until="b"), "no worker was asked for in max@barn:/w/lamp"),
    (queue.First(("w/lamp",)), "no worker w/lamp waits or runs"),
    (queue.Hold((), until="b"), "a move takes the workers it is for"),
    (queue.Only(("b",), on="xmg19"), "no worker b waits (have: lamp-a)"),
    (queue.Only(("a",), on="barn"), "no machine barn runs workers (have: xmg19)"),
], ids=["nobody", "until nobody", "itself", "in a circle", "until a checkout", "no such checkout", "a checkout on no listed machine",
        "a checkout does not go first", "for nobody", "it runs already", "no such machine"])
def test_a_move_that_cannot_hold_is_refused(home: Path, machines: Callable, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                                            move: object, says: str) -> None:
    put(item("a"))
    machines([reads("agent@xmg19", runs=(B,))])
    monkeypatch.setattr(hosts, "machines", lambda: [{"name": "xmg19", "workers": [{"user": "agent"}]}, {"name": "phone"}])
    queue.Hold(("a",), until="b").run([])
    before = queue.load()
    with pytest.raises(SystemExit) as refused:
        move.run([])
    assert refused.value.code == 2 and says in capsys.readouterr().err and queue.load() == before


def test_a_worker_is_tied_to_a_machine_until_it_is_let_go(home: Path, machines: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    put(item("a"))
    machines([PC, XMG])
    monkeypatch.setattr(hosts, "machines", lambda: [{"name": "pc", "workers": [{"user": "agent"}]}])
    assert queue.Only(("a",), on="pc").run([]) == 0 and queue.load().only == {A: "pc"}
    assert queue.Go(("a",)).run([]) == 0 and queue.load().only == {}


def test_a_hold_until_a_time_ends_the_next_time_the_clock_shows_it(home: Path, machines: Callable) -> None:
    put(item("a"))
    machines([XMG])
    queue.Hold(("a",), until="07:30").run([])
    end = queue.load().held[A]
    assert 0 < end - time.time() <= 86400 and time.strftime("%H:%M", time.localtime(end)) == queue.load().until(A) == "07:30"


def held_now(told: list) -> dict[str, str]:
    """What the machines hear of the holds at the next look."""
    told.clear()
    queue.one_look()
    return told[-1][1]["held"] if told else {}


def test_a_checkout_is_held_with_every_worker_it_asked_for_and_will(home: Path, machines: Callable, told: list, capsys: pytest.CaptureFixture[str]) -> None:
    put(item("a"), item("c", at="/w/other/lamp"))
    starts = machines([XMG], 0)
    queue.one_look()
    assert starts == [("a", "agent@xmg19")]
    machines([reads("agent@xmg19", runs=(A, "dispatch-lamp-by-hand"), room="it is full")])
    capsys.readouterr()
    assert queue.Hold(("w/lamp",), until="c").run([]) == 0
    assert capsys.readouterr().out == f"hold   all of {LAMP} until lamp-c is over\n"
    put(*queue.load().waiting, item("b"), state=queue.load())
    both = {A: "lamp-c is over", B: "lamp-c is over"}
    assert held_now(told) == both, "the one that runs, and the one asked for since"

    starts = machines([XMG], 0)
    assert held_now(told) == both, "the first between two rounds too: its next one asks the machine alone"
    assert starts == [("c", "agent@xmg19")]
    starts = machines([reads("agent@xmg19", runs=(C,))])
    assert held_now(told) == both and starts == []
    starts = machines([XMG], 0)
    assert held_now(told) == {} and queue.load().held == {} and starts == [("b", "agent@xmg19")], "the hold is over with what it waited for"


def test_a_checkout_can_be_held_until_a_worker_of_its_own_is_over(home: Path, machines: Callable, told: list) -> None:
    put(item("a"), item("b"))
    starts = machines([XMG], 0)
    queue.Hold(("w/lamp",), until="b").run([])
    assert held_now(told) == {A: "lamp-b is over"} and starts == [("b", "agent@xmg19")]


def test_one_worker_of_a_held_checkout_can_be_let_past(home: Path, machines: Callable, told: list) -> None:
    put(item("a"), item("b"))
    machines([reads("agent@xmg19", room="it is full")])
    queue.First(("b",)).run([])
    queue.Hold(("/w/lamp",), until="07:30").run([])
    assert queue.load().first == () and held_now(told).keys() == {A, B}, "a hold made later holds the one that went first"
    queue.First(("b",)).run([])
    assert held_now(told).keys() == {A}
    queue.Hold(("a",), until="b").run([])
    assert queue.Go(("a", "b")).run([]) == 0 and held_now(told) == {A: "07:30", B: "07:30"}, "without a move of its own each is held with its checkout"
    assert queue.Go(("w/lamp/",)).run([]) == 0 and queue.load().held == {}


def test_a_checkout_that_asked_for_nothing_yet_is_held_by_its_full_name(home: Path, machines: Callable, told: list, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    machines([XMG])
    monkeypatch.setattr(hosts, "machines", lambda: [{"name": "laptop"}])
    assert queue.Hold((f"{FAR}:/w/barn",), until="07:30").run([]) == 0
    said = capsys.readouterr()
    assert (said.out, said.err) == (f"hold   all of {FAR}:/w/barn until 07:30\n", f"queue: no worker was asked for in {FAR}:/w/barn yet\n")
    queue.one_look()
    assert queue.Hold(("w/barn",), until="08:30").run([]) == 0 and queue.load().until(f"{FAR}:/w/barn") == "08:30"


def test_the_order_is_given_again_while_a_start_takes_long(home: Path, machines: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    put(item("a"), item("b"))
    machines([RUNS_C := reads("agent@xmg19", runs=(C,))])
    told, heard = [], threading.Event()

    def tell(target: str, order: dict) -> None:
        told.append(order["held"])
        if sum(C in held for held in told) == 2:
            heard.set()

    def slow(one, target: str, number: str, lock: int) -> tuple[int, str]:
        assert queue.Hold(("c",), until="07:30").run([]) == 0
        assert queue.First(("a",)).run([]) == 0
        assert heard.wait(120), "the hold made meanwhile was not told again and again"
        return 0, ""
    monkeypatch.setattr(queue, "tell", tell)
    monkeypatch.setattr(queue, "LOOK", 0.01)
    monkeypatch.setattr(queue, "start", slow)
    queue.Hold(("b",), until="c").run([])
    queue.one_look()
    assert told[0] == {B: "lamp-c is over"} and told[-1] == {B: "lamp-c is over", C: "07:30"}, "a move made meanwhile among them"
    assert [one.name for one in queue.load().waiting] == [B] and queue.load().held.keys() == {B, C} and RUNS_C.runs == [C]


def test_a_move_outlasts_a_look_its_worker_started_during(home: Path, machines: Callable, told: list, monkeypatch: pytest.MonkeyPatch) -> None:
    put(item("a"), item("b"), item("c"))
    machines([XMG])
    queue.First(("a",)).run([])
    queue.Hold(("b",), until="a").run([])
    queue.Hold(("c",), until="09:00").run([])

    def starts_meanwhile() -> list:
        queue.leave(A, queue.Ended(400, 0, "lamp-a started on agent@xmg19", "agent@xmg19"))
        return [XMG]
    monkeypatch.setattr(queue, "look", starts_meanwhile)
    queue.one_look()
    assert queue.load().first == (A,) and queue.load().held[B] == A
    monkeypatch.setattr(queue, "look", lambda: [reads("agent@xmg19", runs=(A,))])
    queue.one_look()
    assert queue.load().first == (A,) and queue.load().held[B] == A
    monkeypatch.setattr(queue, "look", lambda: [reads("agent@xmg19", room="it is full")])
    queue.one_look()
    assert queue.load().first == () and queue.load().held.keys() == {C}


def test_a_queue_written_while_one_held_every_worker_is_read_on(home: Path) -> None:
    put(item("a"), item("b"))
    said = json.loads((home / "queue/state.json").read_text())
    old = {key: said[key] for key in ("ended", "first", "only", "seen")} | {
        "held": {B: A}, "starting": [A, "agent@xmg19"], "waiting": [{key: value for key, value in one.items() if key not in ("by", "harness")} for one in said["waiting"]]}
    (home / "queue/state.json").write_text(json.dumps(old))
    now = queue.load()
    assert now.waiting == (replace(item("a"), by=()), replace(item("b"), by=())) and now.held == {B: A} and now.starting == {A: queue.Start("agent@xmg19", item("a").asked)}
    (home / "queue/state.json").write_text(json.dumps(old | {"starting": None}))
    assert queue.load().starting == {} and queue.load().line == queue.Line()


def test_a_move_ends_none_by_what_the_machines_said_before_a_start(home: Path, machines: Callable) -> None:
    with queue.changing() as change:
        change.to(waiting(item("b"), item("c"), held={B: A}, seen={A: "agent@xmg19"}))
    machines([XMG])  # read before a started there
    queue.First(("c",)).run([])
    assert queue.load().held == {B: A}


def test_which_checkout_asked_for_a_worker_is_known_for_a_month() -> None:
    ran = waiting(ended={A: queue.Ended(0, 0, "", "", LAMP)})
    after = lambda days: queue.left(ran, B, queue.Ended(days * 86400, 0, "")).checkouts
    assert (after(29), after(31)) == ({A: LAMP}, {})


# --- what a reader sees


def test_the_view_shows_each_machine_and_what_each_worker_waits_for(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hosts.time, "time", lambda: 6000)
    busy = reads("agent@xmg19", runs=("dispatch-lamp-hub",), room="2 heavy runs wait here already",
                 now=[{"label": "make test", "project": "lamp", "of": "dispatch-lamp-hub", "since": 5400, "holds": 3.0}])
    state = waiting(item("a"), item("later"), starting={A: queue.Start("agent@pc", 1100)})
    readings = [busy, reads("agent-hl@xmg19", account="helferline", runs=("dispatch-barn-x", "dispatch-barn-y")), reads("max@laptop", state="unreachable")]
    assert queue.as_text(state, readings, False, 1120).splitlines()[:-1] == [
        "xmg19     6 processes on 12 threads   10.0G of 24G held   3 workers   takes no worker: 2 heavy runs wait here already",
        "            heavy now   make test of lamp-hub, for 10 min, 3G held",
        "laptop    unreachable",
        "",
        "waiting to start",
        "  1  lamp-a       2 min   starting on agent@pc",
        "  2  lamp-later   2 min   xmg19: 2 heavy runs wait here already; laptop: unreachable",
        ""]
    said = queue.as_data(state, readings, True)
    assert (said["runs"], said["starting"], [one["why"] for one in said["waiting"]]) == (
        True, {A: "agent@pc"}, ["starting on agent@pc", "xmg19: 2 heavy runs wait here already; laptop: unreachable"])
    ran = replace(state, ended={one: queue.Ended(0, 0, "", "", "max@pc:/w/barn") for one in ("dispatch-barn-x", "dispatch-barn-gone")}, held={"max@pc:/w/barn": A})
    said = queue.as_data(ran, readings, True)
    assert said["checkouts"] == {LAMP: [A, "dispatch-lamp-later"], "max@pc:/w/barn": ["dispatch-barn-x"]} and said["held"] == {"max@pc:/w/barn": "lamp-a is over"}
    moved = replace(state, first=("dispatch-lamp-later",), only={A: "pc"})
    assert queue.as_text(moved, readings, True, 1120).splitlines()[-6:] == [
        "  1  lamp-later   2 min   xmg19: 2 heavy runs wait here already; laptop: unreachable", "  2  lamp-a       2 min   starting on agent@pc",
        "", "moves", "  first  lamp-later", "  only   lamp-a on pc"]
    assert queue.as_text(queue.State(), [XMG], False, 0).endswith("\nnothing waits to start")
    monkeypatch.setattr(hosts.time, "localtime", time.gmtime)
    assert queue.machine_lines([reads(FAR, by_word=True, open_until=1798664400)])[0].endswith("has room for a worker; open for work until 21:00")


# --- the command


@pytest.fixture
def listed(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Path]:
    """Writes the machines list, with this machine keeping the queue unless told otherwise."""
    monkeypatch.setattr(hosts, "MACHINES", home / "machines.json")
    monkeypatch.delenv("QUEUE_HERE", raising=False)

    def write(**keeper: str) -> Path:
        machines = [{"name": os.uname().nodename, "ssh": "self", "queue": str(BIN / "queue"), **keeper}, {"name": "laptop", "ssh": "lap"}]
        hosts.MACHINES.write_text(json.dumps(machines))
        return home
    return write


def test_the_command_acts_on_the_queues_machine_and_goes_there_from_any_other(
        listed: Callable, monkeypatch: pytest.MonkeyPatch, in_process: Callable, machines: Callable) -> None:
    went = []
    # As an order under the lead known here, whose words come before the command's own.
    order = lambda command: [command[-2], shlex.join(shlex.split(command[-1])[shlex.split(command[-1]).index("--") + 1:])]  # noqa: E731
    monkeypatch.setattr(queue.subprocess, "call", lambda command, **_: went.append(order(command)) or 255)
    machines([XMG])
    assert in_process(queue.main).returncode == 4, "no list"
    listed()
    assert "nothing waits to start" in in_process(queue.main).stdout and json.loads(in_process(queue.main, "--json").stdout)["waiting"] == []
    assert in_process(queue.main, "add", "dispatch-lamp-a").returncode == 2 and went == []

    listed(name="faraway", ssh="faraway")
    gone = in_process(queue.main, "first", "a")
    assert (gone.returncode, gone.stderr) == (255, "queue: faraway, which keeps the order, does not answer\n")
    at = f"{BIN / 'queue'}"
    assert went == [["faraway", f"env QUEUE_HERE=1 {at} first a"]]
    # On its own machine, a user whose it is not goes to the one whose it is.
    listed(queue="/nowhere/queue")
    in_process(queue.main, "wait", "a")
    assert went.pop() == ["self", "env QUEUE_HERE=1 /nowhere/queue wait a"]
    listed(name="faraway", ssh="faraway")
    in_process(queue.main, "wait", "a")
    assert went[1:] == [["faraway", f"env QUEUE_HERE=1 {at} wait a"]]
    monkeypatch.setattr(queue.subprocess, "call", lambda command, **_: 5)
    assert in_process(queue.main, "wait", "a").returncode == 5
    monkeypatch.setenv("QUEUE_HERE", "1")
    assert in_process(queue.main, "wait", "a").returncode == 3 and len(went) == 2, "one that came over ssh goes no further"


@pytest.mark.parametrize(("keeper", "code", "out", "err"), [
    ((1, "", "Traceback\nKeyError: 'line'\n"), 0, "lamp-a started\n", "queue: faraway, which keeps the order, fails: KeyError: 'line'\n"),
    ((127, "", "env: /mx/bin/queue: No such file or directory\n"), 0, "lamp-a started\n",
     "queue: faraway, which keeps the order, fails: env: /mx/bin/queue: No such file or directory\n"),
    ((255, "", "ssh: no route\n"), 0, "lamp-a started\n", ""),
    ((1, "lamp-a did not start\n", ""), 1, "lamp-a did not start\n", ""),
], ids=["it dies", "it has no queue", "it is silent", "it says that the start failed"])
def test_a_wait_for_one_that_left_here_is_answered_here_where_the_keeper_fails(
        listed: Callable, monkeypatch: pytest.MonkeyPatch, in_process: Callable, keeper: tuple[int, str, str], code: int, out: str, err: str) -> None:
    listed(name="faraway", ssh="faraway")
    put(item("a"))
    queue.leave(A, queue.Ended(time.time(), 0, "lamp-a started"))
    monkeypatch.setattr(queue.subprocess, "run", lambda words, **_: subprocess.CompletedProcess(words, *keeper))
    done = in_process(queue.main, "wait", "a")
    assert (done.returncode, done.stdout, done.stderr) == (code, out, err)


@pytest.mark.parametrize("then", ["attic", "faraway"])
@pytest.mark.parametrize("left_here", [True, False])
def test_a_command_refused_under_a_lead_that_is_over_goes_to_the_machine_that_leads_now(listed: Callable, monkeypatch: pytest.MonkeyPatch, in_process: Callable, left_here: bool, then: str) -> None:
    listed(name="faraway", ssh="faraway")
    hosts.MACHINES.write_text(json.dumps([*json.loads(hosts.MACHINES.read_text()), {"name": "attic", "ssh": "attic", "queue": "/mx/bin/queue"}]))
    if left_here:
        put(item("a"))
        queue.leave(A, queue.Ended(time.time(), 0, "lamp-a started"))
    monkeypatch.setattr(queue.leading, "hear", lambda lead: queue.leading.write("heard", " ".join(lead.words)))
    monkeypatch.setattr(queue, "ask_around", lambda: queue.leading.hear(queue.leading.Lead(4, then, "faraway")))
    queue.leading.hear(queue.leading.Lead(3, "faraway", "attic"))
    went, under = [], []

    def answers(words: list[str], **_: object) -> subprocess.CompletedProcess:
        went.append(words[-2])
        order = shlex.split(words[-1])
        under.append(order[order.index("--") - 3:order.index("--")])
        return subprocess.CompletedProcess(words, *((94, "", f"lead=4 {then} faraway\n") if len(went) == 1 else (0, "from attic\n", "")))
    monkeypatch.setattr(queue.subprocess, "run", answers)
    monkeypatch.setattr(queue.subprocess, "call", lambda words: answers(words).returncode)
    assert in_process(queue.main, "wait", "a").returncode == 0 and went == ["faraway", then]
    assert under == [["3", "faraway", "attic"], ["4", then, "faraway"]], "the lead it orders under"


def test_a_worker_in_doubt_starts_once_each_machine_has_said_that_it_did_not_start_there(home: Path, machines: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    put(item("a"), state=queue.State(doubts={A: ("agent@xmg19", "agent@pc")}, number=5))
    starts, silent = machines([XMG], 0), {"agent@pc"}
    monkeypatch.setattr(queue, "ask", lambda target, start: None if target in silent else "not")
    queue.one_look()
    assert queue.load().doubts == {A: ("agent@pc",)} and starts == []
    assert "pc has not said whether it started there since" in queue.turns(queue.load(), [XMG]).why[A]
    assert queue.made(A, queue.load().waiting[0].asked, "agent@xmg19") == queue.Outcome("unsure", "agent@pc"), "nor where the machine that leads says so"
    silent.clear()
    queue.one_look()
    assert starts == [("a", "agent@xmg19")] and queue.load().doubts == {}


def test_a_leader_that_hears_of_another_as_it_gives_its_order_starts_nothing(home: Path, machines: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hosts, "MACHINES", home / "machines.json")
    listed = [{"name": name, "ssh": "", "queue": str(BIN / "queue")} for name in (os.uname().nodename, "attic")]
    hosts.MACHINES.write_text(json.dumps(listed))
    put(item("a"))
    starts = machines([XMG])
    assert queue.standing() == "leads"
    monkeypatch.setattr(queue, "send_order", lambda _: queue.leading.write("heard", "1 attic pc"))
    queue.one_look()
    assert starts == [] and len(queue.load().waiting) == 1


def test_a_worker_is_started_with_the_ssh_agent_it_was_asked_for_with_while_that_is_there(home: Path) -> None:
    a = item("a", command=("start", "{}", "a b", "chmod +x {} +"))
    (home / "agent").touch()
    asked = ["start", "agent@pc", "a b", "chmod +x {} +"]
    assert queue.words(replace(a, agent=str(home / "agent")), "agent@pc", "me 7 5") == ["env", "QUEUE_START=me 7 5", f"SSH_AUTH_SOCK={home}/agent", *asked]
    assert queue.words(replace(a, agent=str(home / "gone")), "agent@pc", "me 7 5") == ["env", "QUEUE_START=me 7 5", *asked], "the service's own agent stands in for one that is gone"


def test_the_list_says_how_this_user_reaches_a_machine(listed: Callable) -> None:
    listed()
    me = HERE.partition("@")[0]
    assert [queue.address(one) for one in (f"{me}@laptop", f"not-{me}@laptop", f"{me}@barn")] == ["lap", f"not-{me}@laptop", f"{me}@barn"]


def test_the_service_starts_what_waits_until_nothing_is_left(home: Path, monkeypatch: pytest.MonkeyPatch, machines: Callable) -> None:
    monkeypatch.undo()
    monkeypatch.setattr(queue, "DIR", home / "queue")
    monkeypatch.setattr(queue.leading, "DIR", home / "lead")
    monkeypatch.setattr(queue, "highest_start", lambda target: None)
    monkeypatch.setattr(hosts, "MACHINES", home / "none")
    waits, looks = [], iter([[reads("agent@xmg19", room="it is full")], [XMG], [XMG]])
    put(item("a"), item("b"))
    starts = machines([XMG], 0, 0)
    monkeypatch.setattr(queue, "look", lambda: next(looks))
    real = queue.Watch.wait
    # It would return at once for a change, its own writes among them.
    monkeypatch.setattr(queue.Watch, "wait", lambda self, seconds: waits.append((seconds, queue.at_work(), real(self, 0), bool(self.poller.poll(0)))))
    assert not queue.at_work() and not queue.at_work(within=0.1)
    assert queue.Starter().run([]) == 0
    assert (starts, waits, queue.at_work()) == ([("a", "agent@xmg19"), ("b", "agent@xmg19")], [(queue.LOOK, True, "changed", False)], False)


def test_a_second_service_leaves_the_queue_to_the_first(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    put(item("a"))
    monkeypatch.setattr(queue.time, "sleep", lambda seconds: None)
    with open(home / "queue/run.lock", "a") as lock:
        queue.fcntl.flock(lock, queue.fcntl.LOCK_EX)
        assert queue.Starter().run([]) == 0
    assert len(queue.load().waiting) == 1


def test_a_wait_ends_at_the_change_it_waits_for_or_once_nobody_reads_it(home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    put(item("a"))
    ends = iter([lambda: queue.leave(A, queue.Ended(1100, 0, "lamp-a started on agent@pc")), lambda: None])
    seen = queue.Watch(queue.DIR)
    put(item("a"), item("b"))
    assert seen.wait(0) == "changed"
    real = queue.Watch.wait
    monkeypatch.setattr(queue.Watch, "wait", lambda self, seconds: (next(ends)(), real(self, 1))[1])
    assert queue.Wait("a").run([]) == 0 and capsys.readouterr().out == "lamp-a started on agent@pc\n"
    monkeypatch.setattr(queue.Watch, "wait", lambda self, seconds: "nobody reads")
    assert queue.Wait("b").run([]) == 1


def test_a_watch_whose_reader_is_gone_says_so(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reader, writer = os.pipe()
    kept = os.dup(1)
    os.dup2(writer, 1)
    try:
        watch = queue.Watch(queue.DIR)
        os.close(writer)
        os.close(reader)
        assert watch.wait(120) == "nobody reads"
    finally:
        os.dup2(kept, 1)
        os.close(kept)


def test_what_is_dropped_while_the_machines_are_asked_does_not_start(home: Path, machines: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    put(item("a"), item("b"))
    starts = machines([XMG], 0)
    turns = queue.turns

    def dropped_meanwhile(*args: object) -> object:
        now = turns(*args)
        if now.start and now.start[0].name == A:
            queue.Drop("a").run([])
        return now
    monkeypatch.setattr(queue, "turns", dropped_meanwhile)
    queue.one_look()
    assert starts == [("b", "agent@xmg19")]


def test_a_move_nobody_carries_out_says_so(home: Path, machines: Callable, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    put(item("a"))
    machines([XMG])
    monkeypatch.setattr(queue, "at_work", lambda within=0: False)
    assert queue.First(("a",)).run([]) == 0 and "nothing carries this out" in capsys.readouterr().err
    assert queue.Add("dispatch-lamp-b").run(["start"]) == 0 and "nothing starts it" in capsys.readouterr().err


def test_the_machines_are_read_as_hosts_reads_them(listed: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    listed(workers=[{"user": "agent", "account": "personal"}])
    asked, agent = [], f"agent@{os.uname().nodename}"
    monkeypatch.setattr(hosts, "probe", lambda entry, path, *_: asked.append(path) or hosts.Answer({}))
    assert [(r.target, r.state) for r in queue.look()] == [(agent, "unreachable")]
    put(replace(item("a", source=agent), by=("env", "PATH=/its/bin", "/mx/bin/queue")))
    queue.look()
    assert asked == ["", "/its/bin"], "a worker that starts where it was asked for has the PATH it was asked for with"


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_start_that_hangs_or_cannot_run_ends_and_says_so(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(queue, "START_LASTS", 0.3)
    here, lock = replace(item("a"), at=str(home)), os.open(home / "other", os.O_CREAT)
    code, said = queue.start(replace(here, command=("sh", "-c", "echo setting up; sleep 60 & wait")), "agent@pc", "me 1 1", lock)
    assert code == 124 and said.startswith("setting up\nqueue: stopped after 0.3 s\n(")
    code, said = queue.start(replace(here, at=str(home / "gone")), "agent@pc", "me 1 1", lock)
    assert code == 127 and f"No such file or directory: '{home / 'gone'}'" in said


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_start_whose_queue_was_ended_is_still_under_way(home: Path) -> None:
    """What it left running holds the lock, so nobody starts the worker beside it."""
    a = replace(item("a"), at=str(home), command=("sh", "-c", "sleep 60 & echo $! > left"))
    with queue.starting_here() as lock:
        assert queue.start(a, "agent@pc", "me 1 1", lock)[0] == 0
    left = int((home / "left").read_text())
    try:
        with queue.starting_here() as lock:
            assert lock is None
    finally:
        gone = os.pidfd_open(left)
        os.kill(left, signal.SIGKILL)
        select.select([gone], [], [], 120)
        os.close(gone)
    with queue.starting_here() as lock:
        assert lock is not None


@pytest.fixture
def ask(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., str | None]:
    """What became of a start on this machine, in a home of its own."""
    monkeypatch.undo()
    monkeypatch.setenv("HOME", str(home))

    def asked(number: int, settled: int = 0, name: str = A, age: int = 60) -> str | None:
        return queue.ask(HERE, [HERE, str(number), str(settled), name, str(age)])
    return asked


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_start_leaves_its_trace_where_the_queue_looks_for_it(home: Path, ask: Callable) -> None:
    """One that took no number, as an mx from before there were any makes it."""
    scratch = home / ".local/state/dispatch/lamp-main"
    scratch.mkdir(parents=True)
    then = int(time.time()) - 50
    for log in (f"{A}-{then}.log", f"{A}-later-{then}.log", f"{A}.install.log"):
        (scratch / log).touch()
    (scratch / "dispatch-ctl").write_text("read -r _\n")
    spawn = subprocess.Popen(["bash", str(scratch / "dispatch-ctl"), "spawn", "b", "opus"], stdin=subprocess.PIPE)
    try:
        assert ask(1, age=110) == "started" and ask(2, age=10) == "not", "a run of an earlier round says nothing"
        assert ask(3, name=B) == "starting" and ask(4, name="dispatch-barn-b") == "not"
    finally:
        spawn.communicate(b"\n")
    assert ask(3, name=B) == "not"


@pytest.mark.full_path
@pytest.mark.starts_process
@pytest.mark.parametrize("old", [True, False], ids=["an older python3", "no python3"])
def test_a_machine_whose_only_python_of_use_is_uvs_says_what_became_of_a_start(home: Path, ask: Callable, monkeypatch: pytest.MonkeyPatch, old: bool) -> None:
    only = home / "only"
    only.mkdir()
    for name in ("bash", "sh", "env", "cat", "uv"):
        (only / name).symlink_to(shutil.which(name))
    if old:
        (only / "python3").write_text("#!/bin/sh\nexit 1\n")
        (only / "python3").chmod(0o755)
    monkeypatch.setenv("UV_PYTHON_INSTALL_DIR", subprocess.run(["uv", "python", "dir"], env={**os.environ, "HOME": pwd.getpwuid(os.getuid()).pw_dir}, capture_output=True, text=True, check=True).stdout.strip())
    monkeypatch.setenv("PATH", str(only))
    assert ask(1) == "not"


NUMBERS = BIN.parent / "skills/dispatch/start-numbers"


def numbered(*args: object) -> int:
    return subprocess.run([NUMBERS, *map(str, args)], capture_output=True, check=False).returncode


@pytest.mark.full_path
@pytest.mark.starts_process
def test_two_that_come_at_once_with_one_number_are_one_start(home: Path, ask: Callable) -> None:
    for number in range(1, 6):
        came = [subprocess.Popen([NUMBERS, "take", HERE, str(number), "0", str(os.getpid())], stderr=subprocess.DEVNULL) for _ in range(6)]
        assert sorted(one.wait() for one in came) == [0, 1, 1, 1, 1, 1]
    assert ask(5) == "starting" and numbered("begin", HERE, 5) == 0 and ask(5) == "started"


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_start_a_boot_ended_is_given_up_though_its_pid_is_in_use_again(home: Path, ask: Callable) -> None:
    assert numbered("take", HERE, 7, 0, os.getpid()) == 0 and ask(7) == "starting"
    kept = home / ".local/state/mx/starts" / HERE
    kept.write_text(kept.read_text().replace(Path("/proc/sys/kernel/random/boot_id").read_text().strip(), "the-boot-before"))
    assert ask(7) == "not" and numbered("begin", HERE, 7) == 1 and numbered("take", HERE, 7, 0, os.getpid()) == 1
    assert numbered("take", HERE, 8, 0, os.getpid()) == 0, "a later start of the same worker"


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_target_says_nothing_while_it_cannot_keep_its_word(home: Path, ask: Callable) -> None:
    kept = home / ".local/state/mx/starts"
    assert ask(1) == "not"
    kept.chmod(0o500)
    assert ask(2) is None and numbered("take", HERE, 3, 0, os.getpid()) == 1
    kept.chmod(0o700)
    assert numbered("take", HERE, 3, 0, os.getpid()) == 0


# Runs a command as another machine: with that name, and the queue it keeps there. One that is `gone` does not answer, and a
# command on the laptop finds no `uv`, as one over ssh may not.
SSH = """#!/usr/bin/env bash
while [[ $1 == -o* ]]; do [ "$1" != -o ] || shift; shift; done
target=${1#*@}; shift
[ -e "$SCRATCH/$target.gone" ] && exit 255
if [ $# = 0 ]; then echo "no command" >&2; exit 2; fi
[ "$target" = laptop ] && bare="PATH=$BARE;"
exec "$SCRATCH/on" "$target" bash -c "$bare $*"
"""
ON = """#!/usr/bin/env bash
name=$1; shift
exec bwrap --dev-bind / / --unshare-uts --hostname "$name" --setenv QUEUE_DIR "$SCRATCH/$name" --setenv LEAD_DIR "$SCRATCH/$name-lead" "$@"
"""


# `room` there: an order is a line of `<machine>.orders`, and the last one is the order it lists.
ROOM = """#!/usr/bin/env bash
orders=$SCRATCH/$(uname -n).orders
if [ "$1" = order ]; then { cat; echo; } >> "$orders"; exit; fi
order=$(tail -n1 "$orders" 2>/dev/null)
echo "{\\"worker\\": null, \\"first_worker\\": null, \\"now\\": [], \\"next\\": [], \\"order\\": ${order:-null}, \\"running\\": 1, \\"threads\\": 2, \\"most\\": 8, \\"free\\": 8}"
"""


ME = HERE.partition("@")[0]
STARTS = ("--", "sh", "-c", 'echo "$0 $(uname -n) $PWD" >> started', "{}")


class TwoMachines:
    """A keeper and a laptop on this machine, each with the `queue` it is given."""

    def __init__(self, at: Path, keeper: Path, laptop: Path) -> None:
        self.at, self.queues = at, {"keeper": keeper, "laptop": laptop}
        # `hosts` asks each base harness there whether it is signed in, which no worker here needs.
        for name, text in (("ssh", SSH), ("on", ON), ("room", ROOM), ("claude", "#!/bin/sh\nexit 1\n"), ("agy", "#!/bin/sh\nexit 1\n")):
            (at / name).write_text(text)
            (at / name).chmod(0o755)
        self.listed = [{"name": "keeper", "ssh": "keeper", "queue": str(keeper), "workers": [{"user": "agent", "account": "personal"}]},
                       {"name": "laptop", "ssh": "laptop", "workers": [{"user": ME, "account": None, "placement": "last"}]}]
        (at / "machines.json").write_text(json.dumps(self.listed))
        self.env = {**{k: v for k, v in os.environ.items() if "TOKEN" not in k}, "PATH": f"{at}:{os.environ['PATH']}", "SCRATCH": str(at),
                    "MACHINES_FILE": str(at / "machines.json"),
                    "BARE": ":".join([str(at), *(one for one in os.environ["PATH"].split(":") if not (Path(one) / "uv").exists())])}
        (at / "lamp").mkdir()

    def words(self, machine: str, *args: str) -> list:
        return [self.at / "on", machine, self.queues[machine], *args]

    def on(self, machine: str, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(self.words(machine, *args), cwd=self.at / "lamp", env=self.env, capture_output=True, text=True, timeout=120)


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_laptop_has_its_worker_started_in_the_keepers_order_and_by_itself_once_the_keeper_is_gone(tmp_path: Path) -> None:
    """Through the commands, two machines of this one: what is asked for on the laptop starts there, in its directory, by the command
    given, whichever of the two says when, and a wait begun before hears of it at once."""
    two = TwoMachines(tmp_path, BIN / "queue", BIN / "queue")
    on, env = two.on, two.env
    added = on("laptop", "add", "dispatch-lamp-hub", *STARTS)
    assert added.returncode == 0 and "lamp-hub is number 1 in the queue" in added.stdout and "nothing starts it" in added.stderr, added
    waits = subprocess.Popen(two.words("laptop", "wait", "hub", "--deadline", "120"), env=env, stdout=subprocess.PIPE, text=True)
    assert "first  lamp-hub" in on("laptop", "first", "hub").stdout, "a move is the keeper's, from any machine"
    seen = on("laptop")
    assert "lamp-hub" in seen.stdout and "keeper, which keeps the order, last answered at" in seen.stdout, seen
    ran = on("keeper", "run")
    assert ran.returncode == 0, ran
    assert waits.communicate(timeout=150)[0].startswith("lamp-hub started on agent@keeper") and waits.returncode == 0
    assert (tmp_path / "lamp/started").read_text() == f"agent@keeper laptop {tmp_path / 'lamp'}\n"
    orders = [json.loads(line) for line in (tmp_path / "keeper.orders").read_text().splitlines()]
    assert orders == [{"first": ["dispatch-lamp-hub"], "held": {}}, NO_ORDER], "told as it waits, and told again once it is over"

    (tmp_path / "keeper.gone").touch()
    added = on("laptop", "add", "dispatch-lamp-menu", *STARTS)
    assert added.returncode == 0 and "keeper, which keeps the order, does not answer, so this machine starts it itself from " in added.stdout, added
    assert on("laptop", "first", "menu").returncode == 255
    state = json.loads((tmp_path / "laptop/state.json").read_text())
    state["line"]["away"] -= queue.ALONE
    (tmp_path / "laptop/state.json").write_text(json.dumps(state))
    runs = subprocess.Popen(two.words("laptop", "run"), env=env, stderr=subprocess.PIPE, text=True)
    assert on("laptop", "wait", "menu", "--deadline", "120").stdout.startswith(f"lamp-menu started on {ME}@laptop")
    (tmp_path / "keeper.gone").unlink()
    on("laptop")  # which the keeper answers, so the service has nothing left to do
    assert runs.wait(timeout=120) == 0, runs.stderr.read()
    runs.stderr.close()
    assert (tmp_path / "lamp/started").read_text().splitlines()[1:] == [f"{ME}@laptop laptop {tmp_path / 'lamp'}"]
    assert on("keeper", "wait", "menu").stdout.startswith(f"lamp-menu started on {ME}@laptop")

    (tmp_path / "machines.json").write_text(json.dumps(two.listed[1:]))
    assert on("laptop").returncode == 4


RELEASED_1_4 = "80103bb7"  # the last release whose queue dies on a field it does not know, and knows no `harness`


@pytest.mark.full_path
@pytest.mark.starts_process
@pytest.mark.parametrize(("version", "older"), [("the one before", "keeper"), ("the one before", "laptop"), (RELEASED_1_4, "laptop")])
def test_two_versions_order_and_start_a_worker_between_them(tmp_path: Path, version: str, older: str) -> None:
    old = of_version(the_one_before("mx/bin/queue") if version == "the one before" else version, tmp_path / "old") / "bin/queue"
    two = TwoMachines(tmp_path, **{"keeper": BIN / "queue", "laptop": BIN / "queue", older: old})
    two.on("keeper", "add", "dispatch-lamp-menu", *STARTS)
    added = two.on("laptop", "add", "dispatch-lamp-hub", *STARTS)
    assert "lamp-hub is number 2 in the queue" in added.stdout, added
    assert [one["name"] for one in json.loads(two.on("laptop", "--json").stdout)["waiting"]] == ["dispatch-lamp-menu", "dispatch-lamp-hub"], "the keeper's list"
    ran = two.on("keeper", "run")
    assert ran.returncode == 0 and (tmp_path / "lamp/started").read_text().splitlines() == [
        f"agent@keeper {machine} {tmp_path / 'lamp'}" for machine in ("keeper", "laptop")], ran
    for machine in ("keeper", "laptop"):
        assert two.on(machine, "wait", "hub").stdout.startswith("lamp-hub started on agent@keeper")


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_worker_waits_for_a_keeper_too_old_to_take_it(tmp_path: Path) -> None:
    two = TwoMachines(tmp_path, of_version(RELEASED_1_4, tmp_path / "old") / "bin/queue", BIN / "queue")
    died = "TypeError: Item.__init__() got an unexpected keyword argument 'harness'"
    added = two.on("laptop", "add", "dispatch-lamp-hub", *STARTS)
    assert added.returncode == 0 and f"takes it; now it fails at that: {died}" in added.stdout, added
    seen = json.loads(two.on("laptop", "--json").stdout)
    assert seen["keeper"]["failed"] == died and [one["name"] for one in seen["waiting"]] == ["dispatch-lamp-hub"]
