"""What every check shares: the leak check, which fails a test that leaves a process it started running and kills
the process; a wait for what a command under test left running in the background; and the machine's own tools, for
a check that puts them on a PATH of its own."""

import _posixsubprocess
import ctypes
import functools
import os
import select
import shutil
import signal
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def no_process_left_behind() -> Iterator[set[int]]:
    """Hands on the processes running before the test started. One a higher-scoped fixture holds across tests is
    among them, so it is left alone. One the test killed that the kernel has not yet taken down is waited for."""
    before = set(running_descendants(os.getpid()))
    yield before
    left = {pid: cmd for pid, cmd in running_descendants(os.getpid()).items() if pid not in before}
    going = [pid for pid in left if dying(pid)]
    gone = set(going) - set(still_running(going, within=10))
    left = {pid: cmd for pid, cmd in left.items() if pid not in gone}
    for pid in left:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if left:
        pytest.fail("left running, now killed:\n" + "\n".join(f"  {pid}  {cmd[:400]}" for pid, cmd in left.items()),
                    pytrace=False)


@pytest.fixture
def awaited(no_process_left_behind: set[int]) -> Callable[..., None]:
    """Waits until every process this test started whose command line holds `text` has ended, for a command under
    test that starts one in the background and waits on none. With `kill`, each is killed first, with its process
    group where it leads one and with everything under it. One still running after `within` seconds fails the test."""

    def wait(text: str = "", kill: bool = False, within: float = 60) -> None:
        found = {pid: cmd for pid, cmd in running_descendants(os.getpid()).items()
                 if pid not in no_process_left_behind and text in cmd}
        if kill:
            found |= {d: cmd for pid in list(found) for d, cmd in running_descendants(pid).items()}
            for pid in found:
                try:
                    os.killpg(pid, signal.SIGKILL) if os.getpgid(pid) == pid else os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        if left := still_running(list(found), within):
            pytest.fail(f"still running after {within} s:\n" + "\n".join(f"  {pid}  {found[pid][:400]}" for pid in left),
                        pytrace=False)

    return wait


def still_running(pids: list[int], within: float) -> list[int]:
    """Those of pids still running once each has ended or `within` seconds have passed."""
    fds = {}
    for pid in pids:
        try:
            fds[os.pidfd_open(pid)] = pid
        except ProcessLookupError:
            pass
    try:
        deadline, waiting = time.monotonic() + within, list(fds)
        while waiting and (ended := select.select(waiting, [], [], max(0, deadline - time.monotonic()))[0]):
            waiting = [fd for fd in waiting if fd not in ended]
        return [fds[fd] for fd in waiting]
    finally:
        for fd in fds:
            os.close(fd)


PF_EXITING = 0x4
SIGKILL_BIT = 1 << (signal.SIGKILL - 1)


def dying(pid: int) -> bool:
    """Whether pid is on its way out: exiting already (proc(5): stat's flags), or with a SIGKILL pending, which takes
    it down the next time it is scheduled."""
    try:
        flags = int(Path(f"/proc/{pid}/stat").read_bytes().rsplit(b")", 1)[1].split()[6])
        pending = [int(line.split()[1], 16) for line in Path(f"/proc/{pid}/status").read_text().splitlines()
                   if line.startswith(("SigPnd:", "ShdPnd:"))]
    except (FileNotFoundError, ProcessLookupError):
        return True
    return bool(flags & PF_EXITING) or any(mask & SIGKILL_BIT for mask in pending)


PR_SET_CHILD_SUBREAPER = 36
# The children this process started itself, whose exit status is their starter's to collect.
STARTED: set[int] = set()
# A start whose pid is not yet in STARTED holds the reaping back until it is.
starting = {"count": 0, "deferred": False}


def pytest_configure() -> None:
    """A process whose parent died is handed to the test process, a subreaper (prctl(2)), so it stays among the
    descendants the leak check reads. Once it exits it is reaped, as init would, so that nothing waiting for it
    to be gone waits on its zombie."""
    for module, name in [(os, "fork"), (os, "forkpty"), (os, "posix_spawn"), (os, "posix_spawnp"),
                         (_posixsubprocess, "fork_exec"), (subprocess, "_fork_exec")]:
        if hasattr(module, name):
            setattr(module, name, recording(getattr(module, name)))
    signal.signal(signal.SIGCHLD, reap_adopted)
    ctypes.CDLL(None, use_errno=True).prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0)


def recording(start: Callable) -> Callable:
    @functools.wraps(start)
    def started(*args, **kwargs):
        starting["count"] += 1
        try:
            result = start(*args, **kwargs)
            pid = result[0] if isinstance(result, tuple) else result
            if pid:  # 0 in the child of a fork
                STARTED.add(pid)
            return result
        finally:
            starting["count"] -= 1
            if starting["deferred"] and not starting["count"]:
                reap_adopted()
    return started


def reap_adopted(*_) -> None:
    if starting["count"]:
        starting["deferred"] = True
        return
    starting["deferred"] = False
    children = set()
    for task in Path("/proc/self/task").iterdir():
        try:
            children.update(int(pid) for pid in (task / "children").read_text().split())
        except FileNotFoundError:
            pass
    STARTED.intersection_update(children)
    for pid in children - STARTED:
        try:
            if Path(f"/proc/{pid}/stat").read_bytes().rsplit(b")", 1)[1].split()[0] == b"Z":
                os.waitpid(pid, os.WNOHANG)
        except (FileNotFoundError, ProcessLookupError, ChildProcessError):
            pass


def running_descendants(root: int) -> dict[int, str]:
    """pid -> command line of every live process under root; a zombie is not running."""
    children: dict[int, list[int]] = {}
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            # The command name sits in parentheses and may hold any byte; the fields follow it.
            state, ppid = stat.read_bytes().rsplit(b")", 1)[1].split()[:2]
        except (FileNotFoundError, ProcessLookupError):
            continue
        if state != b"Z":
            children.setdefault(int(ppid), []).append(int(stat.parent.name))
    found, todo = {}, [root]
    while todo:
        for pid in children.get(todo.pop(), []):
            try:
                found[pid] = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
            except (FileNotFoundError, ProcessLookupError):
                continue
            todo.append(pid)
    return found


@pytest.fixture
def machine_tool() -> Callable[[str], str | None]:
    """Where `tool` is on the machine's PATH, past what Claude Code puts first on it for its own shell.
    Its rm guard is a stand-in that hands on to the next rm on PATH, and finding none there falls back
    to /bin/rm. So linked into a PATH cut down to a few tools, it works where /bin/rm exists (Ubuntu)
    and fails with "rm: command not found" where it does not (NixOS)."""
    claude = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
    machine = os.pathsep.join(d for d in os.environ["PATH"].split(os.pathsep) if not Path(d).is_relative_to(claude))
    return lambda tool: shutil.which(tool, path=machine)
