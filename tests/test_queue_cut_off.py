"""The queue over several machines whose lines to each other come and go: what a machine cut off from the keeper does with the
workers asked for on it, and that no worker starts twice whatever is lost, and when.

pc keeps the order, and the laptop asks for workers too. mx/bin/queue runs as each of them in turn, in a directory of its own;
stood in for are the clock, ssh, what a machine answers, and what a start does there, which `Fleet` holds and counts.
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from check import BIN, bin_module

queue = bin_module("queue", "queue_cut_off")
hosts = queue.hosts
PC, LAPTOP = "max@pc", "max@laptop"
MACHINES = [{"name": "pc", "ssh": "pc", "queue": "/mx/bin/queue", "workers": [{"user": "agent"}]}, {"name": "laptop", "ssh": "laptop"}, {"name": "xmg19"}]
TARGETS = {"agent@xmg19": "personal", "agent@pc": "personal", LAPTOP: None}  # each with its account
ON = {PC: ("a", "b", "c"), LAPTOP: ("x", "y", "z")}  # the workers asked for on each


class Crash(Exception):
    """The process that made a start is gone in the middle of it."""


def machine(user_at: str) -> str:
    return user_at.partition("@")[2]


class Fleet:
    """The machines as they are, whatever each knows of the others."""

    def __init__(self, at: Path, patch: pytest.MonkeyPatch) -> None:
        self.dir, self.now, self.me = at, 1_800_000_000.0, PC
        self.down: set[frozenset[str]] = set()  # the lines that are, each by its two machines
        self.full: set[str] = set()
        self.runs: list[tuple[str, str, float]] = []  # each worker that runs: its name, where, since when
        self.began: list[tuple[str, str, float]] = []  # every one that ever did
        self.spawning: list[tuple[tuple[str, float], str]] = []  # a start whose line was lost and that is still at it there
        self.made: Counter[tuple[str, float]] = Counter()  # how often each worker asked for has started
        self.by_itself: list[str] = []  # those the laptop started without being told to
        self.failed: set[tuple[str, float]] = set()
        self.calls: list[str] = []  # what one machine ran on another
        self.fates: list[str] = []  # what becomes of the next starts, `runs` once they are used up
        self.losses: list[str] = []  # what becomes of the next calls to another machine
        self.told_to = False
        self.locked = False  # whether pc answers and reaches nobody, as with its ssh key locked
        self.stays_down = False  # whether a line lost in a start is down from then on
        patch.setattr(queue, "time", SimpleNamespace(time=lambda: self.now, strftime=time.strftime, localtime=time.localtime, monotonic=time.monotonic))
        patch.setattr(hosts, "here", lambda: self.me)
        patch.setattr(hosts, "machines", lambda: MACHINES)
        patch.setattr(queue, "elsewhere", lambda: None if self.me == PC else MACHINES[0])
        patch.setattr(queue, "at_work", lambda within=0: True)
        patch.setattr(queue, "tell", lambda target, order: None)
        patch.setattr(queue, "order_kept", contextlib.nullcontext)
        for name in ("look", "start", "traces", "over_ssh"):
            patch.setattr(queue, name, getattr(self, name))

    @contextlib.contextmanager
    def as_(self, who: str) -> Iterator[None]:
        before, self.me = self.me, who
        queue.DIR = self.dir / machine(who)
        try:
            yield
        finally:
            self.me = before
            queue.DIR = self.dir / machine(before)

    def reaches(self, target: str) -> bool:
        if self.me == PC and self.locked:
            return target == PC
        return machine(self.me) == machine(target) or frozenset((machine(self.me), machine(target))) not in self.down

    def look(self) -> list:
        def reading(target: str, account: str | None):
            up = self.reaches(target)
            why = "it is full" if target in self.full else None
            room = {"worker": why, "first_worker": why, "now": [], "next": [], "running": 1, "threads": 12, "most": 24.0, "free": 14.0, "order": None}
            return hosts.Reading(target, machine(target), account, True, "up" if up else "unreachable", None, None, [], None, None, 1.0, [], None, None,
                                 [name for name, on, _ in self.runs if on == target] if up else [], room if up else None)
        return [reading(*one) for one in TARGETS.items()]

    def begins(self, ask: tuple[str, float], target: str) -> None:
        self.made[ask] += 1
        self.runs.append((ask[0], target, self.now))
        self.began.append((ask[0], target, self.now))

    def start(self, item, target: str, lock: int) -> tuple[int, str]:
        assert item.source == self.me, "a worker starts from where it was asked for"
        if self.me == LAPTOP and not self.told_to:
            self.by_itself.append(item.name)
        ask, fate = (item.name, item.asked), self.fates.pop(0) if self.fates else "runs"
        self.now += 5
        if not self.reaches(target):
            return queue.NO_SSH, "no line"
        if fate in ("runs", "the line is lost after", "the starter is gone after"):
            self.begins(ask, target)
        if fate == "the line is lost, and it is still at it":
            self.spawning.append((ask, target))
        if self.stays_down and "line is lost" in fate and machine(self.me) != machine(target):
            self.down.add(frozenset((machine(self.me), machine(target))))
        if fate.startswith("the starter is gone"):
            raise Crash
        if fate == "it fails":
            self.failed.add(ask)
        return {"runs": 0, "it is full": queue.FULL, "it fails": 7}.get(fate, queue.NO_SSH), "said"

    def traces(self, target: str, name: str) -> dict[str, list[str]]:
        if not self.reaches(target):
            return {}
        return {"looked": ["1"], "began": [str(int(self.now - at)) for one, on, at in self.began if (one, on) == (name, target)],
                "spawns": [f"lamp-main {ask[0].removeprefix('dispatch-lamp-')}" for ask, on in self.spawning if on == target]}

    def over_ssh(self, to: str, words: list[str], given: str = "", within: float = 60) -> tuple[int, str]:
        there, loss = LAPTOP if "laptop" in to else PC, self.losses.pop(0) if self.losses else ""
        said = words[next(at for at, word in enumerate(words) if word.endswith("mx/bin/queue")) + 1:]
        self.calls.append(said[0])
        if not self.reaches(there) or loss == "before":
            return queue.NO_SSH, ""
        out, stdin = io.StringIO(), sys.stdin
        sys.stdin, self.told_to = io.StringIO(given), True
        try:
            with self.as_(there), contextlib.redirect_stdout(out):
                queue.Told().run([]) if said[0] == "told" else queue.Order(said[1], float(said[3]), said[5]).run([])
        except Crash:
            return 1, ""
        finally:
            sys.stdin, self.told_to = stdin, False
        return (queue.NO_SSH, "") if loss == "after" else (0, out.getvalue())

    # What a user or a service does on a machine.

    def add(self, on: str, name: str) -> tuple[int, str]:
        said = io.StringIO()
        with self.as_(on), contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            return queue.Add(f"dispatch-lamp-{name}").run(["start", "{}"]), said.getvalue()

    def looks(self, on: str) -> None:
        with self.as_(on), contextlib.suppress(Crash):
            queue.one_look()

    def waits(self, on: str) -> list[str]:
        with self.as_(on):
            return [one.name.removeprefix("dispatch-lamp-") for one in queue.load().order]

    def asks(self, on: str) -> set[tuple[str, float]]:
        with self.as_(on):
            return {(one.name, one.asked) for one in queue.load().waiting}

    def why(self, on: str) -> dict[str, str]:
        with self.as_(on):
            return {name.removeprefix("dispatch-lamp-"): why for name, why in queue.turns(queue.load(), self.look()).why.items()}

    def cut(self, *lines: tuple[str, str]) -> None:
        self.down = {frozenset(line) for line in lines}


@pytest.fixture
def fleet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fleet:
    monkeypatch.setattr(queue, "DIR", tmp_path / "pc")
    monkeypatch.chdir(tmp_path)
    return Fleet(tmp_path, monkeypatch)


# --- whatever is lost, and when

LOSS = st.sampled_from(["", "", "before", "after"])
# Weighted to the starts that got there though the starter cannot know: those are the ones that could be made twice.
FATE = st.sampled_from(["the line is lost after", "the line is lost after", "the line is lost after", "the starter is gone after", "the line is lost, and it is still at it",
                        "runs", "runs", "it is full", "it fails", "the line is lost before", "the starter is gone before"])


class LinesComeAndGo(RuleBasedStateMachine):
    """Two machines ask for workers, three take them, and every line, process and call may be lost at any step."""

    def __init__(self) -> None:
        super().__init__()
        self.scratch, self.patch = TemporaryDirectory(), pytest.MonkeyPatch()
        self.patch.setattr(queue, "DIR", Path(self.scratch.name) / "pc")
        self.fleet = Fleet(Path(self.scratch.name), self.patch)
        self.asked: dict[tuple[str, float], str] = {}  # each worker asked for, and where
        self.dropped: set[tuple[str, float]] = set()

    @rule(on=st.sampled_from([PC, LAPTOP]), which=st.integers(0, 2), loss=LOSS)
    def a_worker_is_asked_for(self, on: str, which: int, loss: str) -> None:
        self.fleet.now += 1
        self.fleet.losses = [loss]
        before = self.fleet.asks(on)
        self.fleet.add(on, ON[on][which])
        self.asked |= dict.fromkeys(self.fleet.asks(on) - before, on)
        if on == PC:  # its copies of the laptop's are none of its own
            self.asked = {ask: LAPTOP if ask[0][-1] in ON[LAPTOP] else PC for ask in self.asked}

    @rule(on=st.sampled_from([PC, LAPTOP]), losses=st.tuples(LOSS, LOSS), fates=st.tuples(FATE, FATE), stays_down=st.booleans())
    def its_service_looks(self, on: str, losses: tuple[str, str], fates: tuple[str, str], stays_down: bool) -> None:
        self.fleet.now += 1
        self.fleet.losses, self.fleet.fates, self.fleet.stays_down = list(losses), list(fates), stays_down
        self.fleet.looks(on)

    @rule(fate=FATE, stays_down=st.booleans())
    def the_laptop_is_cut_off_for_long(self, fate: str, stays_down: bool) -> None:
        self.fleet.down.add(frozenset(("laptop", "pc")))
        self.fleet.fates, self.fleet.stays_down = [fate], stays_down
        for _ in range(queue.ALONE // 60 + 2):
            self.fleet.looks(LAPTOP)
            self.fleet.now += 60

    @rule(line=st.sampled_from([("pc", "laptop"), ("pc", "xmg19"), ("laptop", "xmg19")]))
    def a_line_goes_or_comes(self, line: tuple[str, str]) -> None:
        self.fleet.down ^= {frozenset(line)}

    @rule()
    def pcs_key_is_locked_or_unlocked(self) -> None:
        self.fleet.locked = not self.fleet.locked

    @rule(where=st.sampled_from(sorted(TARGETS)))
    def a_machine_fills_or_empties(self, where: str) -> None:
        self.fleet.full ^= {where}

    @rule(seconds=st.sampled_from([10, 100, queue.ALONE, 5000]))
    def time_passes(self, seconds: float) -> None:
        self.fleet.now += seconds

    @precondition(lambda self: self.fleet.runs)
    @rule(which=st.integers(0, 9))
    def a_worker_is_over(self, which: int) -> None:
        self.fleet.runs.pop(which % len(self.fleet.runs))

    @precondition(lambda self: self.fleet.spawning)
    @rule(runs=st.booleans())
    def a_start_still_at_it_gets_there_or_not(self, runs: bool) -> None:
        self.fleet.now += 60
        ask, target = self.fleet.spawning.pop(0)
        if runs:
            self.fleet.begins(ask, target)

    @rule(move=st.sampled_from([lambda name: queue.First((name,)), lambda name: queue.Hold((name,), until="07:30"), lambda name: queue.Only((name,), on="pc"),
                                lambda name: queue.Go((name,)), lambda name: queue.Drop(name)]), name=st.sampled_from("abcxyz"))
    def pc_makes_a_move(self, move: object, name: str) -> None:
        before = self.fleet.asks(PC)
        with self.fleet.as_(PC), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), contextlib.suppress(SystemExit):
            move(name).run([])
        self.dropped |= before - self.fleet.asks(PC)

    @rule(name=st.sampled_from(ON[LAPTOP]), loss=LOSS)
    def one_is_dropped_on_the_laptop(self, name: str, loss: str) -> None:
        self.fleet.losses = [loss]
        before = self.fleet.asks(LAPTOP)
        with self.fleet.as_(LAPTOP), contextlib.redirect_stderr(io.StringIO()):
            queue.Drop(name).run([])
        self.dropped |= before - self.fleet.asks(LAPTOP)

    @rule()
    def every_line_is_back(self) -> None:
        """What has not started stands in pc's one list, in the order it was asked for."""
        fleet = self.fleet
        fleet.down, fleet.losses, fleet.fates, fleet.locked = set(), [], [], False
        while fleet.spawning:
            fleet.begins(*fleet.spawning.pop(0))
        fleet.now += 10
        fleet.full = set(TARGETS)
        for on in (LAPTOP, PC, LAPTOP):
            fleet.looks(on)
        left = {ask for ask in self.asked if not fleet.made[ask]} - self.dropped
        assert left - fleet.failed <= fleet.asks(PC) <= left
        with fleet.as_(PC):
            state = queue.load()
        assert state.starting == {}
        assert [one.asked for one in state.order if one.name not in state.first] == sorted(one.asked for one in state.waiting if one.name not in state.first)

    @invariant()
    def none_has_started_twice(self) -> None:
        assert not self.fleet.made or max(self.fleet.made.values()) == 1

    def teardown(self) -> None:
        """At the end every line is back, there is room, and each worker still wanted starts."""
        try:
            self.every_line_is_back()
            self.fleet.now += 2 * 86400  # past every hold
            self.fleet.full = set()
            for _ in range(2 * len(self.asked) + 2):
                self.fleet.looks(LAPTOP)
                self.fleet.looks(PC)
            self.none_has_started_twice()
            for ask in self.asked:
                assert self.fleet.made[ask] or ask in self.dropped | self.fleet.failed, f"{ask} never started"
        finally:
            self.patch.undo()
            self.scratch.cleanup()


TestNoWorkerStartsTwice = LinesComeAndGo.TestCase
TestNoWorkerStartsTwice.settings = settings(max_examples=200, stateful_step_count=30, deadline=None)


# --- a machine cut off


def test_a_laptop_without_a_line_starts_what_is_asked_for_there_and_says_so(fleet: Fleet) -> None:
    fleet.cut(("laptop", "pc"), ("laptop", "xmg19"))
    code, said = fleet.add(LAPTOP, "x")
    from_then = time.strftime("%H:%M", time.localtime(fleet.now + queue.ALONE))
    assert (code, said) == (0, f"lamp-x waits here: pc, which keeps the order, does not answer, so this machine starts it itself from {from_then} on, once it finds room\n")
    fleet.full = {LAPTOP}
    for _ in range(8):
        fleet.looks(LAPTOP)
        fleet.now += queue.LOOK
    assert fleet.made.total() == 0 and fleet.why(LAPTOP)["x"].endswith("laptop: it is full"), "it waits for room there"
    assert fleet.add(LAPTOP, "y")[1].endswith("so this machine starts it itself, once it finds room\n")
    fleet.full = set()
    fleet.looks(LAPTOP)
    fleet.looks(LAPTOP)
    assert [(name, on) for name, on, _ in fleet.runs] == [("dispatch-lamp-x", LAPTOP), ("dispatch-lamp-y", LAPTOP)]


def test_what_waited_on_pc_when_it_went_starts_on_a_machine_the_laptop_reaches(fleet: Fleet) -> None:
    fleet.full = set(TARGETS)
    assert fleet.add(PC, "a")[0] == 0 and fleet.add(LAPTOP, "x")[1] == "lamp-x is number 2 in the queue; `queue` shows what it waits for\n"
    assert fleet.waits(PC) == ["a", "x"] and fleet.waits(LAPTOP) == ["x"]
    fleet.cut(("laptop", "pc"))
    fleet.full = set()
    for _ in range(queue.ALONE // queue.LOOK + 1):
        assert fleet.made.total() == 0
        fleet.looks(LAPTOP)
        fleet.now += queue.LOOK
    assert [(name, on) for name, on, _ in fleet.runs] == [("dispatch-lamp-x", "agent@xmg19")]


def test_a_line_that_stutters_moves_nothing(fleet: Fleet) -> None:
    fleet.full = set(TARGETS)
    fleet.add(LAPTOP, "x")
    fleet.looks(PC)
    before, fleet.calls = (fleet.dir / "pc/state.json").stat().st_mtime_ns, []
    fleet.full = {"agent@pc", "agent@xmg19"}  # the laptop itself has room, and pc is the one to say so
    for seconds in (queue.ALONE - 40, 20) * 4:
        fleet.down ^= {frozenset(("laptop", "pc"))}
        for _ in range(seconds // 20):
            fleet.now += 20
            fleet.looks(LAPTOP)
    assert fleet.by_itself == [] and set(fleet.calls) == {"told"}
    assert (fleet.dir / "pc/state.json").stat().st_mtime_ns == before and fleet.waits(PC) == ["x"]
    fleet.looks(PC)
    assert fleet.runs[0][:2] == ("dispatch-lamp-x", LAPTOP)


def test_a_pc_that_answers_and_reaches_nobody_holds_up_no_other_machine(fleet: Fleet) -> None:
    fleet.locked = True
    fleet.add(LAPTOP, "x")
    for _ in range(queue.ALONE // queue.LOOK):
        assert fleet.by_itself == []
        fleet.looks(PC)
        fleet.looks(LAPTOP)
        fleet.now += queue.LOOK
    fleet.looks(LAPTOP)
    assert fleet.by_itself == ["dispatch-lamp-x"] and fleet.waits(PC) == ["x"]
    fleet.looks(LAPTOP)
    assert fleet.waits(PC) == []


def test_silence_counts_only_while_it_is_listened_to(fleet: Fleet) -> None:
    fleet.cut(("laptop", "pc"))
    fleet.add(LAPTOP, "x")
    fleet.now += 8 * 3600  # it slept, and wakes before its network does
    fleet.looks(LAPTOP)
    assert fleet.by_itself == []


def test_a_move_applies_again_once_pc_is_back(fleet: Fleet) -> None:
    fleet.cut(("laptop", "pc"), ("laptop", "xmg19"))
    fleet.full = set(TARGETS)
    fleet.add(LAPTOP, "x")
    fleet.now += 60
    fleet.add(PC, "a")
    fleet.now += 60
    fleet.add(LAPTOP, "y")
    assert fleet.waits(PC) == ["a"]
    fleet.cut()
    fleet.looks(LAPTOP)
    assert fleet.waits(PC) == ["x", "a", "y"], "as they were asked for"
    with fleet.as_(PC), contextlib.redirect_stdout(io.StringIO()):
        queue.First(("y",)).run([])
        queue.Hold(("x",), until="a").run([])
    fleet.full = {LAPTOP}
    for _ in range(3):
        fleet.looks(PC)
    assert [name for name, *_ in fleet.runs] == ["dispatch-lamp-y", "dispatch-lamp-a"] and fleet.waits(LAPTOP) == ["x"]


def test_a_start_whose_line_was_lost_lets_the_next_one_past(fleet: Fleet) -> None:
    fleet.cut(("laptop", "pc"))
    fleet.add(LAPTOP, "x")
    fleet.now += 1
    fleet.add(LAPTOP, "y")
    for _ in range(6):
        fleet.looks(LAPTOP)
        fleet.now += queue.LOOK
    fleet.fates = ["the line is lost after"]
    fleet.looks(LAPTOP)
    fleet.cut(("laptop", "pc"), ("laptop", "xmg19"))
    fleet.runs.clear()  # and it was over before the line came back
    fleet.looks(LAPTOP)
    assert fleet.why(LAPTOP).get("x", "").startswith("it may have started on agent@xmg19") or fleet.made.total() == 2
    fleet.cut()
    fleet.looks(LAPTOP)
    assert set(fleet.made.values()) == {1} and fleet.waits(LAPTOP) == []


def test_pc_hears_what_the_laptop_started_meanwhile_and_a_hold_of_its_checkout_reaches_it(fleet: Fleet) -> None:
    fleet.cut(("laptop", "pc"))
    fleet.add(LAPTOP, "x")
    for _ in range(8):
        fleet.looks(LAPTOP)
        fleet.now += queue.LOOK
    with fleet.as_(LAPTOP):
        assert queue.load().waiting == () and queue.load().open, "it stays at it until pc has heard"
    fleet.cut()
    fleet.looks(LAPTOP)
    with fleet.as_(LAPTOP):
        assert not queue.load().open
    with fleet.as_(PC), contextlib.redirect_stdout(said := io.StringIO()):
        assert queue.Wait("x").run([]) == 0 and "lamp-x started on agent@xmg19" in said.getvalue()
        assert queue.Hold((f"{LAPTOP}:{os.getcwd()}",), until="07:30").run([]) == 0
        assert queue.order_of(queue.load())["held"].keys() == {"dispatch-lamp-x"}


def test_a_laptop_at_another_start_or_unsure_of_this_one_holds_up_nobody_else(fleet: Fleet) -> None:
    fleet.full = set(TARGETS)
    fleet.add(LAPTOP, "x")
    fleet.now += 1
    fleet.add(PC, "a")
    fleet.full = set()
    with fleet.as_(LAPTOP), queue.starting_here():
        fleet.looks(LAPTOP)
        fleet.looks(PC)
    assert [name for name, *_ in fleet.runs] == ["dispatch-lamp-a"]
    fleet.fates, fleet.stays_down = ["the line is lost before"], True
    for full in ({"agent@pc"}, set()):  # the second time pc would have it start elsewhere
        fleet.full = full
        fleet.looks(PC)
        assert fleet.why(PC)["x"] == "starting on agent@xmg19" and fleet.why(LAPTOP)["x"] == "it may have started on agent@xmg19, which does not answer"
    fleet.cut()
    fleet.looks(PC)
    assert fleet.made.total() == 2 and fleet.waits(PC) == []


def test_one_dropped_on_pc_just_before_its_turn_is_not_ordered(fleet: Fleet, monkeypatch: pytest.MonkeyPatch) -> None:
    fleet.add(LAPTOP, "x")
    turns = queue.turns

    def dropped_meanwhile(state: object, *args: object) -> object:
        now = turns(state, *args)
        if now.start:
            with contextlib.redirect_stdout(io.StringIO()):
                queue.Drop("x").run([])
        return now
    monkeypatch.setattr(queue, "turns", dropped_meanwhile)
    fleet.looks(PC)
    assert fleet.made.total() == 0 and fleet.waits(PC) == []


# --- what the keeper does not take


def test_a_worker_that_waits_on_another_machine_is_not_taken_twice(fleet: Fleet) -> None:
    fleet.full = set(TARGETS)
    fleet.add(PC, "a")
    assert fleet.add(LAPTOP, "a") == (1, "queue: lamp-a waits already, asked for on max@pc\n") and fleet.waits(LAPTOP) == []


def test_one_dropped_on_pc_leaves_the_laptop_once_it_hears_of_it(fleet: Fleet) -> None:
    fleet.full = set(TARGETS)
    fleet.add(LAPTOP, "x")
    with fleet.as_(PC), contextlib.redirect_stdout(said := io.StringIO()):
        assert queue.Drop("x").run([]) == 0
    assert said.getvalue() == "max@laptop, where it was asked for, hears of it when it next answers; cut off, it may have started it by then\n"
    fleet.looks(LAPTOP)
    with fleet.as_(LAPTOP), contextlib.redirect_stdout(said := io.StringIO()):
        assert queue.Wait("x").run([]) == 1 and said.getvalue() == "lamp-x was taken out of the queue\n"
    fleet.now += 60
    assert fleet.add(LAPTOP, "x")[0] == 0 and fleet.waits(PC) == ["x"], "one that left may come back"


def test_a_refusal_changes_nothing_for_a_worker_that_left_meanwhile(fleet: Fleet, monkeypatch: pytest.MonkeyPatch) -> None:
    fleet.full = set(TARGETS)
    fleet.add(LAPTOP, "x")

    def refuses(to: str, words: list[str], given: str) -> tuple[int, str]:
        queue.leave("dispatch-lamp-x", queue.Ended(fleet.now, 0, "lamp-x started on agent@pc", "agent@pc"))
        return 0, json.dumps({"order": [], "refused": {"dispatch-lamp-x": "it waits already"}, "reached": True})
    monkeypatch.setattr(queue, "over_ssh", refuses)
    with fleet.as_(LAPTOP):
        queue.say_to(MACHINES[0])
        assert queue.load().ended["dispatch-lamp-x"].said == "lamp-x started on agent@pc"


def an_item(name: str, source: str, asked: float):
    return queue.Item(f"dispatch-lamp-{name}", asked, source, "/w", "", "personal", (), ("start",))


def test_what_was_said_before_something_newer_changes_nothing() -> None:
    x = an_item("x", LAPTOP, 1000)
    now, _ = queue.taken_in(queue.State(), LAPTOP, 1200, [], {x.name: queue.Ended(1100, 0, "lamp-x started", "agent@pc", asked=1000)})
    assert queue.taken_in(now, LAPTOP, 1050, [x], {}) == (now, {})


def test_the_end_of_a_laptops_worker_leaves_one_of_its_name_from_elsewhere_waiting() -> None:
    before = queue.State(waiting=(an_item("x", PC, 1000),))
    assert queue.taken_in(before, LAPTOP, 1200, [], {"dispatch-lamp-x": queue.Ended(1100, 0, "lamp-x started", asked=900)}) == (before, {})


# --- what a reader sees


def test_the_view_on_a_machine_cut_off_shows_what_it_knows_and_when_pc_last_answered(fleet: Fleet) -> None:
    def view(as_json: bool = False) -> str:
        with fleet.as_(LAPTOP), contextlib.redirect_stdout(said := io.StringIO()):
            assert queue.View(as_json).run([]) == 0
        return said.getvalue()
    clock = lambda at: time.strftime("%H:%M", time.localtime(at))  # noqa: E731
    fleet.full = set(TARGETS)
    fleet.add(PC, "a")
    fleet.add(LAPTOP, "x")
    answered = fleet.now
    fleet.now += 600
    fleet.cut(("laptop", "pc"))
    assert view().splitlines()[-1] == f"pc, which keeps the order, last answered at {clock(answered)}; this machine starts what was asked for here itself from {clock(fleet.now + queue.ALONE)} on"
    fleet.now += queue.ALONE
    said = json.loads(view(as_json=True))
    assert said["keeper"] == {"name": "pc", "answered": answered, "alone": True} and [one["name"] for one in said["waiting"]] == ["dispatch-lamp-x"]
    assert view().endswith("asked for here itself\n")
    fleet.now += 86400
    assert f"last answered at {clock(answered)} on {time.strftime('%Y-%m-%d', time.localtime(answered))}; this" in view()


def test_the_view_away_from_pc_is_pcs_while_it_answers(fleet: Fleet, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(queue, "say_to", lambda keeper: [])
    monkeypatch.setattr(queue, "over_ssh", lambda to, words, *_: (0, '{"waiting": ["pc\'s"], "keeper": null}\n' if "--json" in words else "pc's list\n"))
    with fleet.as_(LAPTOP):
        with queue.changing() as change:
            change.to(queue.State(line=queue.Line(answered=fleet.now)))
        with contextlib.redirect_stdout(said := io.StringIO()):
            queue.View().run([])
            queue.View(as_json=True).run([])
    text, _, data = said.getvalue().partition("{")
    assert text == f"pc's list\n\npc, which keeps the order, last answered at {time.strftime('%H:%M', time.localtime(fleet.now))}\n"
    assert json.loads("{" + data) == {"waiting": ["pc's"], "keeper": {"name": "pc", "answered": fleet.now, "alone": False}}
    monkeypatch.setattr(queue, "over_ssh", lambda *_: (queue.NO_SSH, ""))
    with fleet.as_(LAPTOP), contextlib.redirect_stdout(said := io.StringIO()):
        queue.View().run([])
    assert "\nnothing waits to start\n" in said.getvalue(), "gone in between, this machine's own"
