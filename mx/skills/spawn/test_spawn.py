"""Checks for `spawn` at its own seam: the script, run with a stand-in `job` that runs the job's command at once, as a
job that already ended, and a stand-in `claude` that notes how it was started and writes the report its message
names. The oracle is the spawner-starts-every-subagent ticket: the report's path printed at start, the subagent run as
job NAME with MX_SPAWNED and MX_ORIGIN_SESSION, --fork from the caller's session, --continue from NAME's."""

import json
import os
import subprocess
from pathlib import Path

import pytest

SPAWN = Path(__file__).resolve().parent / "spawn"
MX = SPAWN.parents[2]
CALLER = "11111111-2222-3333-4444-555555555555"

# A stand-in `job`: `run NAME --cwd DIR -- CMD` notes NAME and DIR, then runs CMD in DIR, its output to the job's log.
JOB = """#!/usr/bin/env bash
[ "$1" = run ] || exit 9
name=$2; cwd=$4; shift 5
[ -e "$STUB/refuse" ] && { echo "job: job '$name' is running" >&2; exit 1; }
mkdir -p "$STUB/jobs/$name"
printf '%s\\n' "$cwd" > "$STUB/jobs/$name/cwd"
(cd "$cwd" && "$@") > "$STUB/jobs/$name/log" 2>&1
echo $? > "$STUB/jobs/$name/exit"
echo "started $name"
"""
# A stand-in `claude`: notes its argv, environment and message, writes the report the message names unless told not
# to, and answers as `claude -p --output-format stream-json` does, which model-runs reads.
CLAUDE = """#!/usr/bin/env bash
n=$(ls "$STUB/claude" 2>/dev/null | wc -l); d="$STUB/claude/$n"; mkdir -p "$d"
printf '%s\\n' "$@" > "$d/argv"; env > "$d/env"; cat > "$d/message"
report=$(sed -n 's/^Your report goes to \\(.*\\)\\.$/\\1/p' "$d/message")
[ -e "$STUB/silent" ] || echo "found it" > "$report"
echo '{"type":"result","subtype":"success","session_id":"s","result":"done"}'
"""


@pytest.fixture
def stub(tmp_path: Path) -> Path:
    (tmp_path / "bin").mkdir()
    for name, text in (("job", JOB), ("claude", CLAUDE)):
        (tmp_path / "bin" / name).write_text(text)
        (tmp_path / "bin" / name).chmod(0o755)
    (tmp_path / "work").mkdir()
    return tmp_path


def spawn(stub: Path, *args: str, **env: str) -> subprocess.CompletedProcess:
    base = {k: v for k, v in os.environ.items() if k not in {"MX_ORIGIN_SESSION", "MX_SPAWNED"}}
    return subprocess.run([str(SPAWN), *args], capture_output=True, text=True, cwd=stub / "work",
                          env=base | {"PATH": f"{stub / 'bin'}:{os.environ['PATH']}", "STUB": str(stub),
                                      "SPAWN_STATE_DIR": str(stub / "state"), "CLAUDE_CODE_SESSION_ID": CALLER,
                                      "CLAUDECODE": "1", "MODEL_RUNS_LOG": str(stub / "runs.jsonl")} | env)


def started(stub: Path, run: int = 0) -> tuple[list[str], dict, str]:
    """The stand-in claude's argv, environment and message on its `run`th start."""
    d = stub / "claude" / str(run)
    env = dict(line.split("=", 1) for line in (d / "env").read_text().splitlines() if "=" in line)
    return (d / "argv").read_text().splitlines(), env, (d / "message").read_text()


def after(argv: list[str], flag: str) -> str:
    return argv[argv.index(flag) + 1]


def test_a_spawn_prints_its_report_path_and_the_subagent_runs_as_job_name_and_writes_there(stub: Path) -> None:
    done = spawn(stub, "survey", "Count the files.", "--model", "opus", "--effort", "low")
    assert done.returncode == 0, done.stderr
    told = dict(line.split(None, 1) for line in done.stdout.splitlines()[1:])
    report = Path(told["report"])
    assert report == stub / "state" / "survey" / "1" / "report.md" and Path(told["run"]) == report.parent
    assert report.read_text() == "found it\n", "the subagent wrote its answer where spawn said"
    assert (stub / "jobs" / "survey" / "cwd").read_text().strip() == str(stub / "work")
    assert (stub / "jobs" / "survey" / "log").read_text().splitlines()[-1] == f"report: {report}"
    assert (stub / "jobs" / "survey" / "exit").read_text().strip() == "0"

    argv, env, message = started(stub)
    assert argv[0] == "-p" and after(argv, "--model") == "opus" and after(argv, "--effort") == "low"
    assert after(argv, "--session-id") in done.stdout.splitlines()[0]
    assert after(argv, "--setting-sources") == "project" and after(argv, "--plugin-dir") == str(MX)
    assert message.startswith("Count the files.") and message.rstrip().endswith(f"Your report goes to {report}.")
    assert env["MX_SPAWNED"] == "1" and env["MX_ORIGIN_SESSION"] == CALLER
    assert "CLAUDECODE" not in env and "CLAUDE_CODE_SESSION_ID" not in env, "the subagent is a session of its own"
    assert json.loads((stub / "runs.jsonl").read_text())["site"] == "spawn", "the run is logged by model-runs"


def test_a_spawned_caller_passes_on_the_session_the_user_talks_to(stub: Path) -> None:
    assert spawn(stub, "inner", "x", "--model", "opus", "--effort", "low", MX_ORIGIN_SESSION="origin-id").returncode == 0
    assert started(stub)[1]["MX_ORIGIN_SESSION"] == "origin-id"


def test_the_subagent_is_told_the_shared_part_of_the_worker_contract_and_has_no_agent_tool(stub: Path) -> None:
    spawn(stub, "p", "x", "--model", "opus", "--effort", "low")
    argv = started(stub)[0]
    prompt = Path(after(argv, "--append-system-prompt-file")).read_text()
    contract = (MX / "skills/dispatch/worker-prompt.md").read_text()
    assert prompt.startswith((SPAWN.parent / "prompt.md").read_text())
    for tag in ("workflow", "style", "tools", "taste"):
        block = contract[contract.index(f"<{tag}>"):contract.index(f"</{tag}>")]
        assert block in prompt, tag
    assert "<contract>" not in prompt and "<git>" not in prompt, "a ticket's and a worktree's rules are the worker's"
    assert "## What the user decides" in prompt
    assert "Agent" in json.loads(after(argv, "--settings"))["permissions"]["deny"]


def test_a_fork_starts_from_the_callers_session_as_one_of_its_own(stub: Path) -> None:
    done = spawn(stub, "--fork", "page", "Build it.", "--model", "opus", "--effort", "medium")
    assert done.returncode == 0, done.stderr
    argv = started(stub)[0]
    assert after(argv, "--resume") == CALLER and "--fork-session" in argv
    assert after(argv, "--session-id") != CALLER
    assert spawn(stub, "--fork", "page2", "x", "--model", "opus", "--effort", "low",
                 CLAUDE_CODE_SESSION_ID="").returncode == 1, "no caller's session, no fork"


def test_continue_resumes_the_names_latest_session_as_its_next_run(stub: Path) -> None:
    first = json.loads(spawn(stub, "survey", "Count.", "--model", "opus", "--effort", "low", "--json").stdout)
    second = spawn(stub, "--continue", "survey", "Now sum.", "--model", "opus", "--effort", "low", "--json")
    assert second.returncode == 0, second.stderr
    told = json.loads(second.stdout)
    argv, _, message = started(stub, 1)
    assert after(argv, "--resume") == first["session"] == told["session"] and "--fork-session" not in argv
    assert told["run"].endswith("/survey/2") and message.startswith("Now sum.")
    assert Path(first["report"]).exists() and Path(told["report"]).exists(), "each run keeps its own report"


def test_continue_with_no_run_of_that_name_starts_nothing(stub: Path) -> None:
    done = spawn(stub, "--continue", "nobody", "x", "--model", "opus", "--effort", "low")
    assert done.returncode == 1 and "no run of nobody" in done.stderr
    assert not (stub / "claude").exists()


def test_a_run_that_wrote_no_report_ends_non_zero_and_says_so(stub: Path) -> None:
    (stub / "silent").touch()
    assert spawn(stub, "quiet", "x", "--model", "opus", "--effort", "low").returncode == 0
    assert (stub / "jobs" / "quiet" / "exit").read_text().strip() == "1"
    assert (stub / "jobs" / "quiet" / "log").read_text().splitlines()[-1].startswith("no report at ")


def test_a_name_whose_job_runs_is_refused_with_jobs_reason_and_leaves_no_run(stub: Path) -> None:
    (stub / "refuse").touch()
    done = spawn(stub, "busy", "x", "--model", "opus", "--effort", "low")
    assert done.returncode == 1 and "job 'busy' is running" in done.stderr
    assert not any((stub / "state" / "busy").iterdir())


def test_pi_is_refused_until_it_has_its_adapter(stub: Path) -> None:
    done = spawn(stub, "p", "x", "--model", "opus", "--effort", "low", "--base", "pi")
    assert done.returncode == 1 and "pi-moves-long-calls-to-job" in done.stderr


def test_an_isolated_host_runs_its_subagents_with_permissions_bypassed(stub: Path) -> None:
    home = stub / "home"
    home.mkdir()
    (home / "HOST.md").write_text("---\nhost: pc\nisolated: true\n---\n\nisolated: false\n")
    uv_cache = subprocess.run(["uv", "cache", "dir"], capture_output=True, text=True).stdout.strip()
    spawn(stub, "a", "x", "--model", "opus", "--effort", "low", HOME=str(home), UV_CACHE_DIR=uv_cache)
    assert after(started(stub)[0], "--permission-mode") == "bypassPermissions"
    (home / "HOST.md").write_text("---\nhost: laptop\n---\n\nisolated: true\n")
    spawn(stub, "b", "x", "--model", "opus", "--effort", "low", HOME=str(home), UV_CACHE_DIR=uv_cache)
    assert after(started(stub, 1)[0], "--permission-mode") == "auto"
    spawn(stub, "c", "x", "--model", "opus", "--effort", "low", "--permission-mode", "plan")
    assert after(started(stub, 2)[0], "--permission-mode") == "plan"

