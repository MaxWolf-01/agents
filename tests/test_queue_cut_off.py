"""The queue over several machines whose lines to each other come and go: what a machine cut off from the keeper does with the
workers asked for on it, and that no worker starts twice whatever is lost, and when.

pc keeps the order, and the laptop asks for workers too. mx/bin/queue runs as each of them in turn, in a directory of its own;
stood in for are the clock, ssh, what a machine answers, and what a start does there, which `Fleet` holds and counts.
"""

import contextlib
import io
import json
import os
import random
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from check import bin_module

queue = bin_module("queue", "queue_cut_off")
hosts = queue.hosts
PC, LAPTOP = "max@pc", "max@laptop"
MACHINES = [{"name": "pc", "ssh": "pc", "queue": "/mx/bin/queue", "workers": [{"user": "agent"}]}, {"name": "laptop", "ssh": "laptop"}, {"name": "xmg19"}]
TARGETS = {"agent@xmg19": "personal", "agent@pc": "personal", LAPTOP: None}  # each with its account
ON = {PC: ("a", "b", "c"), LAPTOP: ("x", "y", "c")}  # the workers asked for on each, and one that is on both


class Crash(Exception):
    """The process that made a start is gone in the middle of it."""


def machine(user_at: str) -> str:
    return user_at.partition("@")[2]


class Numbers:
    """What `start-numbers` says on one machine, as the simulation has it; test_a_target_keeps_* holds the two to each other."""

    def __init__(self) -> None:
        self.highest: Counter[str] = Counter()
        self.taken: dict[str, dict[int, str]] = {}  # by who asks: each start not settled yet, `begun` or what makes it

    def settle(self, by: str, settled: int) -> dict[int, str]:
        self.taken[by] = {one: how for one, how in self.taken.get(by, {}).items() if one >= settled}
        self.highest[by] = max(self.highest[by], settled - 1)
        return self.taken[by]

    def take(self, by: str, number: int, settled: int, maker: str) -> bool:
        if number <= self.highest[by]:
            return False
        self.settle(by, settled)[number] = maker
        self.highest[by] = number
        return True

    def begin(self, by: str, number: int) -> bool:
        if self.taken.get(by, {}).get(number, "begun") == "begun":
            return False
        self.taken[by][number] = "begun"
        return True

    def ask(self, by: str, number: int, settled: int, alive: Callable[[str], bool]) -> str:
        taken = self.settle(by, settled)
        if maker := taken.get(number):
            if maker == "begun" or alive(maker):
                return "started" if maker == "begun" else "starting"
            del taken[number]
        self.highest[by] = max(self.highest[by], number)
        return "not"


@dataclass(frozen=True)
class Call:
    """A start on its way to its target."""

    ask: tuple[str, float]
    target: str
    by: str
    number: int
    settled: int
    lowest: int  # that of the starts in doubt on its target as it was made, itself among them

    @property
    def maker(self) -> str:
        return f"{self.by} {self.number}"


class Fleet:
    """The machines as they are, whatever each knows of the others."""

    def __init__(self, at: Path, patch: pytest.MonkeyPatch) -> None:
        self.dir, self.now, self.me = at, 1_800_000_000.0, PC
        self.down: set[frozenset[str]] = set()  # the lines that are, each by its two machines
        self.full: set[str] = set()
        self.runs: list[tuple[str, str, float]] = []  # each worker that runs: its name, where, since when
        self.numbers = {target: Numbers() for target in TARGETS}
        self.lowest: Counter[tuple[str, str]] = Counter()  # by target and who asks: the lowest number in doubt there when the target last heard from it
        self.spawning: list[Call] = []  # the starts whose line was lost and that are still at it there
        self.typed: list[Call] = []  # those that ended with the line of their runner typed, which its pane has yet to read
        self.late_starts: list[Call] = []  # those that have not arrived, or arrive again
        self.unheard: list[bool] = []  # whether the next answers to what became of a start are lost on the way back
        self.made: Counter[tuple[str, float]] = Counter()  # how often each worker asked for has started
        self.by_itself: list[str] = []  # those the laptop started without being told to
        self.failed: set[tuple[str, float]] = set()
        self.calls: list[str] = []  # what one machine ran on another
        self.fates: list[str] = []  # what becomes of the next starts, `runs` once they are used up
        self.losses: list[str] = []  # what becomes of the next calls to another machine
        self.late: list[tuple[str, list[str], str]] = []  # the calls given up on that get there yet
        self.meanwhile: list[str] = []  # the machines whose service looks during the next start
        self.fails: dict[str, str] = {}  # the machines that answer and fail at whatever they are told, each with what it says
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
        for name in ("look", "start", "ask", "over_ssh"):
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

    def arrives(self, call: Call, goes: str) -> None:
        """A start gets to its target, and there it begins, is still at it, or ends before it began."""
        if not self.numbers[call.target].take(call.by, call.number, call.settled, call.maker):
            return
        self.hears(call.target, call.by, call.lowest)
        if goes == "is still at it":
            self.spawning.append(call)
        elif goes == "ends, its line typed":
            self.typed.append(call)
        elif goes == "begins":
            self.begins(call)

    def in_doubt(self, target: str) -> int:
        return min(one.number for one in queue.load().starting.values() if one.number and one.on == target)

    def hears(self, target: str, by: str, lowest: int) -> None:
        self.lowest[target, by] = max(self.lowest[target, by], lowest)

    def begins(self, call: Call) -> None:
        if self.numbers[call.target].begin(call.by, call.number):
            self.made[call.ask] += 1
            self.runs.append((call.ask[0], call.target, self.now))

    def start(self, item, target: str, number: str, lock: int) -> tuple[int, str]:
        assert item.source == self.me, "a worker starts from where it was asked for"
        if self.me == LAPTOP and not self.told_to:
            self.by_itself.append(item.name)
        by, number, settled = number.split()
        call = Call((item.name, item.asked), target, by, int(number), int(settled), self.in_doubt(target))
        fate = self.fates.pop(0) if self.fates else "runs"
        self.now += 5
        if self.meanwhile:
            told_to, self.told_to = self.told_to, False
            self.looks(self.meanwhile.pop())
            self.told_to = told_to
        if not self.reaches(target):
            return queue.NO_SSH, "no line"
        if fate in ("runs", "it runs, and arrives again", "the line is lost after", "the starter is gone after"):
            self.arrives(call, "begins")
        elif fate == "the line is lost, and it is still at it":
            self.arrives(call, "is still at it")
        elif fate == "the starter is gone, its line typed":
            self.arrives(call, "ends, its line typed")
        elif fate in ("it is full", "it fails"):
            self.arrives(call, "ends")
        if "arrives" in fate:
            self.late_starts.append(call)
        if self.stays_down and "line is lost" in fate and machine(self.me) != machine(target):
            self.down.add(frozenset((machine(self.me), machine(target))))
        if fate.startswith("the starter is gone"):
            raise Crash
        if fate == "it fails":
            self.failed.add(call.ask)
        return {"runs": 0, "it runs, and arrives again": 0, "it is full": queue.FULL, "it fails": 7}.get(fate, queue.NO_SSH), "said"

    def ask(self, target: str, start: list[str]) -> str | None:
        if not self.reaches(target):
            return None
        by, number, settled, *_ = start
        said = self.numbers[target].ask(by, int(number), int(settled), lambda maker: maker in [one.maker for one in self.spawning])
        self.hears(target, by, self.in_doubt(target))
        return None if self.unheard and self.unheard.pop(0) else said

    def over_ssh(self, to: str, words: list[str], given: str = "", within: float = 60) -> tuple[int, str]:
        there, loss = LAPTOP if "laptop" in to else PC, self.losses.pop(0) if self.losses else ""
        said = words[next(at for at, word in enumerate(words) if word.endswith("mx/bin/queue")) + 1:]
        self.calls.append(said[0])
        if loss == "late":
            self.late.append((there, said, given))
        if not self.reaches(there) or loss in ("before", "late"):
            return queue.NO_SSH, ""
        if loss == "fails" or there in self.fails:
            return 1, self.fails.get(there, "it broke")
        code, out = self.runs_there(there, said, given)
        return (queue.NO_SSH, "") if loss == "after" else (code, out)

    def runs_there(self, there: str, said: list[str], given: str) -> tuple[int, str]:
        command = {"told": lambda: queue.Told(), "start": lambda: queue.StartHere(said[1], float(said[3]), said[5]), "view": lambda: queue.View("--json" in said)}[said[0]]()
        out, stdin, told_to = io.StringIO(), sys.stdin, self.told_to
        sys.stdin, self.told_to = io.StringIO(given), True
        try:
            with self.as_(there), contextlib.redirect_stdout(out):
                command.run([])
        except Crash:
            return 1, ""
        finally:
            sys.stdin, self.told_to = stdin, told_to
        return 0, out.getvalue()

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

LOSS = st.sampled_from(["", "", "", "", "before", "after", "late", "fails"])
# Weighted to the starts that got there though the starter cannot know: those are the ones that could be made twice.
FATE = st.sampled_from(["the starter is gone, its line typed", "the line is lost, and it arrives late", "the line is lost, and it arrives late", "it runs, and arrives again", "the line is lost after", "the line is lost after", "the line is lost after", "the starter is gone after", "the line is lost, and it is still at it", "the line is lost, and it is still at it",
                        "runs", "runs", "it is full", "it fails", "the line is lost before", "the starter is gone before"])
MOVES = {"first": lambda name: queue.First((name,)), "hold": lambda name: queue.Hold((name,), until="07:30"), "only": lambda name: queue.Only((name,), on="pc"),
         "go": lambda name: queue.Go((name,)), "drop": lambda name: queue.Drop(name)}


class LinesComeAndGo(RuleBasedStateMachine):
    """Two machines ask for workers, three take them, and every line, process and call may be lost at any step."""

    def __init__(self) -> None:
        super().__init__()
        self.scratch, self.patch = TemporaryDirectory(), pytest.MonkeyPatch()
        self.patch.setattr(queue, "DIR", Path(self.scratch.name) / "pc")
        self.fleet = Fleet(Path(self.scratch.name), self.patch)
        self.asked: set[tuple[str, float]] = set()
        self.dropped: set[tuple[str, float]] = set()
        self.refused: set[tuple[str, float]] = set()  # those pc did not take beside one of their name

    @rule(on=st.sampled_from([PC, LAPTOP]), which=st.integers(0, 2), loss=LOSS)
    def a_worker_is_asked_for(self, on: str, which: int, loss: str) -> None:
        self.fleet.now += 1
        self.fleet.losses = [loss]
        before = self.fleet.asks(on)
        self.fleet.add(on, ON[on][which])
        self.asked |= self.fleet.asks(on) - before

    @rule(on=st.lists(st.sampled_from([PC, LAPTOP]), min_size=1, max_size=4), losses=st.tuples(LOSS, LOSS), fates=st.tuples(FATE, FATE, FATE), stays_down=st.booleans(),
          meanwhile=st.sampled_from([[], [PC], [LAPTOP]]), unheard=st.lists(st.booleans(), max_size=2))
    def the_services_look(self, on: list[str], losses: tuple[str, ...], fates: tuple[str, ...], stays_down: bool, meanwhile: list[str], unheard: list[bool]) -> None:
        self.fleet.unheard = unheard
        self.fleet.losses, self.fleet.fates, self.fleet.stays_down, self.fleet.meanwhile = list(losses), list(fates), stays_down, [*meanwhile]
        for one in on:
            self.fleet.now += 1
            self.fleet.looks(one)
        self.fleet.meanwhile = []

    @rule(fate=FATE, meanwhile=st.sampled_from([[], [PC], [LAPTOP]]))
    def pc_looks_again_with_a_start_in_doubt(self, fate: str, meanwhile: list[str]) -> None:
        self.fleet.cut()
        self.fleet.full, self.fleet.locked, self.fleet.stays_down = set(), False, False
        self.fleet.losses, self.fleet.fates, self.fleet.meanwhile = [], [fate], [*meanwhile]
        for _ in range(2):
            self.fleet.now += 1
            self.fleet.looks(PC)
        self.fleet.meanwhile = []

    @precondition(lambda self: self.fleet.late)
    @rule()
    def a_call_given_up_on_gets_there(self) -> None:
        self.fleet.now += 1
        self.fleet.losses, self.fleet.fates = [], []
        self.fleet.runs_there(*self.fleet.late.pop(0))

    @precondition(lambda self: self.fleet.late_starts)
    @rule(which=st.integers(0, 9), goes=st.sampled_from(["begins", "begins", "is still at it", "ends"]), again=st.booleans())
    def a_late_start_arrives(self, which: int, goes: str, again: bool) -> None:
        """At any time, whatever was asked and answered since, and as often as it likes."""
        self.fleet.now += 1
        call = self.fleet.late_starts.pop(which % len(self.fleet.late_starts))
        self.fleet.late_starts += [call] * again
        self.fleet.arrives(call, goes)

    @rule(which=st.sampled_from(sorted(TARGETS)))
    def a_target_boots(self, which: str) -> None:
        """What it keeps on its disk is all that is left there."""
        self.fleet.runs = [one for one in self.fleet.runs if one[1] != which]
        for under_way in (self.fleet.spawning, self.fleet.typed):
            under_way[:] = [one for one in under_way if one.target != which]

    @rule(fate=FATE, stays_down=st.booleans())
    def the_laptop_is_cut_off_for_long(self, fate: str, stays_down: bool) -> None:
        self.fleet.down.add(frozenset(("laptop", "pc")))
        self.fleet.fates, self.fleet.stays_down = [fate], stays_down
        for _ in range(queue.ALONE // 60 + 2):
            self.fleet.looks(LAPTOP)
            self.fleet.now += 60

    @rule(down=st.lists(st.sampled_from([("pc", "laptop"), ("pc", "xmg19"), ("laptop", "xmg19")]), max_size=2), locked=st.sampled_from([False, False, False, True]))
    def lines_go_and_come(self, down: list[tuple[str, str]], locked: bool) -> None:
        self.fleet.cut(*down)
        self.fleet.locked = locked

    @rule(full=st.lists(st.sampled_from(sorted(TARGETS)), max_size=2))
    def machines_fill_and_empty(self, full: list[str]) -> None:
        self.fleet.full = set(full)

    @rule(seconds=st.sampled_from([10, 100, queue.ALONE, 5000]))
    def time_passes(self, seconds: float) -> None:
        self.fleet.now += seconds

    @precondition(lambda self: self.fleet.runs)
    @rule(which=st.integers(0, 9))
    def a_worker_is_over(self, which: int) -> None:
        self.fleet.runs.pop(which % len(self.fleet.runs))

    @precondition(lambda self: self.fleet.spawning)
    @rule(goes=st.sampled_from(["begins", "ends", "ends, its line typed"]))
    def a_start_still_at_it_gets_there_or_not(self, goes: str) -> None:
        self.fleet.now += 60
        call = self.fleet.spawning.pop(0)
        if goes == "begins":
            self.fleet.begins(call)
        self.fleet.typed += [call] * ("typed" in goes)

    @precondition(lambda self: self.fleet.typed)
    @rule()
    def a_pane_reads_the_line_typed_into_it(self) -> None:
        self.fleet.begins(self.fleet.typed.pop(0))

    @rule(move=st.sampled_from(sorted(MOVES)), name=st.sampled_from("abcxy"))
    def pc_makes_a_move(self, move: str, name: str) -> None:
        before = self.fleet.asks(PC)
        with self.fleet.as_(PC), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), contextlib.suppress(SystemExit):
            MOVES[move](name).run([])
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
        while fleet.late:
            self.a_call_given_up_on_gets_there()
        fleet.down, fleet.losses, fleet.fates, fleet.locked = set(), [], [], False
        while fleet.spawning:
            fleet.begins(fleet.spawning.pop(0))
        fleet.unheard = []
        fleet.now += 10
        fleet.full = set(TARGETS)
        for on in (LAPTOP, PC, LAPTOP):
            fleet.looks(on)
        self.none_has_started_twice()
        left = {ask for ask in self.asked if not fleet.made[ask]} - self.dropped - self.refused
        assert left - fleet.failed <= fleet.asks(PC) <= left
        with fleet.as_(PC):
            state = queue.load()
        assert state.starting == {}
        assert [one.asked for one in state.order if one.name not in state.first] == sorted(one.asked for one in state.waiting if one.name not in state.first)

    @invariant()
    def none_has_started_twice(self) -> None:
        assert not self.fleet.made or max(self.fleet.made.values()) == 1
        ended = []
        for on in (PC, LAPTOP):
            with self.fleet.as_(on):
                ended += queue.load().ended.items()
        self.refused |= {(name, how.asked) for name, how in ended if "waits already" in how.said}

    @invariant()
    def a_target_keeps_no_more_than_may_be_asked_about(self) -> None:
        """A target forgets only when it hears from who asks, and a start in doubt there by then holds every later one."""
        most = max(len(names) for names in ON.values()) + 1  # those that wait there, and the last one made
        for target, numbers in self.fleet.numbers.items():
            for by, taken in numbers.taken.items():
                assert len([one for one in taken if one < self.fleet.lowest[target, by]]) < most, "the lowest in doubt is one of them"

    def teardown(self) -> None:
        """At the end every line is back, there is room, and each worker still wanted starts."""
        try:
            self.every_line_is_back()
            self.fleet.now += 2 * 86400  # past every hold
            self.fleet.full = set()
            for _ in range(2 * len(self.asked) + 2):
                self.fleet.looks(LAPTOP)
                self.fleet.looks(PC)
            for call in self.fleet.late_starts:
                self.fleet.arrives(call, "begins")
            for call in self.fleet.typed:
                self.fleet.begins(call)
            self.none_has_started_twice()
            for ask in self.asked:
                assert self.fleet.made[ask] or ask in self.dropped | self.fleet.failed | self.refused, f"{ask} never started"
        finally:
            self.patch.undo()
            self.scratch.cleanup()


TestNoWorkerStartsTwice = LinesComeAndGo.TestCase
TestNoWorkerStartsTwice.settings = settings(max_examples=300, stateful_step_count=30, deadline=None)


def test_a_start_still_at_it_holds_the_later_ones_on_its_own_target() -> None:
    state = LinesComeAndGo()
    try:
        state.lines_go_and_come(down=[("pc", "laptop"), ("laptop", "xmg19")], locked=False)
        state.a_worker_is_asked_for(on=LAPTOP, which=0, loss="")
        state.the_laptop_is_cut_off_for_long(fate="the line is lost, and it is still at it", stays_down=False)
        for _ in range(4):
            state.a_worker_is_asked_for(on=LAPTOP, which=1, loss="")
            state.the_laptop_is_cut_off_for_long(fate="runs", stays_down=False)
        kept = state.fleet.numbers[LAPTOP].taken
        assert len(kept[LAPTOP]) == 5
        state.a_target_keeps_no_more_than_may_be_asked_about()
        state.a_start_still_at_it_gets_there_or_not(goes="begins")
        state.the_laptop_is_cut_off_for_long(fate="runs", stays_down=False)
        assert state.fleet.waits(LAPTOP) == []
        state.a_target_keeps_no_more_than_may_be_asked_about()
        state.a_worker_is_asked_for(on=LAPTOP, which=1, loss="")
        state.the_laptop_is_cut_off_for_long(fate="runs", stays_down=False)
        assert len(kept[LAPTOP]) == 1, "the last one made"
    finally:
        state.teardown()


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
    fleet.fates, fleet.stays_down = ["the line is lost after"], True
    fleet.looks(LAPTOP)
    assert [(name, on) for name, on, _ in fleet.runs] == [("dispatch-lamp-x", "agent@xmg19"), ("dispatch-lamp-y", LAPTOP)]
    assert fleet.why(LAPTOP) == {"x": "it may have started on agent@xmg19, which does not answer"}
    fleet.runs.clear()  # and it was over before the line came back
    fleet.cut()
    fleet.looks(LAPTOP)
    assert set(fleet.made.values()) == {1} and fleet.waits(LAPTOP) == []


@pytest.fixture
def x_waits_on_the_laptop_alone(fleet: Fleet) -> Fleet:
    """The laptop is cut off from pc, starts its own by now, and finds no room for x."""
    fleet.cut(("laptop", "pc"))
    fleet.full = set(TARGETS)
    fleet.add(LAPTOP, "x")
    for _ in range(queue.ALONE // queue.LOOK + 1):
        fleet.looks(LAPTOP)
        fleet.now += queue.LOOK
    return fleet


def test_a_start_in_doubt_on_a_silent_machine_holds_no_numbers_on_another(x_waits_on_the_laptop_alone: Fleet) -> None:
    fleet = x_waits_on_the_laptop_alone
    fleet.full, fleet.stays_down = set(), True
    fleet.fates = ["the line is lost, and it arrives late"] * 2
    fleet.looks(LAPTOP)
    fleet.add(LAPTOP, "y")
    fleet.looks(LAPTOP)
    on_xmg19, on_the_laptop = fleet.late_starts
    assert (on_xmg19.target, on_the_laptop.target) == ("agent@xmg19", LAPTOP)
    fleet.arrives(on_the_laptop, "begins")
    assert fleet.made.total() == 0, "refused, with no later number there yet"
    for _ in range(6):
        fleet.now += queue.LOOK
        fleet.add(LAPTOP, "y")
        fleet.looks(LAPTOP)
    assert fleet.why(LAPTOP) == {"x": "it may have started on agent@xmg19, which does not answer"} and fleet.made.total() == 6
    assert len(fleet.numbers[LAPTOP].taken[LAPTOP]) == 1, "the last one made"
    fleet.cut()
    fleet.looks(LAPTOP)
    fleet.arrives(on_xmg19, "begins")
    assert fleet.made.total() == 6


def test_two_starts_in_doubt_on_one_machine_are_both_known_there(x_waits_on_the_laptop_alone: Fleet) -> None:
    fleet = x_waits_on_the_laptop_alone
    fleet.full = {LAPTOP}
    fleet.fates, fleet.unheard = ["the line is lost after"] * 2, [True] * 9
    fleet.looks(LAPTOP)
    fleet.add(LAPTOP, "y")
    fleet.looks(LAPTOP)
    assert fleet.why(LAPTOP) == dict.fromkeys("xy", "starting on agent@xmg19") and fleet.unheard
    fleet.unheard = []
    for _ in range(2):
        fleet.looks(LAPTOP)
    assert fleet.waits(LAPTOP) == [] and list(fleet.made.values()) == [1, 1]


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


# --- two versions, and a machine that fails

DIED = "TypeError: Item.__init__() got an unexpected keyword argument 'harness'"


def test_a_field_only_the_other_machine_knows_is_left_out_and_logged_once(fleet: Fleet, monkeypatch: pytest.MonkeyPatch) -> None:
    def newer(said: object) -> object:
        """What was said, with a field more wherever it has fields."""
        if isinstance(said, list):
            return [newer(one) for one in said]
        if not isinstance(said, dict) or not said:
            return said
        more = {name: newer(value) for name, value in said.items()}
        return more if any(name.startswith("dispatch-") for name in said) else more | {"colour": "red"}

    def over_ssh(to: str, words: list[str], given: str = "", within: float = 60) -> tuple[int, str]:
        code, out = fleet.over_ssh(to, words, given and json.dumps(newer(json.loads(given))))
        return code, json.dumps(newer(json.loads(out))) if code == 0 else out
    monkeypatch.setattr(queue, "over_ssh", over_ssh)
    fleet.add(LAPTOP, "x")
    fleet.add(LAPTOP, "y")
    with fleet.as_(LAPTOP):
        assert queue.Drop("y").run([]) == 0
    fleet.looks(PC)
    fleet.looks(LAPTOP)
    assert [name for name, *_ in fleet.runs] == ["dispatch-lamp-x"] and fleet.waits(PC) == fleet.waits(LAPTOP) == []
    named = {on: [line.partition("  ")[2] for line in (fleet.dir / on / "log").read_text().splitlines() if "colour" in line] for on in ("pc", "laptop")}
    assert named == {on: [f"{sender} sends `colour`, which this version does not know: taken without it"] for on, sender in (("pc", LAPTOP), ("laptop", "pc"))}


def test_a_keeper_that_fails_is_not_taken_for_one_that_is_silent(fleet: Fleet) -> None:
    def view(as_json: bool = False) -> str:
        with fleet.as_(LAPTOP), contextlib.redirect_stdout(said := io.StringIO()):
            assert queue.View(as_json).run([]) == 0
        return said.getvalue()

    def looks_for(seconds: int) -> None:
        for _ in range(seconds // queue.LOOK):
            fleet.looks(LAPTOP)
            fleet.now += queue.LOOK
    fleet.cut(("laptop", "pc"))
    looks_for(queue.ALONE)
    fleet.cut()
    fleet.fails = {PC: DIED}
    assert fleet.add(LAPTOP, "x") == (0, f"lamp-x waits here until pc, which keeps the order, takes it; now it fails at that: {DIED}\n")
    looks_for(4 * queue.ALONE)
    assert fleet.made.total() == 0 and fleet.waits(LAPTOP) == ["x"]
    assert f"{LAPTOP}, where it was asked from: pc, which keeps the order, fails\n" in view()
    assert view().endswith(f"pc, which keeps the order, has not answered yet; now it fails, and what was asked for here waits for it: {DIED}\n")
    assert json.loads(view(as_json=True))["keeper"] == {"name": "pc", "answered": None, "alone": False, "failed": DIED}

    fleet.cut(("laptop", "pc"))
    looks_for(queue.ALONE)
    assert fleet.made.total() == 0, "the three minutes start with the silence"
    looks_for(2 * queue.LOOK)
    assert fleet.by_itself == ["dispatch-lamp-x"]
    fleet.cut()
    looks_for(queue.LOOK)
    with fleet.as_(LAPTOP):
        assert queue.load().unheard.keys() == {"dispatch-lamp-x"}, "it has yet to hear of the start"
    fleet.fails = {}
    looks_for(queue.LOOK)
    with fleet.as_(PC):
        assert queue.load().ended["dispatch-lamp-x"].code == 0


def test_a_keeper_that_fails_at_its_list_alone_holds_up_nothing(fleet: Fleet) -> None:
    fleet.add(LAPTOP, "x")
    fleet.losses = ["", "fails"]
    with fleet.as_(LAPTOP), contextlib.redirect_stdout(said := io.StringIO()), contextlib.redirect_stderr(why := io.StringIO()):
        assert queue.View(as_json=True).run([]) == 0
    assert why.getvalue() == "queue: pc, which keeps the order, fails at its list, so this is what waits here alone: it broke\n"
    seen = json.loads(said.getvalue())
    assert seen["keeper"]["failed"] is None and [(one["name"], one["why"]) for one in seen["waiting"]] == [("dispatch-lamp-x", "it starts")]


def test_a_laptop_that_fails_at_a_start_is_not_said_to_be_silent(fleet: Fleet) -> None:
    fleet.add(LAPTOP, "x")
    fleet.fails = {LAPTOP: DIED}
    fleet.looks(PC)
    assert f"dispatch-lamp-x: busy it fails at that: {DIED}\n" in (fleet.dir / "pc/log").read_text() and fleet.waits(PC) == ["x"]


@pytest.mark.parametrize(("stderr", "says"), [
    (f"Traceback (most recent call last):\n  File \"queue\", line 351, in run\n{DIED}\n\n", DIED),
    ("╭─ Unrecognized options ──────────╮\n│ Unrecognized options: tell-newer  │\n│ ───────────────────────────────── │\n"
     "│ For full helptext, run queue --help │\n╰───────────────────────────────────╯\n", "Unrecognized options: tell-newer"),
    ("", "exit 7"),
])
def test_what_a_failed_command_said_is_told_in_the_line_that_says_why(stderr: str, says: str) -> None:
    assert queue.last_said(stderr, 7) == says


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


def test_an_end_told_of_late_undoes_no_drop_made_since() -> None:
    x = an_item("x", LAPTOP, 1000)
    dropped = queue.left(queue.State(waiting=(x,)), x.name, queue.Ended(1100, None, "lamp-x was taken out of the queue", asked=1000))
    late, _ = queue.taken_in(dropped, LAPTOP, [], {x.name: queue.Ended(950, 0, "lamp-x started", asked=900)})
    assert queue.taken_in(late, LAPTOP, [x], {}) == (dropped, {x.name: "lamp-x was taken out of the queue"})


def test_the_end_of_a_laptops_worker_leaves_one_of_its_name_from_elsewhere_waiting() -> None:
    before = queue.State(waiting=(an_item("x", PC, 1000),))
    assert queue.taken_in(before, LAPTOP, [], {"dispatch-lamp-x": queue.Ended(1100, 0, "lamp-x started", asked=900)}) == (before, {})


# --- what a reader sees


def test_the_view_on_a_machine_cut_off_shows_what_it_knows_and_when_pc_last_answered(fleet: Fleet) -> None:
    def view(as_json: bool = False) -> str:
        with fleet.as_(LAPTOP), contextlib.redirect_stdout(said := io.StringIO()):
            assert queue.View(as_json).run([]) == 0
        return said.getvalue()
    clock = lambda at: time.strftime("%H:%M", time.localtime(at))
    fleet.full = set(TARGETS)
    fleet.add(PC, "a")
    fleet.add(LAPTOP, "x")
    answered = fleet.now
    fleet.now += 600
    fleet.cut(("laptop", "pc"))
    assert view().splitlines()[-1] == f"pc, which keeps the order, last answered at {clock(answered)}; this machine starts what was asked for here itself from {clock(fleet.now + queue.ALONE)} on"
    fleet.now += queue.ALONE
    said = json.loads(view(as_json=True))
    assert said["keeper"] == {"name": "pc", "answered": answered, "alone": True, "failed": None} and [one["name"] for one in said["waiting"]] == ["dispatch-lamp-x"]
    assert view().endswith("asked for here itself\n")
    fleet.now += 86400
    assert f"last answered at {clock(answered)} on {time.strftime('%Y-%m-%d', time.localtime(answered))}; this" in view()


def test_the_view_away_from_pc_is_pcs_while_it_answers(fleet: Fleet) -> None:
    def view(as_json: bool = False) -> str:
        with fleet.as_(LAPTOP), contextlib.redirect_stdout(said := io.StringIO()):
            assert queue.View(as_json).run([]) == 0
        return said.getvalue()
    fleet.full = set(TARGETS)
    fleet.add(PC, "a")
    fleet.cut(("laptop", "pc"))
    fleet.now += 1
    fleet.add(LAPTOP, "x")
    fleet.cut()
    lines = view().splitlines()
    assert [line.split()[1] for line in lines if line.startswith(("  1 ", "  2 "))] == ["lamp-a", "lamp-x"], "what was asked for while it was away among them"
    assert lines[-1] == f"pc, which keeps the order, last answered at {time.strftime('%H:%M', time.localtime(fleet.now))}"
    said = json.loads(view(as_json=True))
    assert [one["name"] for one in said["waiting"]] == ["dispatch-lamp-a", "dispatch-lamp-x"] and said["keeper"] == {"name": "pc", "answered": fleet.now, "alone": False, "failed": None}
    fleet.losses = ["", "before"]
    assert "lamp-x" in (own := view()) and "lamp-a" not in own, "gone in between, this machine's own"


# --- a worker that left the laptop and waits on pc now


@pytest.fixture
def x_waits_on_pc(fleet: Fleet, monkeypatch: pytest.MonkeyPatch) -> Fleet:
    """The laptop's x started, and another of its name was asked for on pc since. The command line of the laptop reaches pc."""
    fleet.add(LAPTOP, "x")
    fleet.looks(PC)
    fleet.now += 60
    fleet.full = set(TARGETS)
    fleet.add(PC, "x")

    def on_pc(keeper: object, args: list[str], quiet: bool = False) -> int:
        if not fleet.reaches(PC):
            return queue.NO_SSH
        with fleet.as_(PC):
            return queue.COMMANDS[args[0]](args[1], **({"deadline": 0} if args[0] == "wait" else {})).run([])
    monkeypatch.setattr(queue, "there", on_pc)
    monkeypatch.setattr(queue, "queue_machine", lambda: MACHINES[0])
    return fleet


def test_a_drop_or_a_wait_is_for_the_worker_that_waits_not_for_one_that_left_here(x_waits_on_pc: Fleet, in_process: Callable) -> None:
    fleet = x_waits_on_pc
    with fleet.as_(LAPTOP):
        waited = in_process(queue.main, "wait", "x")
        assert (waited.returncode, waited.stderr) == (5, "queue: lamp-x still waits\n")
        fleet.cut(("laptop", "pc"))
        assert in_process(queue.main, "wait", "x").stdout.startswith("lamp-x started on "), "all this machine can say"
        assert in_process(queue.main, "drop", "x").returncode == queue.NO_SSH and fleet.waits(PC) == ["x"]
        fleet.cut()
        assert in_process(queue.main, "drop", "x").returncode == 0 and fleet.waits(PC) == []


def test_one_that_waits_here_is_dropped_here_though_pc_is_away(x_waits_on_pc: Fleet, in_process: Callable) -> None:
    fleet = x_waits_on_pc
    fleet.cut(("laptop", "pc"))
    fleet.add(LAPTOP, "y")
    with fleet.as_(LAPTOP):
        assert in_process(queue.main, "drop", "y").returncode == 0 and fleet.waits(LAPTOP) == []


def test_one_whose_start_was_cut_off_can_be_given_up_where_it_was_asked_for(fleet: Fleet) -> None:
    fleet.add(LAPTOP, "x")
    fleet.full = {"agent@pc"}
    fleet.fates, fleet.stays_down = ["the line is lost before"], True
    fleet.looks(PC)
    with fleet.as_(PC), contextlib.redirect_stderr(said := io.StringIO()):
        assert queue.Drop("x").run([]) == 1 and said.getvalue() == "queue: x is starting\n"
    with fleet.as_(LAPTOP):
        with queue.starting_here(), contextlib.redirect_stderr(io.StringIO()):
            assert queue.Drop("x").run([]) == 1, "a start still under way"
        with contextlib.redirect_stdout(said := io.StringIO()):
            assert queue.Drop("x").run([]) == 0
    assert said.getvalue() == "lamp-x may run on agent@xmg19 all the same\n" and fleet.waits(LAPTOP) == fleet.waits(PC) == []
    assert fleet.add(LAPTOP, "x")[0] == 0


# --- clocks, and machines no list names


def test_a_clock_set_back_loses_nothing(fleet: Fleet) -> None:
    fleet.full = set(TARGETS)
    fleet.add(LAPTOP, "x")
    fleet.now -= 3600
    assert fleet.add(LAPTOP, "y")[0] == 0 and fleet.waits(PC) == ["y", "x"]
    with fleet.as_(LAPTOP):
        assert queue.Drop("x").run([]) == 0
    assert fleet.waits(PC) == ["y"]


def test_pc_says_that_it_cannot_reach_a_machine_no_list_names(fleet: Fleet, monkeypatch: pytest.MonkeyPatch) -> None:
    """Its user takes no workers, so no reading says whether it answers: the start it was to make does."""
    monkeypatch.delitem(TARGETS, LAPTOP)
    fleet.add(LAPTOP, "x")
    fleet.losses = ["before"]
    fleet.looks(PC)
    with fleet.as_(PC):
        assert queue.load().deaf == (LAPTOP,)
    fleet.looks(PC)
    with fleet.as_(PC):
        assert queue.load().deaf == () and fleet.runs[0][0] == "dispatch-lamp-x"


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_target_keeps_the_numbers_as_the_simulation_has_it(tmp_path: Path) -> None:
    """The property is about `Numbers`, and what runs is `start-numbers`: both say the same through any order of calls."""
    script, env = Path(queue.__file__).resolve().parents[1] / "skills/dispatch/start-numbers", {**os.environ, "HOME": str(tmp_path)}
    gone = subprocess.Popen(["true"])
    gone.wait()
    pids, seen, draw = {"alive": os.getpid(), "gone": gone.pid}, Counter(), random.Random(6)
    numbers, last = Numbers(), Counter()
    for _ in range(250):
        by, what, maker = draw.choice((PC, LAPTOP)), draw.choice(("take", "take", "begin", "ask")), draw.choice(tuple(pids))
        number = last[by] = max(last[by], last[by] + draw.randint(-3, 2), 1)
        number, settled = max(1, number - draw.randint(0, 3)), max(0, number - draw.randint(0, 6))
        settled = min(settled, number)
        expected = {"take": lambda: numbers.take(by, number, settled, maker), "begin": lambda: numbers.begin(by, number),
                    "ask": lambda: numbers.ask(by, number, settled, lambda one: one == "alive")}[what]()
        rest = {"take": [settled, pids[maker]], "begin": [], "ask": [settled, "dispatch-lamp-none", 1]}[what]
        done = subprocess.run([script, what, by, str(number), *map(str, rest)], env=env, capture_output=True, text=True, check=False)
        said = done.stdout.strip().removeprefix("answer=") if what == "ask" else done.returncode == 0
        assert said == expected, (what, by, number, settled, done.stderr)
        seen[what, expected] += 1
    assert len(seen) == 7, "each answer came up"
