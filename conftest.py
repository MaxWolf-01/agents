"""What every check shares: the leak check, which fails a test that leaves a process it started running and kills
the process; a wait for what a command under test left running in the background; a command run in the check's own
process; and the machine's own tools, for a check that puts them on a PATH of its own."""

import io
import os
import select
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def no_process_left_behind() -> Iterator[set[int]]:
    """Hands on the processes running before the test started. One a higher-scoped fixture holds across tests is
    among them, so it is left alone. One the test killed that the kernel has not yet taken down is waited for."""
    before = set(ours())
    yield before
    left = {pid: cmd for pid, cmd in ours().items() if pid not in before}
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
        found = {pid: cmd for pid, cmd in ours().items() if pid not in no_process_left_behind and text in cmd}
        if kill:
            found = under(processes()[0], list(found))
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


# Set in this process's environment before any fixture runs, so every process a test starts carries it, and keeps
# it once its parent is gone, unless it was started with an environment of its own.
MARK = "MX_LEAK_CHECK"
TOKEN = f"{os.getpid()}.{time.time_ns()}"


def pytest_configure() -> None:
    os.environ[MARK] = TOKEN


def ours() -> dict[int, str]:
    """pid -> command line of every live process this one started: under it, or carrying its mark wherever its
    parent is now, and whatever runs under one of those.
    One read of the process table can miss a process: one forked after the listing whose parent ended before it was
    read, or one between execve(2) mapping its new memory and the loader writing its environment into it, which reads
    as having none. Nothing announces either's end, so the table is read again until two reads agree and none reads
    empty, or a second has passed, which leaves only a process started with an empty environment as it was."""
    deadline, last = time.monotonic() + 1, None
    while True:
        tree, marked, unsettled = processes()
        found = under(tree, [os.getpid(), *marked])
        found.pop(os.getpid(), None)
        if (found == last and not unsettled) or time.monotonic() > deadline:
            return found
        last = found
        time.sleep(0.001)


def processes() -> tuple[dict[int, list[int]], list[int], bool]:
    """Every live process's pid by its parent's, those whose environment carries this process's mark, and whether
    any read as having no environment at all; a zombie is not running."""
    mark = f"\0{MARK}={TOKEN}\0".encode()
    tree: dict[int, list[int]] = {}
    marked, unsettled = [], False
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            # The command name sits in parentheses and may hold any byte; the fields follow it.
            state, ppid = (proc / "stat").read_bytes().rsplit(b")", 1)[1].split()[:2]
            if state == b"Z":
                continue
            environ = b"\0" + (proc / "environ").read_bytes()
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
        tree.setdefault(int(ppid), []).append(int(proc.name))
        if mark in environ:
            marked.append(int(proc.name))
        elif environ == b"\0" and int(ppid) not in (0, 2):  # 0 and 2 start the kernel's own threads, which have none
            unsettled = True
    return tree, marked, unsettled


def under(tree: dict[int, list[int]], roots: list[int]) -> dict[int, str]:
    """pid -> command line of each of roots and every process under them."""
    found, todo = {}, list(roots)
    while todo:
        pid = todo.pop()
        if pid in found:
            continue
        try:
            found[pid] = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
        except (FileNotFoundError, ProcessLookupError):
            continue
        todo.extend(tree.get(pid, []))
    return found


@pytest.fixture
def in_process(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> Callable[..., subprocess.CompletedProcess]:
    """Run a command's `main` on its arguments and `stdin`, and give what a process of it would: Python prints the text
    `sys.exit` is given on stderr and exits 1."""

    def run(main: Callable[[], None], *args: str, stdin: str = "") -> subprocess.CompletedProcess:
        monkeypatch.setattr(sys, "argv", [main.__module__, *args])
        monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
        code = None
        try:
            main()
        except SystemExit as ended:
            code = ended.code
        out, err = capsys.readouterr()
        return subprocess.CompletedProcess(args, 1, out, f"{err}{code}\n") if isinstance(code, str) else subprocess.CompletedProcess(args, code or 0, out, err)

    return run


@pytest.fixture
def machine_tool() -> Callable[[str], str | None]:
    """Where `tool` is on the machine's PATH, past what Claude Code puts first on it for its own shell.
    Its rm guard is a stand-in that hands on to the next rm on PATH, and finding none there falls back
    to /bin/rm. So linked into a PATH cut down to a few tools, it works where /bin/rm exists (Ubuntu)
    and fails with "rm: command not found" where it does not (NixOS)."""
    claude = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
    machine = os.pathsep.join(d for d in os.environ["PATH"].split(os.pathsep) if not Path(d).is_relative_to(claude))
    return lambda tool: shutil.which(tool, path=machine)
