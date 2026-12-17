"""A test run the Makefile starts is contained: every process it started is gone once it has ended, however
it ended and whatever session the process moved to, and no file it writes grows past FILE_LIMIT."""

import os
import random
import select
import signal
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# Starts one process in a session of its own and one daemon that double-forked, each a `sleep` whose
# duration carries TAG, and holds the run there until it is killed.
ESCAPING = """
import os, subprocess, time
import pytest

@pytest.mark.full_path
def test_starts_what_escapes_the_run():
    tag = os.environ["TAG"]
    subprocess.Popen(["setsid", "sleep", f"600.{tag}1"])
    subprocess.run(["bash", "-c", f"( setsid sleep 600.{tag}2 & ) &"])
    time.sleep(600)
"""

WRITING = """
import subprocess
import pytest

@pytest.mark.full_path
def test_writes_past_the_limit():
    subprocess.run(["head", "-c", "4M", "/dev/zero"], stdout=open("{out}", "wb"))
"""


def tagged(tag: str) -> list[int]:
    found = subprocess.run(["pgrep", "-f", rf"^sleep 600\.{tag}[12]$"], capture_output=True, text=True).stdout.split()
    return [int(pid) for pid in found]


def started(tag: str, within: float) -> list[int]:
    """Both of the stand-in's processes, once each has exec'd its `sleep`, which no event announces."""
    deadline = time.monotonic() + within
    while len(found := tagged(tag)) < 2 and time.monotonic() < deadline:
        time.sleep(0.1)
    return found


def pytest_under(root: int) -> int:
    """The process running pytest itself, among root's descendants; uv's own command line names pytest too."""
    for child in map(int, subprocess.run(["pgrep", "-P", str(root)], capture_output=True, text=True).stdout.split()):
        argv = Path(f"/proc/{child}/cmdline").read_bytes().split(b"\0")
        if "python" in os.path.basename(argv[0].decode()) and os.path.basename(argv[1].decode()) == "pytest":
            return child
        if found := pytest_under(child):
            return found
    return 0


def gone(pids: list[int], within: float) -> list[int]:
    """The pids still running once each has exited or `within` seconds have passed, by its pidfd."""
    fds = {}
    for pid in pids:
        try:
            fds[os.pidfd_open(pid)] = pid
        except ProcessLookupError:
            pass
    try:
        waiting = list(fds)
        while waiting:
            readable, _, _ = select.select(waiting, [], [], within)
            if not readable:
                break
            waiting = [fd for fd in waiting if fd not in readable]
        return [fds[fd] for fd in waiting]
    finally:
        for fd in fds:
            os.close(fd)


@pytest.mark.parametrize("killed", ["pytest", "make"])
def test_what_a_run_started_ends_with_it_when_the_run_is_killed(tmp_path: Path, killed: str) -> None:
    """Killed with SIGKILL, so no cleanup of its own runs: the pytest process alone, or make's whole process group."""
    (tmp_path / "test_escaping.py").write_text(ESCAPING)
    tag = str(random.randrange(10**9))
    run = subprocess.Popen(["make", "-s", "test-full-path", f"TESTS={tmp_path / 'test_escaping.py'}", "JOBS=0"],
                           cwd=ROOT, env={**os.environ, "TAG": tag}, start_new_session=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        escaped = started(tag, within=120)
        assert len(escaped) == 2, "the stand-in test never started both its processes"

        if killed == "make":
            os.killpg(run.pid, signal.SIGKILL)
        else:
            os.kill(pytest_under(run.pid), signal.SIGKILL)

        assert gone(escaped, within=30) == []
    finally:
        for pid in tagged(tag):
            os.kill(pid, signal.SIGKILL)
        if run.poll() is None:
            os.killpg(run.pid, signal.SIGKILL)
        run.wait()


def test_a_file_a_run_writes_stops_at_the_limit(tmp_path: Path) -> None:
    out = tmp_path / "out"
    (tmp_path / "test_writing.py").write_text(WRITING.format(out=out))
    limit = 1024 * 1024

    subprocess.run(["make", "-s", "test-full-path", f"TESTS={tmp_path / 'test_writing.py'}", "JOBS=0",
                    f"FILE_LIMIT={limit}"], cwd=ROOT, capture_output=True, timeout=300)

    assert out.stat().st_size == limit
