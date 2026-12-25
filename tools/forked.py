"""`subprocess.run` for one of this repo's Python scripts, on a fork of the test process: the script runs whole,
as `__main__` in a process of its own, on an interpreter that already holds what it imports. Starting one through
`uv run --script` spends about 0.3 s of CPU before the script's first line.

The fork stands in for the start alone, so what `uv run --script` adds is held by the tests that start a script by
its path: its shebang, the dependencies its header declares, and its environment on PATH. The script also sees the
modules the test process imported, a monkeypatched one included."""

import functools
import io
import os
import select
import signal
import subprocess
import sys
import tempfile
import traceback
import types
import warnings
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NoReturn


def run(argv: Sequence[str | Path], *, cwd: Path | None = None, env: Mapping[str, str] | None = None, input: str | None = None,
        timeout: float = 180, check: bool = False) -> subprocess.CompletedProcess[str]:
    """`argv`'s output is always captured, as text. With no `input` its stdin is empty."""
    args = [str(one) for one in argv]
    script = compiled(os.path.realpath(args[0]))
    with tempfile.TemporaryFile() as given, tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        given.write((input or "").encode())
        given.seek(0)
        pid = fork(script, args, cwd, os.environ if env is None else env, (given.fileno(), out.fileno(), err.fileno()))
        code = ended(pid, args, timeout)
        said = []
        for stream in (out, err):
            stream.seek(0)
            said.append(io.TextIOWrapper(stream, encoding="utf-8").read())
    done = subprocess.CompletedProcess(args, code, *said)
    if check:
        done.check_returncode()
    return done


class Started:
    """What `subprocess.Popen` gives for `argv` in a session of its own, with no stdin and its stdout dropped."""

    def __init__(self, argv: Sequence[str | Path], env: Mapping[str, str], stderr: int) -> None:
        self.args, self.returncode = [str(one) for one in argv], None
        null = os.open(os.devnull, os.O_RDWR)
        self.pid = fork(compiled(os.path.realpath(self.args[0])), self.args, None, env, (null, null, stderr), session=True)
        os.close(null)
        STARTED.append(self)

    def poll(self) -> int | None:
        if self.returncode is None and (reaped := os.waitpid(self.pid, os.WNOHANG))[0]:
            self.returncode = os.waitstatus_to_exitcode(reaped[1])
        return self.returncode

    def wait(self) -> int:
        if self.returncode is None:
            self.returncode = os.waitstatus_to_exitcode(os.waitpid(self.pid, 0)[1])
        return self.returncode


STARTED: list[Started] = []


def fork(script: types.CodeType, args: list[str], cwd: Path | None, env: Mapping[str, str], stdio: tuple[int, int, int], session: bool = False) -> int:
    with warnings.catch_warnings():
        # The other threads are pytest-xdist's, which hold no lock the script takes.
        warnings.filterwarnings("ignore", message=".*multi-threaded.*fork", category=DeprecationWarning)
        pid = os.fork()
    if pid == 0:
        become(script, args, cwd, env, stdio, session)
    return pid


@functools.cache
def compiled(script: str) -> types.CodeType:
    return compile(Path(script).read_bytes(), script, "exec", dont_inherit=True)


def ended(pid: int, args: list[str], timeout: float) -> int:
    """The exit status as `subprocess` gives it, negative for a signal; the process is killed at `timeout`."""
    alive = os.pidfd_open(pid)
    try:
        in_time = bool(select.select([alive], [], [], timeout)[0])
        if not in_time:
            os.kill(pid, signal.SIGKILL)
        code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
    finally:
        os.close(alive)
    if not in_time:
        raise subprocess.TimeoutExpired(args, timeout)
    return code


def become(script: types.CodeType, args: list[str], cwd: Path | None, env: Mapping[str, str], stdio: tuple[int, int, int], session: bool = False) -> NoReturn:
    """The forked process from here to its end: never back into pytest, whose cleanup is the parent's to run."""
    code = 1
    try:
        env = dict(env)
        for fd, stream in enumerate(stdio):
            os.dup2(stream, fd)
        if session:  # it outlives the call, so it holds nothing open of the process it was forked from
            os.setsid()
            os.closerange(3, os.sysconf("SC_OPEN_MAX"))
            for one in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
                signal.signal(one, signal.SIG_DFL)
        sys.stdin, sys.stdout = open(0, closefd=False), open(1, "w", closefd=False)
        sys.stderr = open(2, "w", closefd=False, buffering=1, errors="backslashreplace")
        os.environ.clear()
        os.environ.update(env)
        tempfile.tempdir = None  # read from TMPDIR once, which this process has just used
        if cwd is not None:
            os.chdir(cwd)
        code = status_of(script, args)
    except BaseException:
        traceback.print_exc()
    finally:
        sys.stdout.flush()
        os._exit(code)


def status_of(script: types.CodeType, args: list[str]) -> int:
    """`script` run as `__main__` in this process, and the status Python would exit with after it."""
    sys.argv = args
    main = sys.modules["__main__"] = types.ModuleType("__main__")
    main.__file__ = args[0]
    try:
        exec(script, main.__dict__)
    except SystemExit as asked:
        if isinstance(asked.code, str):
            print(asked.code, file=sys.stderr)
        return asked.code if isinstance(asked.code, int) else int(asked.code is not None)
    except BaseException:
        traceback.print_exc()
        return 1
    return 0
