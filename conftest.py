"""What every check shares: the rule that a test starts no process unless it is marked `starts_process`; the leak
check, which fails a test that leaves a process it started running and kills the process; a wait for what a command
under test left running in the background; a command run in the check's own process; and the machine's own tools, for
a check that puts them on a PATH of its own."""

import io
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager, nullcontext
from datetime import date
from pathlib import Path

import hypothesis
import pytest

import base_harness
import browsing
import trial

pytest_plugins = ["check_needs", "pytester"]

# What a test starts by name is this tree's own command, never the installed plugin's.
os.environ["PATH"] = f"{Path(__file__).parent / 'mx/bin'}{os.pathsep}{os.environ['PATH']}"

# An example that took long says how busy the machine is: Hypothesis would fail one that took 200 ms, and a test slow to draw its examples.
hypothesis.settings.register_profile("mx", deadline=None, suppress_health_check=[hypothesis.HealthCheck.too_slow])
hypothesis.settings.load_profile("mx")

STARTED: list[str] = []
"""Each process this one started, with the lines of the repo that led to it. An audit hook fills it, so a process that
ends within the test is in it too. One that a started process or a multiprocessing pool starts is not. One started
while a test file is imported is, and counts for no test."""
STARTS = {"subprocess.Popen", "os.system", "os.exec", "os.fork", "os.forkpty", "os.posix_spawn"}
STARTED_BY_FIXTURE = pytest.StashKey[dict[object, list[str]]]()
PASSED = pytest.StashKey[bool]()
HERE = f"{Path(__file__).parent}{os.sep}"
RECORDS = os.environ.get("PROCESS_STARTS")
"""The directory tools/process_starts.py reads what each test did from, to set the marks by. With it set, no test fails
for a start or for a mark."""


def started(event: str, args: tuple) -> None:
    if event in STARTS:
        what = args[1] if event == "subprocess.Popen" else args[0] if args else ""
        frame, calls = sys._getframe(1), []
        while frame:
            file = frame.f_code.co_filename
            if file.startswith(HERE) and file != __file__:
                calls.append(f"{file.removeprefix(HERE)}:{frame.f_lineno}")
            frame = frame.f_back
        STARTED.append(f"{event} {str(what)[:200]} at {' from '.join(calls)}")


sys.addaudithook(started)


@pytest.hookimpl(wrapper=True)
def pytest_fixture_setup(fixturedef: pytest.FixtureDef, request: pytest.FixtureRequest) -> Generator:
    """Keeps what a fixture shared by several tests starts, which counts for each of them, whichever runs first."""
    before = len(STARTED)
    try:
        return (yield)
    finally:
        if fixturedef.scope != "function":
            request.session.stash.setdefault(STARTED_BY_FIXTURE, {})[fixturedef] = STARTED[before:]


def case_of(test: pytest.Function) -> str | None:
    return test.callspec.id if hasattr(test, "callspec") else None


def record(tests: list[pytest.Function], started: bool, passed: bool) -> None:
    with open(Path(RECORDS) / str(os.getpid()), "a") as file:
        for test in tests:
            seen = {"file": str(test.path), "test": test.originalname, "case": case_of(test), "started": started, "passed": passed}
            file.write(json.dumps(seen) + "\n")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if RECORDS:  # one that a skipif keeps from running at all is known by this alone
        record([item for item in items if isinstance(item, pytest.Function)], started=False, passed=False)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Generator:
    """Checks for a leak too where the item is no Python function, since no fixture runs for one."""
    with nullcontext() if isinstance(item, pytest.Function) else leak_check():
        yield
    item.stash[PASSED] = True


@pytest.fixture(autouse=True)
def starts_no_process_unmarked(request: pytest.FixtureRequest) -> Iterator[None]:
    """The mark counts on the test function alone, with `cases` for those of its cases that start one, so that no line
    marks a whole file."""
    before, test = len(STARTED), request.node
    yield
    shared = test.session.stash.get(STARTED_BY_FIXTURE, {})
    used = test._request._fixture_defs.values()  # only here does pytest say which it used, a getfixturevalue's included
    starts = [start for fixture in used for start in shared.get(fixture, [])] + STARTED[before:]
    case, passed = case_of(test), test.stash.get(PASSED, False)
    if RECORDS:
        return record([test], bool(starts), passed)
    marks = [mark for mark in getattr(test.function, "pytestmark", []) if mark.name == "starts_process"]
    marked = any("cases" not in mark.kwargs or case in mark.kwargs["cases"] for mark in marks)
    if starts and not marked:
        first, *others = dict.fromkeys(starts)
        way = ("a full-path check may, so mark it" if test.get_closest_marker("full_path") else
               "no fast test gains that mark: write a decision so that a call tests it, and hold that a command's parts are "
               "joined in one full-path check, marked full_path and starts_process (/mx:testing, Two kinds of run)")
        pytest.fail("\n  ".join([f"starts a process and is not marked starts_process: {first}; {way}", *others]), pytrace=False)
    if marked and not starts and passed:
        pytest.fail("starts no process any more: take its @pytest.mark.starts_process off, or this case out of the mark's cases",
                    pytrace=False)


@pytest.fixture(autouse=True)
def no_trial_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    """What mx tries on the user, and whose account this machine works on, decide nothing in a check that does not ask."""
    monkeypatch.setattr(trial, "TRIALS", Path("/nonexistent/trials"))
    monkeypatch.setattr(trial, "host_account", lambda: trial.PERSONAL)


@pytest.fixture(autouse=True)
def unfinished_work_of_its_own(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    """Where a check keeps what a crash must not lose, which every model run does, is not the user's."""
    monkeypatch.setenv("UNFINISHED_DIR", str(tmp_path_factory.getbasetemp() / f"unfinished-{uuid.uuid4()}"))


@pytest.fixture
def tries(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[..., trial.Trial]:
    """Writes a trial that began long ago, in a home of the check's own, and hands it back as it is read: one on pages with one
    option, `new`, which gets half of them, but for the fields given."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(trial, "TRIALS", tmp_path / "trials")
    trial.TRIALS.mkdir()

    def write(name: str, **fields: object) -> trial.Trial:
        given = {"question": "Is it better?", "on": "page", "outcome": "sent-back", "rule": "Better: it stays.", "starts": date(2026, 12, 1),
                 "ends": date(2027, 1, 30), "default": {"name": "old"}, "options": {"new": {"share": 0.5}}} | fields
        (trial.TRIALS / f"{name}.toml").write_text("".join(f"{key} = {inline(value)}\n" for key, value in given.items() if value is not None))
        return trial.read(trial.TRIALS / f"{name}.toml")

    return write


def inline(value: object) -> str:
    """A value as TOML has it on one line."""
    if isinstance(value, dict):
        return "{" + ", ".join(f"{json.dumps(key)} = {inline(one)}" for key, one in value.items()) + "}"
    return value.isoformat() if isinstance(value, date) else json.dumps(value)


@pytest.fixture(autouse=True)
def no_process_left_behind() -> Iterator[set[int]]:
    """Hands on the processes running before the test started. One a higher-scoped fixture holds across tests is
    among them, so it is left alone. One the test killed that the kernel has not yet taken down is waited for."""
    with leak_check() as before:
        yield before


@contextmanager
def leak_check() -> Iterator[set[int]]:
    """Kills what was started within and is still running, and fails naming it, unless the test failed of itself.
    The process table is read only where something was started: it takes longer than most tests."""
    global SCANNED
    at, before = SCANNED
    if not started_none_since(at):
        before = set(ours())
    at = len(STARTED)
    SCANNED = at, before
    browsing.LEFT.clear()
    try:
        yield before
    except BaseException:
        end_leftovers(before)
        raise
    if started_none_since(at):
        return
    if left := browsing.LEFT | end_leftovers(before):
        pytest.fail("left running, now killed:\n" + "\n".join(f"  {pid}  {cmd[:400]}" for pid, cmd in left.items()),
                    pytrace=False)


SCANNED: tuple[int, set[int]] = (0, set())
"""How many starts STARTED held when the process table was last read, and what of ours was running then."""


def started_none_since(at: int) -> bool:
    """Whether STARTED has gained nothing, and this process has no child, as it has where multiprocessing started one,
    which STARTED does not hear of; browsing's servers aside."""
    children = set()
    for thread in os.listdir("/proc/self/task"):
        try:
            with open(f"/proc/self/task/{thread}/children", "rb") as file:
                children.update(map(int, file.read().split()))
        except FileNotFoundError:
            return False  # a thread that ended just now, whose children are another's
    return len(STARTED) == at and children <= {process.pid for process in browsing.SERVED.values()}


def end_leftovers(before: set[int]) -> dict[int, str]:
    left = {pid: cmd for pid, cmd in ours().items() if pid not in before}
    going = [pid for pid in left if browsing.dying(pid)]
    gone = set(going) - set(still_running(going, within=10))
    left = {pid: cmd for pid, cmd in left.items() if pid not in gone}
    for pid in left:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    return left


@pytest.fixture
def awaited(no_process_left_behind: set[int]) -> Callable[..., None]:
    """Waits until every process this test started whose command line holds `text` has ended, for a command under
    test that starts one in the background and waits on none. With `kill`, each is killed first, with its process
    group where it leads one and with everything under it. One still running after `within` seconds fails the test."""

    def wait(text: str = "", kill: bool = False, within: float = 120) -> None:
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


# Set in this process's environment before any fixture runs, so every process a test starts carries it, and keeps
# it once its parent is gone, unless it was started with an environment of its own.
MARK = "MX_LEAK_CHECK"
TOKEN = f"{os.getpid()}.{time.time_ns()}"


OF_THE_CALLER = {name for adapter in base_harness.ADAPTERS.values() for name in getattr(adapter, "SESSION_VARIABLES", ())} | {
    "MX_SPAWNED", "MX_ORIGIN_SESSION", "MX_ABOVE", "SPAWN_NEEDS", *(name for name in os.environ if name.startswith("DISPATCH_"))}
"""What says whose session a process is in, and which worker. The suite is often run by an agent, and a job that a test
starts would take that agent for its own and wait to tell it of its end."""


def pytest_configure() -> None:
    os.environ[MARK] = TOKEN
    for name in OF_THE_CALLER:
        os.environ.pop(name, None)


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
        for pid in under(tree, [process.pid for process in browsing.SERVED.values()]):
            found.pop(pid, None)  # it serves every later test, and ends what a script left there itself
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
    for pid in filter(str.isdecimal, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/stat", "rb") as file:
                # The command name sits in parentheses and may hold any byte; the fields follow it.
                state, ppid = file.read().rsplit(b")", 1)[1].split(None, 2)[:2]
            if state == b"Z":
                continue
            with open(f"/proc/{pid}/environ", "rb") as file:
                environ = b"\0" + file.read()
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
        tree.setdefault(int(ppid), []).append(int(pid))
        if mark in environ:
            marked.append(int(pid))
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
