"""long_calls.py, run as Claude Code runs it before a Bash call: the hook JSON on stdin, the rewrite on stdout. The
fast tests put a stand-in `job` on PATH. The full-path checks at the end drive the real one (tmux) and a real `claude
-p` running this checkout's mx plugin: they need a `job` on PATH that has `call`, and the claude one a logged-in
claude and a few minutes."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from plugin_session import claude_p, unspawned

HOOKS = Path(__file__).resolve().parent
HOOK = HOOKS / "long_calls.py"
SHELLS = [s for s in ("bash", "zsh") if shutil.which(s)]
NAME = "make-mGnoVr"  # what the hook names `make test`, called as toolu_01Rhm2YHm8jdrVEHJPmGnoVr

# Answers as the real `job` does, from what it is asked. `call` takes the 30 s window and runs the command in place,
# its stderr merged into its output as the real job's log merges it; the command as written is its --as.
FAKE_JOB = r"""#!/usr/bin/env bash
case $1 in
    --help) echo "Usage: job run  <name> -- <command>"; echo "       job call <name> [--within SECS] [--as TEXT] -- <command>" ;;
    call) [ "$3 $4 $5 $7" = "--within 30 --as --" ] && [ "$6" = "${*: -1}" ] || { echo "fake job: unexpected call: $*" >&2; exit 99; }
          shift 7; "$@" 2>&1 ;;
esac
"""


@pytest.fixture
def path(tmp_path: Path) -> str:
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "job").write_text(FAKE_JOB)
    (tmp_path / "bin" / "job").chmod(0o755)
    return f"{tmp_path / 'bin'}:{os.environ['PATH']}"


def hook(mode: str, call: dict, path: str, **env: str) -> subprocess.CompletedProcess:
    environ = {k: v for k, v in os.environ.items() if k != "MX_SPAWNED"} | {"PATH": path} | env
    return subprocess.run([HOOK, mode], input=json.dumps({"tool_name": "Bash", "tool_use_id": "toolu_01Rhm2YHm8jdrVEHJPmGnoVr"}
                                                 | call), capture_output=True, text=True, env=environ, timeout=60)


def rewritten(tool_input: dict, path: str, call: dict | None = None, **env: str) -> dict | None:
    out = hook("rewrite", {"tool_input": tool_input} | (call or {}), path, **env).stdout
    return json.loads(out)["hookSpecificOutput"]["updatedInput"] if out.strip() else None


@pytest.mark.parametrize("shell", SHELLS)
def test_a_rewritten_call_that_ends_reads_as_the_command_run_in_place(shell: str, path: str, tmp_path: Path) -> None:
    """Output, exit code, the shell that reads it, and the directory a `cd` leaves for the next call, as the tool's
    own shell would have; nothing left behind in the temp directory."""
    (tmp_path / "it's here").mkdir()
    (tmp_path / "tmp").mkdir()
    agent_wrote = f"cd {tmp_path}/\"it's here\" && echo 'a \"quoted\" $word' ${{ZSH_NAME:-bash}}; echo err >&2; exit 3"
    command = rewritten({"command": agent_wrote}, path)["command"]
    ran = subprocess.run([shell, "-c", f"{command}; echo \"exit=$? cwd=$PWD\""], capture_output=True, text=True,
                         env=os.environ | {"PATH": path, "TMPDIR": str(tmp_path / "tmp")}, cwd=tmp_path, timeout=60)
    assert ran.stdout.splitlines() == [f'a "quoted" $word {shell}', "err", f"exit=3 cwd={tmp_path}/it's here"]
    assert list((tmp_path / "tmp").iterdir()) == []


def test_the_job_is_named_after_the_command_and_the_call(path: str) -> None:
    assert rewritten({"command": "cd /x && FOO=1 /usr/bin/make test"}, path)["command"].split()[2] == NAME
    assert rewritten({"command": "echo 'unclosed"}, path)["command"].split()[2] == "echo-mGnoVr", \
        "a command the shell will refuse is still run, for the shell to say so"


def test_the_rest_of_the_call_is_kept_and_a_timeout_inside_the_window_is_raised_past_it(path: str) -> None:
    assert rewritten({"command": "make", "description": "Build"}, path)["description"] == "Build"
    assert "timeout" not in rewritten({"command": "make"}, path)
    assert rewritten({"command": "make", "timeout": 10_000}, path)["timeout"] == 60_000
    assert rewritten({"command": "make", "timeout": 600_000}, path)["timeout"] == 600_000


@pytest.mark.parametrize("call, env", [
    ({}, {"MX_SPAWNED": "1"}),
    ({"agent_id": "a6095b8c661ea9d1f", "agent_type": "general-purpose"}, {}),
])
def test_a_spawned_session_and_a_subagent_are_left_as_written(call: dict, env: dict, path: str) -> None:
    assert rewritten({"command": "make test"}, path, call, **env) is None


def test_without_a_job_that_has_call_and_messages_its_agent_a_call_is_left_as_written(tmp_path: Path) -> None:
    (tmp_path / "uv-only").mkdir()
    (tmp_path / "uv-only" / "uv").symlink_to(shutil.which("uv"))
    assert rewritten({"command": "make test"}, str(tmp_path / "uv-only")) is None
    shutil.copytree(tmp_path / "uv-only", tmp_path / "old-job", symlinks=True)
    (tmp_path / "old-job" / "job").write_text('#!/bin/sh\necho "Usage: job run  <name> -- <command>"\n')
    (tmp_path / "old-job" / "job").chmod(0o755)
    assert rewritten({"command": "make test"}, str(tmp_path / "old-job")) is None
    (tmp_path / "old-job" / "job").write_text('#!/bin/sh\necho "       job call <name> [--within SECS] -- <command>"\n')
    assert rewritten({"command": "make test"}, str(tmp_path / "old-job")) is None


def test_a_mode_it_does_not_have_is_refused(path: str) -> None:
    refused = subprocess.run([HOOK, "rewite"], input="{}", capture_output=True, text=True, timeout=60)
    assert refused.returncode == 1 and "usage" in refused.stderr


# --- with the real job, and a real claude

def full_path(test):
    needs_job = pytest.mark.skipif(not shutil.which("job") or "[--as TEXT]" not in subprocess.run(
        ["job", "--help"], capture_output=True, text=True).stdout, reason="needs a `job` on PATH that has `call --as`")
    return pytest.mark.full_path(needs_job(test))


@pytest.fixture
def jobs(tmp_path: Path):
    """A job state directory of the test's own, and every job in it removed afterwards."""
    state = tmp_path / "jobs"
    yield os.environ | {"JOB_STATE_DIR": str(state)}
    for job in state.glob("*"):
        subprocess.run(["job", "rm", job.name], env=os.environ | {"JOB_STATE_DIR": str(state)}, capture_output=True)


@full_path
@pytest.mark.parametrize("shell", SHELLS)
def test_a_call_that_ends_in_its_window_reads_as_the_command_run_in_place(shell: str, jobs: dict,
                                                                         tmp_path: Path) -> None:
    command = rewritten({"command": f"cd {tmp_path} && echo \"$JOB_STATE_DIR\"; exit 4"}, os.environ["PATH"])["command"]
    ran = subprocess.run([shell, "-c", f"{command}; echo \"exit=$? cwd=$PWD\""], capture_output=True, text=True,
                         env=jobs, cwd="/")
    assert ran.stdout.splitlines() == [jobs["JOB_STATE_DIR"], f"exit=4 cwd={tmp_path}"]
    assert list(Path(jobs["JOB_STATE_DIR"]).iterdir()) == [], "a call that ended leaves no job behind"


@full_path
def test_a_process_a_call_leaves_running_outlives_the_call(jobs: dict) -> None:
    """As a `cmd &` outlives a Bash call run in place, though `job call` closes the tmux session it ran in."""
    command = rewritten({"command": "sleep 6137 >/dev/null 2>&1 & echo $!"}, os.environ["PATH"])["command"]
    left = int(subprocess.run(["bash", "-c", command], capture_output=True, text=True, env=jobs, timeout=60).stdout)
    try:
        os.kill(left, 0)
    finally:
        os.kill(left, 15)


@full_path
def test_a_40s_command_comes_back_as_a_job_and_a_12s_one_returns_in_place(jobs: dict, tmp_path: Path) -> None:
    _, results = claude_p(
        "Run exactly these two Bash commands, each as its own call, and no other command: "
        "`sleep 40; echo slept-40`, `sleep 12; echo a`. The first comes back as a job while it still runs: go "
        "straight on to the next command, without waiting for it or reading its log. After the second, reply with "
        "one line.", unspawned(jobs), tmp_path)
    assert len(results) == 2, results
    assert "is still running after 30s" in results[0][1] and "slept-40" not in results[0][1], results[0]
    assert results[1][1] == '"a"', "a 12 s call returns its output in place"


@full_path
def test_a_spawned_session_blocks_on_a_150s_command_to_its_end(jobs: dict, tmp_path: Path) -> None:
    """A spawned session's calls stay as written, and with background tasks off the Bash tool kills a call at its
    timeout, 120 s unless the user settings raise it."""
    lines, results = claude_p(
        "Run exactly this Bash command once, without a timeout parameter, and no other command: "
        "`sleep 150; echo slept-150`. Then reply with one line.", unspawned(jobs) | {"MX_SPAWNED": "1"}, tmp_path)
    assert [r for _, r in results] == ['"slept-150"'], results
