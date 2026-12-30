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
import shutil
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
from killed import drop_killed, killed_sessions
from record_checks import HARNESSES, Agy, Claude, Harness, Machine, script

service = script("../services/killed-sessions")
sessions = script("sessions")
KILLED, OF_ITSELF, OUT_OF_MEMORY = signal.SIGKILL, 0, "Out of memory: Killed process {pid} (claude) total-vm:74448kB, anon-rss:9000kB"


@dataclass
class World:
    """A machine whose processes end as the check says."""

    machine: Machine
    patch: pytest.MonkeyPatch
    now: float = 1000.0
    booted: float = 1_800_000_000.0
    journal: list[dict] | None = field(default_factory=list)  # what journalctl prints, None where there is none
    asked: list[str] = field(default_factory=list)
    lives: dict[int, int] = field(default_factory=dict)  # by pid, what keeps its pidfd from hanging up
    statuses: dict[int, int | None] = field(default_factory=dict)  # by pid, None where the kernel does not tell

    def __post_init__(self) -> None:
        self.pids: dict[int, int] = {}
        self.boots("0b00-7")
        self.patch.setattr(os, "pidfd_open", self.pidfd)
        self.patch.setattr(fcntl, "ioctl", self.info)
        self.patch.setattr(subprocess, "run", self.journalctl)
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

    def journalctl(self, argv: list[str], **_: object) -> SimpleNamespace:
        assert argv[0] == "journalctl", "it runs nothing else"
        if self.journal is None:
            raise FileNotFoundError
        self.asked.append(" ".join(argv))
        return SimpleNamespace(stdout="".join(f"{json.dumps({'__REALTIME_TIMESTAMP': f'{int(self.time() * 1e6)}'} | entry)}\n" for entry in self.journal))

    def tmux(self, *panes: Harness, scope: str = "app.slice/tmux.scope") -> int:
        """A tmux server with each of them in a pane, under the pane's shell."""
        server = max(int(at.name) for at in self.machine.table.iterdir() if at.name.isdigit()) + 1000
        for pid, name, over in ((server, "tmux: server", 1), *((server + n, "zsh", server) for n in range(1, len(panes) + 1))):
            (at := self.machine.table / str(pid)).mkdir()
            at.joinpath("stat").write_text(f"{pid} (x) S {over} {'0 ' * 17}{pid}")
            at.joinpath("comm").write_text(f"{name}\n")
            at.joinpath("cgroup").write_text(f"0::/user.slice/user@1000.service/{scope}\n")
        for n, one in enumerate(panes, 1):
            one.listed(one.pid, server + n, one.began)
        return server

    def server_ends(self, server: int, status: int | None, reaped: bool = True) -> None:
        self.statuses[server] = status
        if not reaped:
            (self.machine.table / str(server) / "stat").write_text(f"{server} (tmux: server) Z 1 {'0 ' * 17}{server} {'0 ' * 29}{status}\n")
            os.write(self.lives[server], b"!")  # readable, as a pidfd is from the exit on, and not hung up
            return
        shutil.rmtree(self.machine.table / str(server))
        if server in self.lives:
            os.close(self.lives.pop(server))

    def ends(self, one: Harness, status: int | None) -> None:
        self.statuses[one.pid] = status
        one.killed()
        if one.pid in self.lives:
            os.close(self.lives.pop(one.pid))

    def watches(self) -> "service.Watcher":
        watcher = service.Watcher(service.Disk(looks), self)
        watcher.start()
        return watcher

    def settles(self, watcher: "service.Watcher") -> None:
        self.now = watcher.settles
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


def causes() -> dict[str, str]:
    return {record["id"]: record["cause"] for record in killed_sessions()}


def scoped(message_id: str, unit: str) -> dict:
    """What systemd says of a unit of the user's."""
    return {"MESSAGE_ID": message_id, "MESSAGE": f"{unit}: The kernel OOM killer killed some processes in this unit.", "USER_UNIT": unit, "UNIT": None}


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
                      "name": "The ledger's rounding", "at": died, "cause": "ended from outside (SIGKILL)"}
    world.settles(watcher)
    assert killed_sessions() == [record]


@pytest.mark.parametrize("status", [OF_ITSELF, 129 << 8, 130 << 8, 143 << 8, signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_a_session_that_ended_as_it_was_asked_to_is_not_listed_and_the_wait_goes_on_without_a_clock(world: World, status: int) -> None:
    one = said_in(world)
    world.tmux(one)
    watcher = world.watches()
    world.ends(one, status)
    watcher.step()
    world.settles(watcher)
    assert listed() == []
    waits: list[int | None] = []
    world.patch.setattr(select, "poll", lambda: SimpleNamespace(register=lambda *_: None, poll=lambda timeout=None: waits.append(timeout) or []))
    watcher.step()
    assert waits == [None]


def test_a_session_that_failed_is_listed_with_its_exit_code(world: World, kind: type[Harness]) -> None:
    one = said_in(world, kind)
    watcher = world.watches()
    world.ends(one, 1 << 8)
    watcher.step()
    assert causes() == {one.context: "exited with error 1"}


def test_the_sessions_of_a_tmux_server_that_was_killed_are_listed_until_they_are_restored(world: World) -> None:
    """Each ends in order once its terminal is gone, some long after the server."""
    three, elsewhere = [said_in(world, kind) for kind in HARNESSES], said_in(world)
    server, other = world.tmux(*three), world.tmux(elsewhere)
    watcher = world.watches()
    world.server_ends(server, KILLED)
    watcher.step()
    for one in (*three, elsewhere):
        world.now += 5
        world.ends(one, OF_ITSELF)
        watcher.step()
        world.settles(watcher)
    assert (other in world.lives, causes()) == (True, {one.context: "its tmux ended from outside (SIGKILL)" for one in three})
    world.machine.start(type(three[0]), three[0].context).resume(three[0].context)
    watcher.step()
    assert sorted(listed()) == sorted(one.context for one in three[1:])


def test_a_session_ended_before_its_tmux_server_was_killed_is_not_listed(world: World) -> None:
    one, another = said_in(world), said_in(world)
    server = world.tmux(one, another)
    watcher = world.watches()
    world.ends(one, OF_ITSELF)
    watcher.step()
    world.server_ends(server, KILLED)
    watcher.step()
    world.settles(watcher)
    assert listed() == []


@pytest.mark.parametrize("asked", [OF_ITSELF, signal.SIGTERM])
def test_a_tmux_server_that_ended_as_it_was_asked_to_lists_none(world: World, asked: int) -> None:
    one = said_in(world)
    server = world.tmux(one)
    watcher = world.watches()
    world.server_ends(server, asked)
    world.ends(one, OF_ITSELF)
    watcher.step()
    world.settles(watcher)
    assert listed() == []


@pytest.mark.parametrize(("message", "unit", "cause"), [
    (service.OOMD_KILLED, "tmux.scope", "the machine ran low on memory"),
    (service.OUT_OF_MEMORY, "tmux.scope", "memory ran out in its terminal"),
    (service.OUT_OF_MEMORY, "pane-1.scope", "memory ran out in its terminal"),
    (service.OUT_OF_MEMORY, "user@1000.service", None),  # above them all, which says so too and runs on
    ("39f53479d3a045ac8e11786248231fbf", "tmux.scope", None),  # that it started
])
def test_what_systemd_ended_for_memory_is_listed_though_it_ended_in_order(world: World, message: str, unit: str, cause: str | None) -> None:
    one = said_in(world)
    server = world.tmux(one)
    (one.proc / "cgroup").write_text("0::/user.slice/user@1000.service/app.slice/pane-1.scope\n")
    watcher = world.watches()
    world.journal = [scoped(message, unit)]
    world.server_ends(server, OF_ITSELF)
    world.ends(one, 143 << 8)
    watcher.step()
    assert listed() == []
    world.settles(watcher)
    assert causes() == ({one.context: cause} if cause else {})


@pytest.mark.parametrize("status", [OF_ITSELF, 129 << 8, 1 << 8])
def test_a_session_that_ended_beside_a_process_killed_for_memory_is_not_said_to_have(world: World, status: int) -> None:
    """The kernel killed a test run in its scope, which runs on, and the user typed /exit a moment later."""
    one = said_in(world)
    world.tmux(one)
    (one.proc / "cgroup").write_text("0::/user.slice/user@1000.service/app.slice/pane-1.scope\n")
    watcher = world.watches()
    world.journal = [scoped(service.OUT_OF_MEMORY, "pane-1.scope")]
    world.ends(one, status)
    watcher.step()
    world.settles(watcher)
    assert causes() == ({one.context: "exited with error 1"} if status == 1 << 8 else {})


def test_what_ran_out_of_memory_at_another_time_ended_none(world: World) -> None:
    stopped, away = said_in(world), said_in(world)
    (stopped.proc / "cgroup").write_text("0::/user.slice/user@1000.service/app.slice/pane-1.scope\n")
    watcher = world.watches()
    long_ago = f"{int((world.time() - 60) * 1e6)}"
    world.now += 100
    os.utime(service.watched_file(), (world.time() - 90, world.time() - 90))  # written last before the memory ran out
    world.ends(away, None)
    watcher = world.watches()
    world.ends(stopped, signal.SIGTERM)
    watcher.step()
    world.journal = [scoped(service.OUT_OF_MEMORY, "pane-1.scope") | {"__REALTIME_TIMESTAMP": long_ago}]
    world.settles(watcher)
    assert stopped.context not in listed()


def test_the_sessions_of_a_killed_tmux_server_are_listed_though_it_is_reaped_after_them(world: World) -> None:
    one = said_in(world)
    server = world.tmux(one)
    watcher = world.watches()
    world.server_ends(server, KILLED, reaped=False)
    world.ends(one, OF_ITSELF)
    watcher.step()
    world.settles(watcher)
    assert causes() == {one.context: "its tmux ended from outside (SIGKILL)"}


def test_a_second_one_ends_at_its_start_and_leaves_the_first_as_it_is(world: World) -> None:
    first = said_in(world)
    world.watches()
    kept = json.loads(service.watched_file().read_text()) | {"pid": first.pid, "started": base_harness.began(first.pid)}
    service.watched_file().write_text(json.dumps(kept))
    with pytest.raises(SystemExit, match=f"process {first.pid} records them already"):
        world.watches()
    assert json.loads(service.watched_file().read_text()) == kept


def test_the_service_started_again_goes_on_from_what_it_knew(world: World) -> None:
    refined, waiting, running = (said_in(world) for _ in range(3))
    server = world.tmux(waiting, running)
    watcher = world.watches()
    world.server_ends(server, KILLED)
    world.ends(waiting, OF_ITSELF)
    world.ends(refined, KILLED)
    watcher.step()
    world.journal = [{"MESSAGE": OUT_OF_MEMORY.format(pid=refined.pid)}]
    watcher = world.watches()
    world.settles(watcher)
    by_tmux = "its tmux ended from outside (SIGKILL)"
    assert causes() == {refined.context: "the machine ran out of memory", waiting.context: by_tmux}
    world.ends(running, OF_ITSELF)
    watcher.step()
    world.settles(watcher)
    assert causes()[running.context] == by_tmux


def test_a_tmux_server_that_outlived_the_service_is_watched_on(world: World) -> None:
    closed, stays = said_in(world), said_in(world)
    server = world.tmux(closed, stays)
    watcher = world.watches()
    world.ends(closed, OF_ITSELF)
    watcher.step()
    came = said_in(world)
    came.listed(came.pid, server + 1, came.began)
    watcher = world.watches()
    world.settles(watcher)
    assert listed() == []
    world.server_ends(server, KILLED)
    for one in (stays, came):
        world.ends(one, OF_ITSELF)
    watcher.step()
    world.settles(watcher)
    assert sorted(listed()) == sorted([stays.context, came.context])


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
    world.settles(watcher)
    assert listed() == []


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
    world.settles(watcher)
    assert listed() == []


def test_a_process_that_ends_as_it_is_read_is_none_to_watch(world: World) -> None:
    ending, runs = said_in(world), said_in(world)
    server, opened = world.tmux(runs), os.pidfd_open

    def gone(pid: int) -> int:
        if pid in (ending.pid, server):
            raise ProcessLookupError
        return opened(pid)
    world.patch.setattr(os, "pidfd_open", gone)
    watcher = world.watches()
    world.ends(runs, KILLED)
    watcher.step()
    assert listed() == [runs.context]


@pytest.mark.parametrize(("message", "cause"), [
    (OUT_OF_MEMORY, "the machine ran out of memory"),
    ("Memory cgroup out of memory: Killed process {pid} (claude) total-vm:74448kB", "it reached its memory limit"),
    ("Out of memory: Killed process 1{pid} (claude) total-vm:74448kB", "ended from outside (SIGKILL)"),
    ([79, 117, 116], "ended from outside (SIGKILL)"),  # how the journal writes one that is no text
])
def test_the_cause_is_what_the_system_says_killed_it(world: World, message: object, cause: str) -> None:
    one = said_in(world)
    watcher = world.watches()
    world.journal = [{"MESSAGE": message.format(pid=one.pid) if isinstance(message, str) else message}]
    world.ends(one, KILLED)
    watcher.step()
    world.settles(watcher)
    assert [record["cause"] for record in killed_sessions()] == [cause]


@pytest.mark.parametrize(("by", "cause"), [(signal.SIGSEGV, "crashed (SIGSEGV)"), (signal.SIGABRT, "crashed (SIGABRT)"), (signal.SIGKILL, "ended from outside (SIGKILL)")])
def test_without_a_journal_the_signal_is_the_cause(world: World, by: int, cause: str) -> None:
    one, world.journal = said_in(world), None
    watcher = world.watches()
    world.ends(one, by)
    watcher.step()
    world.settles(watcher)
    assert causes() == {one.context: cause}


def test_after_the_machine_went_down_those_are_listed_that_did_not_come_back(world: World) -> None:
    before, back, left, killed_first, left_long_ago = (said_in(world) for _ in range(5))
    watcher = world.watches()
    world.ends(left_long_ago, OF_ITSELF)
    watcher.step()
    world.settles(watcher)
    world.ends(left, OF_ITSELF)  # as the machine going down ends it, ahead of the service
    world.ends(killed_first, KILLED)
    watcher.step()
    for one in (before, back):
        one.killed()
    world.boots("0b00-8")
    world.now, world.booted = 20.0, world.booted + 9000
    world.journal = [{"__REALTIME_TIMESTAMP": "1800000003000000"}]
    watcher = world.watches()
    assert {(record["id"], record["at"], record["cause"]) for record in killed_sessions() if record["id"] != killed_first.context} == {
        (one.context, 1_800_000_003.0, "the machine went down") for one in (before, back, left)}
    assert (causes()[killed_first.context], world.asked[-1].endswith(" --lines 1 _BOOT_ID=0b007"), watcher.settles) == ("ended from outside (SIGKILL)", True, None)
    world.machine.start(Claude, back.context).resume(back.context)
    watcher.step()
    assert sorted(listed()) == sorted(one.context for one in (before, left, killed_first))


def test_where_sessions_were_back_before_it_started_only_the_others_are_listed(world: World) -> None:
    lost, back = said_in(world), said_in(world)
    world.watches()
    for one in (lost, back):
        one.killed()
    world.boots("0b00-8")
    world.machine.start(Claude, back.context).resume(back.context)
    world.watches()
    [record] = killed_sessions()
    assert (record["id"], record["at"]) == (lost.context, world.booted)  # where the journal has nothing of the boot before


@pytest.mark.parametrize("away", [True, False], ids=["while-nothing-watched", "on-a-kernel-that-does-not-tell"])
def test_where_nothing_tells_how_it_ended_the_entry_it_left_does(world: World, kind: type[Harness], away: bool) -> None:
    """agy leaves its entry however it ends."""
    killed_, ended = said_in(world, kind), said_in(world, kind)
    watcher = world.watches()
    base_harness.ADAPTERS[kind.name].registry(ended.pages()).joinpath(f"{ended.pid}.json").unlink()
    for one in (killed_, ended):
        world.ends(one, None)
    world.watches() if away else watcher.step()
    assert [(record["id"], record["cause"]) for record in killed_sessions()] == ([(killed_.context, "cause unknown")] if kind is not Agy else [])


def test_started_by_its_path_it_says_what_it_does(in_process: Callable[..., subprocess.CompletedProcess]) -> None:
    helped = in_process(lambda: runpy.run_path(service.__file__, run_name="__main__"), "--help")
    assert (helped.returncode, helped.stdout.startswith("usage: ")) == (0, True)


def test_it_ends_where_it_cannot_hear_of_the_sessions(world: World, in_process: Callable[..., subprocess.CompletedProcess]) -> None:
    from hub import disk_watch

    def refuses(*_: object) -> int:
        raise OSError(errno.ENOSPC, "no space left on device")
    add = disk_watch.Inotify.add
    one = said_in(world)
    world.watches()
    one.killed()  # so that the next start writes it down, in a directory that is new to its watch
    with world.patch.context() as patch:
        patch.setattr(disk_watch.Inotify, "add", lambda watch, directory: refuses() if directory.endswith("/killed") and os.path.isdir(directory) else add(watch, directory))
        assert "no longer hears of the sessions" in in_process(service.main).stderr
    assert listed() == [one.context]
    with world.patch.context() as patch:
        patch.setattr(disk_watch.Inotify, "__init__", refuses)
        assert "without inotify" in in_process(service.main).stderr


def test_sessions_killed_prints_them_with_how_to_resume_each_and_forgets_one(world: World, in_process: Callable[..., subprocess.CompletedProcess]) -> None:
    three = {kind.name: said_in(world, kind) for kind in HARNESSES}
    watcher = world.watches()
    for one in three.values():
        world.ends(one, KILLED)
        watcher.step()
        world.now += 1
    shutil.rmtree(world.machine.table / str(os.getpid()))
    alone = in_process(sessions.main, "killed")
    assert "killed-sessions does not run" in alone.stderr
    three["pi"].listed(os.getpid(), 1)
    watcher.keep()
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
    assert (refused.returncode, refused.stderr) == (1, f"no session that closed unexpectedly is {context['agy']}\n")
