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

# `call` runs the command in place and says it ended; `wait` prints what the real one prints of an ended job.
FAKE_JOB = r"""#!/usr/bin/env bash
case $1 in
    call) while [ "$1" != -- ]; do shift; done; shift; "$@" ;;
    wait) [ -z "${FAKE_DEADLINE:-}" ] || { echo "deadline  not finished 60s into this wait"; exit 5; }
          echo "done  exit=3 ended=2026-12-02T10:00:00+00:00 secs=41"; echo "-- log tail"; echo "built"; exit 1 ;;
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
    args = [HOOK, mode] + (["--deadline", "60"] if mode == "wake" else [])
    return subprocess.run(args, input=json.dumps({"tool_name": "Bash", "tool_use_id": "toolu_01Rhm2YHm8jdrVEHJPmGnoVr"}
                                                 | call), capture_output=True, text=True, env=environ)


def rewritten(tool_input: dict, path: str, call: dict | None = None, **env: str) -> dict | None:
    out = hook("rewrite", {"tool_input": tool_input} | (call or {}), path, **env).stdout
    return json.loads(out)["hookSpecificOutput"]["updatedInput"] if out.strip() else None


@pytest.mark.parametrize("shell", SHELLS)
def test_a_rewritten_call_that_ends_reads_as_the_command_run_in_place(shell: str, path: str, tmp_path: Path) -> None:
    """Output, exit code, and the directory a `cd` leaves for the next call, as the tool's own shell would have."""
    (tmp_path / "it's here").mkdir()
    agent_wrote = f"cd {tmp_path}/\"it's here\" && echo 'a \"quoted\" $word'; echo err >&2; exit 3"
    command = rewritten({"command": agent_wrote}, path)["command"]
    ran = subprocess.run([shell, "-c", f"{command}; echo \"exit=$? cwd=$PWD\""], capture_output=True, text=True,
                         env=os.environ | {"PATH": path}, cwd=tmp_path)
    assert ran.stdout.splitlines() == ['a "quoted" $word', f"exit=3 cwd={tmp_path}/it's here"]
    assert ran.stderr == "err\n"


def test_the_job_is_named_after_the_command_and_the_call(path: str) -> None:
    assert ". " in (command := rewritten({"command": "cd /x && FOO=1 /usr/bin/make test"}, path)["command"])
    assert command.split()[2] == "make-mGnoVr"
    assert rewritten({"command": "echo 'unclosed"}, path)["command"].split()[2] == "echo-mGnoVr", \
        "a command the shell will refuse is still run, for the shell to say so"


def test_the_rest_of_the_call_is_kept_and_a_timeout_inside_the_window_is_raised_past_it(path: str) -> None:
    assert rewritten({"command": "make", "description": "Build"}, path)["description"] == "Build"
    assert "timeout" not in rewritten({"command": "make"}, path)
    assert rewritten({"command": "make", "timeout": 10_000}, path)["timeout"] == 60_000
    assert rewritten({"command": "make", "timeout": 600_000}, path)["timeout"] == 600_000


@pytest.mark.parametrize("tool_input, call, env", [
    ({"command": "make test"}, {}, {"MX_SPAWNED": "1"}),
    ({"command": "make test"}, {"agent_id": "a6095b8c661ea9d1f", "agent_type": "general-purpose"}, {}),
    ({"command": "make test", "run_in_background": True}, {}, {}),
])
def test_a_spawned_session_a_subagent_and_a_background_call_are_left_as_written(tool_input: dict, call: dict,
                                                                                env: dict, path: str) -> None:
    assert rewritten(tool_input, path, call, **env) is None


def test_without_job_on_path_a_call_is_left_as_written() -> None:
    assert rewritten({"command": "make test"}, os.path.dirname(shutil.which("uv"))) is None


def came_back(path: str, stdout: str) -> dict:
    return {"tool_input": rewritten({"command": "make test"}, path), "tool_response": {"stdout": stdout}}


def test_a_call_that_came_back_still_running_wakes_the_agent_with_its_job_and_how_it_ended(path: str) -> None:
    name = "make-mGnoVr"
    woke = hook("wake", came_back(path, f"building\njob {name} is still running after 30s: `job log {name}` ..."),
                path)
    assert woke.returncode == 2
    assert woke.stderr.splitlines()[:2] == [f"Job {name} (`make test`) ended.", "done  exit=3 ended=2026-12-02T10:00:00+00:00 secs=41"]
    assert "built" in woke.stderr


def test_a_job_still_running_at_the_wakers_deadline_says_nothing_more_will_come(path: str) -> None:
    woke = hook("wake", came_back(path, "job make-mGnoVr is still running after 30s: ..."), path, FAKE_DEADLINE="1")
    assert woke.returncode == 2
    assert "nothing will say when it ends: `job wait make-mGnoVr" in woke.stderr


@pytest.mark.parametrize("call", [
    lambda path: came_back(path, "built\n"),
    lambda path: came_back(path, "job make-other is still running after 30s: ..."),
    lambda path: {"tool_input": {"command": "make test"}, "tool_response": {"stdout": "job make-mGnoVr is still running after 30s"}},
    lambda path: {"tool_input": {"command": "echo 'unclosed"}, "tool_response": {"stdout": ""}},
])
def test_any_other_call_ends_the_waker_at_once_and_silently(call, path: str) -> None:
    woke = hook("wake", call(path), path)
    assert (woke.returncode, woke.stderr.strip()) == (0, "")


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
def test_a_40s_command_comes_back_as_a_job_and_its_end_reaches_the_agent_mid_turn(jobs: dict, tmp_path: Path) -> None:
    session = str(uuid.uuid4())
    env = {k: v for k, v in jobs.items() if k not in {"CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "MX_SPAWNED"}}
    prompt = ("Run exactly these four Bash commands, each as its own call, and no other command: "
              "`sleep 40; echo slept-40`, `sleep 12; echo a`, `sleep 12; echo b`, `sleep 12; echo c`. The first comes "
              "back as a job while it still runs: go straight on to the next command, without waiting for it or "
              "reading its log. After the fourth, reply with one line.")
    ran = subprocess.run(
        ["claude", "-p", "--setting-sources", "", "--strict-mcp-config", "--plugin-dir", str(MX),
         "--settings", json.dumps({"env": {"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"}}),
         "--permission-mode", "bypassPermissions", "--model", "sonnet", "--session-id", session, prompt],
        capture_output=True, text=True, env=env, cwd=tmp_path, timeout=400, stdin=subprocess.DEVNULL)
    assert ran.returncode == 0, ran.stderr
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
    lines = next(config.glob(f"projects/*/{session}.jsonl")).read_text().splitlines()
    results = [(at, json.dumps(block.get("content"))) for at, line in enumerate(lines)
               for block in (json.loads(line).get("message") or {}).get("content") or []
               if isinstance(block, dict) and block.get("type") == "tool_result"]
    assert len(results) == 4, results
    assert "is still running after 30s" in results[0][1] and "slept-40" not in results[0][1], results[0]
    assert [r for _, r in results[1:]] == ['"a"', '"b"', '"c"'], "a 12 s call returns its output in place"
    notice = next(at for at, line in enumerate(lines) if "(`sleep 40; echo slept-40`) ended." in line)
    assert "slept-40" in lines[notice].split("ended.", 1)[1], "the notice carries the job's log tail"
    assert notice < results[-1][0], "the notice arrived while the agent was still at work"
