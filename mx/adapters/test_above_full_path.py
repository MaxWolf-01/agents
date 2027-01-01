"""Which session a command of a real `job` finds, this process standing for the session's Claude Code. The oracle is its pid.
Run: make test-full-path TESTS=mx/adapters/test_above_full_path.py"""

import os
import shlex
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

ADAPTERS = Path(__file__).parent
JOB = ADAPTERS.parent / "bin/job"

pytestmark = pytest.mark.full_path


@pytest.fixture
def who(tmp_path: Path) -> str:
    """A command that prints the base harness it finds itself under, and its pid."""
    script = tmp_path / "who"
    script.write_text(f"""#!{sys.executable}
import sys
sys.path.insert(0, {str(ADAPTERS)!r})
import base_harness
adapter, pid = base_harness.harness_process()
print(adapter and adapter.name, pid)
""")
    script.chmod(0o755)
    return str(script)


@pytest.fixture
def job(tmp_path: Path) -> Iterator[Callable[..., str]]:
    env = {k: v for k, v in os.environ.items() if k != "MX_ABOVE"} | {
        "JOB_STATE_DIR": str(tmp_path / "jobs"), "JOB_TMUX_SOCKET": str(tmp_path / "tmux"), "CLAUDE_PID": str(os.getpid()),
        "CLAUDE_CODE_SESSION_ID": "here", "XDG_STATE_HOME": str(tmp_path / "state"), "UNFINISHED_DIR": str(tmp_path / "unfinished")}

    def ran(*args: str) -> str:
        done = subprocess.run([JOB, *args], env=env, capture_output=True, text=True, timeout=120)
        assert done.returncode == 0, done
        return done.stdout
    yield ran
    subprocess.run(["tmux", "-S", str(tmp_path / "tmux"), "kill-server"], capture_output=True)


HERE = f"claude {os.getpid()}"


@pytest.mark.starts_process
def test_a_call_finds_its_session(job: Callable[..., str], who: str) -> None:
    assert job("call", "one", "--", who).splitlines() == [HERE]


@pytest.mark.starts_process
def test_a_run_begun_in_a_call_finds_it_once_both_the_call_and_its_job_are_gone(job: Callable[..., str], who: str, tmp_path: Path) -> None:
    later = f"until [ -e {tmp_path}/go ]; do sleep 0.05; done; {who}"
    job("call", "a-call", "--", "sh", "-c", f"{JOB} run later -- sh -c {shlex.quote(later)}")
    assert not (tmp_path / "jobs/a-call").exists()
    (tmp_path / "go").touch()
    assert HERE in job("wait", "later", "--deadline", "110").splitlines()
    # Its runner still sends the session the message of its end.
    runner = dict(line.split("=", 1) for line in (tmp_path / "jobs/later/meta").read_text().splitlines())["pid"]
    subprocess.run(["tail", f"--pid={runner}", "-f", "/dev/null"], timeout=120, check=True)


@pytest.mark.starts_process
def test_what_left_its_job_finds_none(job: Callable[..., str], who: str, tmp_path: Path) -> None:
    """As what runs in a tmux server that a command started: its sessions are their own."""
    said = tmp_path / "said"
    alone = f"while [ $(ps -o ppid= -p $$) != 1 ] && ! ps -o comm= -p $(ps -o ppid= -p $$) | grep -q systemd; do sleep 0.05; done; {who} > {said}.new; mv {said}.new {said}"
    job("call", "starts-one", "--", "sh", "-c", f"setsid -f sh -c {shlex.quote(alone)}")
    subprocess.run(["sh", "-c", f"until [ -e {said} ]; do sleep 0.05; done"], timeout=120, check=True)
    assert said.read_text() == "None 0\n"
