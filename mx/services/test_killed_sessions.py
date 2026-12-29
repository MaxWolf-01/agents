"""Checks for `killed-sessions`, the service that writes down each session that is killed, on stand-ins for the base
harnesses (`record_checks.py`) and for what the kernel says of a process's end. Run: make test, or pytest on this file.

`mx/adapters/test_record_full_path.py` has the real base harnesses, really killed.
"""

import errno
import fcntl
import json
import os
import runpy
import select
import signal
import struct
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import pytest

import base_harness
import looks
from killed import drop_killed, killed_sessions, lock_file
from record_checks import HARNESSES, Agy, Claude, Harness, Machine, script

service = script("../services/killed-sessions")
sessions = script("sessions")
KILLED, OF_ITSELF, OUT_OF_MEMORY = signal.SIGKILL, 0, "Out of memory: Killed process {pid} (claude) total-vm:74448kB, anon-rss:9000kB"


@dataclass
class World:
    """A machine whose processes end as the check says, and what the user is told."""

    machine: Machine
    patch: pytest.MonkeyPatch
    now: float = 1000.0
    booted: float = 1_800_000_000.0
    journal: list[dict] | None = field(default_factory=list)  # what journalctl prints, None where there is none
    asked: list[str] = field(default_factory=list)
    told: list[str] = field(default_factory=list)
    up: set[str] = field(default_factory=set)  # the keys of the notifications on screen
    desktop: bool = True  # whether one is there to show them
    lives: dict[int, int] = field(default_factory=dict)  # by pid, what keeps its pidfd from hanging up
    statuses: dict[int, int | None] = field(default_factory=dict)  # by pidfd, None where the kernel does not tell

    def __post_init__(self) -> None:
        self.pids: dict[int, int] = {}
        self.boots("0b00-7")
        self.patch.setattr(os, "pidfd_open", self.pidfd)
        self.patch.setattr(fcntl, "ioctl", self.info)
        self.patch.setattr(subprocess, "run", self.runs)
        for listens in ("heard", "kept"):
            self.patch.setattr(looks, listens, None)

    def time(self) -> float:
        return self.booted + self.now

    def monotonic(self) -> float:
        return self.now

    def boots(self, id: str) -> None:
        (at := self.machine.table / "sys/kernel/random/boot_id").parent.mkdir(parents=True, exist_ok=True)
        at.write_text(f"{id}\n")

    def pidfd(self, pid: int) -> int:
        if not (self.machine.table / str(pid)).is_dir():
            raise ProcessLookupError
        fd, self.lives[pid] = os.pipe()
        self.pids[fd] = pid
        return fd

    def info(self, fd: int, request: int, into: bytearray) -> None:
        if (status := self.statuses[self.pids[fd]]) is None:
            raise OSError(errno.ENOTTY, "no such ioctl")
        struct.pack_into("Q", into, 0, 1 << 3)
        struct.pack_into("i", into, 60, status)

    def runs(self, argv: list[str], **_: object) -> SimpleNamespace:
        if argv[0] == "journalctl":
            if self.journal is None:
                raise FileNotFoundError
            self.asked.append(" ".join(argv))
            return SimpleNamespace(stdout="".join(f"{json.dumps(entry)}\n" for entry in self.journal))
        assert argv[0].endswith("/bin/notify")
        if argv[1] == "withdraw":
            self.up.discard(argv[2])
        else:
            what, key, whiles, pid, summary, body = argv[1:]
            assert (what, whiles, pid) == ("raise", "--while", str(os.getpid()))
            if self.desktop:
                self.up.add(key)
                self.told.append(f"{summary}: {', '.join(body.partition('\n\n')[0].splitlines())}")
        return SimpleNamespace(returncode=0 if self.desktop else 69)

    def ends(self, one: Harness, status: int | None) -> None:
        self.statuses[one.pid] = status
        one.killed()
        if one.pid in self.lives:
            os.close(self.lives.pop(one.pid))

    def watches(self) -> "service.Watcher":
        watcher = service.Watcher(service.Disk(looks), self)
        watcher.start()
        return watcher

    def burst_over(self, watcher: "service.Watcher") -> None:
        self.now = watcher.over
        watcher.step()


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    for variable in ("CLAUDE_CONFIG_DIR", "CLAUDE_ACCOUNT"):
        monkeypatch.delenv(variable, raising=False)
    machine = Machine("lamp", tmp_path / "lamp" / "max", monkeypatch)
    machine.sits()
    return World(machine, monkeypatch)


@pytest.fixture(params=HARNESSES, ids=lambda kind: kind.name)
def kind(request: pytest.FixtureRequest) -> type[Harness]:
    return request.param


def said_in(world: World, kind: type[Harness] = Claude, **how: object) -> Harness:
    one = world.machine.start(kind, **how)
    one.turn()
    return one


def listed() -> list[str]:
    return [record["id"] for record in killed_sessions()]


def test_a_killed_session_is_listed_with_its_name_when_it_died_and_what_killed_it(world: World, kind: type[Harness]) -> None:
    watcher = world.watches()
    one = said_in(world, kind)
    one.titles(one.context, "The ledger's rounding")
    one.turn()
    watcher.step()
    world.now += 5  # seconds after it started
    died = world.time()
    world.ends(one, KILLED)
    watcher.step()
    [record] = killed_sessions()
    assert record == {"id": one.context, "harness": kind.name, "home": str(one.pages()), "cwd": str(world.machine.cwd),
                      "name": "The ledger's rounding", "at": died, "cause": "SIGKILL"}
    world.burst_over(watcher)
    assert (killed_sessions(), world.told) == ([record], ["A session was killed: The ledger's rounding"])


@pytest.mark.parametrize("status", [OF_ITSELF, 143 << 8, signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_a_session_that_ended_as_it_was_asked_to_is_not_listed_and_the_wait_goes_on_without_a_clock(world: World, status: int) -> None:
    one = said_in(world)
    watcher = world.watches()
    world.ends(one, status)
    watcher.step()
    world.burst_over(watcher)
    assert (listed(), world.told) == ([], [])
    waits: list[int | None] = []
    world.patch.setattr(select, "poll", lambda: SimpleNamespace(register=lambda *_: None, poll=lambda timeout=None: waits.append(timeout) or []))
    watcher.step()
    assert waits[0] is None


def test_a_burst_of_deaths_raises_one_notification_which_goes_with_the_last_of_them(world: World) -> None:
    three = [said_in(world, kind) for kind in HARNESSES]
    watcher = world.watches()
    for one in three:
        world.now += 2
        world.ends(one, KILLED)
        watcher.step()
    assert world.told == []
    world.burst_over(watcher)
    assert (len(world.told), world.told[0].partition(":")[0], len(world.up)) == (1, "3 sessions were killed", 1)
    again = world.machine.start(type(three[0]), three[0].context)
    again.resume(three[0].context)
    watcher.step()
    assert (sorted(listed()), len(world.told), len(world.up)) == (sorted(one.context for one in three[1:]), 1, 1)
    for one in three[1:]:
        drop_killed(one.context)
    watcher.step()
    assert world.up == set()


def test_a_burst_that_the_service_is_started_again_in_is_told_all_the_same(world: World) -> None:
    one = said_in(world)
    watcher = world.watches()
    world.journal = [{"MESSAGE": OUT_OF_MEMORY.format(pid=one.pid)}]
    world.ends(one, KILLED)
    watcher.step()
    watcher = world.watches()
    world.burst_over(watcher)
    assert (len(world.told), killed_sessions()[0]["cause"]) == (1, "the kernel ran out of memory")


def test_a_burst_that_no_desktop_shows_is_told_once_one_does(world: World) -> None:
    first, second = said_in(world), said_in(world)
    watcher = world.watches()
    world.desktop = False
    world.ends(first, KILLED)
    watcher.step()
    world.burst_over(watcher)
    assert (world.told, watcher.over) == ([], None)
    world.desktop = True
    world.ends(second, OF_ITSELF)
    watcher.step()
    world.burst_over(watcher)
    assert [said.partition(":")[0] for said in world.told] == ["A session was killed"]


def test_a_session_that_went_on_leaves_the_list_however_it_did(world: World, tmp_path: Path, kind: type[Harness]) -> None:
    resumed, picked_up, moved = (said_in(world, kind) for _ in range(3))
    watcher = world.watches()
    for one in (resumed, picked_up, moved):
        world.ends(one, KILLED)
        watcher.step()
    assert len(listed()) == 3
    (again := world.machine.start(kind, resumed.context)).resume(resumed.context)
    again.turn()  # until which the stand-in of agy is in no registry, where the real one's status line writes it there
    watcher.step()
    assert sorted(listed()) == sorted([picked_up.context, moved.context])
    said_in(world, kind).picks_up(picked_up.context)
    watcher.step()
    assert listed() == [moved.context]
    desk = Machine("desk", tmp_path / "desk" / "max", world.patch)
    desk.sits()
    desk.pulls(world.machine)
    base_harness.arrived(moved.context, desk.home / base_harness.COPIES / "lamp" / "max" / base_harness.IN_A_HOME)
    world.machine.sits()
    world.machine.pulls(desk)
    said_in(world, kind)  # any event at all
    watcher.step()
    assert listed() == []


def test_a_session_handed_off_before_its_process_is_killed_is_not_listed(world: World, kind: type[Harness]) -> None:
    one = said_in(world, kind)
    watcher = world.watches()
    said_in(world, kind).picks_up(one.context)
    world.ends(one, KILLED)
    watcher.step()
    world.burst_over(watcher)
    assert (listed(), world.told) == ([], [])


def test_the_context_a_session_was_cleared_to_is_the_one_listed(world: World) -> None:
    one = said_in(world)
    watcher = world.watches()
    before = one.context
    one.clear()
    one.turn()
    watcher.step()
    world.ends(one, KILLED)
    watcher.step()
    assert one.context != before and listed() == [one.context]


def test_a_session_open_in_another_window_too_is_not_listed(world: World) -> None:
    one = said_in(world)
    world.machine.start(Claude, one.context)
    watcher = world.watches()
    world.ends(one, KILLED)
    watcher.step()
    assert listed() == []


def test_a_worker_a_script_and_a_session_nothing_was_said_in_are_not_listed(world: World) -> None:
    silent, worker, scripted = world.machine.start(Claude), said_in(world), said_in(world, Agy, prints=True)
    (worker.proc / "environ").write_bytes(b"HOME=/\0DISPATCH_WORKLOG=/w/log\0")
    said_in(world)
    watcher = world.watches()
    for one in (silent, worker, scripted):
        world.ends(one, KILLED)
    watcher.step()
    world.burst_over(watcher)
    assert (listed(), world.told) == ([], [])


def test_a_process_that_ends_as_it_is_read_is_none_to_watch(world: World) -> None:
    ending, runs = said_in(world), said_in(world)
    opened = os.pidfd_open

    def gone(pid: int) -> int:
        if pid == ending.pid:
            raise ProcessLookupError
        return opened(pid)
    world.patch.setattr(os, "pidfd_open", gone)
    watcher = world.watches()
    world.ends(runs, KILLED)
    watcher.step()
    assert listed() == [runs.context]


@pytest.mark.parametrize(("message", "cause"), [
    (OUT_OF_MEMORY, "the kernel ran out of memory"),
    ("Memory cgroup out of memory: Killed process {pid} (claude) total-vm:74448kB", "its memory limit was reached"),
    ("Killed /user.slice/user@1000.service/tmux.slice due to memory pressure for /user.slice being 61.02% > 50.00%", "systemd-oomd, for memory pressure"),
    ("Killed /user.slice/user@1000.service/tmux due to memory used (3) / total (4)", "SIGKILL"),  # which begins as another's name does
    ("Out of memory: Killed process 1{pid} (claude) total-vm:74448kB", "SIGKILL"),
    ([79, 117, 116], "SIGKILL"),  # how the journal writes one that is no text
])
def test_the_cause_is_what_the_system_says_killed_it(world: World, message: object, cause: str) -> None:
    one = said_in(world)
    (one.proc / "cgroup").write_text("0::/user.slice/user@1000.service/tmux.slice/tmux-spawn-7.scope\n")
    watcher = world.watches()
    world.journal = [{"MESSAGE": message.format(pid=one.pid) if isinstance(message, str) else message}]
    world.ends(one, KILLED)
    watcher.step()
    world.burst_over(watcher)
    assert [record["cause"] for record in killed_sessions()] == [cause]


def test_without_a_journal_the_signal_is_the_cause(world: World) -> None:
    one, world.journal = said_in(world), None
    watcher = world.watches()
    world.ends(one, signal.SIGSEGV)
    watcher.step()
    world.burst_over(watcher)
    assert ([record["cause"] for record in killed_sessions()], len(world.told)) == (["SIGSEGV"], 1)


def test_after_the_machine_went_down_those_are_listed_that_did_not_come_back(world: World) -> None:
    before, *back, left, left_long_ago = (said_in(world) for _ in range(6))
    watcher = world.watches()
    world.ends(left_long_ago, OF_ITSELF)
    watcher.step()
    world.burst_over(watcher)
    world.ends(left, OF_ITSELF)  # as the machine going down ends it, ahead of the service
    watcher.step()
    for one in (before, *back):
        one.killed()
    world.boots("0b00-8")
    world.now, world.booted = 20.0, world.booted + 9000
    world.journal = [{"__REALTIME_TIMESTAMP": "1800000003000000"}]
    watcher = world.watches()
    assert sorted(listed()) == sorted(one.context for one in (before, *back, left))
    assert {(record["at"], record["cause"]) for record in killed_sessions()} == {(1_800_000_003.0, "the machine went down")}
    assert (world.asked[-1].endswith(" --lines 1 _BOOT_ID=0b007"), watcher.over) == (True, None)

    for one in back:  # each within a minute of the one before it, and the last of them later than that after the first
        world.now += 40
        world.machine.start(Claude, one.context).resume(one.context)
        watcher.step()
    assert (sorted(listed()), world.told) == (sorted([before.context, left.context]), [])
    world.burst_over(watcher)
    assert [said.partition(":")[0] for said in world.told] == ["2 sessions were killed"]


def test_where_sessions_were_back_before_it_started_the_user_is_told_all_the_same(world: World) -> None:
    lost, back = said_in(world), said_in(world)
    world.watches()
    for one in (lost, back):
        one.killed()
    world.boots("0b00-8")
    world.machine.start(Claude, back.context).resume(back.context)
    watcher = world.watches()
    [record] = killed_sessions()
    assert (record["id"], record["at"]) == (lost.context, world.booted)  # where the journal has nothing of the boot before
    world.burst_over(watcher)
    assert len(world.told) == 1


@pytest.mark.parametrize("away", [True, False], ids=["while-nothing-watched", "on-a-kernel-that-does-not-tell"])
def test_where_nothing_tells_how_it_ended_the_entry_it_left_does(world: World, kind: type[Harness], away: bool) -> None:
    """agy leaves its entry however it ends."""
    killed_, ended = said_in(world, kind), said_in(world, kind)
    watcher = world.watches()
    base_harness.ADAPTERS[kind.name].registry(ended.pages()).joinpath(f"{ended.pid}.json").unlink()
    for one in (killed_, ended):
        world.ends(one, None)
    world.watches() if away else watcher.step()
    assert [(record["id"], record["cause"]) for record in killed_sessions()] == ([(killed_.context, "")] if kind is not Agy else [])


def test_started_by_its_path_it_says_what_it_does(in_process: Callable[..., subprocess.CompletedProcess]) -> None:
    helped = in_process(lambda: runpy.run_path(service.__file__, run_name="__main__"), "--help")
    assert (helped.returncode, helped.stdout.startswith("usage: ")) == (0, True)


def test_it_ends_where_it_cannot_hear_of_the_sessions(world: World, in_process: Callable[..., subprocess.CompletedProcess]) -> None:
    from hub import disk

    def refuses(*_: object) -> int:
        raise OSError(errno.ENOSPC, "no space left on device")
    add = disk.Inotify.add
    one = said_in(world)
    world.watches()
    one.killed()  # so that the next start writes it down, in a directory that is new to its watch
    with world.patch.context() as patch:
        patch.setattr(disk.Inotify, "add", lambda watch, directory: refuses() if directory.endswith("/killed") and os.path.isdir(directory) else add(watch, directory))
        assert "no longer hears of the sessions" in in_process(service.main).stderr
    assert listed() == [one.context]
    with world.patch.context() as patch:
        patch.setattr(disk.Inotify, "__init__", refuses)
        assert "without inotify" in in_process(service.main).stderr


def test_sessions_killed_prints_them_with_how_to_resume_each_and_forgets_one(world: World, in_process: Callable[..., subprocess.CompletedProcess]) -> None:
    three = {kind.name: said_in(world, kind) for kind in HARNESSES}
    watcher = world.watches()
    for one in three.values():
        world.ends(one, KILLED)
        watcher.step()
        world.now += 1
    alone = in_process(sessions.main, "killed")
    assert "killed-sessions does not run" in alone.stderr
    with lock_file().open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        ran = in_process(sessions.main, "killed")
    assert (ran.stderr, ran.stdout) == ("", alone.stdout)
    printed = json.loads(ran.stdout)
    there, context = f"cd {world.machine.cwd} && ", {name: one.context for name, one in three.items()}
    assert [record["harness"] for record in printed] == ["pi", "agy", "claude"]  # the last first
    assert [record["resume"].startswith(there) and context[record["harness"]] in record["resume"] for record in printed] == [True] * 3
    assert printed[0]["resume"] == f"{there}pi --session {context['pi']}"
    world.machine.cwd.rmdir()
    assert [record["resume"].startswith("cd ") for record in json.loads(in_process(sessions.main, "killed").stdout)] == [False] * 3
    assert in_process(sessions.main, "killed", "--forget", context["agy"]).returncode == 0
    assert listed() == [context["pi"], context["claude"]]
    refused = in_process(sessions.main, "killed", "--forget", context["agy"])
    assert (refused.returncode, refused.stderr) == (1, f"no killed session is {context['agy']}\n")
