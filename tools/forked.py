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
import threading
import time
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
        with warnings.catch_warnings():
            # The other threads are pytest-xdist's, which hold no lock the script takes.
            warnings.filterwarnings("ignore", message=".*multi-threaded.*fork", category=DeprecationWarning)
            pid = os.fork()
        if pid == 0:
            become(script, args, cwd, os.environ if env is None else env, (given.fileno(), out.fileno(), err.fileno()))
        code = ended(pid, args, timeout)
        said = []
        for stream in (out, err):
            stream.seek(0)
            said.append(io.TextIOWrapper(stream, encoding="utf-8").read())
    done = subprocess.CompletedProcess(args, code, *said)
    if check:
        done.check_returncode()
    return done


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


def become(script: types.CodeType, args: list[str], cwd: Path | None, env: Mapping[str, str], stdio: tuple[int, int, int]) -> NoReturn:
    """The forked process from here to its end: never back into pytest, whose cleanup is the parent's to run."""
    code = 1
    try:
        env = dict(env)
        for fd, stream in enumerate(stdio):
            os.dup2(stream, fd)
        sys.stdin, sys.stdout = open(0, closefd=False), open(1, "w", closefd=False)
        sys.stderr = open(2, "w", closefd=False, buffering=1, errors="backslashreplace")
        os.environ.clear()
        os.environ.update(env)
        if cwd is not None:
            os.chdir(cwd)
        time.tzset()
        sys.argv = args
        main = types.ModuleType("__main__")
        main.__file__ = args[0]
        sys.modules["__main__"] = main
        exec(script, main.__dict__)
        code = 0
    except SystemExit as asked:
        if isinstance(asked.code, str):
            print(asked.code, file=sys.stderr)
        code = asked.code if isinstance(asked.code, int) else int(asked.code is not None)
    except BaseException:
        traceback.print_exc()
    finally:
        for thread in threading.enumerate():
            # The threads the script started; those the fork left behind in the parent are gone from here.
            if thread is not threading.current_thread() and not thread.daemon:
                thread.join()
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.flush()
            except OSError:
                code = 120  # as the interpreter exits where its last flush fails
        os._exit(code & 0xFF)
