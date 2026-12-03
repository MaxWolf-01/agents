"""long_calls.py, run as Claude Code runs it around a Bash call: the hook JSON on stdin, the rewrite on stdout, the
wake as an exit code and stderr. The fast tests put a stand-in `job` on PATH. The full-path checks at the end drive
the real one (tmux) and a real `claude -p` running this checkout's mx plugin: they need a `job` on PATH that has
`call`, and the claude one a logged-in claude and a minute and a half."""

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent
MX = HOOKS.parent
HOOK = HOOKS / "long_calls.py"
SHELLS = [s for s in ("bash", "zsh") if shutil.which(s)]
NAME = "make-mGnoVr"  # what the hook names `make test`, called as toolu_01Rhm2YHm8jdrVEHJPmGnoVr

# Answers as the real `job` does, from what it is asked. `call` takes the 30 s window and runs the command in place,
# its stderr merged into its output as the real job's log merges it. `wait` on a job the test left in $FAKE_JOBS
# reports it done with exit 3, or, where its file says `never`, outlasts the --deadline it was given; on a name with
# no job it exits 64, as the real one does for a call that ended in its window.
FAKE_JOB = r"""#!/usr/bin/env bash
case $1 in
    --help) echo "Usage: job run  <name> -- <command>"; echo "       job call <name> [--within SECS] -- <command>" ;;
    call) [ "$3 $4 $5" = "--within 30 --" ] || { echo "fake job: unexpected call: $*" >&2; exit 99; }
          shift 5; "$@" 2>&1 ;;
    wait) [ -e "$FAKE_JOBS/$2" ] || { echo "job: no job '$2'" >&2; exit 64; }
          if [ "$(cat "$FAKE_JOBS/$2")" = never ]; then
              [[ " $* " == *" --deadline "* ]] || { echo "fake job: a wait with no deadline never ends" >&2; exit 99; }
              echo "deadline  not finished"; exit 5
          fi
          echo "done  exit=3 ended=2026-12-02T10:00:00+00:00 secs=41"; echo "-- log tail"; echo "built"; exit 1 ;;
esac
"""


@pytest.fixture
def path(tmp_path: Path) -> str:
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "job").write_text(FAKE_JOB)
    (tmp_path / "bin" / "job").chmod(0o755)
    return f"{tmp_path / 'bin'}:{os.environ['PATH']}"


@pytest.fixture
def jobs_left(tmp_path: Path) -> Path:
    (tmp_path / "jobs").mkdir()
    return tmp_path / "jobs"


def hook(mode: str, call: dict, path: str, **env: str) -> subprocess.CompletedProcess:
    environ = {k: v for k, v in os.environ.items() if k != "MX_SPAWNED"} | {"PATH": path} | env
    args = [HOOK, mode] + (["--deadline", "60"] if mode == "wake" else [])
    return subprocess.run(args, input=json.dumps({"tool_name": "Bash", "tool_use_id": "toolu_01Rhm2YHm8jdrVEHJPmGnoVr"}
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


def test_without_a_job_that_has_call_a_call_is_left_as_written(tmp_path: Path) -> None:
    (tmp_path / "uv-only").mkdir()
    (tmp_path / "uv-only" / "uv").symlink_to(shutil.which("uv"))
    assert rewritten({"command": "make test"}, str(tmp_path / "uv-only")) is None
    shutil.copytree(tmp_path / "uv-only", tmp_path / "old-job", symlinks=True)
    (tmp_path / "old-job" / "job").write_text('#!/bin/sh\necho "Usage: job run  <name> -- <command>"\n')
    (tmp_path / "old-job" / "job").chmod(0o755)
    assert rewritten({"command": "make test"}, str(tmp_path / "old-job")) is None


def came_back(path: str) -> dict:
    return {"tool_input": rewritten({"command": "make test"}, path),
            "tool_response": {"stdout": f"job {NAME} is still running after 30s: ..."}}


def test_a_call_that_came_back_still_running_wakes_the_agent_with_its_job_and_how_it_ended(
        path: str, jobs_left: Path) -> None:
    (jobs_left / NAME).write_text("ends")
    woke = hook("wake", came_back(path), path, FAKE_JOBS=str(jobs_left))
    assert woke.returncode == 2
    assert woke.stderr.splitlines() == [f"Job {NAME} (`make test`) ended.",
                                        "done  exit=3 ended=2026-12-02T10:00:00+00:00 secs=41", "-- log tail", "built"]


def test_a_job_still_running_at_the_wakers_deadline_says_nothing_more_will_come(path: str, jobs_left: Path) -> None:
    (jobs_left / NAME).write_text("never")
    woke = hook("wake", came_back(path), path, FAKE_JOBS=str(jobs_left))
    assert woke.returncode == 2
    assert f"nothing will say when it ends: `job wait {NAME}" in woke.stderr


@pytest.mark.parametrize("call", [
    lambda path: came_back(path),  # its job ended in the window, and `call` forgot it
    lambda path: {"tool_input": {"command": "make test"}, "tool_response": {"stdout": ""}},
    lambda path: {"tool_input": {"command": "echo 'unclosed"}, "tool_response": {"stdout": ""}},
])
def test_any_other_call_ends_the_waker_at_once_and_silently(call, path: str, jobs_left: Path) -> None:
    woke = hook("wake", call(path), path, FAKE_JOBS=str(jobs_left))
    assert (woke.returncode, woke.stderr.strip()) == (0, "")


def test_a_mode_it_does_not_have_is_refused(path: str) -> None:
    refused = subprocess.run([HOOK, "rewite"], input="{}", capture_output=True, text=True, timeout=60)
    assert refused.returncode == 1 and "usage" in refused.stderr


# --- with the real job, and a real claude

def full_path(test):
    needs_job = pytest.mark.skipif(not shutil.which("job") or "job call" not in subprocess.run(
        ["job", "--help"], capture_output=True, text=True).stdout, reason="needs a `job` on PATH that has `call`")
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


def claude_p(prompt: str, env: dict, cwd: Path) -> tuple[list[str], list[tuple[int, str]]]:
    """A `claude -p` session on this checkout's mx plugin and the env of the user settings (claude/settings.json), as
    a session max starts has them: its transcript's lines, and each tool result with the line it is on."""
    session = str(uuid.uuid4())
    settings = {"env": json.loads((MX.parent / "claude" / "settings.json").read_text())["env"]}
    ran = subprocess.run(
        ["claude", "-p", "--setting-sources", "", "--strict-mcp-config", "--plugin-dir", str(MX),
         "--settings", json.dumps(settings), "--permission-mode", "bypassPermissions", "--model", "sonnet",
         "--session-id", session, prompt],
        capture_output=True, text=True, env=env, cwd=cwd, timeout=600, stdin=subprocess.DEVNULL)
    assert ran.returncode == 0, ran.stderr
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
    lines = next(config.glob(f"projects/*/{session}.jsonl")).read_text().splitlines()
    results = [(at, json.dumps(block.get("content"))) for at, line in enumerate(lines)
               for block in (json.loads(line).get("message") or {}).get("content") or []
               if isinstance(block, dict) and block.get("type") == "tool_result"]
    return lines, results


def unspawned(env: dict) -> dict:
    return {k: v for k, v in env.items() if k not in {"CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "MX_SPAWNED"}}


@full_path
def test_a_40s_command_comes_back_as_a_job_and_its_end_reaches_the_agent_mid_turn(jobs: dict, tmp_path: Path) -> None:
    lines, results = claude_p(
        "Run exactly these four Bash commands, each as its own call, and no other command: "
        "`sleep 40; echo slept-40`, `sleep 12; echo a`, `sleep 12; echo b`, `sleep 12; echo c`. The first comes "
        "back as a job while it still runs: go straight on to the next command, without waiting for it or "
        "reading its log. After the fourth, reply with one line.", unspawned(jobs), tmp_path)
    assert len(results) == 4, results
    assert "is still running after 30s" in results[0][1] and "slept-40" not in results[0][1], results[0]
    assert [r for _, r in results[1:]] == ['"a"', '"b"', '"c"'], "a 12 s call returns its output in place"
    notice = next(at for at, line in enumerate(lines) if "(`sleep 40; echo slept-40`) ended." in line)
    assert "slept-40" in lines[notice].split("ended.", 1)[1], "the notice carries the job's log tail"
    assert notice < results[-1][0], "the notice arrived while the agent was still at work"


@full_path
def test_a_spawned_session_blocks_on_a_150s_command_to_its_end(jobs: dict, tmp_path: Path) -> None:
    """A spawned session's calls stay as written, and with background tasks off the Bash tool kills a call at its
    timeout, 120 s unless the user settings raise it."""
    lines, results = claude_p(
        "Run exactly this Bash command once, without a timeout parameter, and no other command: "
        "`sleep 150; echo slept-150`. Then reply with one line.", unspawned(jobs) | {"MX_SPAWNED": "1"}, tmp_path)
    assert [r for _, r in results] == ['"slept-150"'], results
