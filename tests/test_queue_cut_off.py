"""The queue over several machines whose lines to each other come and go: what a machine cut off from the keeper does with the
workers asked for on it, and that no worker starts twice whatever is lost, and when.

pc keeps the order, and the laptop asks for workers too (queue_fleet.py).
"""

import contextlib
import io
import json
import os
import random
import shutil
import subprocess
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from queue_fleet import LAPTOP, MACHINES, ON, PC, TARGETS, Fleet, Numbers, machine, queue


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
        self.forgotten: set[tuple[str, float]] = set()  # those of them that the machine asked for them never hears of, as a leader said to be off dropped them (ADR 0010, Costs)
        self.refused: set[tuple[str, float]] = set()  # those pc did not take beside one of their name
        self.put_back = False  # whether pc's disk was, with which what was asked for since the backup is gone

    @rule(on=st.sampled_from([PC, LAPTOP]), which=st.integers(0, 2), loss=LOSS)
    def a_worker_is_asked_for(self, on: str, which: int, loss: str) -> None:
        self.fleet.now += 3  # `became` dates a start with two seconds to spare, and no spawn of a worker takes less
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
        self.is_typed(PC, MOVES[move](name))

    @rule(name=st.sampled_from(ON[LAPTOP]), loss=LOSS)
    def one_is_dropped_on_the_laptop(self, name: str, loss: str) -> None:
        self.fleet.losses = [loss]
        self.is_typed(LAPTOP, queue.Drop(name))

    def is_typed(self, on: str, command: object) -> None:
        """What `queue` does with it there: one that is the keeper's goes on to it."""
        with self.fleet.as_(on):
            if (keeper := queue.elsewhere()) and queue.for_the_keeper(command):
                on = f"max@{keeper['name']}"
                if not self.fleet.reaches(on):
                    return
        before = self.fleet.asks(on)
        with self.fleet.as_(on), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), contextlib.suppress(SystemExit):
            command.run([])
        # One that leads no more takes the other's workers off its list too, with the first answer it hears.
        self.was_dropped(on, {one for one in before - self.fleet.asks(on) if isinstance(command, queue.Drop) and one[0].endswith(f"-{command.name}")})

    def was_dropped(self, on: str, asks: set[tuple[str, float]]) -> None:
        self.dropped |= asks
        if self.heard(on) < max(self.heard(PC), self.heard(LAPTOP)):
            self.forgotten |= asks & self.own(LAPTOP if on == PC else PC)

    def heard(self, on: str) -> int:
        with self.fleet.as_(on):
            return queue.leading.heard().number

    def own(self, on: str) -> set[tuple[str, float]]:
        with self.fleet.as_(on):
            return {(one.name, one.asked) for one in queue.load().waiting if one.source == on}

    @rule(to=st.sampled_from([PC, LAPTOP]))
    def the_lead_moves(self, to: str) -> None:
        """Whether or not the machine that led answers, and is off as he says."""
        self.fleet.now += 1
        with self.fleet.as_(to):
            for other in {PC, LAPTOP} - {to}:
                if self.fleet.reaches(other):
                    self.fleet.copies(machine(other))
                else:
                    self.forgotten |= self.dropped & self.own(to)
        self.leader_is_typed(to)

    def leader_is_typed(self, to: str) -> None:
        try:
            self.fleet.types_leader(to, off=True)
        except SystemExit:  # pc led already before its disk was put back: the laptop has the copy to go on from
            assert self.put_back and to == PC and "`leader laptop` goes on from the copy" in self.fleet.failed_with.getvalue()
            self.fleet.types_leader(LAPTOP, off=True)

    @rule(on=st.sampled_from([PC, LAPTOP]))
    def a_machine_pulls_and_tidies_up(self, on: str) -> None:
        self.fleet.now += 1
        self.fleet.pulls(on)

    @rule(on=st.sampled_from([PC, LAPTOP]))
    def a_machine_that_may_lead_boots(self, on: str) -> None:
        self.fleet.goes_down(machine(on))
        self.fleet.boots_up(machine(on))
        self.a_target_boots("agent@pc" if on == PC else LAPTOP)

    @rule()
    def pc_is_backed_up(self) -> None:
        for one in ("pc", "pc-lead"):
            shutil.rmtree(self.fleet.dir / f"backup-of-{one}", ignore_errors=True)
            if (self.fleet.dir / one).exists():
                shutil.copytree(self.fleet.dir / one, self.fleet.dir / f"backup-of-{one}")

    @precondition(lambda self: (self.fleet.dir / "backup-of-pc").exists() and not self.fleet.late_starts and not self.fleet.spawning and not self.fleet.typed)
    @rule()
    def the_disk_of_pc_is_put_back(self) -> None:
        """While it reaches every machine: one that reaches none cannot ask what it had started (ADR 0010, Costs)."""
        self.put_back = True
        for one in ("pc", "pc-lead"):
            shutil.rmtree(self.fleet.dir / one)
            shutil.copytree(self.fleet.dir / f"backup-of-{one}", self.fleet.dir / one)
        self.fleet.cut()
        self.fleet.losses, self.fleet.fates, self.fleet.unheard, self.fleet.locked = [], [], [], False
        self.fleet.now += 3600
        self.a_machine_that_may_lead_boots(PC)
        self.fleet.looks(PC)

    @rule()
    def every_line_is_back(self) -> None:
        """What has not started stands in one list, that of the machine that leads, in the order it was asked for."""
        fleet = self.fleet
        while fleet.late:
            self.a_call_given_up_on_gets_there()
        fleet.down, fleet.losses, fleet.fates, fleet.locked = set(), [], [], False
        while fleet.spawning:
            fleet.begins(fleet.spawning.pop(0))
        fleet.unheard = []
        fleet.now += 10
        fleet.full = set(TARGETS)
        for on in (LAPTOP, PC, LAPTOP, PC, LAPTOP):
            fleet.looks(on)
        self.none_has_started_twice()
        if self.put_back:  # to before it took over the lead it has, pc waits for `leader pc`
            assert len(fleet.leaders()) <= 1
            return
        assert len(fleet.leaders()) == 1
        leads = f"max@{fleet.leaders()[0]}"
        left = {ask for ask in self.asked if not fleet.made[ask]} - self.dropped - self.refused
        assert left - fleet.failed <= fleet.asks(leads) <= left | self.forgotten
        with fleet.as_(leads):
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
            if self.put_back and not self.fleet.leaders():
                self.leader_is_typed(PC)  # as the user has to (ADR 0010, Costs)
            for _ in range(2 * len(self.asked) + 2):
                self.fleet.looks(LAPTOP)
                self.fleet.looks(PC)
            for call in self.fleet.late_starts:
                self.fleet.arrives(call, "begins")
            for call in self.fleet.typed:
                self.fleet.begins(call)
            self.none_has_started_twice()
            # What was asked for on pc since the backup is gone with its disk.
            for ask in [one for one in self.asked if one[0][-1] in "xy"] if self.put_back else self.asked:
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

    def over_ssh(to: str, words: list[str], given: str = "", within: float = 60, lead: object = None) -> tuple[int, str]:
        code, out = fleet.over_ssh(to, words, given and json.dumps(newer(json.loads(given))), within, lead)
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

    def refuses(to: str, words: list[str], given: str, *_: object) -> tuple[int, str]:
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
def test_a_target_keeps_the_numbers_as_the_simulation_has_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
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
    for by in (PC, LAPTOP):
        for home, highest in ((tmp_path, numbers.highest[by]), (tmp_path / "locked", None)):
            monkeypatch.setattr(queue.hosts, "here", lambda by=by: by)
            monkeypatch.setattr(queue.hosts, "reach", lambda _, home=home: ["env", f"HOME={home}"])
            assert queue.highest_start("agent@pc") == highest
