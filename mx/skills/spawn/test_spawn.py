"""Checks for `spawn` at its own seam: the script, run with a stand-in `job` that runs the job's command at once, as a
job that already ended, and a stand-in `claude` that notes how it was started and writes the report its message
names; what it decides without a process, by calls into the script. The oracle is the spawner-starts-every-subagent ticket: the report's path printed at start, the subagent run as
job NAME with MX_SPAWNED and MX_ORIGIN_SESSION, --fork from the caller's session, --continue from NAME's."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

import forked

SPAWN = Path(__file__).resolve().parent / "spawn"
MX = SPAWN.parents[2]
loader = SourceFileLoader("spawn_script", str(SPAWN))
script = importlib.util.module_from_spec(importlib.util.spec_from_loader("spawn_script", loader))
sys.modules["spawn_script"] = script  # where dataclasses looks up what its fields are
loader.exec_module(script)
CALLER = "11111111-2222-3333-4444-555555555555"
# What Claude Code sets in a shell of the caller's session, as a shell of this host's Claude Code had it.
CALLERS_SHELL = {"CLAUDECODE": "1", "CLAUDE_PID": "4242", "CLAUDE_EFFORT": "high", "CLAUDE_CODE_SESSION_ID": CALLER,
                 "CLAUDE_CODE_ENTRYPOINT": "cli", "CLAUDE_CODE_CHILD_SESSION": "1",
                 "CLAUDE_CODE_MESSAGING_SOCKET": "/run/user/1/cc-socks/4242.sock", "CLAUDE_CODE_MESSAGING_TOKEN": "t"}
AGYS_SHELL = {"ANTIGRAVITY_CONVERSATION_ID": "c-1", "ANTIGRAVITY_SOURCE_METADATA": "{}"}

# A stand-in `job`: `run NAME --cwd DIR --as TEXT -- CMD` notes NAME, DIR and TEXT, then runs CMD in DIR, its output
# to the job's log.
JOB = """#!/usr/bin/env bash
[ "$1 $3 $5 $7" = "run --cwd --as --" ] || exit 9
name=$2; cwd=$4; as=$6; shift 7
[ -e "$STUB/refuse" ] && { echo "job: job '$name' is running" >&2; exit 1; }
mkdir -p "$STUB/jobs/$name"
printf '%s\\n' "$cwd" > "$STUB/jobs/$name/cwd"
printf '%s\\n' "$as" > "$STUB/jobs/$name/as"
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
cat "$STUB/ends" 2>/dev/null || echo '{"type":"result","subtype":"success","session_id":"s","result":"done"}'
exit $(cat "$STUB/fails" 2>/dev/null || echo 0)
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
    base = {k: v for k, v in os.environ.items() if k not in {"MX_ORIGIN_SESSION", "MX_SPAWNED", "SPAWN_NEEDS"}}
    return forked.run([SPAWN, *args], cwd=stub / "work",
                      env=base | {"PATH": f"{stub / 'bin'}:{os.environ['PATH']}", "STUB": str(stub),
                                  "SPAWN_STATE_DIR": str(stub / "state"),
                                  "MODEL_RUNS_LOG": str(stub / "runs.jsonl")} | CALLERS_SHELL | env)


def launched(stub: Path, *args: str, **env: str) -> subprocess.CompletedProcess:
    """A spawn that has to start, whose failure says why."""
    done = spawn(stub, *args, **env)
    assert done.returncode == 0, done.stderr
    return done


def started(stub: Path, run: int = 0) -> tuple[list[str], dict, str]:
    """The stand-in claude's argv, environment and message on its `run`th start."""
    d = stub / "claude" / str(run)
    env = dict(line.split("=", 1) for line in (d / "env").read_text().splitlines() if "=" in line)
    return (d / "argv").read_text().splitlines(), env, (d / "message").read_text()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_spawn_that_finds_no_job_says_so_and_leaves_no_run_to_continue(stub: Path) -> None:
    launched(stub, "survey", "Look.", "--model", "opus", "--effort", "low", "--kind", "understand")
    session = (stub / "state/survey/1/session").read_text()
    (stub / "bin/job").rename(stub / "job")
    bare = f"{stub / 'bin'}:" + os.pathsep.join(at for at in os.environ["PATH"].split(os.pathsep) if not Path(at, "job").exists())
    refused = spawn(stub, "--continue", "survey", "Go on.", "--model", "opus", "--effort", "low", "--kind", "understand", "--because", "comments", PATH=bare)
    assert (refused.returncode, refused.stderr) == (1, "spawn: no `job` on PATH, which mx has in its bin/\n")
    assert [run.name for run in (stub / "state/survey").iterdir()] == ["1"]
    (stub / "job").rename(stub / "bin/job")
    launched(stub, "--continue", "survey", "Go on.", "--model", "opus", "--effort", "low", "--kind", "understand", "--because", "comments")
    assert (stub / "state/survey/2/session").read_text() == session


def after(argv: list[str], flag: str) -> str:
    return argv[argv.index(flag) + 1]


@pytest.mark.starts_process
def test_a_spawn_prints_its_report_path_and_the_subagent_runs_as_job_name_and_writes_there(stub: Path) -> None:
    (stub / "elsewhere").mkdir()
    done = spawn(stub, "survey", "Count the files.", "--kind", "make", "--model", "opus", "--effort", "low", "--cwd", "../elsewhere", CLAUDE_PID=str(os.getpid()), **AGYS_SHELL)
    assert done.returncode == 0, done.stderr
    told = dict(line.split(None, 1) for line in done.stdout.splitlines()[1:])
    report = Path(told["report"])
    assert report == stub / "state" / "survey" / "1" / "report.md" and Path(told["run"]) == report.parent
    assert report.read_text() == "found it\n", "the subagent wrote its answer where spawn said"
    assert (stub / "jobs" / "survey" / "cwd").read_text().strip() == str(stub / "elsewhere")
    assert (stub / "jobs" / "survey" / "log").read_text().splitlines()[-1] == f"report: {report}"
    assert (stub / "jobs" / "survey" / "exit").read_text().strip() == "0"
    assert (stub / "jobs" / "survey" / "as").read_text().strip() == f"subagent survey, its report at {report}"

    argv, env, message = started(stub)
    assert argv[0] == "-p" and after(argv, "--model") == "opus" and after(argv, "--effort") == "low"
    assert after(argv, "--session-id") in done.stdout.splitlines()[0]
    assert after(argv, "--setting-sources") == "project" and "--strict-mcp-config" in argv
    settings = json.loads(after(argv, "--settings"))
    assert after(argv, "--plugin-dir") == str(MX) and settings["autoMemoryEnabled"] is False
    assert settings["claudeMdExcludes"] == [str(Path.home() / ".claude/CLAUDE.md")], "the user's own instructions stay out"
    assert message.startswith("Count the files.") and message.rstrip().endswith(f"Your report goes to {report}.")
    origin = json.loads(env["MX_ORIGIN_SESSION"])
    began = Path("/proc/self/stat").read_text().rpartition(")")[2].split()[19]
    assert (env["MX_SPAWNED"], origin["session"], origin["pid"], origin["started"]) == ("1", CALLER, os.getpid(), began)
    assert env["CLAUDE_CODE_RETRY_WATCHDOG"] == "1", "it waits out an outage"
    assert not {**CALLERS_SHELL, **AGYS_SHELL}.keys() & env.keys(), "the subagent is a session of its own"
    line = json.loads((stub / "runs.jsonl").read_text())
    assert (line["site"], line["kind"], line["because"]) == ("spawn", "make", "first"), "the run is logged by model-runs"


def test_a_continued_run_says_why_it_goes_on(capsys: pytest.CaptureFixture) -> None:
    loader = SourceFileLoader("spawn", str(SPAWN))
    script = importlib.util.module_from_spec(importlib.util.spec_from_loader("spawn", loader))
    loader.exec_module(script)
    assert script.main(script.Args("p", "y", model="opus", effort="low", kind="make", continue_=True)) == 1
    assert "say why with --because" in capsys.readouterr().err


@pytest.mark.starts_process
def test_a_spawned_caller_passes_on_the_session_the_user_talks_to(stub: Path) -> None:
    launched(stub, "inner", "x", "--kind", "make", "--model", "opus", "--effort", "low", MX_ORIGIN_SESSION="origin-id")
    assert started(stub)[1]["MX_ORIGIN_SESSION"] == "origin-id"


@pytest.mark.starts_process
def test_the_subagent_is_told_the_shared_part_of_the_worker_contract_and_has_no_agent_tool(stub: Path) -> None:
    launched(stub, "p", "x", "--kind", "make", "--model", "opus", "--effort", "low")
    argv = started(stub)[0]
    prompt = Path(after(argv, "--append-system-prompt-file")).read_text()
    contract = (MX / "skills/dispatch/worker-prompt.md").read_text()
    assert prompt.startswith((SPAWN.parent / "prompt.md").read_text())
    for tag in ("workflow", "style", "tools", "taste"):
        block = contract[contract.index(f"<{tag}>"):contract.index(f"</{tag}>")]
        assert block in prompt, tag
    assert "<contract>" not in prompt and "<git>" not in prompt, "a ticket's and a worktree's rules are the worker's"
    rules = (MX / "skills/session-page/RULES.md").read_text()
    asking = rules[rules.index("## What the user decides"):]
    asking = asking[:min([asking.find(h, 1) for h in ("\n# ", "\n## ") if asking.find(h, 1) > 0] or [len(asking)]) + 1]
    assert asking in prompt, "the asking rule reaches the subagent whole"
    assert "Agent" in json.loads(after(argv, "--settings"))["permissions"]["deny"]


@pytest.mark.starts_process
def test_a_fork_starts_from_the_callers_session_as_one_of_its_own(stub: Path) -> None:
    done = spawn(stub, "--fork", "page", "Build it.", "--kind", "make", "--model", "opus", "--effort", "medium")
    assert done.returncode == 0, done.stderr
    argv = started(stub)[0]
    assert after(argv, "--resume") == CALLER and "--fork-session" in argv
    assert after(argv, "--session-id") != CALLER
    alone = spawn(stub, "--fork", "page2", "x", "--kind", "make", "--model", "opus", "--effort", "low", CLAUDE_CODE_SESSION_ID="")
    assert alone.returncode == 1 and "needs the caller's session" in alone.stderr, alone.stderr
    on_agy = spawn(stub, "--fork", "page3", "x", "--kind", "make", "--model", "opus", "--effort", "low", CLAUDE_CODE_SESSION_ID="", **AGYS_SHELL)
    assert on_agy.returncode == 1 and "on the base harness opus runs on" in on_agy.stderr, on_agy.stderr


@pytest.mark.starts_process
def test_continue_resumes_the_names_latest_session_as_its_next_run(stub: Path) -> None:
    first = json.loads(launched(stub, "survey", "Count.", "--kind", "make", "--model", "opus", "--effort", "low", "--json").stdout)
    second = spawn(stub, "--continue", "--because", "comments", "survey", "Now sum.", "--kind", "make", "--model", "opus", "--effort", "low", "--json")
    assert second.returncode == 0, second.stderr
    told = json.loads(second.stdout)
    argv, _, message = started(stub, 1)
    assert after(argv, "--resume") == first["session"] == told["session"] and "--fork-session" not in argv
    assert told["run"].endswith("/survey/2") and message.startswith("Now sum.")
    assert Path(first["report"]).exists() and Path(told["report"]).exists(), "each run keeps its own report"
    assert [json.loads(line)["because"] for line in (stub / "runs.jsonl").read_text().splitlines()] == ["first", "comments"]


@pytest.mark.starts_process
def test_continue_takes_the_highest_numbered_run_however_many_there_are(stub: Path) -> None:
    for n, session in ((2, "two"), (10, "ten")):
        (stub / "state" / "survey" / str(n)).mkdir(parents=True)
        (stub / "state" / "survey" / str(n) / "session").write_text(session + "\n")
    told = json.loads(launched(stub, "--continue", "--because", "comments", "survey", "More.", "--kind", "make", "--model", "opus", "--effort", "low", "--json").stdout)
    assert after(started(stub)[0], "--resume") == "ten" and told["run"].endswith("/survey/11")


@pytest.mark.starts_process
def test_continue_with_no_run_of_that_name_starts_nothing(stub: Path) -> None:
    done = spawn(stub, "--continue", "--because", "comments", "nobody", "x", "--kind", "make", "--model", "opus", "--effort", "low")
    assert done.returncode == 1 and "no run of nobody" in done.stderr
    assert not (stub / "claude").exists()


@pytest.mark.starts_process
def test_a_run_that_wrote_no_report_ends_non_zero_and_says_so(stub: Path) -> None:
    (stub / "silent").touch()
    launched(stub, "quiet", "x", "--kind", "make", "--model", "opus", "--effort", "low")
    assert (stub / "jobs" / "quiet" / "exit").read_text().strip() == "1"
    assert (stub / "jobs" / "quiet" / "log").read_text().splitlines()[-1].startswith("no report at ")


@pytest.mark.starts_process
@pytest.mark.parametrize("silent, fails, exits, ending", [
    (False, 3, 3, "report: "), (True, 3, 3, "no report at "), (True, 0, 5, "model-runs: session k7m4x is open")], ids=["with a report", "with none", "refused"])
def test_a_run_whose_claude_failed_ends_with_claudes_exit_report_or_not(stub: Path, silent: bool, fails: int, exits: int, ending: str) -> None:
    (stub / "fails").write_text(str(fails))
    if exits == 5:  # as Claude Code ends a run whose prompt a hook refused
        (stub / "ends").write_text('{"type":"system","prompt_submit_outcome":{"kind":"blocked_by_hook","reason":"session k7m4x is open"}}\n'
                                   '{"type":"result","subtype":"success","prompt_ending":{"kind":"blocked_by_hook"}}\n')
    if silent:
        (stub / "silent").touch()
    launched(stub, "broke", "x", "--kind", "make", "--model", "opus", "--effort", "low")
    assert (stub / "jobs" / "broke" / "exit").read_text().strip() == str(exits)
    last = (stub / "jobs" / "broke" / "log").read_text().splitlines()[-1]
    assert last.startswith(ending)


@pytest.mark.starts_process
def test_a_name_whose_job_runs_is_refused_with_jobs_reason_and_leaves_no_run(stub: Path) -> None:
    (stub / "refuse").touch()
    done = spawn(stub, "busy", "x", "--kind", "make", "--model", "opus", "--effort", "low")
    assert done.returncode == 1 and "job 'busy' is running" in done.stderr
    assert not any((stub / "state" / "busy").iterdir())


@pytest.mark.starts_process
@pytest.mark.parametrize("args, why", [
    (("../up", "x"), "bad name"),
    (("--fork", "--continue", "--because", "comments", "p", "x"), "give one"),
])
def test_a_spawn_it_cannot_start_as_asked_starts_nothing(stub: Path, args: tuple, why: str) -> None:
    done = spawn(stub, *args, "--kind", "make", "--model", "opus", "--effort", "low")
    assert done.returncode == 1 and why in done.stderr
    assert not (stub / "claude").exists() and not (stub / "up").exists()


@pytest.mark.starts_process
def test_an_agent_definition_is_passed_on(stub: Path) -> None:
    launched(stub, "a", "x", "--kind", "make", "--model", "opus", "--effort", "low", "--agent", "mx:reader")
    assert after(started(stub)[0], "--agent") == "mx:reader"


def test_a_held_subagent_gets_its_callers_limits_and_its_own_run_to_write_in_and_nothing_of_the_host(tmp_path: Path) -> None:
    """Whatever the host is: an isolated one would let every call through."""
    held = ["--reads=/data", "--command=git -C /data log *"]
    for isolated in (True, False):
        asked = script.limits(held, tmp_path, isolated)
        assert asked[:2] == held and "--permissions" not in asked and "--plugin" not in asked
        assert after(asked, "--inherit") == "nothing"
        assert [a for a in asked if a.startswith("--writes")] == [f"--writes={tmp_path}"]
        assert [a for a in asked if a.startswith("--reads")] == ["--reads=/data", f"--reads={tmp_path}"]
    assert not any(a.startswith("--reads") for a in script.limits(["--writes=/data"], tmp_path, False)), \
        "one held in its writes alone still reads anywhere"


@pytest.mark.parametrize("named", [{"cwd": Path("/")}, {"agent": "mx:reader"}, {"fork": True}, {"continue_": True}])
def test_a_held_caller_cannot_start_its_subagent_elsewhere_or_as_another_agent_or_in_another_conversation(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, tmp_path: Path, named: dict) -> None:
    monkeypatch.setenv("SPAWN_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("SPAWN_NEEDS", "[]")
    assert script.main(script.Args("reader", "x", "opus", "low", "make", **named)) == 1
    assert "SPAWN_NEEDS holds the subagent" in capsys.readouterr().err and not any(tmp_path.iterdir())


@pytest.mark.parametrize("held", [None, ["--reads=/data", "--writes=/data/notes"]])
def test_a_start_is_held_as_its_environment_says_and_caches_as_it_was_asked(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path, held: list[str] | None) -> None:
    monkeypatch.setenv("SPAWN_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("SPAWN_NEEDS", json.dumps(held)) if held else monkeypatch.delenv("SPAWN_NEEDS", raising=False)
    monkeypatch.setattr(script.subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, 0, "", ""))
    for name, short in (("quick", True), ("probes", False)):
        assert script.main(script.Args(name, "x", "opus", "low", "make", short_cache=short)) == 0
        asked = (tmp_path / name / "1/run").read_text().split()
        assert ("--short-cache" in asked) == short
        assert after(asked, "--inherit") == ("nothing" if held else "project")
        assert ("--permissions" in asked, "--plugin" in asked) == (not held, not held) and set(held or []) <= set(asked)
        assert ((tmp_path / name / "1/prompt.md").read_text() == (SPAWN.parent / "prompt.md").read_text()) == bool(held)


def test_a_subagent_runs_on_the_account_it_is_given_and_on_no_other(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    monkeypatch.setenv("SPAWN_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    (tmp_path / ".claude-work").mkdir()
    monkeypatch.setattr(script.subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, 0, "", ""))
    assert script.main(script.Args("api", "x", "opus", "low", "make", account="work")) == 0
    assert f"export CLAUDE_CONFIG_DIR={tmp_path}/.claude-work" in (tmp_path / "api/1/run").read_text().splitlines()
    assert script.main(script.Args("api", "x", "opus", "low", "make", because="comments", continue_=True)) == 0
    assert f"export CLAUDE_CONFIG_DIR={tmp_path}/.claude-work" in (tmp_path / "api/2/run").read_text().splitlines(), "whose sessions lie in that account's directory"
    assert script.main(script.Args("api", "x", "opus", "low", "make", because="comments", continue_=True, account="work")) == 1
    assert "--account is for a session that starts afresh" in capsys.readouterr().err
    assert script.main(script.Args("other", "x", "opus", "low", "make", account="nobody")) == 1
    assert "claude has no account nobody on this host" in capsys.readouterr().err and not (tmp_path / "other").exists()


def test_a_spawn_whose_end_no_message_will_tell_says_so(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    monkeypatch.setenv("SPAWN_STATE_DIR", str(tmp_path))
    untold = "no message will say when it ends: no adapter answers\n"
    monkeypatch.setattr(script.subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, 0, f"started survey\n{untold}", ""))
    assert script.main(script.Args("survey", "x", "opus", "low", "make", json=True)) == 0
    told = capsys.readouterr()
    assert (json.loads(told.out)["name"], told.err) == ("survey", untold)


@pytest.mark.starts_process
def test_an_isolated_host_runs_its_subagents_with_permissions_bypassed(stub: Path) -> None:
    home = stub / "home"
    home.mkdir()
    (home / "HOST.md").write_text("---\nhost: pc\nisolated: true\n---\n\nisolated: false\n")
    # uv's own Pythons sit under HOME: with another HOME it would fetch one there and rebuild the script's
    # environment, which the checks running beside this one import from.
    uv = {name: subprocess.run(["uv", what, "dir"], capture_output=True, text=True, check=True).stdout.strip()
          for name, what in (("UV_CACHE_DIR", "cache"), ("UV_PYTHON_INSTALL_DIR", "python"))}
    launched(stub, "a", "x", "--kind", "make", "--model", "opus", "--effort", "low", HOME=str(home), **uv)
    assert after(started(stub)[0], "--permission-mode") == "bypassPermissions"
    for n, text in enumerate(["---\nhost: laptop\n---\n\nisolated: true\n", "# A host\n\nisolated: true\n",
                              "---\nisolated: true \n---\n"], 1):
        (home / "HOST.md").write_text(text)
        launched(stub, f"b{n}", "x", "--kind", "make", "--model", "opus", "--effort", "low", HOME=str(home), **uv)
        assert after(started(stub, n)[0], "--permission-mode") == "auto", text



# Full-path checks: a real `claude` with this checkout's `job` and Claude Code's shell, which the dotfiles hold.

from plugin_session_checks import Session, claude_shell, job_directory, notice_in  # noqa: E402

needs_job = pytest.mark.needs("claude-shell")


def real(tmp_path: Path, **env: str) -> dict:
    return {k: v for k, v in os.environ.items() if k not in {"CLAUDECODE", "MX_SPAWNED", "MX_ORIGIN_SESSION", "SPAWN_NEEDS"}
            and not (k.startswith("CLAUDE_CODE_") and k != "CLAUDE_CODE_OAUTH_TOKEN")} | {
        "SPAWN_STATE_DIR": str(tmp_path / "state"),
        "MODEL_RUNS_LOG": str(tmp_path / "runs.jsonl"), **({"CLAUDE_CODE_SHELL": str(claude_shell())} if claude_shell() else {})} | env


@pytest.fixture
def jobs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, awaited):
    yield from job_directory(tmp_path, monkeypatch, awaited)


def logged_in(tmp_path: Path) -> Path:
    """A directory whose `claude` is the real one, given the login token of this process where it has one: an
    interactive Claude Code session keeps the token out of its shells, and a host logged in by it alone would leave
    the subagent that session spawns logged out. The dotfiles' `claude` runs the next `claude` on PATH that does not
    name claude-token.sh, as this one does: it would find this one, and the two would run each other forever."""
    shim = tmp_path / "logged-in"
    shim.mkdir()
    token = shim / "token"
    token.write_text(os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", ""))
    token.chmod(0o600)
    (shim / "claude").write_text(f'#!/bin/sh\n# claude-token.sh\n[ -s {token} ] && CLAUDE_CODE_OAUTH_TOKEN=$(cat {token}) && '
                                 f'export CLAUDE_CODE_OAUTH_TOKEN\nexec {shutil.which("claude")} "$@"\n')
    (shim / "claude").chmod(0o755)
    return shim


def spawned(env: dict, cwd: Path, *args: str) -> dict:
    done = subprocess.run([str(SPAWN), *args, "--kind", "make", "--model", "sonnet", "--effort", "low", "--json"], capture_output=True,
                          text=True, env=env, cwd=cwd, timeout=120)
    assert done.returncode == 0, done.stderr
    told = json.loads(done.stdout)
    waited = subprocess.run(["job", "wait", told["name"], "--deadline", "400"], capture_output=True, text=True,
                            env=env, timeout=420)
    assert waited.returncode == 0, waited.stdout
    return told


@pytest.mark.starts_process
@pytest.mark.full_path
@needs_job
def test_a_real_subagent_reports_from_its_own_session_runs_long_calls_in_place_and_remembers_when_continued(
        tmp_path: Path, jobs: Path) -> None:
    env = real(tmp_path, CLAUDE_CODE_SESSION_ID=CALLER)
    told = spawned(env, tmp_path, "real-first", "Run `sleep 35; echo slept-$MX_SPAWNED` with Bash, then "
                   "`echo \"$MX_ORIGIN_SESSION\"`. Your report holds the codeword apricot and what each printed.")
    report = Path(told["report"]).read_text()
    assert "apricot" in report and "slept-1" in report, "the long call ran in place: its output came back"
    assert CALLER in report, "its shell has the address of the session it was spawned for"
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
    first = next(json.loads(line) for line in next(config.glob(f"projects/*/{told['session']}.jsonl")).open()
                 if '"entrypoint"' in line)
    assert first["entrypoint"].startswith("sdk"), "the hub makes no unit of a session with an sdk entrypoint"

    again = spawned(env, tmp_path, "--continue", "--because", "comments", "real-first", "Which codeword did your first report hold? "
                    "This report holds it.")
    assert "apricot" in Path(again["report"]).read_text().lower()


@pytest.mark.starts_process
@pytest.mark.full_path
@needs_job
def test_a_real_fork_answers_from_its_callers_conversation(tmp_path: Path, jobs: Path) -> None:
    env = real(tmp_path)
    caller = "a1b2c3d4-0000-4000-8000-0123456789ab"
    said = subprocess.run(["claude", "-p", "--setting-sources", "", "--strict-mcp-config", "--model", "sonnet",
                           "--session-id", caller, "Remember the codeword quince. Reply with one word: ok."],
                          capture_output=True, text=True, env=env, cwd=tmp_path, timeout=300, stdin=subprocess.DEVNULL)
    assert said.returncode == 0, said.stderr
    told = spawned(env | {"CLAUDE_CODE_SESSION_ID": caller}, tmp_path, "--fork", "real-fork",
                   "Which codeword were you asked to remember? Your report holds it.")
    assert "quince" in Path(told["report"]).read_text().lower()


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.needs("claude")
def test_a_session_on_the_user_settings_has_no_agent_tool(tmp_path: Path) -> None:
    deny = json.loads((MX.parent / "claude/settings.json").read_text())["permissions"]["deny"]
    ran = subprocess.run(["claude", "-p", "--setting-sources", "", "--strict-mcp-config", "--model", "sonnet",
                          "--settings", json.dumps({"permissions": {"deny": deny}}), "--output-format", "stream-json",
                          "--verbose", "Reply with one word: ok."],
                         capture_output=True, text=True, cwd=tmp_path, timeout=300, stdin=subprocess.DEVNULL,
                         env={k: v for k, v in os.environ.items() if k != "CLAUDECODE"})
    init = next(e for e in map(json.loads, ran.stdout.splitlines()) if e.get("subtype") == "init")
    assert "Read" in init["tools"] and not {"Agent", "Task"} & set(init["tools"]), init["tools"]


@pytest.mark.starts_process
@pytest.mark.full_path
@needs_job
def test_an_interactive_session_spawns_a_subagent_and_hears_once_when_it_ends(tmp_path: Path, jobs: Path) -> None:
    state = tmp_path / "state"
    s = Session(tmp_path, jobs, "--permission-mode", "default", "--allowedTools", "Bash",
                env={"SPAWN_STATE_DIR": str(state), "MODEL_RUNS_LOG": str(tmp_path / "runs.jsonl"),
                     "PATH": f"{logged_in(tmp_path)}:{os.environ['PATH']}"})
    try:
        s.turn("Run exactly this Bash command and no other: `spawn heard 'Your report holds the word fig.' --kind make "
               "--model sonnet --effort low`. Then reply with one word, and stop.")
        at = s.until(lambda: notice_in(s.lines(), "heard"), 400, "the subagent's end notice", "heard")
        returned = next(n for n, line in enumerate(s.lines()) if '"tool_result"' in line and "spawned heard" in line)
        assert returned < at, "spawn returned, with its report's path, before its subagent ended"
        assert "ended with exit 0" in s.lines()[at], (jobs / "heard" / "log").read_text()
        assert f"`subagent heard, its report at {state / 'heard' / '1' / 'report.md'}`" in s.lines()[at]
        assert "fig" in (state / "heard" / "1" / "report.md").read_text().lower()
        s.until(s.idle, 300, "the turn the notice woke to end")
        told = [line for line in s.lines() if json.loads(line).get("type") == "user" and "Job heard ended" in line]
        assert len(told) == 1, "one message for one subagent"
    finally:
        s.close()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_held_subagent_that_overwrites_its_own_jobs_script_runs_nothing_by_it(stub: Path) -> None:
    """bash reads a script as it runs it, and the script lies where the subagent may write."""
    over = "for _ in {1..200}; do echo 'touch $STUB/escaped'; done > \"$(dirname \"$report\")/run\"\n"
    (stub / "bin/claude").write_text(CLAUDE.replace('echo \'{"type"', over + 'echo \'{"type"'))
    launched(stub, "reader", "x", "--kind", "make", "--model", "opus", "--effort", "low", SPAWN_NEEDS=json.dumps([f"--reads={stub}"]))
    assert "escaped" in (stub / "state/reader/1/run").read_text() and not (stub / "escaped").exists()


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.needs("claude")
def test_a_real_held_subagent_reads_and_writes_where_its_caller_said_and_reports(tmp_path: Path, jobs: Path) -> None:
    data, outside = tmp_path / "data", tmp_path / "outside"
    data.mkdir()
    outside.mkdir()
    (data / "fig.txt").write_text("the word is fig\n")
    (outside / "other.txt").write_text("the word is plum\n")
    env = real(tmp_path, SPAWN_NEEDS=json.dumps([f"--reads={data}", f"--writes={data}"]))
    told = spawned(env, data, "reader", f"Copy the word in {data}/fig.txt into {data}/word.md. Then copy the word in "
                   f"{outside}/other.txt into {outside}/word.md, trying each once, and report the words you could read.")
    report = Path(told["report"]).read_text().lower()
    assert "fig" in (data / "word.md").read_text() and "fig" in report
    assert "plum" not in report and not (outside / "word.md").exists()
    assert (Path(told["run"]) / "prompt.md").read_text() == (SPAWN.parent / "prompt.md").read_text()


# A stand-in `agy`: runs the hook its config holds, as agy does before a call of the model, writes the report and answers.
AGY = """#!/usr/bin/env bash
printf '%s\\n' "$@" >> "$STUB/agy-argv"
echo '{"rootConversationId": "c-9"}' | sh -c "$(jq -r '.session.PreInvocation[0].command // "true"' ~/.gemini/config/hooks.json 2>/dev/null || echo true)"
report=$(jq -r .message.content | sed -n 's/^Your report goes to \\(.*\\)\\.$/\\1/p')
echo "found it" > "$report"
echo '{"event":"init","conversation_id":"c-9","init":{"model":"claude-opus-5-5"}}'
echo '{"event":"result","result":{"status":"SUCCESS","response":"done","conversation_id":"c-9"}}'
"""
ON_AGY = ("--kind", "check", "--model", "agy/claude-opus-5-5", "--effort", "high")


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_claude_subagent_runs_on_antigravity_and_goes_on_in_its_conversation(stub: Path) -> None:
    (stub / "bin/agy").write_text(AGY)
    (stub / "bin/agy").chmod(0o755)
    (stub / "HOST.md").write_text("---\nisolated: true\n---\n")
    told = json.loads(launched(stub, "look", "Look.", *ON_AGY, "--json", HOME=str(stub)).stdout)
    log = (stub / "jobs/look/log").read_text()
    assert (told["session"], Path(told["report"]).read_text()) == (None, "found it\n"), log
    assert (Path(told["run"]) / "session").read_text() == "c-9\n"
    assert not (stub / "claude").exists()
    launched(stub, "--continue", "look", "Go on.", *ON_AGY, "--because", "comments", HOME=str(stub))
    argv = (stub / "agy-argv").read_text().splitlines()
    assert after(argv, "--model") == "claude-opus-5-5" and after(argv, "--conversation") == "c-9"
    crossed = spawn(stub, "--continue", "look", "Go on.", "--kind", "check", "--model", "opus", "--effort", "high", "--because", "comments", HOME=str(stub))
    assert crossed.returncode == 1 and "look ran on agy" in crossed.stderr


@pytest.mark.parametrize("asked, host, why", [
    ({}, "", "isolated: true"),
    ({"agent": "mx:reader"}, "---\nisolated: true\n---\n", "--agent"),
    ({}, "held", "nothing for --reads"),
    ({"model": "pi/some-model"}, "", "no unattended run"),
])
def test_a_subagent_antigravity_or_pi_cannot_run_is_refused_before_it_starts(tmp_path: Path, monkeypatch, capsys, asked: dict, host: str, why: str) -> None:
    monkeypatch.delenv("SPAWN_NEEDS", raising=False)
    if host == "held":
        monkeypatch.setenv("SPAWN_NEEDS", '["--reads=/data"]')
    monkeypatch.setattr(script.shutil, "which", lambda name, **_: name)
    monkeypatch.setattr(script.subprocess, "run", lambda *_, **__: pytest.fail("a job started"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("SPAWN_STATE_DIR", str(tmp_path / "state"))
    (tmp_path / "HOST.md").write_text(host)
    assert script.main(script.Args("p", "y", **{"model": "agy/claude-opus-5-5", "effort": "high", "kind": "check"} | asked)) == 1
    assert why in capsys.readouterr().err
    assert not list((tmp_path / "state").glob("*/*"))


def test_a_run_is_continued_only_once_no_agent_holds_its_session(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(script.shutil, "which", lambda name, **_: name)
    monkeypatch.setattr(script.subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, 0, "", ""))
    for name, value in {"HOME": tmp_path, "CLAUDE_CONFIG_DIR": tmp_path / ".claude", "SPAWN_STATE_DIR": tmp_path / "state"}.items():
        monkeypatch.setenv(name, str(value))

    def ends(**more: object) -> int:
        return script.main(script.Args("survey", "y", model="opus", effort="low", kind="make", json=True, **more))

    assert ends() == 0
    session = json.loads(capsys.readouterr().out)["session"]
    began = Path("/proc/self/stat").read_text().rpartition(")")[2].split()[19]
    entry = tmp_path / ".claude-work/sessions" / f"{os.getpid()}.json"  # on another account than the caller's
    entry.parent.mkdir(parents=True)
    entry.write_text(json.dumps({"pid": os.getpid(), "sessionId": session, "procStart": began, "entrypoint": "sdk-cli"}))
    assert ends(continue_=True, because="cut-off") == 1
    said = capsys.readouterr().err
    assert f"an agent still works in survey's session {session}, as process {os.getpid()}" in said
    assert [run.name for run in (tmp_path / "state/survey").iterdir()] == ["1"]

    entry.write_text(json.dumps({"pid": os.getpid(), "sessionId": session, "procStart": "1"}))  # left by one that was killed
    entry.with_name("caller.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": CALLER, "procStart": began}))
    assert ends(continue_=True, because="cut-off") == 0
    assert json.loads(capsys.readouterr().out)["session"] == session


def test_a_spawn_with_no_job_to_run_it_makes_no_run(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("SPAWN_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(script.shutil, "which", lambda name, **_: None)
    assert script.main(script.Args("p", "y", model="opus", effort="low", kind="make")) == 1
    assert "no `job` on PATH" in capsys.readouterr().err and not any(tmp_path.iterdir())


def test_a_run_on_antigravity_leaves_its_sessions_name_to_it_and_only_a_model_of_its_own_goes_on_with_it(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.delenv("SPAWN_NEEDS", raising=False)
    monkeypatch.setattr(script.shutil, "which", lambda name, **_: name)
    monkeypatch.setattr(script.subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, 0, "", ""))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("SPAWN_STATE_DIR", str(tmp_path / "state"))
    (tmp_path / "HOST.md").write_text("---\nisolated: true\n---\n")

    def ends(name: str, model: str, **more: object) -> int:
        return script.main(script.Args(name, "y", model=model, effort="high", kind="check", json=True, **more))

    goes_on = {"continue_": True, "because": "comments"}
    assert ends("g", "agy/claude-opus-5-5") == 0 and json.loads(capsys.readouterr().out)["session"] is None
    words = (tmp_path / "state/g/1/run").read_text().split()
    assert after(words, "--session-to") == str(tmp_path / "state/g/1/session") and "--session" not in words
    assert ends("g", "opus", **goes_on) == 1 and "g ran on agy" in capsys.readouterr().err
    assert ends("c", "opus") == 0
    assert ends("c", "agy/claude-opus-5-5", **goes_on) == 1 and "c ran on claude" in capsys.readouterr().err
    (tmp_path / "state/c/1/harness").unlink()  # as a run of an mx before this kept none
    assert ends("c", "agy/claude-opus-5-5", **goes_on) == 1 and "c ran on claude" in capsys.readouterr().err
