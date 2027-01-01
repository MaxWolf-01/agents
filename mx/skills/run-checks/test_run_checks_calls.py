"""What a call of `run-checks` makes of what `hosts` and the machines answer, both standing in, as is the clock.
That it reaches a real machine is test_run_checks.py's."""

import fcntl
import json
import os
import signal
import subprocess
import sys
import threading
from collections import deque
from collections.abc import Callable, Iterator
from pathlib import Path
from queue import Empty
from types import FrameType, SimpleNamespace
from typing import NamedTuple

import pytest

import on_host
import run_checks
from check_runs import SILENT

COMMIT = "c0ffee" * 6
PLAIN, GPUS, HERE = "agent@plain", "agent@gpus", "me@here"
REFUSAL = "room: this laptop takes no heavy run while another machine answers"
GPU_TEST = json.dumps({"test": "t.py::test_forward", "needs": ["gpu"], "here": False})


class Called(NamedTuple):
    """What a call made of it: its exit status, its stderr and its stdout."""

    code: int
    said: str
    out: str


class Clock:
    """Time that passes only once every thread waits for it: `get`, the call's own wait for news, moves it on to what comes next."""

    def __init__(self) -> None:
        self.now, self.running, self.sleepers, self.over = 1e9, 0, {}, False
        self.moved = threading.Condition()

    def sleep(self, seconds: float) -> None:
        me = threading.get_ident()
        with self.moved:
            if me == threading.main_thread().ident:
                self.now += seconds
                return
            self.sleepers[me] = self.now + seconds
            self.running -= 1
            self.moved.notify_all()
            self.moved.wait_for(lambda: self.over or me not in self.sleepers)
        if self.over:
            sys.exit("the test is over")

    def thread(self, target: Callable[[], None], daemon: bool) -> SimpleNamespace:
        def run() -> None:
            try:
                target()
            finally:
                with self.moved:
                    self.running -= 1
                    self.moved.notify_all()

        def start() -> None:
            with self.moved:
                self.running += 1
            threading.Thread(target=run, daemon=daemon).start()
        return SimpleNamespace(start=start)

    def queue(self) -> SimpleNamespace:
        news: deque = deque()

        def get(timeout: float | None) -> object:
            until = float("inf") if timeout is None else self.now + max(0, timeout)
            with self.moved:
                while True:
                    assert self.moved.wait_for(lambda: self.running == 0, 30), "a machine never came to rest"
                    if news:
                        said = news.popleft()
                        if isinstance(said, BaseException):
                            raise said
                        return said
                    wakes = min(self.sleepers, key=self.sleepers.__getitem__, default=None)
                    if wakes is None or self.sleepers[wakes] > until:
                        assert until < float("inf"), "the call waits for nothing"
                        self.now = until
                        raise Empty
                    self.now = max(self.now, self.sleepers.pop(wakes))
                    self.running += 1
                    self.moved.notify_all()
        return SimpleNamespace(get=get, put=news.append)


class Machines:
    """The machines `hosts` lists, and what becomes of the runs they are given."""

    def __init__(self, repo: Path, clock: Clock) -> None:
        self.repo, self.clock = repo, clock
        self.offers = {PLAIN: ["x86_64"], GPUS: ["gpu"]}
        """Those that are listed, best first."""
        self.room_from: dict[str, float] = {}
        """The seconds from the start on which each has room; the others have it all along."""
        self.away: dict[str, tuple[float, float]] = {}
        """From when to when one does not answer."""
        self.does: dict[str, list] = {}
        """What the runs on each do, one after the other: seconds that pass, what is printed, a call made, an exit status."""
        self.here = "x86_64 nix mem=8G"
        self.dirty = ""
        self.in_shell = False
        self.may: Callable[[], int] | None = None
        """What `room may` exits with here; without it, `room` knows no such question."""
        self.opens: dict[str, float] = {}
        """From when a machine that takes work by word is open; closed, it takes it only while no other answers."""
        self.fails = 0  # `hosts place`'s exit where it is none of its answers
        self.reports: list[str] = []
        self.no_send: set[str] = set()
        self.drops = ""
        """The step at which the line drops, once and for a minute."""
        self.made = {"out.xml": "file", "shots": "directory"}
        self.only: dict[str, list[str]] = {}
        """The tests the run in each tree is for, where it is not for all."""
        self.trees: list[tuple[str, str]] = []
        """Those not removed yet."""
        self.runs: list[SimpleNamespace] = []
        self.ended: dict[str, str] = {}
        """How the run in each tree ended."""
        self.brought: list[str] = []
        self.asked: list[tuple[str, ...]] = []

    @property
    def at(self) -> float:
        return self.clock.now - 1e9

    def is_away(self, host: str) -> bool:
        since, until = self.away.get(host, (0, 0))
        return since <= self.at < until

    def is_closed(self, host: str) -> bool:
        return self.at < self.opens.get(host, 0) and not all(map(self.is_away, {HERE, *self.offers} - {host}))

    def hosts(self, *args: str) -> subprocess.CompletedProcess[str]:
        self.asked.append(args)
        if args[0] == "offers":
            return subprocess.CompletedProcess(args, 0 if self.here else 1, self.here, "" if self.here else "no such machine")
        needs = {need for need in args if need in ("gpu", "camera")}
        could = [dict(target=name, offers=offers, for_one_kb=32 * 1048576, state="unreachable" if self.is_away(name) else "up",
                      refusal="unreachable" if self.is_away(name) else "0G is free" if self.at < self.room_from.get(name, 0) else None,
                      closed="closed" if self.is_closed(name) else None, never=None)
                 for name, offers in self.offers.items() if needs <= set(offers)]
        could.sort(key=lambda one: (one["refusal"] or one["closed"]) is not None)
        code = self.fails or (run_checks.UNPLACED if not could else run_checks.WAITS if could[0]["refusal"] or could[0]["closed"] else 0)
        others = [dict(target=name, refusal=None, closed=None, never=f"it does not offer {' '.join(needs - set(offers))}") for name, offers in self.offers.items() if not needs <= set(offers)]
        return subprocess.CompletedProcess(args, code, json.dumps(could + others), "none takes it\n" if code else "")

    def room(self, *args: str) -> subprocess.CompletedProcess[str]:
        if args == ("run", "--help"):
            return subprocess.CompletedProcess(args, 0, "usage: room run [--needs STR]" + (" [--may]" if self.may else ""), "")
        assert args[:2] == ("may", "--as") and self.may
        exits = self.may()
        return subprocess.CompletedProcess(args, exits, "", f"{REFUSAL}\n" if exits == run_checks.REFUSED else "")

    def git(self, repo: Path, *args: str) -> str:
        return {"--porcelain": self.dirty, "--local-env-vars": "GIT_DIR\nGIT_CONFIG_COUNT", "--show-toplevel": str(self.repo), "--verify": COMMIT}[args[1]]

    def write(self, host: str, tree: str, name: str, text: str) -> None:
        if name == "only":
            self.only[tree] = text.split()

    def make(self, host: str, tree: str) -> None:
        if self.drops == "make":
            self.drop(host)
        if host in self.no_send:
            raise SystemExit(f"could not make the tree on {host}: no route")
        self.trees.append((host, tree))

    def start(self, host: str, tree: str, script: str, memory: str, eta: str, label: str, worker: str, offers: str, starts: str, at: str,
              unasked: str, landing: str, *command: str, as_worker: bool) -> None:
        self.runs.append(SimpleNamespace(host=host, memory=memory, eta=eta, label=label, worker=worker, offers=offers.split(), command=command, at=self.at,
                                         unasked=bool(unasked), landing=landing, only=self.only.get(tree, [])))

    def followed(self, host: str, tree: str, log, show: Callable[[bytes], object]) -> str | None:
        while True:
            if self.is_away(host):
                return None
            if tree in self.ended:
                return self.ended[tree]
            does = self.does.setdefault(host, [])
            step = does.pop(0) if does else None
            if step is None:
                self.does[host] = [run_checks.STARTS, "it ran\n", 0]
            elif isinstance(step, float):
                left = min(step, self.away.get(host, (float("inf"), 0))[0] - self.at)
                self.clock.sleep(left if left > 0 else step)
                if 0 < left < step:
                    does.insert(0, step - left)
            elif isinstance(step, BaseException):
                raise step
            elif callable(step):
                step()
            elif isinstance(step, int) or step in ("", on_host.GONE):
                self.ended[tree] = str(step)
            else:
                log.write(step.encode())
                log.flush()
                show(step.encode())

    def on(self, host: str, step: str, script: str, *args: str) -> str:
        if step == self.drops:
            self.drop(host)
        if step.startswith("look for"):
            return self.made.get(args[0].partition(f"/{self.repo.name}/")[2], "none") + "\n"
        return self.reports.pop(0) if self.reports else ""

    def drop(self, host: str) -> None:
        step, self.drops, self.away = self.drops, "", {host: (self.at, self.at + 60)}
        raise SystemExit(f"could not {step} on {host}: the line dropped")

    def copy(self, step: str, *args: str) -> None:
        if step == self.drops:
            self.drop(PLAIN)
        self.brought.append(args[-1])

    def remove(self, host: str, tree: str) -> bool:
        if self.is_away(host):
            self.clock.sleep(10)  # as long as ssh takes to give up
        else:
            self.trees = [one for one in self.trees if one != (host, tree)]
        return not self.is_away(host)

    @property
    def left(self) -> list[str]:
        """The hosts on which a run is still to be ended."""
        return [path.read_text() for path in (self.repo / "state/left").glob("*")]


@pytest.fixture
def machines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Machines]:
    clock = Clock()
    stand_in = Machines(tmp_path, clock)
    for name in ("git", "make", "write", "start", "followed", "on", "copy", "remove"):
        monkeypatch.setattr(on_host, name, getattr(stand_in, name))
    for name, value in dict(home_of=lambda top: top, has_dev_shell=lambda top, commit: stand_in.in_shell, lacking=lambda host, tree, sent: [1_500_000],
                            send=lambda *_: None, this_host=lambda: HERE, leave_uvs_environment=lambda env: None,
                            answers=lambda host: not stand_in.is_away(host), hang_up=lambda: None).items():
        monkeypatch.setattr(on_host, name, value)
    monkeypatch.setenv("ROOM_MAY", "1")  # as an agent's shell has it
    monkeypatch.setattr(run_checks, "hosts", stand_in.hosts)
    monkeypatch.setattr(run_checks, "room", stand_in.room)
    monkeypatch.setattr(run_checks, "STATE", tmp_path / "state")
    monkeypatch.setattr(run_checks, "LEFT", tmp_path / "state/left")
    monkeypatch.setattr(run_checks, "have_ended_what_is_left", lambda: None)
    monkeypatch.setattr(run_checks, "time", SimpleNamespace(time=lambda: clock.now, monotonic=lambda: clock.now, sleep=clock.sleep))
    monkeypatch.setattr(run_checks, "threading", SimpleNamespace(Thread=clock.thread, RLock=threading.RLock))
    monkeypatch.setattr(run_checks, "SimpleQueue", clock.queue)
    handlers = {one: signal.getsignal(one) for one in (signal.SIGINT, signal.SIGTERM)}
    yield stand_in
    with clock.moved:
        clock.over = True
        clock.moved.notify_all()
    for one, handler in handlers.items():
        signal.signal(one, handler)


@pytest.fixture
def call(machines: Machines, monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture) -> Callable[..., Called]:
    def one(*args: str) -> Called:
        monkeypatch.setattr("sys.argv", ["run-checks", *args])
        with pytest.raises(SystemExit) as done:
            try:
                run_checks.ended(run_checks.main())
            except SystemExit as refused:
                run_checks.ended(refused.code)
        out, err = capsysbinary.readouterr()
        return Called(done.value.code or 0, err.decode(), out.decode())

    return one


def test_a_command_runs_on_the_machine_placed_for_it_and_leaves_nothing_but_its_log(machines: Machines, call, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MX_RUN", "dispatch-lamp-hub-179")
    machines.does[PLAIN], machines.dirty = [run_checks.STARTS + "it ran\n", 3], " M a\n M b\n"
    code, said, out = call("--needs", "mem=2G", "--bring", "out.xml", "--bring", "shots/", "--bring=never", "make", "check")
    assert (code, out) == (3, "it ran\n")
    (run,) = machines.runs
    assert (run.host, run.memory, run.command, run.label, run.worker) == (PLAIN, "2G", ("make", "check"), "make check", "dispatch-lamp-hub-179")
    assert machines.brought == [str(machines.repo / "out.xml"), f"{machines.repo / 'shots'}/"] and "left no never on agent@plain" in said
    assert "2 uncommitted changes here are not in c0ffeec0ffee" in said and "sending 1.5 MB" in said
    assert machines.trees == [] and sorted(path.name for path in (machines.repo / "state").glob("*/*")) == ["1.log", "lock"]


def test_a_command_runs_in_its_commits_dev_shell_on_a_machine_with_nix(machines: Machines, call) -> None:
    machines.in_shell = True
    call("--as", "check", "make", "check")
    assert machines.runs[0].command == (*run_checks.DEV_SHELL, "make", "check") and machines.runs[0].label == "check"
    assert machines.asked[0][-2:] == ("--needs", "nix")


def test_a_test_the_first_machine_lacks_something_for_runs_on_one_that_has_it(machines: Machines, call) -> None:
    machines.reports = [GPU_TEST, json.dumps({"test": "t.py::test_forward", "ran": True})]
    code, said, _ = call("--bring", "out.xml", "--eta", "5m", "make", "test")
    assert code == 0, said
    assert [(run.host, run.eta, "gpu" in run.offers) for run in machines.runs] == [(PLAIN, "", False), (GPUS, "5m", True)]
    assert machines.brought == [str(machines.repo / "out.xml"), str(machines.repo / "out.xml.2")]
    assert "goes to agent@gpus for 1 test: t.py::test_forward (needs gpu)" in said


@pytest.mark.parametrize("landing", ["1", ""])
def test_each_machine_is_told_whether_the_run_is_a_landing(machines: Machines, call, monkeypatch: pytest.MonkeyPatch, landing: str) -> None:
    monkeypatch.setenv("ROOM_LANDING", landing)
    machines.reports = [GPU_TEST, json.dumps({"test": "t.py::test_forward", "ran": True})]
    call("make", "test")
    assert [(run.host, run.landing) for run in machines.runs] == [(PLAIN, landing), (GPUS, landing)]


def test_a_test_no_machine_takes_fails_the_call_by_name(machines: Machines, call) -> None:
    machines.reports = [GPU_TEST]
    del machines.offers[GPUS]
    code, said, _ = call("make", "test")
    assert code == 1 and "ran nowhere: t.py::test_forward (needs gpu)" in said


def test_the_tests_left_ask_for_what_they_need_and_not_for_what_the_whole_suite_did(machines: Machines, call) -> None:
    big = dict(test="t.py::test_big", needs=["gpu", "mem=12G"])
    machines.reports = [GPU_TEST + "\n" + json.dumps(big | {"here": False}),
                        json.dumps({"test": "t.py::test_forward", "ran": True}) + "\n" + json.dumps(big | {"here": False}), json.dumps({"test": "t.py::test_big", "ran": True})]
    code, said, _ = call("--needs", "mem=16G", "make", "test")
    assert code == 0, said
    assert [(run.host, run.memory, run.label) for run in machines.runs] == [
        (PLAIN, "16G", "make test"), (GPUS, "", "make test, the tests left"), (GPUS, "12G", "make test, the tests left")]
    assert "mem=4G" in machines.runs[1].offers and "mem=12G" in machines.runs[2].offers


def test_a_call_that_failed_waits_for_no_room_for_the_tests_it_left(machines: Machines, call) -> None:
    machines.reports, machines.does[PLAIN], machines.room_from = [GPU_TEST], [run_checks.STARTS, 2], {GPUS: 60}
    code, said, _ = call("make", "test")
    assert (code, [run.host for run in machines.runs]) == (2, [PLAIN]) and "ran nowhere: t.py::test_forward (needs gpu)" in said


def test_the_tests_a_failed_run_left_go_to_this_machine_where_no_other_offers_what_they_need(machines: Machines, call) -> None:
    machines.reports, machines.does[PLAIN], machines.here = [GPU_TEST, json.dumps({"test": "t.py::test_forward", "ran": True})], [run_checks.STARTS, 2], "gpu"
    del machines.offers[GPUS]
    code, said, _ = call("make", "test")
    assert (code, [run.host for run in machines.runs]) == (2, [PLAIN, HERE]) and "ran nowhere" not in said


# --- a laptop, which takes a check only while no other machine answers


def closed(machines: Machines) -> Callable[[], int]:
    """`room may` on a closed laptop, by the rule max set on 2026-12-30."""
    machines.opens[HERE] = 1e6
    return lambda: 0 if all(map(machines.is_away, (PLAIN, GPUS))) else run_checks.REFUSED


def test_a_check_waits_for_a_full_machine_before_a_closed_laptop_takes_it(machines: Machines, call) -> None:
    machines.offers = {HERE: ["x86_64"], **machines.offers}
    machines.may, machines.room_from = closed(machines), {PLAIN: 5000, GPUS: 1e6}
    machines.does = {PLAIN: ["room: it waits\n", 5000.0, run_checks.STARTS, 0]}
    code, said, _ = call("make", "test")
    assert (code, [run.host for run in machines.runs]) == (0, [PLAIN]) and said.count(REFUSAL) == 1


@pytest.mark.parametrize("listed", [True, False])
def test_a_closed_laptop_takes_a_check_once_no_other_machine_answers(machines: Machines, call, listed: bool) -> None:
    machines.offers = {**machines.offers, **({HERE: ["x86_64"]} if listed else {})}
    machines.may, machines.away = closed(machines), {PLAIN: (50, 1e6), GPUS: (600, 1e6)}
    machines.does, machines.room_from = {PLAIN: [run_checks.STARTS, 9000.0], GPUS: ["room: it waits\n", 9000.0]}, {GPUS: 1e6}
    code, _, _ = call("make", "test")
    assert code == 0 and [run.host for run in machines.runs] == [PLAIN, GPUS, HERE] and 600 <= machines.runs[-1].at <= 600 + SILENT + run_checks.LOOK
    assert not any(run.unasked for run in machines.runs)


@pytest.mark.parametrize("args", [["--here"], ["--needs", "camera"]])
def test_a_check_only_a_closed_laptop_could_run_gives_no_result_and_says_why(machines: Machines, call, args: list[str]) -> None:
    machines.may, machines.here = closed(machines), "camera"
    code, said, _ = call(*args, "make", "test")
    assert code == 125 and REFUSAL in said and machines.runs == [] and machines.at == 0


@pytest.mark.parametrize("listed", [True, False])
def test_a_check_for_this_machine_first_goes_to_another_while_this_one_is_closed(machines: Machines, call, listed: bool) -> None:
    """2027-01-01, yapit: no flake names what its check uses, so its landings were tied to the closed laptop."""
    machines.offers = {**({HERE: ["x86_64"]} if listed else {}), **machines.offers}
    machines.may, machines.does = closed(machines), {PLAIN: [run_checks.STARTS, 3]}
    code, said, _ = call("--here-first", "make", "test")
    assert (code, [run.host for run in machines.runs]) == (3, [PLAIN]) and REFUSAL in said


def test_a_check_for_this_machine_first_stays_on_it_while_it_takes_the_check(machines: Machines, call) -> None:
    machines.does[HERE] = ["room: it waits\n", 5000.0, run_checks.STARTS, 3]
    code, _, _ = call("--here-first", "make", "test")
    assert (code, [run.host for run in machines.runs]) == (3, [HERE])


def test_a_check_for_this_machine_first_goes_to_another_where_this_one_loses_it(machines: Machines, call) -> None:
    machines.does = {HERE: [run_checks.STARTS, ""], PLAIN: [run_checks.STARTS, 3]}
    code, _, _ = call("--here-first", "make", "test")
    assert (code, [run.host for run in machines.runs]) == (3, [HERE, PLAIN])


def test_a_check_for_this_machine_first_goes_where_what_it_needs_is(machines: Machines, call) -> None:
    code, said, _ = call("--here-first", "--needs", "gpu", "make", "test")
    assert (code, [run.host for run in machines.runs]) == (0, [GPUS]), said


def test_a_check_no_machine_takes_names_each_with_its_reason(machines: Machines, call) -> None:
    machines.may, machines.no_send, machines.here = closed(machines), {GPUS}, "gpu"
    code, said, _ = call("--here-first", "--needs", "gpu", "make", "test")
    assert code == 125 and machines.runs == []
    (line,) = [line for line in said.splitlines() if "no machine took it" in line]
    assert f"{PLAIN}: it does not offer gpu" in line and f"{HERE}: {REFUSAL}" in line and f"{GPUS}: could not make the tree on {GPUS}: no route" in line


@pytest.mark.parametrize("shell", [{}, {"ROOM_MAY": "0"}])
@pytest.mark.parametrize("args", [["--here"], ["--needs", "camera"]])
def test_what_a_person_types_on_a_closed_laptop_starts_there_unasked(machines: Machines, call, monkeypatch: pytest.MonkeyPatch, args: list[str], shell: dict[str, str]) -> None:
    monkeypatch.delenv("ROOM_MAY")
    for name, value in shell.items():
        monkeypatch.setenv(name, value)
    machines.may, machines.here = closed(machines), "camera"
    code, said, _ = call(*args, "make", "test")
    assert (code, [(run.host, run.unasked) for run in machines.runs]) == (0, [(HERE, True)]) and REFUSAL not in said


def test_what_a_person_sends_to_another_machine_is_asked_about_there(machines: Machines, call, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ROOM_MAY", "0")
    code, _, _ = call("make", "test")
    assert (code, [(run.host, run.unasked) for run in machines.runs]) == (0, [(PLAIN, False)])


def test_a_question_that_fails_is_a_no(machines: Machines, call) -> None:
    machines.may = lambda: 70
    code, said, _ = call("--here", "make", "test")
    assert code == 125 and "`room may` exited 70" in said and machines.runs == []


def test_a_laptop_that_refuses_at_the_start_gives_no_red_check_and_may_take_it_later(machines: Machines, call) -> None:
    answers = iter([0, run_checks.REFUSED])
    machines.may, machines.does[HERE] = lambda: next(answers), [f"{REFUSAL}\n", run_checks.REFUSED]
    code, said, _ = call("--here", "make", "test")
    assert code == 125 and said.count(REFUSAL) == 2 and machines.trees == []
    machines.may, machines.does[HERE] = lambda: 0, [f"{REFUSAL}\n", run_checks.REFUSED]
    code, said, _ = call("--here", "make", "test")
    assert code == 0 and "goes back" in said


def test_only_the_tests_no_other_machine_could_run_start_on_a_closed_laptop_unasked(machines: Machines, call) -> None:
    """D22: the tests of a release that need `claude-shell`, here the camera's. `plain` left one that `gpus` can run, too."""
    needing = {"t.py::test_photo": ["camera"], "t.py::test_forward": ["gpu"], "t.py::test_film": ["camera", "gpu"]}
    left = "\n".join(json.dumps(dict(test=test, needs=needs, here=False)) for test, needs in needing.items())
    machines.offers[HERE], machines.may, machines.here = ["camera"], closed(machines), "camera"
    machines.does = {PLAIN: [run_checks.STARTS, 1]}
    machines.reports = [left, json.dumps({"test": "t.py::test_photo", "ran": True}), json.dumps({"test": "t.py::test_forward", "ran": True})]
    code, said, _ = call("--needs", "mem=16G", "make", "test")
    assert [(run.host, run.unasked, run.only, run.memory) for run in machines.runs] == [
        (PLAIN, False, [], "16G"), (HERE, True, ["t.py::test_photo", "t.py::test_film"], ""), (GPUS, False, ["t.py::test_forward", "t.py::test_film"], "")]
    assert code == 1 and "ran nowhere: t.py::test_film (needs camera, gpu)" in said


def test_a_closed_laptop_seen_from_another_machine_takes_a_check_once_it_is_open(machines: Machines, call) -> None:
    machines.offers, machines.opens = {PLAIN: ["x86_64"], GPUS: ["gpu"]}, {GPUS: 1000}
    code, _, _ = call("--needs", "gpu", "make", "test")
    assert code == 0 and [run.host for run in machines.runs] == [GPUS] and 1000 <= machines.runs[0].at <= 1000 + run_checks.LOOK


def test_a_machine_elsewhere_that_closes_as_a_check_comes_up_there_may_take_it_later(machines: Machines, call) -> None:
    machines.does[PLAIN] = [f"{REFUSAL}\n", run_checks.REFUSED]
    code, said, _ = call("make", "test")
    assert code == 0 and [run.host for run in machines.runs] == [PLAIN, PLAIN] and f"{PLAIN} takes the check no longer" in said


def test_a_test_a_silent_machine_may_offer_what_it_needs_for_is_no_exception(machines: Machines, call) -> None:
    machines.offers[HERE], machines.here, machines.reports = ["gpu"], "gpu", [GPU_TEST]
    machines.may, machines.away = closed(machines), {GPUS: (0, 1e6)}
    code, said, _ = call("make", "test")
    assert code == 1 and [run.host for run in machines.runs] == [PLAIN] and REFUSAL in said and "ran nowhere: t.py::test_forward" in said


# --- a machine that goes silent, dies, or has no room


def test_a_run_whose_machine_goes_silent_starts_on_another_and_the_first_result_counts(machines: Machines, call) -> None:
    machines.does = {PLAIN: [run_checks.STARTS, "plain began\n", 600.0, "plain ended\n", 1], GPUS: [run_checks.STARTS, "gpus began\n", 60.0, "gpus ended\n", 0]}
    machines.away = {PLAIN: (50, 1e6)}
    code, said, out = call("--bring", "out.xml", "make", "test")
    assert code == 0 and [(run.host, run.at) for run in machines.runs] == [(PLAIN, 0), (GPUS, 50 + SILENT)]
    assert machines.at == 50 + SILENT + 60
    assert out == "plain began\ngpus began\ngpus ended\n" and "what follows is what agent@gpus prints, in place of agent@plain" in said
    assert len(machines.brought) == 1 and [host for host, _ in machines.trees] == machines.left == [PLAIN]


def test_a_line_that_comes_back_in_time_costs_nothing(machines: Machines, call) -> None:
    machines.does, machines.away = {PLAIN: [run_checks.STARTS, 300.0, "it ran\n", 4]}, {PLAIN: (50, 50 + SILENT - 40)}
    code, _, out = call("make", "test")
    assert (code, out, [run.host for run in machines.runs], machines.trees, machines.left) == (4, "it ran\n", [PLAIN], [], [])


def test_a_silent_run_that_answers_again_may_still_give_the_result(machines: Machines, call) -> None:
    machines.does = {PLAIN: [run_checks.STARTS, "plain began\n", 300.0, "plain ended\n", 1], GPUS: [run_checks.STARTS, "gpus began\n", 900.0, 0]}
    machines.away = {PLAIN: (50, 50 + SILENT + 60)}
    code, said, out = call("make", "test")
    assert code == 1 and out == "plain began\ngpus began\nplain ended\n" and "agent@plain ran everything and exited 1" in said
    assert machines.trees == machines.left == []


def test_a_run_whose_machine_dies_starts_on_this_one_where_no_other_answers(machines: Machines, call) -> None:
    machines.does, machines.away = {PLAIN: [run_checks.STARTS, 600.0]}, {PLAIN: (50, 1e6), GPUS: (0, 1e6)}
    code, said, _ = call("make", "test")
    assert code == 0 and [(run.host, run.at) for run in machines.runs] == [(PLAIN, 0), (HERE, 50 + SILENT)]
    assert "no other machine that could run it answers, so it goes to this one" in said


@pytest.mark.parametrize("end", ["", on_host.GONE])
def test_a_run_that_was_cut_off_starts_on_another_machine_at_once(machines: Machines, call, end: str) -> None:
    machines.does = {PLAIN: [run_checks.STARTS, 20.0, end], GPUS: [run_checks.STARTS, 3]}
    code, said, _ = call("make", "test")
    assert code == 3 and [(run.host, run.at) for run in machines.runs] == [(PLAIN, 0), (GPUS, 20)] and "agent@plain was cut off" in said
    assert machines.trees == []


def test_a_call_whose_run_every_machine_loses_says_why_and_ends(machines: Machines, call) -> None:
    machines.no_send, machines.here = {PLAIN}, "x86_64"
    machines.does = {GPUS: ["room: it needs 30G, and this machine never has more than 8G for one run\n", 2], HERE: [run_checks.STARTS, ""]}
    code, said, _ = call("make", "test")
    assert code == 125 and "no route" in said and "agent@gpus did not start it: room: it needs 30G" in said and "me@here was cut off" in said
    assert machines.trees == [] and not list((machines.repo / "state").glob("*/state.json"))


def test_each_try_of_a_run_has_a_log_of_its_own(machines: Machines, call) -> None:
    machines.room_from = {PLAIN: 1e6, GPUS: 60}
    machines.does = {PLAIN: [5000.0], GPUS: [run_checks.STARTS, "gpus began\n", 400.0, "gpus goes on\n", 2000.0, 1],
                     HERE: [run_checks.STARTS, "here began\n", 600.0, "here ended\n", 0]}
    machines.away = {PLAIN: (100, 1e6), GPUS: (100, 100 + SILENT + 60)}
    code, _, out = call("make", "test")
    assert [run.host for run in machines.runs] == [PLAIN, GPUS, HERE]
    assert (code, out) == (0, "gpus began\nhere began\nhere ended\n")
    assert len(list((machines.repo / "state").glob("*/*.log"))) == 3


def test_a_run_lost_after_more_than_an_hour_waits_an_hour_for_the_next_machine(machines: Machines, call) -> None:
    machines.offers["agent@other"] = ["gpu"]
    machines.does = {GPUS: [run_checks.STARTS, 4000.0, ""]}
    machines.away = {"agent@other": (3000, 4300)}
    code, said, _ = call("--needs", "gpu", "make", "test")
    assert (code, [run.host for run in machines.runs]) == (0, [GPUS, "agent@other"]), said


@pytest.mark.parametrize("step", ["read the run's report", "look for out.xml", "bring out.xml from agent@plain"])
def test_a_line_that_drops_once_the_run_has_ended_costs_its_result_nothing(machines: Machines, call, step: str) -> None:
    machines.does[PLAIN], machines.drops = [run_checks.STARTS, "it ran\n", 50.0, 4], step
    code, said, out = call("--bring", "out.xml", "make", "test")
    assert (code, out, [run.host for run in machines.runs], machines.trees, len(machines.brought)) == (4, "it ran\n", [PLAIN], [], 1), said


def test_a_silent_run_is_left_to_be_ended_as_soon_as_another_machine_has_it(machines: Machines, call, monkeypatch: pytest.MonkeyPatch) -> None:
    machines.room_from, machines.away = {PLAIN: 1e6, GPUS: 160}, {PLAIN: (50, 1e6)}
    machines.does = {PLAIN: [5000.0], GPUS: ["room: it waits\n", 60.0, run_checks.STARTS, 3000.0, 0]}
    asked: list[float] = []
    monkeypatch.setattr(run_checks, "have_ended_what_is_left", lambda: asked.append(machines.at) if machines.left else None)
    assert call("make", "test").code == 0 and machines.at > 3000 and asked[0] < 400


def test_a_call_killed_while_it_ends_a_run_leaves_it_to_be_ended(machines: Machines, call, monkeypatch: pytest.MonkeyPatch) -> None:
    tries: list[str] = []

    def killed(host: str, tree: str) -> bool:
        tries.append(tree)
        assert len(tries) == 1, "the run is ended by one at a time"
        assert not run_checks.ended_later(run_checks.LEFT / tree)
        raise KeyboardInterrupt

    with monkeypatch.context() as here:
        here.setattr(on_host, "remove", killed)
        with pytest.raises(KeyboardInterrupt):
            call("make", "test")
    assert machines.left == [PLAIN]
    run_checks.end_what_is_left()
    assert machines.left == machines.trees == []


def test_a_file_that_cannot_be_brought_leaves_the_result_as_it_is(machines: Machines, call, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(on_host, "copy", lambda step, *args: sys.exit(f"could not {step}: no rsync there"))
    code, said, _ = call("--bring", "out.xml", "make", "test")
    assert (code, [run.host for run in machines.runs]) == (0, [PLAIN]) and "no rsync there" in said


def test_the_only_machine_is_tried_again_after_a_line_that_drops_as_the_commit_is_sent(machines: Machines, call) -> None:
    machines.drops = "make"
    code, said, _ = call("--needs", "gpu", "make", "test")
    assert (code, [run.host for run in machines.runs]) == (0, [GPUS]) and machines.at < 120 and "may be tried again" in said


def test_an_error_while_a_run_is_followed_is_no_silence(machines: Machines, call) -> None:
    machines.does[PLAIN] = [run_checks.STARTS, OSError("no space left on this disk")]
    code, said, _ = call("make", "test")
    assert (code, [run.host for run in machines.runs]) == (0, [PLAIN, GPUS]) and "no space left on this disk" in said


def test_a_stop_that_comes_at_any_line_forgets_no_tree_and_ends(machines: Machines, call) -> None:
    """The scene goes through a silent machine, another one's try and the first one's return. Each line is stopped at as it is first met."""
    met: set[tuple[str, int]] = set()
    measuring = sys.gettrace()

    def stopped_at_a_new_line(frame: FrameType, event: str, _: object) -> Callable | None:
        at = (frame.f_code.co_name, frame.f_lineno)
        if event == "line" and at not in met and signal.getsignal(signal.SIGTERM) is run_checks.stop:
            met.add(at)
            sys.settrace(None)
            run_checks.stop(signal.SIGTERM, None)
        return stopped_at_a_new_line

    while True:
        before, machines.trees = len(met), []
        machines.does = {PLAIN: [run_checks.STARTS, 300.0, 1], GPUS: [run_checks.STARTS, 900.0, 0]}
        machines.away = {PLAIN: (machines.at + 50, machines.at + 50 + SILENT + 60)}
        sys.settrace(lambda frame, *_: stopped_at_a_new_line if frame.f_code.co_filename == run_checks.__file__ else None)
        try:
            code = call("--bring", "out.xml", "make", "test").code
        finally:
            sys.settrace(measuring)
        if len(met) == before:
            break
        left = {path.name for path in (machines.repo / "state/left").glob("*")}
        assert code == 128 + signal.SIGTERM and not list((machines.repo / "state").glob("*/state.json")), max(met)
        assert {tree for _, tree in machines.trees} <= left
    assert len(met) > 100


def test_a_run_that_waits_for_room_starts_on_the_machine_that_has_it_first(machines: Machines, call) -> None:
    machines.room_from = {PLAIN: 2880, GPUS: 95}
    machines.does = {PLAIN: ["room: make test waits for room\n", 2880.0, run_checks.STARTS, 1]}
    code, said, out = call("make", "test")
    assert (code, out) == (0, "it ran\n") and [(run.host, run.at) for run in machines.runs] == [(PLAIN, 0), (GPUS, 120)]
    assert machines.trees == machines.left == [] and "and waits there: 0G is free" in said and "room: make test waits for room" in said


@pytest.fixture
def stands_still(machines: Machines, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Callable[[], None]]:
    """Notes in its `seen`, when called and at each look for a machine, the time and whether the caller's clock stands still:
    whether the FIFO that ROOM_WAITS names, as `mq` does, is held open."""
    fifo, seen = tmp_path / "waits", []
    os.mkfifo(fifo)
    monkeypatch.setenv("ROOM_WAITS", str(fifo))
    reader = [os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)]

    def note() -> None:
        try:
            while held := bool(os.read(reader[0], 4096)):
                pass
        except BlockingIOError:
            held = True
        seen.append((machines.at, held))
        if not held:  # read as `mq` reads it: opened anew once nobody holds it
            os.close(reader[0])
            reader[0] = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)

    monkeypatch.setattr(run_checks, "hosts", lambda *args: note() or machines.hosts(*args))
    note.seen = seen
    yield note
    os.close(reader[0])


def test_the_callers_clock_stands_still_while_the_check_waits_for_room_and_goes_on_as_it_runs(machines: Machines, call, stands_still) -> None:
    machines.room_from = {PLAIN: 500, GPUS: 1e6}
    machines.does = {PLAIN: ["room: make test waits for room\n", 500.0, stands_still, run_checks.STARTS, 5.0, stands_still, 600.0, stands_still, 0]}
    assert call("make", "test").code == 0
    looks, runs = stands_still.seen[:-2], stands_still.seen[-2:]
    assert len(looks) > 10 and all(held for _, held in looks) and runs == [(505, False), (1105, False)]
    assert "ROOM_WAITS" not in os.environ, "the run here would tell of its own wait, beside one that goes on elsewhere"


def test_the_callers_clock_stands_still_while_no_machine_can_take_the_check(machines: Machines, call, stands_still) -> None:
    machines.away, machines.does = {GPUS: (0, 1000)}, {GPUS: [run_checks.STARTS, 5.0, stands_still, 0]}
    assert call("--needs", "gpu", "make", "test").code == 0
    *looks, runs = stands_still.seen
    assert looks[-1][0] >= 1000 and all(held for _, held in looks) and not runs[1]


def test_the_callers_clock_goes_on_over_a_cut_line_and_stands_still_once_the_check_needs_another_machine(machines: Machines, call, stands_still) -> None:
    machines.away, machines.room_from = {PLAIN: (100, 1e6)}, {GPUS: 1000}
    machines.does = {PLAIN: [run_checks.STARTS, 50.0, stands_still, 9000.0], GPUS: [900.0, stands_still, run_checks.STARTS, 5.0, stands_still, 0]}
    assert call("make", "test").code == 0
    first, runs, *lost, again = stands_still.seen
    assert (first[1], runs, again[1]) == (True, (50, False), False)
    assert lost[0][0] >= 100 + SILENT and lost[-1][0] >= 1000 and all(held for _, held in lost[1:])


def test_a_machine_that_finds_room_after_all_keeps_the_run_from_the_others(machines: Machines, call) -> None:
    machines.room_from = {PLAIN: 1e6, GPUS: 60}
    machines.does = {PLAIN: [70.0, run_checks.STARTS, 100.0, 5], GPUS: ["room: it waits here too\n", 1000.0]}
    code, _, _ = call("make", "test")
    assert code == 5 and machines.at == 170 and machines.trees == []


def test_where_no_machine_can_run_it_one_is_waited_for_for_an_hour(machines: Machines, call) -> None:
    machines.away = {GPUS: (0, 1e6)}
    code, said, _ = call("--needs", "gpu", "make", "test")
    (line,) = [line for line in said.splitlines() if "no machine took it" in line]
    assert f"{GPUS}: unreachable" in line and f"{PLAIN}: it does not offer gpu" in line and f"{HERE}: this machine does not offer gpu" in line
    assert code == 125 and said.count("looking again") == 1 and said.count("run-checks: this machine does not offer gpu") == 1 and 3600 <= machines.at <= 3600 + 2 * run_checks.LOOK
    machines.away = {GPUS: (0, machines.at + 600)}
    assert call("--needs", "gpu", "make", "test").code == 0


def test_a_run_no_other_machine_can_take_over_is_kept_for_the_same_call_again(machines: Machines, call) -> None:
    machines.does, machines.away = {GPUS: [run_checks.STARTS, "it began\n", 9000.0, "it ended\n", 0]}, {GPUS: (4000, 8000)}
    code, said, _ = call("--needs", "gpu", "make", "test")
    assert code == 125 and "has not answered for 60 minutes" in said and machines.at >= 4000 + 3600 and len(machines.trees) == 1 and not machines.left
    code, said, out = call("--needs", "gpu", "make", "test")
    assert code == 0 and "going on with the run on agent@gpus" in said and len(machines.runs) == 1 and machines.trees == []
    assert out == "it began\nit ended\n"


def test_a_stop_before_the_call_goes_on_with_a_kept_run_ends_that_run(machines: Machines, call, monkeypatch: pytest.MonkeyPatch) -> None:
    machines.does, machines.away = {GPUS: [run_checks.STARTS, 90000.0]}, {GPUS: (50, 4000)}
    assert call("--needs", "gpu", "make", "test").code == 125 and len(machines.trees) == 1

    def stopped(*_: object) -> None:
        raise run_checks.Stopped(signal.SIGINT)

    monkeypatch.setattr(run_checks, "next_run", stopped)
    assert call("--needs", "gpu", "make", "test").code == 128 + signal.SIGINT and machines.left == [GPUS]


def test_a_call_killed_in_its_second_run_goes_on_with_that_one_alone(machines: Machines, call) -> None:
    machines.reports = [GPU_TEST, json.dumps({"test": "t.py::test_forward", "ran": True})]
    machines.does[GPUS], machines.away = [run_checks.STARTS, 9000.0, 0], {GPUS: (50, 5000)}
    assert call("make", "test").code == 125
    code, said, _ = call("make", "test")
    assert (code, [run.host for run in machines.runs]) == (0, [PLAIN, GPUS]) and "ran there: t.py::test_forward (needs gpu)" in said


def test_a_call_killed_with_the_run_on_two_machines_follows_both_again(machines: Machines, call, monkeypatch: pytest.MonkeyPatch) -> None:
    machines.does = {PLAIN: [run_checks.STARTS, 9000.0, 1], GPUS: [run_checks.STARTS, 900.0, 0]}
    machines.away = {PLAIN: (50, 400)}
    with monkeypatch.context() as power_cut:
        power_cut.setattr(run_checks, "next_silence", lambda *_: 1 / 0 if machines.at > 450 else 20)
        with pytest.raises(ZeroDivisionError):
            call("make", "test")
    machines.does = {PLAIN: [9000.0, 1], GPUS: [300.0, 0]}
    code, said, _ = call("make", "test")
    assert (code, [run.host for run in machines.runs]) == (0, [PLAIN, GPUS]) and machines.trees == machines.left == [], said
    assert "going on with the run on agent@plain" in said and "going on with the run on agent@gpus" in said


def test_a_run_whose_report_cannot_be_read_gives_no_result(machines: Machines, call, monkeypatch: pytest.MonkeyPatch) -> None:
    def on(host: str, step: str, *_: str) -> str:
        sys.exit(f"could not {step}: no such file") if host == PLAIN else None
        return ""

    monkeypatch.setattr(on_host, "on", on)
    code, said, _ = call("make", "test")
    assert (code, [run.host for run in machines.runs]) == (0, [PLAIN, GPUS]) and "no such file; its run is over" in said


def test_a_call_from_a_git_hook_reads_the_repo_it_is_in(machines: Machines, call, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_DIR", "/another/.git")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "0")
    assert call("make", "test").code == 0 and "GIT_DIR" not in os.environ and "GIT_CONFIG_COUNT" in os.environ


def test_a_tree_a_killed_call_had_not_filled_yet_is_removed_by_the_next(machines: Machines, call, monkeypatch: pytest.MonkeyPatch) -> None:
    with monkeypatch.context() as power_cut:
        power_cut.setattr(run_checks, "next_silence", lambda *_: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            call("make", "test")
    (state,) = (machines.repo / "state").glob("*/state.json")
    (kept,) = json.loads(state.read_text())["out"]
    assert not kept["sent"]
    machines.trees = [(kept["host"], kept["tree"])]
    assert call("make", "test").code == 0 and machines.trees == []


def test_a_machine_beaten_before_its_tree_was_made_gets_none(machines: Machines, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(run_checks, "threading", SimpleNamespace(Thread=lambda **_: SimpleNamespace(start=lambda: None), RLock=threading.RLock))
    news: list = []
    kept = {"host": PLAIN, "tree": "t", "sent": False, "log": str(tmp_path / "log")}
    one = run_checks.Tried(None, tmp_path, None, None, kept, SimpleNamespace(put=news.append))
    assert one.end()
    one.carry()
    assert news[-1][1:] == ("failed", "not wanted any more") and machines.trees == []


def test_the_line_that_says_a_command_starts_may_come_in_two_pieces(machines: Machines, call) -> None:
    half = len(run_checks.STARTS) // 2
    machines.does = {PLAIN: ["room: it waits\n" + run_checks.STARTS[:half], 1.0, run_checks.STARTS[half:] + "it ran\n", 0]}
    code, said, out = call("make", "test")
    assert (code, out) == (0, "it ran\n") and "room: it waits\n" in said and run_checks.STARTS not in said


def test_a_call_for_this_machine_asks_for_no_other_but_for_the_tests_it_lacks_something_for(machines: Machines, call) -> None:
    machines.reports = [GPU_TEST, json.dumps({"test": "t.py::test_forward", "ran": True})]
    code, said, _ = call("--here", "make", "test")
    assert code == 0, said
    assert [run.host for run in machines.runs] == [HERE, GPUS]
    code, said, _ = call("--here", "--needs", "gpu", "make", "test")
    assert code == 125 and "this machine does not offer gpu" in said and len(machines.runs) == 2


@pytest.mark.parametrize(("answers", "says", "left"), [(True, "stopped, and the run with it", []), (False, "agent@plain does not answer, and the run there is ended once it does", [PLAIN])])
def test_a_stopped_call_ends_its_run_now_or_once_its_machine_answers(machines: Machines, call, monkeypatch: pytest.MonkeyPatch, answers: bool, says: str, left: list[str]) -> None:
    machines.does = {PLAIN: [run_checks.STARTS, 60.0, "x\n"]}
    machines.away = {} if answers else {PLAIN: (30, 1e6)}
    monkeypatch.setattr(run_checks, "show", lambda new: None)

    def stopped(tries: object, now: float) -> None:
        if now - 1e9 >= 60 or (not answers and now - 1e9 >= 30):
            raise run_checks.Stopped(signal.SIGTERM)

    monkeypatch.setattr(run_checks, "next_silence", stopped)
    code, said, _ = call("make", "test")
    assert code == 128 + signal.SIGTERM and says in said and [host for host, _ in machines.trees] == machines.left == left
    assert not list((machines.repo / "state").glob("*/state.json"))


def test_what_is_left_on_a_silent_machine_is_ended_once_it_answers_and_forgotten_after_a_week(machines: Machines) -> None:
    machines.trees = [(PLAIN, "t1"), (GPUS, "t2")]
    machines.away = {PLAIN: (0, 4000), GPUS: (0, 1e9)}
    for host, tree in machines.trees:
        run_checks.leave(host, tree)
        os.utime(run_checks.LEFT / tree, (1e9, 1e9))
    assert run_checks.end_what_is_left() == 0
    assert machines.trees == [(GPUS, "t2")] and machines.left == [] and 7 * 86400 < machines.at < 7 * 86400 + 2 * run_checks.REST


def test_what_is_left_is_ended_by_one_process_at_a_time(machines: Machines) -> None:
    run_checks.leave(PLAIN, "t1")
    with open(run_checks.STATE / "left.lock", "a") as lock:
        assert run_checks.taken(lock)
        assert run_checks.end_what_is_left() == 0 and machines.left == [PLAIN]
    assert run_checks.ended_later(run_checks.LEFT / "one another process has ended since")


def test_a_signal_stops_the_call_once_and_a_second_one_is_ignored(machines: Machines) -> None:
    with pytest.raises(run_checks.Stopped):
        run_checks.stop(signal.SIGTERM, None)
    assert signal.getsignal(signal.SIGTERM) == signal.getsignal(signal.SIGINT) == signal.SIG_IGN


def test_the_same_call_twice_at_once_is_refused(machines: Machines, call) -> None:
    call("make", "test")
    (lock,) = (machines.repo / "state").glob("*/lock")
    with lock.open() as other:
        fcntl.flock(other, fcntl.LOCK_EX)
        code, said, _ = call("make", "test")
    assert code == 125 and "another call is waiting" in said


def test_a_log_goes_after_thirty_days_and_not_while_its_run_is_out(machines: Machines, call) -> None:
    for name, days in (("old", 31), ("old-and-out", 31), ("young", 29)):
        kept = machines.repo / "state" / name
        kept.mkdir(parents=True)
        if name == "old-and-out":
            (kept / "state.json").write_text("{}")
        os.utime(kept, (1e9 - days * 86400,) * 2)
    call("make", "test")
    assert {"old", "old-and-out", "young"} & {path.name for path in (machines.repo / "state").iterdir()} == {"old-and-out", "young"}


def test_an_account_no_machine_is_on_gives_no_result_and_says_so(machines: Machines, call, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_checks, "hosts", lambda *args: subprocess.CompletedProcess(args, run_checks.UNPLACED, "", "hosts: no machine is on account work\n"))
    code, said, _ = call("--account", "work", "make", "test")
    assert code == 125 and "no machine is on account work" in said


def test_a_placement_that_fails_is_no_full_machine(machines: Machines, call) -> None:
    machines.fails = 70
    code, said, _ = call("make", "test")
    assert code == 125 and "`hosts place` failed: none takes it" in said
    machines.fails, machines.offers, machines.here = 0, {}, ""
    assert "`hosts offers` failed: no such machine" in call("make", "test").said


@pytest.mark.parametrize(("args", "why"), [((), "a command to run comes after the options"), (("--bring", "../x", "make"), "a path inside the repo"),
                                           (("--bring", "/x", "make"), "a path inside the repo"), (("--nope", "x", "make"), "--nope"),
                                           (("--here", "--needs", "mem=12", "make"), "mem=<N>G, not mem=12")])
def test_a_call_that_names_no_command_or_a_path_outside_is_refused(call, args: tuple[str, ...], why: str) -> None:
    code, said, _ = call(*args)
    assert code == 125 and why in said


@pytest.mark.parametrize(("words", "options", "command"), [
    ("--needs gpu make check", "--needs gpu", "make check"), ("--needs=gpu --here make -k", "--needs=gpu --here", "make -k"),
    ("--eta 5m -- --odd x", "--eta 5m", "--odd x"), ("--help", "--help", "")])
def test_the_options_end_at_the_commands_first_word(words: str, options: str, command: str) -> None:
    assert run_checks.split(words.split()) == (options.split(), command.split())


@pytest.mark.parametrize(("given", "variable", "session", "account"), [
    (["--account", "a"], "b", "c", "a"), ([], "b", "c", "b"), ([], "", "c", "c"), ([], "", "", "personal")])
def test_a_repo_goes_to_the_account_of_the_session_that_asks(
        machines: Machines, call, monkeypatch: pytest.MonkeyPatch, given: list[str], variable: str, session: str, account: str) -> None:
    monkeypatch.setenv("DISPATCH_ACCOUNT", variable)
    monkeypatch.setattr(run_checks.base_harness, "session_account", lambda: session)
    call(*given, "make", "test")
    assert machines.asked[0][:2] == ("place", account)
