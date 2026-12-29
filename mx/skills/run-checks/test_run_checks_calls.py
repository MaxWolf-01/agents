"""What a call of `run-checks` makes of what `hosts` and the machines answer, both standing in, as is the clock.
That it reaches a real machine is test_run_checks.py's."""

import fcntl
import json
import os
import signal
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

import on_host
import run_checks

COMMIT = "c0ffee" * 6
PLAIN, GPUS, HERE = "agent@plain", "agent@gpus", "me@here"
GPU_TEST = json.dumps({"test": "t.py::test_forward", "needs": ["gpu"], "here": False})


class Machines:
    """The machines `hosts` lists, and what became of the runs they were given."""

    def __init__(self, repo: Path) -> None:
        self.repo = repo
        self.free = {PLAIN: ["x86_64"], GPUS: ["gpu"]}
        self.none_free = run_checks.WAITS  # `hosts place`'s exit where none of them takes a run
        self.listed = True
        self.here = "x86_64 nix mem=8G"
        self.dirty = ""
        self.in_shell = False
        self.ends: list[str | None | BaseException] = []
        """How each `wait` ends, "0" once these are used up."""
        self.reports: list[str] = []
        self.unreachable: set[str] = set()
        self.answers_removal = True
        self.made = {"out.xml": "file", "shots": "directory"}
        self.trees: list[tuple[str, str]] = []
        """Those not removed yet."""
        self.runs: list[SimpleNamespace] = []
        self.brought: list[str] = []
        self.asked: list[tuple[str, ...]] = []

    def hosts(self, *args: str) -> subprocess.CompletedProcess[str]:
        self.asked.append(args)

        def answer(code: int, out: str = "", err: str = "") -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(args, code, out, err)

        if args[0] == "offers":
            return answer(0, self.here) if self.here else answer(1, err="no such machine")
        if not self.listed:
            return answer(run_checks.NO_LIST)
        needs = [need for need in args if need == "gpu"]
        taking = [{"target": name, "offers": offers, "most_kb": 4 * 1048576} for name, offers in self.free.items() if set(needs) <= set(offers)]
        return answer(0, json.dumps(taking)) if taking else answer(self.none_free, err="none takes it\n")

    def git(self, repo: Path, *args: str) -> str:
        return {"--porcelain": self.dirty, "--local-env-vars": "", "--show-toplevel": str(self.repo), "--verify": COMMIT}[args[1]]

    def make(self, host: str, tree: str) -> None:
        if host in self.unreachable:
            raise SystemExit(f"could not make the tree on {host}: no route")
        self.trees.append((host, tree))

    def start(self, host: str, tree: str, script: str, memory: str, eta: str, offers: str, *command: str, slot: bool) -> None:
        self.runs.append(SimpleNamespace(host=host, memory=memory, eta=eta, offers=offers.split(), command=command, slot=slot))

    def wait(self, host: str, tree: str, log, show: Callable[[bytes], object]) -> str | None:
        log.write(b"it ran\n")
        show(b"it ran\n")
        end = self.ends.pop(0) if self.ends else "0"
        if isinstance(end, BaseException):
            raise end
        return end

    def on(self, host: str, step: str, script: str, *args: str) -> str:
        if step.startswith("look for"):
            return self.made.get(args[0].rpartition("/src/")[2], "none") + "\n"
        return self.reports.pop(0) if self.reports else ""

    def copy(self, step: str, *args: str) -> None:
        self.brought.append(args[-1])

    def remove(self, host: str, tree: str) -> bool:
        if self.answers_removal:
            self.trees = [one for one in self.trees if one != (host, tree)]
        return self.answers_removal


@pytest.fixture
def machines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Machines]:
    stand_in = Machines(tmp_path)
    for name in ("git", "make", "start", "wait", "on", "copy", "remove"):
        monkeypatch.setattr(on_host, name, getattr(stand_in, name))
    monkeypatch.setattr(on_host, "home_of", lambda top: top)
    monkeypatch.setattr(on_host, "has_dev_shell", lambda top, commit: stand_in.in_shell)
    monkeypatch.setattr(on_host, "lacking", lambda host, tree, sent: [1_500_000])
    monkeypatch.setattr(on_host, "send", lambda *_: None)
    monkeypatch.setattr(on_host, "write", lambda *_: None)
    monkeypatch.setattr(on_host, "this_host", lambda: HERE)
    monkeypatch.setattr(on_host, "leave_uvs_environment", lambda env: None)
    monkeypatch.setattr(run_checks, "hosts", stand_in.hosts)
    monkeypatch.setattr(run_checks, "STATE", tmp_path / "state")
    now = [1e9]
    monkeypatch.setattr(run_checks, "time", SimpleNamespace(time=lambda: now[0], monotonic=lambda: now[0], time_ns=lambda: int(now[0] * 1e9),
                                                            sleep=lambda seconds: now.__setitem__(0, now[0] + seconds)))
    handlers = {one: signal.getsignal(one) for one in (signal.SIGINT, signal.SIGTERM)}
    yield stand_in
    for one, handler in handlers.items():
        signal.signal(one, handler)


@pytest.fixture
def call(machines: Machines, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> Callable[..., tuple[int, str]]:
    def one(*args: str) -> tuple[int, str]:
        """The exit status, and what it said on stderr."""
        monkeypatch.setattr("sys.argv", ["run-checks", *args])
        with pytest.raises(SystemExit) as done:
            try:
                run_checks.ended(run_checks.main())
            except SystemExit as refused:
                run_checks.ended(refused.code)
        return done.value.code or 0, capsys.readouterr().err

    return one


def test_a_command_runs_on_the_machine_placed_for_it_and_leaves_nothing_but_its_log(machines: Machines, call) -> None:
    machines.ends, machines.dirty = ["3"], " M a\n M b\n"
    code, said = call("--needs", "mem=2G", "--bring", "out.xml", "--bring", "shots/", "--bring=never", "make", "check")
    assert code == 3
    (run,) = machines.runs
    assert (run.host, run.memory, run.command, run.slot) == (PLAIN, "2G", ("make", "check"), True)
    assert machines.brought == [str(machines.repo / "out.xml"), f"{machines.repo / 'shots'}/"] and "left no never on agent@plain" in said
    assert "2 uncommitted changes here are not in c0ffeec0ffee" in said and "sending 1.5 MB" in said
    assert machines.trees == [] and sorted(path.name for path in (machines.repo / "state").glob("*/*")) == ["1.log", "lock"]


def test_a_test_the_first_machine_lacks_something_for_runs_on_one_that_has_it(machines: Machines, call) -> None:
    machines.reports = [GPU_TEST, json.dumps({"test": "t.py::test_forward", "ran": True})]
    code, said = call("--bring", "out.xml", "--eta", "5m", "make", "test")
    assert code == 0, said
    assert [(run.host, run.eta, "gpu" in run.offers) for run in machines.runs] == [(PLAIN, "", False), (GPUS, "5m", True)]
    assert machines.brought == [str(machines.repo / "out.xml"), str(machines.repo / "out.xml.2")]
    assert "goes to agent@gpus for 1 test: t.py::test_forward (needs gpu)" in said


def test_a_test_no_machine_takes_fails_the_call_by_name(machines: Machines, call) -> None:
    machines.reports, machines.none_free = [GPU_TEST], run_checks.UNPLACED
    del machines.free[GPUS]
    code, said = call("make", "test")
    assert code == 1 and "ran nowhere: t.py::test_forward (needs gpu)" in said


def test_a_call_waits_an_hour_for_a_machine_to_be_free(machines: Machines, call) -> None:
    machines.free = {}
    code, said = call("make", "test")
    assert code == 125 and "none takes it" in said
    assert 60 <= sum(args[0] == "place" for args in machines.asked) <= 62


def test_a_call_that_waits_for_no_machine_runs_here_without_a_slot(machines: Machines, call) -> None:
    machines.free = {}
    code, said = call("--or-here", "make", "test")
    assert code == 0 and [(run.host, run.slot) for run in machines.runs] == [(HERE, False)] and "so it runs on this one" in said
    assert sum(args[0] == "place" for args in machines.asked) == 1

    machines.here = "x86_64"
    code, said = call("--or-here", "--needs", "gpu", "make", "test")
    assert code == 125 and "this machine does not offer gpu" in said, "where this one cannot, it waits as any call"


def test_a_call_for_this_machine_asks_for_no_other_but_for_the_tests_it_lacks_something_for(machines: Machines, call) -> None:
    machines.reports = [GPU_TEST, json.dumps({"test": "t.py::test_forward", "ran": True})]
    code, said = call("--here", "make", "test")
    assert code == 0, said
    assert [(run.host, run.slot) for run in machines.runs] == [(HERE, False), (GPUS, True)]
    assert [args[0] for args in machines.asked].index("offers") < [args[0] for args in machines.asked].index("place")

    code, said = call("--here", "--needs", "gpu", "make", "test")
    assert code == 125 and "this machine does not offer gpu" in said and len(machines.runs) == 2


def test_a_machine_lost_as_the_repo_is_sent_fails_the_call_or_leaves_it_to_this_one(machines: Machines, call) -> None:
    machines.unreachable = {PLAIN}
    code, said = call("make", "test")
    assert code == 125 and "no route" in said and machines.trees == []
    code, said = call("--or-here", "make", "test")
    assert code == 0 and [run.host for run in machines.runs] == [HERE] and "no route; running on this machine instead" in said


def test_a_machine_that_went_silent_keeps_its_run_for_the_same_call_again(machines: Machines, call) -> None:
    machines.ends = [None]
    code, said = call("make", "test")
    assert code == 125 and "has not answered for 60 minutes" in said and len(machines.trees) == 1
    code, said = call("make", "test")
    assert code == 0 and "going on with the run on agent@plain" in said and len(machines.runs) == 1 and machines.trees == []


@pytest.mark.parametrize("end", ["", on_host.GONE])
def test_a_run_cut_off_there_gives_no_result_and_starts_anew(machines: Machines, call, end: str) -> None:
    machines.ends = [end]
    code, said = call("make", "test")
    assert code == 125 and "was cut off" in said and machines.trees == []
    assert call("make", "test")[0] == 0 and len(machines.runs) == 2


def test_a_machine_whose_last_slot_went_is_followed_by_another(machines: Machines, call) -> None:
    machines.ends = [on_host.FULL, "4"]
    code, said = call("make", "test")
    assert code == 4 and "had no slot after all" in said and len(machines.runs) == 2


@pytest.mark.parametrize(("answers", "says", "left"), [(True, "stopped, and the run with it", 0), (False, "does not answer and the run goes on there", 1)])
def test_a_stopped_call_ends_its_run_where_it_can(machines: Machines, call, answers: bool, says: str, left: int) -> None:
    machines.ends, machines.answers_removal = [run_checks.Stopped(signal.SIGTERM)], answers
    code, said = call("make", "test")
    assert code == 128 + signal.SIGTERM and says in said and len(machines.trees) == left


def test_a_signal_stops_the_call_once_and_a_second_one_is_ignored(machines: Machines) -> None:
    with pytest.raises(run_checks.Stopped):
        run_checks.stop(signal.SIGTERM, None)
    assert signal.getsignal(signal.SIGTERM) == signal.getsignal(signal.SIGINT) == signal.SIG_IGN


def test_the_same_call_twice_at_once_is_refused(machines: Machines, call) -> None:
    call("make", "test")
    (lock,) = (machines.repo / "state").glob("*/lock")
    with lock.open() as other:
        fcntl.flock(other, fcntl.LOCK_EX)
        code, said = call("make", "test")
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


def test_without_a_machines_list_this_machine_is_the_only_one(machines: Machines, call) -> None:
    machines.listed = False
    assert call("--needs", "nix", "--needs", "mem=8G", "make", "test")[0] == 0
    assert [(run.host, run.slot, run.offers) for run in machines.runs] == [(HERE, True, ["x86_64", "nix", "mem=8G"])]
    code, said = call("--needs", "mem=9G", "make", "test")
    assert code == 125 and "does not offer mem=9G" in said
    machines.here = ""
    assert "`hosts offers` failed: no such machine" in call("make", "test")[1]


def test_a_placement_that_fails_is_no_full_machine(machines: Machines, call) -> None:
    machines.free, machines.none_free = {}, 70
    code, said = call("--or-here", "make", "test")
    assert code == 125 and "`hosts place` failed: none takes it" in said


@pytest.mark.parametrize(("args", "why"), [((), "a command to run comes after the options"), (("--bring", "../x", "make"), "a path inside the repo"),
                                           (("--bring", "/x", "make"), "a path inside the repo")])
def test_a_call_that_names_no_command_or_a_path_outside_is_refused(call, args: tuple[str, ...], why: str) -> None:
    code, said = call(*args)
    assert code == 125 and why in said


@pytest.mark.parametrize(("words", "options", "command"), [
    ("--needs gpu make check", "--needs gpu", "make check"), ("--needs=gpu --or-here make -k", "--needs=gpu --or-here", "make -k"),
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
