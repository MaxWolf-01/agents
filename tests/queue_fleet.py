"""Machines that ask for workers and take them, whatever each knows of the others: what test_queue_cut_off.py and test_leader.py run
mx/bin/queue and bin/leader on. pc and the laptop may lead, pc does until the lead has moved, and xmg19 takes workers.

Each command runs as one of them in turn, in directories of its own; stood in for are the clock, ssh, what a machine answers, what a
start does there, and the hypervisor, which `Fleet` holds and counts.
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from check import BIN, ROOT_BIN, bin_module

queue = bin_module("queue", "queue_cut_off")
hosts, leading, superseded = queue.hosts, queue.leading, queue.superseded
leader = bin_module("leader", where=ROOT_BIN)
session_copies = bin_module("session-copies", where=BIN.parent / "services")
leader.queue, leader.hosts = queue, hosts  # the one of the machine that is stood in for
PC, LAPTOP = "max@pc", "max@laptop"
MACHINES = [{"name": "pc", "ssh": "pc", "queue": "/mx/bin/queue", "workers": [{"user": "agent"}]}, {"name": "laptop", "ssh": "laptop", "queue": "/mx/bin/queue", "workers": [{"user": "max"}]},
            {"name": "xmg19", "ssh": "xmg19", "workers": [{"user": "agent"}]}]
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


class OneByOne:
    def __init__(self, max_workers: int) -> None: ...

    def __enter__(self) -> "OneByOne":
        return self

    def __exit__(self, *_: object) -> None: ...

    map = staticmethod(map)


class Fleet:
    """The machines as they are, whatever each knows of the others."""

    def __init__(self, at: Path, patch: pytest.MonkeyPatch) -> None:
        self.dir, self.now, self.me = at, 1_800_000_000.0, PC
        self.down: set[frozenset[str]] = set()  # the lines that are, each by its two machines
        self.full: set[str] = set()
        self.runs: list[tuple[str, str, float]] = []  # each worker that runs: its name, where, since when
        self.began: list[tuple[str, str, float]] = []  # those that ran at any time, as the logs there tell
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
        patch.setattr(queue, "elsewhere", lambda: None if leading.leader(hosts.machines())["name"] == machine(self.me) else leading.leader(hosts.machines()))
        patch.setattr(queue, "at_work", lambda within=0: True)
        patch.setattr(queue, "tell", lambda target, order: None)
        patch.setattr(queue, "order_kept", contextlib.nullcontext)
        for name in ("look", "start", "ask", "over_ssh", "highest_start"):
            patch.setattr(queue, name, getattr(self, name))
        self.off: set[str] = set()  # the machines that are
        self.boots: Counter[str] = Counter()
        self.hypervisors: set[str] = set()  # where one runs
        self.drains: set[str] = set()  # where the drain has something running
        self.sessions: list[str] = []  # where the hypervisor's session was brought
        self.failed_with = io.StringIO()  # what `leader` said on stderr
        self.breaks: dict[str, str | None] = {}  # what a command that is not to end well says, by its last words; None where it hangs
        patch.setattr(leading, "DIR", at / "pc-lead")
        patch.setattr(leading, "boot", lambda: f"{machine(self.me)} {self.boots[machine(self.me)]}")
        patch.setattr(leading, "hear", self.hear)
        patch.setattr(leading, "ThreadPoolExecutor", OneByOne)  # one stands in for all of them
        patch.setattr(queue, "ThreadPoolExecutor", OneByOne)
        patch.setattr(leader, "ThreadPoolExecutor", OneByOne)
        patch.setattr(leading, "ask_around", lambda machines, here, run=None, ask=leading.ask_around: ask(machines, here, run or self.asks_who_leads))
        patch.setattr(leader, "time", queue.time)
        patch.setattr(superseded, "time", queue.time)
        patch.setattr(leader, "run_on", self.run_on)
        patch.setattr(leader, "subprocess", SimpleNamespace(run=self.runs_on_it, call=subprocess.call, TimeoutExpired=subprocess.TimeoutExpired, DEVNULL=subprocess.DEVNULL))
        patch.setattr(leader, "bring_session", lambda copy: self.sessions.append(machine(self.me)))
        patch.setattr(os, "fsync", lambda fd: None)  # no power is cut here, and it takes most of a run's time
        patch.setenv("HOME", str(at / "pc-home"))
        patch.delenv("XDG_CONFIG_HOME", raising=False)
        for one in (PC, LAPTOP):
            with self.as_(one):
                leading.was_said()

    @contextlib.contextmanager
    def as_(self, who: str) -> Iterator[None]:
        before = self.me
        self.stands_on(who)
        try:
            yield
        finally:
            self.stands_on(before)

    def stands_on(self, who: str) -> None:
        self.me = who
        queue.DIR, leading.DIR = self.dir / machine(who), self.dir / f"{machine(who)}-lead"
        os.environ["HOME"] = str(self.dir / f"{machine(who)}-home")

    def reaches(self, target: str) -> bool:
        if {machine(self.me), machine(target)} & self.off:
            return False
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
        self.target_hears(call.target, call.by, call.lowest)
        if goes == "is still at it":
            self.spawning.append(call)
        elif goes == "ends, its line typed":
            self.typed.append(call)
        elif goes == "begins":
            self.begins(call)

    def in_doubt(self, target: str) -> int:
        """The lowest number, or the next one where a worker is asked about that a disk put back left in doubt."""
        state = queue.load()
        return min((one.number for one in state.starting.values() if one.number and one.on == target), default=state.number + 1)

    def target_hears(self, target: str, by: str, lowest: int) -> None:
        self.lowest[target, by] = max(self.lowest[target, by], lowest)

    def begins(self, call: Call) -> None:
        if self.numbers[call.target].begin(call.by, call.number):
            self.made[call.ask] += 1
            self.runs.append((call.ask[0], call.target, self.now))
            self.began.append(self.runs[-1])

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
        self.target_hears(target, by, self.in_doubt(target))
        if said == "not" and any((name, on) == (start[3], target) and since >= self.now - int(start[4]) for name, on, since in self.began):
            said = "started"  # by its log there, where its number is none that was taken
        return None if self.unheard and self.unheard.pop(0) else said

    def over_ssh(self, to: str, words: list[str], given: str = "", within: float = 60, lead: object = None) -> tuple[int, str]:
        there, loss = LAPTOP if "laptop" in to else PC, self.losses.pop(0) if self.losses else ""
        said = words[next(at for at, word in enumerate(words) if word.endswith("mx/bin/queue")) + 1:]
        self.calls.append(said[0])
        if loss == "late":
            self.late.append((there, said, given))
        if not self.reaches(there) or loss in ("before", "late"):
            return queue.NO_SSH, ""
        if loss == "fails" or there in self.fails:
            return 1, self.fails.get(there, "it broke")
        if lead and (known := self.told(there, lead)) != lead:
            return leading.REFUSED, f"lead={' '.join(known.words)}\n"
        code, out = self.runs_there(there, said, given)
        return (queue.NO_SSH, "") if loss == "after" else (code, out)

    def runs_there(self, there: str, said: list[str], given: str) -> tuple[int, str]:
        command = {"told": lambda: queue.Told(), "start": lambda: queue.StartHere(said[1], float(said[3]), said[5]), "view": lambda: queue.View("--json" in said)}[said[0]]()
        out, stdin, told_to = io.StringIO(), sys.stdin, self.told_to
        sys.stdin, self.told_to = io.StringIO(given), True
        try:
            with self.as_(there), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = command.run([])
        except Crash:
            return 1, ""
        finally:
            sys.stdin, self.told_to = stdin, told_to
        return code, out.getvalue()

    # Who leads.

    def hear(self, said) -> object:
        """What `lead-number` does; test_the_number_* holds the two to each other."""
        known = max(leading.heard(), said)
        if known != leading.heard():
            leading.write("heard", " ".join(known.words))
            os.utime(leading.DIR / "heard", (self.now, self.now))
        return leading.heard()

    def told(self, there: str, said) -> object:
        with self.as_(there):
            known = self.hear(said)
        self.hears(there)
        return known

    def asks_who_leads(self, to: str, words: list[str]) -> tuple[int, str]:
        if not self.reaches(there := f"max@{to}"):
            return 255, "no route"
        return 0, f"lead={' '.join(self.told(there, leading.Lead(int(words[4]), *words[5:7])).words)}\n"

    def run_on(self, entry: dict, words: list[str], within: float = 0) -> tuple[int, str]:
        there = f"max@{entry['name']}"
        if not self.reaches(there):
            return 255, "no route"
        with self.as_(there), contextlib.redirect_stderr(io.StringIO()) as err:
            try:
                return 0, json.dumps(leader.superseded_here() if words == ["_superseded"] else leader.let_go(leading.Lead(int(words[1]), words[2])))
            except SystemExit as ended:
                return ended.code, err.getvalue().strip().splitlines()[-1]

    def types_leader(self, who: str, off: bool = False) -> str:
        """What `leader <who>` says, typed on that machine."""
        with self.as_(who), contextlib.redirect_stderr(io.StringIO()) as self.failed_with:
            return "\n".join(leader.take_the_lead(off))

    def runs_on_it(self, words: list[str], **_: object) -> subprocess.CompletedProcess:
        """The commands `leader` runs on its own machine."""
        here, (command, *said) = machine(self.me), (Path(words[0]).name, *words[1:])
        called = " ".join((command, *said[:1]))
        if called == "session-copies --led" and called in self.breaks:
            return subprocess.CompletedProcess(words, 0, "", self.breaks[called])  # a source that does not answer is no failure of it
        if why := self.breaks.get(called, ""):
            return subprocess.CompletedProcess(words, 1, "", why)
        if why is None:
            raise subprocess.TimeoutExpired(words, 1)
        if called == "hv stop":
            self.hypervisors.discard(here)
        elif called == "hv start":
            return subprocess.CompletedProcess(words, 0 if self.starts_hypervisor() else 1, "", "another leads")
        elif called == "drain _let-go":
            self.drains.discard(here)
        else:
            assert called == "session-copies --led"
            name = said[-1].partition("=")[0]
            assert name not in self.hypervisors | self.drains, "what it copies still writes"
            self.copies(name)
        return subprocess.CompletedProcess(words, 0, "1 pulled", "")

    def starts_hypervisor(self) -> bool:
        with contextlib.redirect_stderr(io.StringIO()):
            if starts := leader.may() == 0:
                self.hypervisors.add(machine(self.me))
        return starts

    def hears(self, on: str) -> None:
        """The hypervisor ends once another machine leads, as its extension has it."""
        with self.as_(on):
            if leading.may_run(hosts.machines(), machine(on)) == "follows":
                self.hypervisors.discard(machine(on))

    def leaders(self) -> list[str]:
        found = []
        for one in (PC, LAPTOP):
            with self.as_(one):
                if machine(one) not in self.off and queue.standing() == "leads":
                    found.append(machine(one))
        return found

    def copies(self, name: str) -> None:
        """What `session-copies` brings here of the state of another machine."""
        copy = leader.copy_of(name)
        state = self.dir / name / "state.json"
        with contextlib.redirect_stderr(io.StringIO()):
            session_copies.keep_what_was_led(copy, json.loads(state.read_text())["writes"] if state.exists() else None, leading.began(self.dir / f"{name}-lead"))
        for source, at in ((self.dir / name / "state.json", leading.QUEUE), *((self.dir / f"{name}-lead" / one, leading.STATE / one) for one in ("heard", "began", "moves"))):
            (copy / at).unlink(missing_ok=True)
            if source.exists():
                (copy / at).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, copy / at)
        for part in (leading.HYPERVISOR, leading.INPUTS, leading.DRAIN, *leading.DRAIN_KEEPS):  # a mirror: what is gone there goes here
            source, at = self.dir / f"{name}-home" / part, copy / part
            shutil.rmtree(at) if at.is_dir() else at.unlink(missing_ok=True)
            at.parent.mkdir(parents=True, exist_ok=True)
            if source.exists():
                (shutil.copytree if source.is_dir() else shutil.copy2)(source, at)
        copy.mkdir(parents=True, exist_ok=True)
        copy.with_name(f"{copy.name}.pulled.json").write_text(json.dumps({"at": self.now}))

    def pulls(self, on: str) -> list[str]:
        """What the service of `session-copies` does on a machine: it asks who leads, copies those that answer, and tidies up."""
        with self.as_(on):
            leading.ask_around(hosts.machines(), machine(on))
            for name in [one["name"] for one in leader.may_lead()]:
                if name != machine(on) and self.reaches(f"max@{name}"):
                    self.copies(name)
            return leader.tidy()

    def memory(self, who: str) -> Path:
        return self.dir / f"{machine(who)}-home" / leading.HYPERVISOR / "optchat/profiles/hv/log"

    def remembers(self, who: str, what: str) -> None:
        self.memory(who).parent.mkdir(parents=True, exist_ok=True)
        with self.memory(who).open("a") as out:
            out.write(f"{what}\n")
        os.utime(self.memory(who), (self.now, self.now))

    def goes_down(self, name: str) -> None:
        self.off.add(name)
        self.hypervisors.discard(name)
        self.runs = [one for one in self.runs if machine(one[1]) != name]

    def boots_up(self, name: str) -> None:
        self.off.discard(name)
        self.boots[name] += 1

    def highest_start(self, target: str) -> int | None:
        return self.numbers[target].highest[self.me] if self.reaches(target) else None

    # What a user or a service does on a machine.

    def add(self, on: str, name: str) -> tuple[int, str]:
        said = io.StringIO()
        with self.as_(on), contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            return queue.Add(f"dispatch-lamp-{name}").run(["start", "{}"]), said.getvalue()

    def looks(self, on: str) -> None:
        with self.as_(on), contextlib.suppress(Crash):
            queue.one_look()
        self.hears(on)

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
