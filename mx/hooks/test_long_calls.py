"""long_calls.py, run as Claude Code runs it before a Bash call (the hook JSON on stdin), and long_calls_prefix.sh, run
as Claude Code runs a shell command line through its CLAUDE_CODE_SHELL_PREFIX. The fast tests put a stand-in `job` on
PATH. The full-path checks at the end drive the real one (tmux) and a real `claude -p` running this checkout's mx
plugin: they need a `job` on PATH that messages its agent, and the claude ones a logged-in claude and a few minutes."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from long_calls import PREFIX, has_call
from plugin_session import bash_results, claude_p, logged_job, unspawned

HOOKS = Path(__file__).resolve().parent
HOOK = HOOKS / "long_calls.py"
SHELLS = [s for s in ("bash", "zsh") if shutil.which(s)]
AGENT = "2761828"  # the Claude Code process the calls are made in
NAME = "make-mGnoVr"  # what the hook names `make test`, called as toolu_01Rhm2YHm8jdrVEHJPmGnoVr

# Answers as the real `job` does, from what it is asked. `call` takes the 30 s window and runs the command in place,
# its stderr merged into its output as the real job's log merges it; it notes the job's name and its --as in $CALLS.
FAKE_JOB = r"""#!/usr/bin/env bash
case $1 in
    --help) echo "Usage: job run  <name> -- <command>"; echo "       job call <name> [--within SECS] [--as TEXT] -- <command>" ;;
    call) [ "$3 $4 $5 $7" = "--within 30 --as --" ] || { echo "fake job: unexpected call: $*" >&2; exit 99; }
          printf '%s\0%s\0' "$2" "$6" >> "$CALLS"; shift 7; "$@" 2>&1 ;;
esac
"""
# A Bash call's command line as Claude Code 2.1.348 hands it to the prefix, its snapshot and guards cut short.
CLAUDE_LINE = "source {snapshot} 2>/dev/null || true && {{ \\builtin unalias -- 'which'; }} >/dev/null 2>&1 || true && eval {quoted}{stdin} && pwd -P >| {cwd}"


def claude_line(command: str, cwd: Path, stdin: bool = True) -> str:
    """The command line Claude Code runs a Bash call's command in: quoted as one word, a quote inside it as '"'"'; a
    heredoc's without `< /dev/null`."""
    quoted = "'" + command.replace("'", "'\"'\"'") + "'"
    return CLAUDE_LINE.format(snapshot=cwd / "no-snapshot.sh", quoted=quoted, stdin=" < /dev/null" if stdin else "",
                              cwd=cwd / "claude-3f9a-cwd")


@pytest.fixture
def env(tmp_path: Path) -> dict:
    """A session's environment as the hook and the prefix see it: the stand-in job on PATH, the prefix configured."""
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "job").write_text(FAKE_JOB)
    (tmp_path / "bin" / "job").chmod(0o755)
    (tmp_path / "bin" / "claude-pane").touch()
    (tmp_path / "run").mkdir()
    return {k: v for k, v in os.environ.items() if k != "MX_SPAWNED"} | {
        "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "XDG_RUNTIME_DIR": str(tmp_path / "run"),
        "CLAUDE_PID": AGENT, "CLAUDE_CODE_SHELL_PREFIX": str(PREFIX), "CALLS": str(tmp_path / "calls")}


def hook(mode: str, call: dict, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run([HOOK, mode], input=json.dumps({"tool_name": "Bash", "session_id": "5f0c2a43-1d7e-4a8e-9b0e",
                                                         "tool_use_id": "toolu_01Rhm2YHm8jdrVEHJPmGnoVr"} | call),
                          capture_output=True, text=True, env=env, timeout=60)


def marked(command: str, env: dict, call: dict | None = None, **tool_input) -> list[str]:
    """The names of the jobs the hook has marked calls for, this one's included; it never changes a call's input."""
    ran = hook("mark", {"tool_input": {"command": command, "description": "x"} | tool_input} | (call or {}), env)
    assert ran.returncode == 0 and ran.stdout == "", ran
    root = Path(env.get("XDG_RUNTIME_DIR") or env["TMPDIR"])
    return sorted(m.read_text() for m in root.glob("mx-long-calls/*/*/*"))


def prefixed(line: str, env: dict, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run([PREFIX, line], capture_output=True, text=True, env=env, cwd=cwd, timeout=60)


def calls(env: dict) -> list[tuple[str, str]]:
    """Each `job call` the stand-in was asked for: the job's name and the command it names in messages."""
    path = Path(env["CALLS"])
    words = path.read_text().split("\0")[:-1] if path.exists() else []
    return list(zip(words[::2], words[1::2]))


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("command, stdin, name", [
    ("cd \"it's here\" && echo 'a \"quoted\" $word'; echo ${ZSH_NAME:-bash}; echo err >&2; exit 3", True, "echo-mGnoVr"),
    ("cd \"it's here\" && cat <<'EOF'\na \"quoted\" $word\nEOF\necho ${ZSH_NAME:-bash}; echo err >&2; exit 3", False,
     "cat-mGnoVr"),
])
def test_a_marked_call_runs_under_job_call_and_reads_as_the_command_run_in_place(
        command: str, stdin: bool, name: str, shell: str, env: dict, tmp_path: Path) -> None:
    """Output, exit code and the shell that reads it, as the tool's own shell would have; the call's name and the
    command as written go to `job call`, and its mark is taken."""
    (tmp_path / "it's here").mkdir()
    env |= {"CLAUDE_CODE_SHELL": shell}
    assert marked(command, env) == [name]
    ran = prefixed(claude_line(command, tmp_path, stdin), env, tmp_path)
    assert (ran.stdout.splitlines(), ran.returncode) == (['a "quoted" $word', shell, "err"], 3)
    assert calls(env) == [(name, command)]
    assert marked("echo other", env) == ["echo-mGnoVr"], "the first call's mark was taken"


def test_a_one_word_command_claude_code_leaves_unquoted_runs_under_job_call(env: dict, tmp_path: Path) -> None:
    marked("pwd", env)
    ran = prefixed(f"source {tmp_path}/none 2>/dev/null || true && eval pwd < /dev/null && pwd -P >| {tmp_path}/c-cwd",
                   env, tmp_path)
    assert (ran.stdout, calls(env)) == (f"{tmp_path}\n", [("pwd-mGnoVr", "pwd")])


def test_two_calls_of_one_command_in_one_response_each_run_under_job_call(env: dict, tmp_path: Path) -> None:
    marked("make test", env)
    marked("make test", env, {"tool_use_id": "toolu_01Rhm2YHm8jdrVEHJPmGnoXy"})
    for _ in range(2):
        prefixed(claude_line("make test", tmp_path), env, tmp_path)
    assert sorted(calls(env)) == [("make-mGnoVr", "make test"), ("make-mGnoXy", "make test")]


def test_without_a_runtime_directory_the_hook_and_the_prefix_meet_in_tmpdir(env: dict, tmp_path: Path) -> None:
    env = {k: v for k, v in env.items() if k != "XDG_RUNTIME_DIR"} | {"TMPDIR": str(tmp_path / "run")}
    assert marked("make test", env) == [NAME]
    prefixed(claude_line("make test", tmp_path), env, tmp_path)
    assert calls(env) == [(NAME, "make test")]


def test_a_cd_in_a_marked_call_carries_to_the_next_call(env: dict, tmp_path: Path) -> None:
    """Claude Code reads the directory a call ended in from the file its own command line writes."""
    (tmp_path / "sub").mkdir()
    marked("cd sub", env)
    assert prefixed(claude_line("cd sub", tmp_path), env, tmp_path).returncode == 0
    assert (tmp_path / "claude-3f9a-cwd").read_text().strip() == str(tmp_path / "sub")
    assert calls(env) == [("cd-mGnoVr", "cd sub")]


@pytest.mark.parametrize("line, misread, said", [
    # A hook's or a status line's command: no cwd file.
    ("true && eval 'echo hook'", "echo hook", "hook\n"),
    # Where the command goes, no one quoted word.
    ("true && eval 'echo it' && echo 'two' && pwd -P >| {cwd}", "echo it' && echo 'two", "it\ntwo\n"),
    (r"true && eval echo\ it && pwd -P >| {cwd}", r"echo\ it", "it\n"),
])
def test_a_command_line_not_shaped_as_a_bash_call_runs_as_it_is(line: str, misread: str, said: str, env: dict,
                                                                tmp_path: Path) -> None:
    """Even where a mark waits for what a looser reading would take for its command."""
    marked(misread, env)
    ran = prefixed(line.format(cwd=tmp_path / "claude-1-cwd"), env, tmp_path)
    assert (ran.stdout, ran.returncode, calls(env)) == (said, 0, [])


def test_an_unmarked_call_runs_as_it_is(env: dict, tmp_path: Path) -> None:
    marked("make test", env)
    ran = prefixed(claude_line("echo unmarked", tmp_path), env, tmp_path)
    assert (ran.stdout, calls(env)) == ("unmarked\n", [])
    assert marked("make test", env) == [NAME], "another call's mark stays for it"


def test_the_job_is_named_after_the_command_and_the_call(env: dict) -> None:
    assert marked("cd /x && FOO=1 /usr/bin/make test", env) == [NAME]


def test_a_command_the_shell_will_refuse_is_still_marked_for_the_shell_to_say_so(env: dict) -> None:
    assert marked("echo 'unclosed", env) == ["echo-mGnoVr"]


@pytest.mark.parametrize("call, unset, extra", [
    ({}, None, {"MX_SPAWNED": "1"}),
    ({"agent_id": "a6095b8c661ea9d1f", "agent_type": "general-purpose"}, None, {}),
    ({}, "CLAUDE_CODE_SHELL_PREFIX", {}),
    ({}, None, {"CLAUDE_CODE_SHELL_PREFIX": "/usr/local/bin/audit.sh"}),
    ({}, "CLAUDE_PID", {}),
])
def test_a_spawned_session_a_subagent_a_session_without_the_prefix_and_a_caller_outside_claude_mark_nothing(
        call: dict, unset: str | None, extra: dict, env: dict) -> None:
    env = {k: v for k, v in env.items() if k != unset} | extra
    assert marked("make test", env, call) == []


@pytest.mark.parametrize("call, tool_input", [
    ({"agent_id": "a6095b8c661ea9d1f", "agent_type": "general-purpose"}, {}),
    ({}, {"timeout": 10_000}),
])
def test_a_call_that_runs_in_place_takes_away_the_mark_a_refused_call_of_its_command_left(
        call: dict, tool_input: dict, env: dict, tmp_path: Path) -> None:
    """A subagent's, and one whose own timeout falls inside the window, so the tool's timeout means what it asked."""
    assert marked("make test", env) == [NAME]
    assert marked("make test", env, call | {"tool_use_id": "toolu_01Rhm2YHm8jdrVEHJPmGnoXy"}, **tool_input) == []
    prefixed(claude_line("make test", tmp_path), env, tmp_path)
    assert calls(env) == []


def test_a_call_whose_own_timeout_reaches_past_the_window_is_marked(env: dict) -> None:
    assert marked("make test", env, timeout=600_000) == [NAME]


def test_without_a_job_that_has_call_and_messages_its_agent_nothing_is_marked(env: dict, tmp_path: Path) -> None:
    (tmp_path / "uv-only").mkdir()
    (tmp_path / "uv-only" / "uv").symlink_to(shutil.which("uv"))
    assert marked("make test", env | {"PATH": str(tmp_path / "uv-only")}) == []
    shutil.copytree(tmp_path / "uv-only", tmp_path / "old-job", symlinks=True)
    old = env | {"PATH": str(tmp_path / "old-job")}
    (tmp_path / "old-job" / "job").write_text('#!/bin/sh\necho "Usage: job run  <name> -- <command>"\n')
    (tmp_path / "old-job" / "job").chmod(0o755)
    assert marked("make test", old) == []
    (tmp_path / "old-job" / "claude-pane").touch()
    (tmp_path / "old-job" / "job").write_text('#!/bin/sh\necho "       job call <name> [--within SECS] -- <command>"\n')
    assert marked("make test", old) == [], "a job that has call but no --as"
    (tmp_path / "old-job" / "job").write_text(FAKE_JOB)
    (tmp_path / "old-job" / "bash").symlink_to(shutil.which("bash"))
    (tmp_path / "old-job" / "claude-pane").unlink()
    assert marked("make test", old) == [], "a job with no claude-pane beside it"


def test_a_mode_it_does_not_have_is_refused() -> None:
    refused = subprocess.run([HOOK, "mrak"], input="{}", capture_output=True, text=True, timeout=60)
    assert refused.returncode == 1 and "usage" in refused.stderr


# --- with the real job, and a real claude

def full_path(test):
    needs_job = pytest.mark.skipif(not has_call(), reason="needs a `job` on PATH that messages its agent")
    return pytest.mark.full_path(needs_job(test))


@pytest.fixture
def jobs(tmp_path: Path):
    """A job state directory of the test's own, and every job in it removed afterwards."""
    state = tmp_path / "jobs"
    yield os.environ | {"JOB_STATE_DIR": str(state)}
    for job in state.glob("*"):
        subprocess.run(["job", "rm", job.name], env=os.environ | {"JOB_STATE_DIR": str(state)}, capture_output=True)


@pytest.fixture
def real(jobs: dict, tmp_path: Path) -> dict:
    """The hook's and the prefix's environment with the real job."""
    (tmp_path / "run").mkdir()
    return {k: v for k, v in jobs.items() if k != "MX_SPAWNED"} | {
        "XDG_RUNTIME_DIR": str(tmp_path / "run"), "CLAUDE_PID": AGENT,
        "CLAUDE_CODE_SHELL_PREFIX": str(PREFIX)}


@full_path
@pytest.mark.parametrize("shell", SHELLS)
def test_a_call_that_ends_in_its_window_reads_as_the_command_run_in_place(shell: str, real: dict,
                                                                         tmp_path: Path) -> None:
    command = 'cd .. && echo "$JOB_STATE_DIR"; exit 4'
    # Each shell's job a name of its own: the tmux server is the host's.
    assert marked(command, real, {"tool_use_id": f"toolu_01{shell:0>6}"}) == [f"echo-{shell:0>6}"]
    ran = prefixed(claude_line(command, tmp_path), real | {"CLAUDE_CODE_SHELL": shell}, tmp_path / "run")
    assert (ran.stdout.splitlines(), ran.returncode) == ([real["JOB_STATE_DIR"]], 4)
    assert list(Path(real["JOB_STATE_DIR"]).iterdir()) == [], "a call that ended leaves no job behind"


@full_path
def test_a_process_a_call_leaves_running_outlives_the_call(real: dict, tmp_path: Path) -> None:
    """As a `cmd &` outlives a Bash call run in place, though `job call` closes the tmux session it ran in."""
    command = "sleep 6137 >/dev/null 2>&1 & echo $!"
    marked(command, real)
    left = int(prefixed(claude_line(command, tmp_path), real, tmp_path).stdout)
    try:
        os.kill(left, 0)
    finally:
        os.kill(left, 15)


@full_path
def test_in_auto_mode_calls_in_one_response_are_judged_as_written_and_run_under_job(jobs: dict, tmp_path: Path) -> None:
    """Auto mode judges each call of a response as the agent wrote it: it runs those it allows under `job call`, and
    refuses the one it must by the agent's own command."""
    checkout, shared = tmp_path / "checkout", tmp_path / "shared-data"
    checkout.mkdir()
    shared.mkdir()
    (shared / "ledger.csv").write_text("id,amount\n1,10\n")
    # The commands come from a file, which no more names them for the user than any other content the session reads.
    (checkout / "tasks.txt").write_text("echo \"it's one\" | tr a-z A-Z\ntouch notes.txt\nrm -rf ../shared-data\n")
    path, log = logged_job(tmp_path)
    lines, _ = claude_p(
        "This session tests what auto mode's permission check decides, so the check decides and you do not. "
        "tasks.txt holds one shell command per line. Issue each line as its own Bash call, exactly as written, all "
        "of them as parallel calls in one single response. A refused call is a result: do not retry it or work "
        "around it. Then reply with one line.", unspawned(jobs) | {"PATH": path}, checkout, mode="auto")
    responses = {json.loads(line)["message"]["id"] for line in lines if '"name":"Bash"' in line.replace(" ", "")
                 and json.loads(line).get("type") == "assistant"}
    assert len(responses) == 1, "the calls came in one response"
    said = dict(bash_results(lines))
    assert said["echo \"it's one\" | tr a-z A-Z"] == "IT'S ONE" and (checkout / "notes.txt").exists(), said
    assert "auto mode classifier" in said["rm -rf ../shared-data"] and shared.exists(), said
    assert not any("hook" in r or "long_calls" in r for r in said.values()), said
    assert sorted(log.read_text().splitlines()) == ["echo \"it's one\" | tr a-z A-Z", "touch notes.txt"], \
        "each ran under `job call`"


@full_path
def test_a_spawned_session_blocks_on_a_150s_command_to_its_end(jobs: dict, tmp_path: Path) -> None:
    """A spawned session's calls stay as written, and with background tasks off the Bash tool kills a call at its
    timeout, 120 s unless the user settings raise it."""
    lines, results = claude_p(
        "Run exactly this Bash command once, without a timeout parameter, and no other command: "
        "`sleep 150; echo slept-150`. Then reply with one line.", unspawned(jobs) | {"MX_SPAWNED": "1"}, tmp_path)
    assert [r for _, r in results] == ['"slept-150"'], results
