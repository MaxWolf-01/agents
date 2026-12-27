"""What every pytest run here loads from the root conftest: the leak check, by which a test that ends with a process it
started still running fails, naming the process, and the process is killed, while one that leaves nothing passes; and
that a test is told nothing of the session or the worker its run was started from."""

import os
import random
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CONFTEST = (ROOT / "conftest.py").read_text()
CALLER = dict.fromkeys(("CLAUDE_CODE_SESSION_ID", "CLAUDE_PID", "ANTIGRAVITY_CONVERSATION_ID", "MX_PI_PID", "MX_ORIGIN_SESSION", "MX_SPAWNED",
                        "MX_ABOVE", "SPAWN_NEEDS", "DISPATCH_BECAUSE", "DISPATCH_WORKLOG"), "the caller's")

STAND_INS = """
import multiprocessing, os, subprocess, time
import pytest

TAG = os.environ["TAG"]


@pytest.mark.starts_process
def test_leaves_a_process_in_a_session_of_its_own():
    subprocess.Popen(["setsid", "sleep", f"600.{TAG}1"])


@pytest.mark.starts_process
def test_leaves_a_daemon_that_double_forked():
    subprocess.run(["bash", "-c", f"( setsid sleep 600.{TAG}2 & ) &"])


def test_leaves_a_process_multiprocessing_spawned():
    '''It starts none that an audit hook hears of.'''
    child = multiprocessing.get_context("spawn").Process(target=time.sleep, args=(600,))
    child.start()
    print("spawned", child.pid)


@pytest.fixture
def follow():
    '''2026-12-17's shape: the cleanup raises before the kill meant to back it up.'''
    proc = subprocess.Popen(["bash", "-c", f"trap '' TERM; echo ready; exec sleep 600.{TAG}3"], stdout=subprocess.PIPE)
    proc.stdout.readline()
    yield proc
    proc.terminate()
    proc.wait(timeout=0.5)
    proc.kill()


@pytest.mark.starts_process
def test_whose_cleanup_raises_before_its_kill(follow):
    assert follow.poll() is None


@pytest.mark.starts_process
def test_that_ends_what_it_started():
    proc = subprocess.Popen(["sleep", "600"])
    proc.kill()
    proc.wait()


@pytest.mark.starts_process
def test_that_kills_a_process_group_and_moves_on():
    '''The kernel takes a killed process down after the kill returns, the later the more memory it holds.'''
    held = "import sys; held = bytearray(512 * 2**20); print(flush=True); sys.stdin.read()"
    group = subprocess.Popen(["python3", "-c", held], stdin=subprocess.PIPE, stdout=subprocess.PIPE, process_group=0)
    group.stdout.readline()
    os.killpg(group.pid, 9)


@pytest.fixture(scope="module")
def server():
    proc = subprocess.Popen(["sleep", f"600.{TAG}4"])
    yield proc
    proc.kill()
    proc.wait()


@pytest.mark.starts_process
@pytest.mark.parametrize("n", [1, 2])
def test_using_a_process_a_module_fixture_holds(server, n):
    assert server.poll() is None


def test_is_told_nothing_of_its_caller():
    assert "the caller's" not in os.environ.values()

"""


@pytest.fixture(scope="module")
def ran(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[str, str]]:
    """The stand-ins' run, its output and the tag their processes carry. Whatever of them a broken leak check
    left is killed once the checks are done, since the leak check over these checks counts it as this fixture's."""
    tag, d = str(random.randrange(10**9)), tmp_path_factory.mktemp("leaks")
    (d / "conftest.py").write_text(CONFTEST)
    (d / "test_stand_ins.py").write_text(STAND_INS)
    done = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-rA", "--rootdir", d, d],
                          cwd=d, env={**os.environ, **CALLER, "TAG": tag, "PYTHONPATH": f"{ROOT / 'tools'}{os.pathsep}{ROOT / 'mx/adapters'}"}, capture_output=True, text=True, timeout=120)
    yield done.stdout, tag
    subprocess.run(["pkill", "-KILL", "-f", rf"^sleep 600\.{tag}"])


def outcome(report: str, test: str) -> str:
    """PASSED, FAILED or ERROR, as the summary -rA prints reports it, the last of them for the test."""
    return [line.split()[0] for line in report.splitlines() if f"::{test} " in line + " " and line.split()[0].isupper()][-1]


@pytest.mark.starts_process
@pytest.mark.parametrize(("test", "sleep"), [("test_leaves_a_process_in_a_session_of_its_own", 1),
                                             ("test_leaves_a_daemon_that_double_forked", 2),
                                             ("test_whose_cleanup_raises_before_its_kill", 3)])
def test_a_test_that_leaves_a_process_running_fails_naming_it_and_it_is_killed(ran, test: str, sleep: int) -> None:
    report, tag = ran
    assert outcome(report, test) == "ERROR", report
    assert f"sleep 600.{tag}{sleep}" in report[report.index(f"of {test}"):], report
    assert subprocess.run(["pgrep", "-f", f"^sleep 600\\.{tag}{sleep}$"]).returncode == 1


@pytest.mark.starts_process
@pytest.mark.full_path
def test_one_no_audit_hook_hears_of_is_killed_too(ran) -> None:
    report, _ = ran
    assert outcome(report, "test_leaves_a_process_multiprocessing_spawned") == "ERROR", report
    pid = re.search(r"^spawned (\d+)", report, re.M)[1]
    assert re.search(rf"left running, now killed:(\n.*)*^  {pid}  ", report, re.M), report
    assert not Path(f"/proc/{pid}").exists()


@pytest.mark.starts_process
@pytest.mark.parametrize("test", ["test_that_ends_what_it_started", "test_that_kills_a_process_group_and_moves_on",
                                  "test_using_a_process_a_module_fixture_holds[1]",
                                  "test_using_a_process_a_module_fixture_holds[2]"])
def test_a_test_that_leaves_nothing_running_passes(ran, test: str) -> None:
    report, _ = ran
    assert outcome(report, test) == "PASSED", report


@pytest.mark.starts_process
def test_a_test_is_told_nothing_of_who_runs_the_suite(ran) -> None:
    """A job it starts would else take the agent running the suite for its own, and wait to tell it of its end."""
    report, _ = ran
    assert outcome(report, "test_is_told_nothing_of_its_caller") == "PASSED", report
