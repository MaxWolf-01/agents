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
from types import SimpleNamespace
from typing import NamedTuple

import pytest

import on_host
import run_checks
from check_runs import SILENT

COMMIT = "c0ffee" * 6
PLAIN, GPUS, HERE = "agent@plain", "agent@gpus", "me@here"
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
        """What the runs on each do, one after the other: seconds that pass, what is printed, an exit status."""
        self.here = "x86_64 nix mem=8G"
        self.dirty = ""
        self.in_shell = False
        self.fails = 0  # `hosts place`'s exit where it is none of its answers
        self.reports: list[str] = []
        self.no_send: set[str] = set()
        self.made = {"out.xml": "file", "shots": "directory"}
        self.trees: list[tuple[str, str]] = []
        """Those not removed yet."""
        self.runs: list[SimpleNamespace] = []
        self.brought: list[str] = []
        self.asked: list[tuple[str, ...]] = []

    @property
    def at(self) -> float:
        return self.clock.now - 1e9

    def is_away(self, host: str) -> bool:
        since, until = self.away.get(host, (0, 0))
        return since <= self.at < until

    def hosts(self, *args: str) -> subprocess.CompletedProcess[str]:
        self.asked.append(args)
        if args[0] == "offers":
            return subprocess.CompletedProcess(args, 0 if self.here else 1, self.here, "" if self.here else "no such machine")
        needs = {need for need in args if need in ("gpu", "camera")}
        could = [dict(target=name, offers=offers, most_kb=4 * 1048576, state="unreachable" if self.is_away(name) else "up",
                      refusal="unreachable" if self.is_away(name) else "0G is free" if self.at < self.room_from.get(name, 0) else None)
                 for name, offers in self.offers.items() if needs <= set(offers)]
        could.sort(key=lambda one: one["refusal"] is not None)
        code = self.fails or (run_checks.UNPLACED if not could else run_checks.WAITS if could[0]["refusal"] else 0)
        return subprocess.CompletedProcess(args, code, json.dumps(could), "none takes it\n" if code else "")

    def git(self, repo: Path, *args: str) -> str:
        return {"--porcelain": self.dirty, "--local-env-vars": "", "--show-toplevel": str(self.repo), "--verify": COMMIT}[args[1]]

    def make(self, host: str, tree: str) -> None:
        if host in self.no_send:
            raise SystemExit(f"could not make the tree on {host}: no route")
        self.trees.append((host, tree))

    def start(self, host: str, tree: str, script: str, memory: str, eta: str, label: str, worker: str, offers: str, starts: str, at: str,
              *command: str, as_worker: bool) -> None:
        self.runs.append(SimpleNamespace(host=host, memory=memory, eta=eta, label=label, worker=worker, offers=offers.split(), command=command, at=self.at))

    def followed(self, host: str, tree: str, log, show: Callable[[bytes], object]) -> str | None:
        while True:
            if self.is_away(host):
                return None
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
            elif isinstance(step, int) or step in ("", on_host.GONE):
                return str(step)
            else:
                log.write(step.encode())
                log.flush()
                show(step.encode())

    def on(self, host: str, step: str, script: str, *args: str) -> str:
        if step.startswith("look for"):
            return self.made.get(args[0].partition(f"/{self.repo.name}/")[2], "none") + "\n"
        return self.reports.pop(0) if self.reports else ""

    def copy(self, step: str, *args: str) -> None:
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
    for name in ("git", "make", "start", "followed", "on", "copy", "remove"):
        monkeypatch.setattr(on_host, name, getattr(stand_in, name))
    for name, value in dict(home_of=lambda top: top, has_dev_shell=lambda top, commit: stand_in.in_shell, lacking=lambda host, tree, sent: [1_500_000],
                            send=lambda *_: None, write=lambda *_: None, this_host=lambda: HERE, leave_uvs_environment=lambda env: None,
                            answers=lambda host: not stand_in.is_away(host), hang_up=lambda: None).items():
        monkeypatch.setattr(on_host, name, value)
    monkeypatch.setattr(run_checks, "hosts", stand_in.hosts)
    monkeypatch.setattr(run_checks, "STATE", tmp_path / "state")
    monkeypatch.setattr(run_checks, "LEFT", tmp_path / "state/left")
    monkeypatch.setattr(run_checks, "have_ended_what_is_left", lambda: None)
    monkeypatch.setattr(run_checks, "time", SimpleNamespace(time=lambda: clock.now, monotonic=lambda: clock.now, sleep=clock.sleep))
    monkeypatch.setattr(run_checks, "threading", SimpleNamespace(Thread=clock.thread, Lock=threading.Lock))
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


def test_a_test_no_machine_takes_fails_the_call_by_name(machines: Machines, call) -> None:
    machines.reports = [GPU_TEST]
    del machines.offers[GPUS]
    code, said, _ = call("make", "test")
    assert code == 1 and "ran nowhere: t.py::test_forward (needs gpu)" in said


def test_a_call_that_failed_waits_for_no_room_for_the_tests_it_left(machines: Machines, call) -> None:
    machines.reports, machines.does[PLAIN], machines.room_from = [GPU_TEST], [run_checks.STARTS, 2], {GPUS: 60}
    code, said, _ = call("make", "test")
    assert (code, [run.host for run in machines.runs]) == (2, [PLAIN]) and "ran nowhere: t.py::test_forward (needs gpu)" in said


def test_the_tests_a_failed_run_left_go_to_this_machine_where_no_other_offers_what_they_need(machines: Machines, call) -> None:
    machines.reports, machines.does[PLAIN], machines.here = [GPU_TEST, json.dumps({"test": "t.py::test_forward", "ran": True})], [run_checks.STARTS, 2], "gpu"
    del machines.offers[GPUS]
    code, said, _ = call("make", "test")
    assert (code, [run.host for run in machines.runs]) == (2, [PLAIN, HERE]) and "ran nowhere" not in said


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


def test_a_run_that_waits_for_room_starts_on_the_machine_that_has_it_first(machines: Machines, call) -> None:
    machines.room_from = {PLAIN: 2880, GPUS: 95}
    machines.does = {PLAIN: ["room: make test waits for room\n", 2880.0, run_checks.STARTS, 1]}
    code, said, out = call("make", "test")
    assert (code, out) == (0, "it ran\n") and [(run.host, run.at) for run in machines.runs] == [(PLAIN, 0), (GPUS, 120)]
    assert machines.trees == machines.left == [] and "and waits there: 0G is free" in said and "room: make test waits for room" in said


def test_a_machine_that_finds_room_after_all_keeps_the_run_from_the_others(machines: Machines, call) -> None:
    machines.room_from = {PLAIN: 1e6, GPUS: 60}
    machines.does = {PLAIN: [70.0, run_checks.STARTS, 100.0, 5], GPUS: ["room: it waits here too\n", 1000.0]}
    code, _, _ = call("make", "test")
    assert code == 5 and machines.at == 170 and machines.trees == []


def test_where_no_machine_can_run_it_one_is_waited_for_for_an_hour(machines: Machines, call) -> None:
    machines.away = {GPUS: (0, 1e6)}
    code, said, _ = call("--needs", "gpu", "make", "test")
    assert code == 125 and "none takes it" in said and 3600 <= machines.at <= 3600 + 2 * run_checks.LOOK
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
    monkeypatch.setattr(run_checks, "threading", SimpleNamespace(Thread=lambda **_: SimpleNamespace(start=lambda: None), Lock=threading.Lock))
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


def test_a_placement_that_fails_is_no_full_machine(machines: Machines, call) -> None:
    machines.fails = 70
    code, said, _ = call("make", "test")
    assert code == 125 and "`hosts place` failed: none takes it" in said
    machines.fails, machines.offers, machines.here = 0, {}, ""
    assert "`hosts offers` failed: no such machine" in call("make", "test").said


@pytest.mark.parametrize(("args", "why"), [((), "a command to run comes after the options"), (("--bring", "../x", "make"), "a path inside the repo"),
                                           (("--bring", "/x", "make"), "a path inside the repo")])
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
