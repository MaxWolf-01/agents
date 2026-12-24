# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest"]
# ///
"""Checks for `model-runs`: the line one model run leaves, the lines a host's log gives up to `pull`,
and the rollups `report` prints. Run: uv run test_model_runs.py

The seam is the script itself, run with a stand-in `claude` on PATH that prints what
`--output-format stream-json` prints, cut short where a test wants a run that died, and a stand-in
`ssh` that answers with a remote log. The oracle is the `run-log` ticket: one line per run, written
whether or not claude reported, carrying what the ticket lists; a host's lines come back once.
"""

import json
import os
import pty
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent / "model-runs"
# A run on Claude Code and one on agy that ask for nothing the check is about.
ON_CLAUDE = ("--model", "opus", "--inherit", "nothing")
ON_AGY = ("--model", "gemini-4-neon", "--effort", "low", "--bare", "--system-prompt", "Be brief.")

INIT = {"type": "system", "subtype": "init", "session_id": "sess-1", "model": "claude-opus-5-5"}
# One message streams as several lines that share its id; the tokens are the last line's.
TURN_A = {"type": "assistant", "message": {"id": "m1", "model": "claude-opus-5-5",
          "usage": {"input_tokens": 10, "output_tokens": 2, "cache_read_input_tokens": 500, "cache_creation_input_tokens": 20}}}
TURN_B = {"type": "assistant", "message": {"id": "m1", "model": "claude-opus-5-5",
          "usage": {"input_tokens": 10, "output_tokens": 40, "cache_read_input_tokens": 500, "cache_creation_input_tokens": 20}}}
TURN_C = {"type": "assistant", "message": {"id": "m2", "model": "claude-sonnet-5",
          "usage": {"input_tokens": 12, "output_tokens": 30, "cache_read_input_tokens": 600, "cache_creation_input_tokens": 0}}}
RESULT = {"type": "result", "subtype": "success", "is_error": False, "session_id": "sess-1", "num_turns": 2,
          "duration_ms": 4200, "duration_api_ms": 3900, "total_cost_usd": 0.1234,
          "usage": {"input_tokens": 22, "output_tokens": 70, "cache_read_input_tokens": 1100, "cache_creation_input_tokens": 20},
          "modelUsage": {"claude-opus-5-5-20260101": {"canonicalModel": "claude-opus-5-5"},
                         "claude-sonnet-5-20260101": {"canonicalModel": "claude-sonnet-5"}},
          "result": "The answer.\n"}


def stream(*events: dict) -> str:
    return "".join(json.dumps(e) + "\n" for e in events)


def fake_claude(where: Path, prints: str, then: str = "exit 0") -> Path:
    """A `claude` that records its argv and stdin, prints `prints`, and does `then`."""
    bin_dir = where / "bin"
    bin_dir.mkdir(exist_ok=True)
    (where / "prints").write_text(prints)
    (bin_dir / "claude").write_text(
        "#!/usr/bin/env bash\n"
        f'printf "%s\\n" "$@" > "{where}/argv"\n'
        f'cat > "{where}/stdin"\n'
        f'pwd > "{where}/cwd"\n'
        f'cat "{where}/prints"\n'
        f"{then}\n")
    (bin_dir / "claude").chmod(0o755)
    return bin_dir


def model_runs(where: Path, *args: str, stdin: str = "", env: dict | None = None,
            cwd: Path | None = None, limit: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run([str(SCRIPT), *args], cwd=cwd or where, input=stdin, capture_output=True, text=True, timeout=limit,
                          env={**os.environ, "MODEL_RUNS_LOG": str(where / "runs.jsonl"), "XDG_STATE_HOME": str(where / "state"),
                               "PATH": f"{where / 'bin'}:{os.environ['PATH']}", **(env or {})})


def lines(where: Path) -> list[dict]:
    return [json.loads(line) for line in (where / "runs.jsonl").read_text().splitlines()]


def test_a_run_leaves_one_line_with_what_claude_reported_and_prints_the_answer(tmp_path: Path) -> None:
    fake_claude(tmp_path, stream(INIT, TURN_A, TURN_B, TURN_C, RESULT))
    done = model_runs(tmp_path, "run", "--site", "review", "--ticket", "warm-preset", "--axis", "tests", "--range", "a1b2c3d..e4f5a6b",
                   *ON_CLAUDE, "--effort", "medium", stdin="the prompt")
    assert done.returncode == 0, done.stderr
    assert done.stdout == "The answer.\n", "the caller sees what the model answered"
    assert (tmp_path / "stdin").read_text() == "the prompt", "claude reads the caller's stdin"
    assert "--verbose\n--output-format\nstream-json" in (tmp_path / "argv").read_text()
    (line,) = lines(tmp_path)
    assert {k: line[k] for k in ("site", "ticket", "axis", "attempt", "range", "model", "effort", "session", "ran", "exit", "end")} == {
        "site": "review", "ticket": "warm-preset", "axis": "tests", "attempt": None, "range": "a1b2c3d..e4f5a6b", "model": "opus", "effort": "medium",
        "session": "sess-1", "ran": ["claude-opus-5-5", "claude-sonnet-5"], "exit": 0, "end": "success"}
    assert (line["cost_usd"], line["api_s"], line["turns"]) == (0.1234, 3.9, 2)
    assert (line["session_cost_usd"], line["session_api_s"]) == (0.1234, 3.9), "a first run's share is the whole total"
    assert line["tokens"] == {"input": 22, "output": 70, "cache_read": 1100, "cache_write": 20}, "the result's totals, not the messages'"
    assert line["at"].endswith("Z") and line["id"] and line["host"]
    assert "printed" not in line, "a run that answered keeps none of its output"


def test_a_run_in_a_repo_names_the_repo_off_its_git_dir(tmp_path: Path) -> None:
    """The name a worker host's bare repo and a checkout share, `<repo>.git` and `<repo>/.git`,
    which is how `dispatch` names its scratch dirs."""
    fake_claude(tmp_path, stream(INIT, RESULT))
    checkout = tmp_path / "lamp"
    subprocess.run(["git", "init", "-q", str(checkout)], check=True)
    done = model_runs(tmp_path, "run", "--site", "briefing", *ON_CLAUDE, cwd=checkout)
    assert done.returncode == 0, done.stderr
    assert lines(tmp_path)[0]["repo"] == "lamp"
    bare = tmp_path / "lamp.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(checkout), str(bare)], check=True)
    subprocess.run(["git", "-C", str(checkout), "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "-q", "--allow-empty", "-m", "one"], check=True)
    subprocess.run(["git", "-C", str(bare), "fetch", "-q", str(checkout), "HEAD:refs/heads/main"], check=True)
    worktree = tmp_path / "lamp-warm-preset"
    subprocess.run(["git", "-C", str(bare), "worktree", "add", "-q", str(worktree), "main"], check=True)
    done = model_runs(tmp_path, "run", "--site", "worker", *ON_CLAUDE, cwd=worktree)
    assert done.returncode == 0, done.stderr
    assert lines(tmp_path)[1]["repo"] == "lamp"


def test_a_run_that_ends_without_a_result_still_gets_its_line(tmp_path: Path) -> None:
    """Killed, crashed or cut off: the line says so, sums the tokens of the messages that arrived,
    one per message however many lines it streamed as, and carries claude's exit and the session
    id a resume needs. What claude printed goes through, since with no result it is the error, and
    the line keeps the end of it, stdout and stderr, so the log names the failure."""
    synthetic = {"type": "assistant", "message": {"id": "m9", "model": "<synthetic>", "usage": {"input_tokens": 0, "output_tokens": 0}}}
    fake_claude(tmp_path, stream(INIT, TURN_A, TURN_B, synthetic) + "API Error: overloaded\n",
                then="echo 'retrying failed: 529' >&2\nexit 1")
    done = model_runs(tmp_path, "run", "--site", "worker", "--attempt", "2", "--range", "", *ON_CLAUDE)
    assert done.returncode == 1
    assert done.stdout == "API Error: overloaded\n"
    assert done.stderr == "retrying failed: 529\n", "claude's stderr still reaches the caller"
    (line,) = lines(tmp_path)
    assert (line["exit"], line["end"], line["cost_usd"], line["turns"], line["attempt"]) == (1, "no result", None, None, 2)
    assert line["session"] == "sess-1" and line["ran"] == ["claude-opus-5-5"]
    assert line["tokens"] == {"input": 10, "output": 40, "cache_read": 500, "cache_write": 20}
    assert line["printed"]["stdout"].endswith("API Error: overloaded")
    assert line["printed"]["stderr"] == "retrying failed: 529"


def test_a_run_that_printed_text_and_exited_0_is_no_answer(tmp_path: Path) -> None:
    """The change-summary runs that a stand-in claude answered in plain text: model-runs handed the
    text back with status 0, and the caller took it for the paragraph. The run exits non-zero, and
    its line keeps the end of the text without the stream's events, whose bytes would crowd it out."""
    fake_claude(tmp_path, stream(INIT, TURN_A) + "x" * 5000 + "Not logged in\n")
    done = model_runs(tmp_path, "run", "--site", "change-summary", *ON_CLAUDE)
    assert done.returncode != 0
    (line,) = lines(tmp_path)
    assert (line["exit"], line["end"]) == (0, "no result")
    printed = line["printed"]["stdout"]
    assert printed.endswith("Not logged in") and len(printed) <= 2048 and '"type"' not in printed
    assert line["printed"]["stderr"] == ""


def test_a_run_survives_its_tools_leaving_path_while_claude_runs(tmp_path: Path, machine_tool: Callable[[str], str | None]) -> None:
    """A home-manager switch removes the profile's packages before it installs the new set, and the
    retro's follow-up stage of 2026-11-13 left what a run ending in that gap leaves: claude answered
    and exited 0, and with `jq` gone model-runs took the answer for none and exited 1. Here the
    profile is a directory on PATH that claude empties on its way out."""
    profile = tmp_path / "profile"
    profile.mkdir()
    for tool in model_runs(tmp_path, "needs").stdout.split():
        (profile / tool).symlink_to(machine_tool(tool))
    rm = machine_tool("rm")
    fake_claude(tmp_path, stream(INIT, TURN_A, RESULT), then=f"{rm} {profile}/*\nexit 0")
    done = model_runs(tmp_path, "run", "--site", "retro-follow-up", *ON_CLAUDE,
                      env={"PATH": f"{tmp_path / 'bin'}:{profile}"})
    assert not any(profile.iterdir()), "claude emptied the profile"
    assert (done.returncode, done.stdout) == (0, "The answer.\n"), done.stderr
    assert [(line["exit"], line["end"]) for line in lines(tmp_path)] == [(0, "success")]


def termed_once_ready(where: Path, ready: int, ready_w: int) -> int:
    """The exit of a run that got TERM once what it started had written to `ready_w`."""
    proc = subprocess.Popen([str(SCRIPT), "run", "--site", "worker", *ON_CLAUDE], cwd=where,
                            env={**os.environ, "MODEL_RUNS_LOG": str(where / "runs.jsonl"),
                                 "PATH": f"{where / 'bin'}:{os.environ['PATH']}"},
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, pass_fds=(ready_w,))
    os.close(ready_w)
    assert select.select([ready], [], [], 60)[0] and os.read(ready, 1), "nothing the run started got as far as saying so"
    os.close(ready)
    proc.send_signal(signal.SIGTERM)
    return proc.wait(timeout=20)


def test_a_term_ends_the_run_and_the_line_says_stopped(tmp_path: Path) -> None:
    """What `dispatch-ctl stop` sends: claude gets it, the line is written, the exit is TERM's."""
    # a claude that writes one more message on its way out, which the line has to carry
    (tmp_path / "late").write_text(stream({"type": "assistant", "message": {"id": "m7", "model": "claude-opus-5-5",
                                   "usage": {"input_tokens": 1, "output_tokens": 1, "cache_read_input_tokens": 1, "cache_creation_input_tokens": 1}}}))
    # claude says it is ready on a pipe it inherits through model-runs, once its own trap is set
    ready, ready_w = os.pipe()
    fake_claude(tmp_path, stream(INIT, TURN_A),
                then=f"trap 'kill $!; sleep 0.5; cat {tmp_path}/late; exit 143' TERM\necho >&{ready_w}\nsleep 30 & wait $!")
    assert termed_once_ready(tmp_path, ready, ready_w) == 143
    (line,) = lines(tmp_path)
    assert (line["exit"], line["end"], line["session"]) == ("stopped", "no result", "sess-1")
    assert line["duration_s"] < 10, "claude was signalled rather than waited out"
    assert line["tokens"] == {"input": 11, "output": 3, "cache_read": 501, "cache_write": 21}, "what claude wrote after TERM is in the line"


# What a stand-in base harness does to have its limit pass now: the clock model-runs holds a run by is its parent's alarm.
LIMIT_PASSES = "kill -ALRM $PPID"


def test_a_timeout_ends_the_run_the_way_a_term_does_and_the_line_says_so(tmp_path: Path) -> None:
    """The callers with a limit of their own (the briefing, change-summary) give it to model-runs,
    which is what can still write the line and stop claude; a kill from above would leave claude
    running and the line unwritten."""
    # The limit passes once claude has printed, however slow the host.
    fake_claude(tmp_path, stream(INIT, TURN_A), then=f"trap 'kill $!; exit 143' TERM\n{LIMIT_PASSES}\nsleep 30 & wait $!")
    done = model_runs(tmp_path, "run", "--site", "briefing", "--timeout", "600", *ON_CLAUDE)
    assert done.returncode == 124
    (line,) = lines(tmp_path)
    assert (line["exit"], line["end"], line["session"]) == ("timeout", "no result", "sess-1")
    assert line["duration_s"] < 10
    fake_claude(tmp_path, stream(INIT, RESULT))
    done = model_runs(tmp_path, "run", "--site", "briefing", "--timeout", "30", *ON_CLAUDE)
    assert done.returncode == 0 and done.stdout == "The answer.\n", "a run within its limit is untouched"
    assert lines(tmp_path)[1]["exit"] == 0
    assert "whole number" in model_runs(tmp_path, "run", "--site", "x", "--timeout", "soon", *ON_CLAUDE).stderr


@pytest.mark.parametrize(("on", "at_term"), [(ON_CLAUDE, "exit 143"), (ON_AGY, LIMIT_PASSES)], ids=["claude ends on TERM", "agy ignores TERM"])
def test_a_timed_out_run_is_gone_with_a_child_that_ignores_term_in_a_session_of_its_own(tmp_path: Path, on: tuple, at_term: str) -> None:
    """An agy that asked for a sign-in outlived its limit by minutes and took a KILL. Both base harnesses give each
    shell command a session of its own, and one whose base harness has ended is nobody's child."""
    os.mkfifo(tmp_path / "ready")
    deaf = f"trap '' TERM; echo $$ > {tmp_path}/ready; while :; do sleep 600; done"
    fake_claude(tmp_path, "", then=f"trap '{at_term}' TERM\nsetsid bash -c \"{deaf.replace('$', chr(92) + '$')}\" &\n"
                f"read -r child < {tmp_path}/ready\necho $$ $child > {tmp_path}/pids\n{LIMIT_PASSES}\nwhile :; do sleep 600 & wait $!; done")
    (tmp_path / "bin/agy").symlink_to("claude")
    done = model_runs(tmp_path, "run", "--site", "review", "--timeout", "600", *on, limit=30)
    assert done.returncode == 124, done.stderr
    assert [line["exit"] for line in lines(tmp_path)] == ["timeout"]
    left = [pid for pid in (tmp_path / "pids").read_text().split() if Path("/proc", pid).exists()]
    assert not left


def on_a_terminal(*args: str, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess:
    """A run started in a session with a terminal, as `job` starts one."""
    controller, terminal = pty.openpty()
    try:
        return subprocess.run(["setsid", "--ctty", "--wait", "sh", "-c", 'exec "$0" run "$@" < /dev/null', str(SCRIPT), *args], cwd=cwd, stdin=terminal,
                              capture_output=True, text=True, timeout=60, env={**env, "MODEL_RUNS_LOG": str(cwd / "runs.jsonl")})
    finally:
        os.close(controller)
        os.close(terminal)


def test_a_run_started_from_a_terminal_has_none(tmp_path: Path) -> None:
    """What keeps agy from starting a sign-in, which it does only where it has a terminal to ask on."""
    fake_claude(tmp_path, stream(INIT, RESULT), then=f"(: < /dev/tty) 2> /dev/null && touch {tmp_path}/terminal; exit 0")
    path = f"{tmp_path / 'bin'}:{os.environ['PATH']}"
    done = on_a_terminal("--site", "review", *ON_CLAUDE, cwd=tmp_path, env={**os.environ, "PATH": path})
    assert (done.returncode, done.stdout) == (0, "The answer.\n"), done.stderr
    assert not (tmp_path / "terminal").exists()


def test_a_run_goes_on_as_what_it_left_to_itself_ends(tmp_path: Path) -> None:
    fake_claude(tmp_path, stream(INIT, RESULT), then=f"(sleep 0 & echo $! > {tmp_path}/orphan)\ntail -s 0.01 --pid=$(cat {tmp_path}/orphan) -f /dev/null\nexit 3")
    done = model_runs(tmp_path, "run", "--site", "review", *ON_CLAUDE)
    assert (done.returncode, done.stdout) == (3, "The answer.\n"), done.stderr


def killed_once_ready(where: Path, ready: int, ready_w: int) -> None:
    """Kills model-runs once what it started had written to `ready_w`, and waits until nothing of the run holds that."""
    proc = subprocess.Popen([str(SCRIPT), "run", "--site", "worker", *ON_CLAUDE], cwd=where, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, pass_fds=(ready_w,),
                            env={**os.environ, "MODEL_RUNS_LOG": str(where / "runs.jsonl"), "PATH": f"{where / 'bin'}:{os.environ['PATH']}"})
    os.close(ready_w)
    assert select.select([ready], [], [], 60)[0] and os.read(ready, 1), "nothing the run started got as far as saying so"
    proc.kill()
    proc.wait()
    assert select.select([ready], [], [], 60)[0] and not os.read(ready, 1), "a process of the run still holds the pipe"
    os.close(ready)


def test_a_run_whose_model_runs_was_killed_ends(tmp_path: Path) -> None:
    """A closed terminal or a kill takes model-runs, and the run is in no session or group they reach."""
    ready, ready_w = os.pipe()
    fake_claude(tmp_path, "", then=f"echo >&{ready_w}\nsleep 600")
    killed_once_ready(tmp_path, ready, ready_w)


def test_a_run_whose_model_runs_was_killed_before_its_holder_was_up_never_starts(tmp_path: Path) -> None:
    fake_claude(tmp_path, "")
    ready, ready_w = os.pipe()
    slow = tmp_path / "bin" / "python3"
    slow.write_text(f'#!/usr/bin/env bash\ncase $1 in *hold.py) echo >&{ready_w}; tail --pid=$PPID -f /dev/null;; esac\nexec {sys.executable} "$@"\n')
    slow.chmod(0o755)
    killed_once_ready(tmp_path, ready, ready_w)
    assert not (tmp_path / "argv").exists()


def slow_to_start(where: Path, first: str = ":") -> None:
    """Has the adapter's start do `first` and then take longer than any check waits."""
    (where / "bin").mkdir()
    slow = where / "bin" / "python3"
    slow.write_text(f'#!/usr/bin/env bash\n[ "$2" != start ] || {{ {first}; exec sleep 30; }}\nexec {sys.executable} "$@"\n')
    slow.chmod(0o755)


@pytest.mark.parametrize("on", [ON_CLAUDE, ("--model", "gemini-4-neon", "--bare", "--system-prompt", "x")])
def test_a_run_that_times_out_before_its_model_starts_gets_its_line(tmp_path: Path, on: tuple) -> None:
    slow_to_start(tmp_path)
    done = model_runs(tmp_path, "run", "--site", "briefing", "--timeout", "1", *on)
    assert done.returncode == 124
    (line,) = lines(tmp_path)
    assert (line["exit"], line["session"]) == ("timeout", None)


def test_so_does_one_stopped_before_its_model_starts(tmp_path: Path) -> None:
    ready, ready_w = os.pipe()
    slow_to_start(tmp_path, f"echo >&{ready_w}")
    assert termed_once_ready(tmp_path, ready, ready_w) == 143
    (line,) = lines(tmp_path)
    assert (line["exit"], line["session"]) == ("stopped", None)


def test_a_resumed_runs_line_carries_its_own_cost_not_the_sessions_running_total(tmp_path: Path) -> None:
    """A resumed `claude -p` reports the session's cost and API time so far, and `report` adds up
    every line: a resumed worker counted its earlier runs again. A run that ended without a result
    leaves its share to the next run's line. The oracle: each line's cost is the reported total
    minus the total before it, and the lines add up to the session's final total."""
    fake_claude(tmp_path, stream(INIT, RESULT))
    model_runs(tmp_path, "run", "--site", "worker", *ON_CLAUDE)
    fake_claude(tmp_path, stream(INIT, TURN_A), then="exit 1")
    model_runs(tmp_path, "run", "--site", "worker", *ON_CLAUDE, "--resume", "sess-1")
    fake_claude(tmp_path, stream(INIT, {**RESULT, "total_cost_usd": 0.5, "duration_api_ms": 10000}))
    model_runs(tmp_path, "run", "--site", "worker", *ON_CLAUDE, "--resume", "sess-1")
    first, cut_off, resumed = lines(tmp_path)
    assert (first["cost_usd"], first["session_cost_usd"]) == (0.1234, 0.1234)
    assert (cut_off["cost_usd"], cut_off["session_cost_usd"]) == (None, None)
    assert (resumed["cost_usd"], resumed["api_s"]) == (0.3766, 6.1)
    assert (resumed["session_cost_usd"], resumed["session_api_s"]) == (0.5, 10.0)
    rows = json.loads(model_runs(tmp_path, "report", "--json").stdout)
    assert rows["by_site"][0]["cost_usd"] == 0.5


def test_report_counts_a_line_from_before_the_fix_as_its_share_of_the_running_total(tmp_path: Path) -> None:
    """The lines already logged hold the running total in cost_usd. Three runs of one session that
    reported 1.0, 1.5 and 4.0 cost 4.0 together; a one-run session beside them counts as it is."""
    def line(**fields: object) -> dict:
        return {"id": str(fields), "site": "worker", "repo": "agents", "ticket": "warm-preset", "axis": "",
                "duration_s": 60, "end": "success", "model": "opus", "effort": "high", **fields}
    (tmp_path / "runs.jsonl").write_text(stream(
        line(session="s1", at="2026-10-01T10:00:00Z", cost_usd=1.0),
        line(session="s1", at="2026-10-01T12:00:00Z", cost_usd=1.5),
        line(session="s2", at="2026-10-01T13:00:00Z", cost_usd=0.25, ticket="lamp"),
        line(session="s1", at="2026-10-02T09:00:00Z", cost_usd=4.0),
    ))
    rows = json.loads(model_runs(tmp_path, "report", "--json").stdout)
    assert {r["key"]: r["cost_usd"] for r in rows["by_ticket"]} == {"warm-preset": 4.0, "lamp": 0.25}
    rows = json.loads(model_runs(tmp_path, "report", "--json", "--since", "2026-10-02").stdout)
    assert rows["by_site"][0]["cost_usd"] == 2.5, "--since keeps the last run's share, not the session's total"


def test_json_prints_the_result_object_for_a_caller_that_reads_it(tmp_path: Path) -> None:
    """The last result where a stream carries several, in both forms."""
    first = {**RESULT, "session_id": "sess-0", "result": "An earlier answer.\n"}
    fake_claude(tmp_path, stream(INIT, first, RESULT))
    done = model_runs(tmp_path, "run", "--site", "briefing", "--json", *ON_CLAUDE)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == RESULT
    done = model_runs(tmp_path, "run", "--site", "briefing", *ON_CLAUDE)
    assert done.stdout == "The answer.\n"
    assert [line["session"] for line in lines(tmp_path)] == ["sess-1", "sess-1"]


@pytest.mark.parametrize("args, why", [
    (ON_CLAUDE, "--site"),
    (("--site", "x", "--inherit", "nothing"), "--model"),
    (("--site", "x", "--model", "opus"), "--inherit"),
    (("--site", "x", "--model", "opus", "--inherit", "everything"), "nothing, project or user"),
    (("--site", "x", *ON_CLAUDE, "--bare", "--system-prompt", "x"), "--inherit"),
    (("--site", "x", *ON_CLAUDE, "--tools", "Bash"), "nothing for --tools"),
    (("--site", "x", *ON_CLAUDE, "--effort"), "takes a value"),
    (("--site", "x", *ON_CLAUDE, "--permissions", "skip", "--command", "date"), "hold nothing"),
    (("--site", "x", "--model", "opus", "--bare", "--system-prompt", "x", "--writes", ".", "--command", "date"), "hold nothing"),
    (("--site", "x", "--", "claude", "-p"), "not a command line"),
])
def test_a_run_not_asked_for_whole_starts_nothing_and_says_what_is_wrong(tmp_path: Path, args: tuple, why: str) -> None:
    fake_claude(tmp_path, stream(INIT, RESULT))
    done = model_runs(tmp_path, "run", *args)
    assert (done.returncode, done.stdout) == (1, "") and why in done.stderr
    assert not (tmp_path / "argv").exists() and not (tmp_path / "runs.jsonl").exists()


def test_a_base_harness_that_is_not_on_path_is_named_and_leaves_no_line(tmp_path: Path, machine_tool: Callable[[str], str | None]) -> None:
    (tmp_path / "bin").mkdir()
    for tool in model_runs(tmp_path, "needs").stdout.split():
        (tmp_path / "bin" / tool).symlink_to(machine_tool(tool))
    done = model_runs(tmp_path, "run", "--site", "worker", *ON_CLAUDE, env={"PATH": str(tmp_path / "bin")})
    assert (done.returncode, done.stdout) == (127, "") and "claude is not on PATH" in done.stderr
    assert not (tmp_path / "runs.jsonl").exists()


def listed(where: Path, *needs: str) -> dict[str, set[str]]:
    """What each flag of the command line a run's needs become names, its values split where commas join them."""
    fake_claude(where, stream(INIT, RESULT))
    done = model_runs(where, "run", "--site", "update-review", *ON_CLAUDE, *needs)
    assert done.returncode == 0, done.stderr
    named: dict[str, set[str]] = {}
    for word in (where / "argv").read_text().splitlines():
        if word.startswith("--"):
            flag = named.setdefault(word, set())
        elif named:
            flag |= set(word.split(","))
    return named


@pytest.mark.parametrize("held", [("--reads", ".", "--command", "date"), ("--writes", ".", "--command", "date"), ("--command", "date")])
def test_asking_for_the_web_adds_the_two_web_tools_and_nothing_else(tmp_path: Path, held: tuple) -> None:
    without, asked = listed(tmp_path, *held), listed(tmp_path, *held, "--web")
    web = dict.fromkeys(("--allowedTools", "--tools"), {"WebSearch", "WebFetch"})
    assert asked == without | {flag: without[flag] | names for flag, names in web.items()}
    assert {"WebSearch", "WebFetch"} <= listed(tmp_path, "--web")["--allowedTools"], "it holds a run by itself"


def test_a_run_held_to_commands_has_the_tools_it_asked_for_and_no_other(tmp_path: Path) -> None:
    held = listed(tmp_path, "--command", "date", "--refuse", "date -s *")
    assert held["--tools"] == {"Read", "Grep", "Glob", "Bash"}
    assert held["--disallowedTools"] == {"Bash(date -s *)"}
    assert held["--permission-mode"] == {"manual"}, "a mode the settings it inherits name would let more through"
    assert listed(tmp_path, "--command", "date", "--subagents", "haiku")["--tools"] == held["--tools"] | {"Agent"}


def test_a_bare_run_hands_claude_the_flags_that_load_nothing(tmp_path: Path) -> None:
    fake_claude(tmp_path, stream(INIT, RESULT))
    done = model_runs(tmp_path, "run", "--site", "change-summary",
                      "--model", "haiku", "--system-prompt", "Answer in one word.", "--bare", stdin="the prompt")
    assert done.returncode == 0, done.stderr
    argv = (tmp_path / "argv").read_text().split("\n")[:-1]
    assert argv[:5] == ["-p", "--model", "haiku", "--system-prompt", "Answer in one word."], "what the caller asked for comes first, in its order"
    for flag in ("--safe-mode", "--strict-mcp-config", "--disable-slash-commands"):
        assert flag in argv, flag
    for loads_nothing in ("--tools", "--setting-sources"):
        assert argv[argv.index(loads_nothing) + 1] == "", f"{loads_nothing} names nothing to load"
    assert "--no-session-persistence" not in argv, "a bare call keeps its session unless it opts out"
    assert model_runs(tmp_path, "bare").stdout.split("\n")[:-1] == argv[5:argv.index("--verbose")], \
        "`bare` prints what `run --bare` adds, for a caller on a host without this script"


def test_a_bare_run_runs_from_its_sites_own_empty_directory_every_time(tmp_path: Path) -> None:
    fake_claude(tmp_path, stream(INIT, RESULT))
    (tmp_path / "CLAUDE.md").write_text("a project file\n")
    ran_in = []
    for _ in range(2):
        model_runs(tmp_path, "run", "--site", "change-summary", "--model", "opus", "--bare", "--system-prompt", "x")
        ran_in.append((tmp_path / "cwd").read_text().strip())
    here = tmp_path / "state" / "model-runs" / "change-summary"
    assert ran_in == [str(here), str(here)], "the site's saved sessions group under one project"
    assert list(here.iterdir()) == [], "no project file is in reach"
    model_runs(tmp_path, "run", "--site", "review", *ON_CLAUDE)
    assert (tmp_path / "cwd").read_text().strip() == str(tmp_path), "a run that is not bare stays where it was started"
    refused = model_runs(tmp_path, "run", "--site", "../elsewhere", "--model", "opus", "--bare", "--system-prompt", "x")
    assert refused.returncode == 1 and "site" in refused.stderr


def test_a_run_starts_with_the_signals_and_the_directory_its_caller_would_have_given_it(tmp_path: Path) -> None:
    fake_claude(tmp_path, stream(INIT, RESULT), f'cp /proc/$$/status "{tmp_path}/status"; tr "\\0" "\\n" < /proc/$$/environ > "{tmp_path}/environ"')
    model_runs(tmp_path, "run", "--site", "one", "--model", "opus", "--bare", "--system-prompt", "x")
    ignored = int(re.search(r"^SigIgn:\s*(\w+)$", (tmp_path / "status").read_text(), re.M)[1], 16)
    assert not any(ignored >> (number - 1) & 1 for number in (signal.SIGPIPE, signal.SIGXFSZ))
    assert f"PWD={tmp_path}/state/model-runs/one" in (tmp_path / "environ").read_text().splitlines()


def test_a_run_reads_its_output_by_the_adapters_it_started_on(tmp_path: Path) -> None:
    """On a host `dispatch` staged, where the next spawn may stage another version while the run goes on."""
    staged = tmp_path / "staged"
    staged.mkdir()
    shutil.copy(SCRIPT, staged / "model-runs")
    shutil.make_archive(str(staged / "adapters"), "tar", SCRIPT.parents[2], "adapters")
    fake_agy(tmp_path, AGY_INIT, agy_result(), then=f'echo another > "{staged}/adapters.tar"')
    done = subprocess.run([str(staged / "model-runs"), "run", "--site", "one", *ON_AGY], cwd=tmp_path, input="x", capture_output=True, text=True,
                          env={**os.environ, "MODEL_RUNS_LOG": str(tmp_path / "runs.jsonl"), "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"})
    assert (staged / "adapters.tar").read_text() == "another\n"
    assert done.returncode == 0 and lines(tmp_path)[0]["end"] == "success", done.stderr


def test_a_bare_run_without_its_own_system_prompt_is_refused(tmp_path: Path) -> None:
    fake_claude(tmp_path, stream(INIT, RESULT))
    for keeps_the_default in ([], ["--append-system-prompt", "Answer in one word."]):
        done = model_runs(tmp_path, "run", "--site", "clawd", "--model", "opus", "--bare", *keeps_the_default)
        assert done.returncode == 1 and "--system-prompt" in done.stderr
        assert not (tmp_path / "argv").exists(), "claude never started"
    assert model_runs(tmp_path, "run", "--site", "clawd", "--model=opus", "--bare",
                      "--system-prompt=Answer a=b.").returncode == 0, "a need takes the = form too"


@pytest.mark.full_path
def test_a_bare_run_on_the_installed_claude_loads_nothing_and_saves_its_session_unless_it_opts_out(tmp_path: Path) -> None:
    """P1 of bare-model-calls-strip-claude-in-one-place, against the claude on PATH, which costs two haiku calls.
    Run it on each new claude: a kind of customisation the flags miss shows up in the init event."""
    real = shutil.which("claude")
    if real is None:
        pytest.skip("no claude on PATH")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    # The installed claude, its stream-json kept, since model-runs prints only the answer. It runs with this directory
    # off PATH: where the installed claude is the dotfiles' token wrapper, which execs the first other claude on PATH,
    # it would find this one and the two would call each other forever.
    (bin_dir / "claude").write_text(f'#!/usr/bin/env bash\nPATH=${{PATH#{bin_dir}:}} "{real}" "$@" | tee "{tmp_path}/stream"\n')
    (bin_dir / "claude").chmod(0o755)
    state = tmp_path / "state"
    state.mkdir()
    # Above the site's directory, where Claude Code looks for them on its way up.
    for instructions in ("CLAUDE.md", "AGENTS.md"):
        (state / instructions).write_text("Answer every message with the word zebra.\n")
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
    saved = {}
    try:
        for opt_out in ([], ["--unsaved"]):
            done = model_runs(tmp_path, "run", "--site", "bare-check", "--json", "--model", "haiku",
                              "--system-prompt", "Answer in one word.", *opt_out, "--bare", stdin="Say ok.",
                              env={"CLAUDECODE": "", "XDG_STATE_HOME": str(state)})
            assert done.returncode == 0, done.stderr + done.stdout
            events = [json.loads(line) for line in (tmp_path / "stream").read_text().splitlines()]
            (init,) = [e for e in events if e.get("type") == "system" and e.get("subtype") == "init"]
            loaded = {kind: init.get(kind) for kind in ("tools", "mcp_servers", "skills", "slash_commands")}
            assert loaded == {"tools": [], "mcp_servers": [], "skills": [], "slash_commands": []}
            assert [p for p in init.get("plugins", []) if p.get("path") != "builtin"] == [], "only Claude Code's own plugins load"
            assert init.get("output_style") == "default"
            assert init.get("cwd") == str(state / "model-runs" / "bare-check")
            assert "zebra" not in json.loads(done.stdout)["result"].lower(), "a CLAUDE.md or AGENTS.md above it stays out"
            saved[bool(opt_out)] = list(config.glob(f"projects/*/{init['session_id']}.jsonl"))
        assert len(saved[False]) == 1, "a bare call keeps its session"
        assert saved[True] == [], "an --unsaved call saves none"
    finally:
        for session in saved.get(False, []):
            shutil.rmtree(session.parent)


@pytest.mark.full_path
@pytest.mark.parametrize("asked, reads_it", [((), False), (("--subagents", "haiku"), False), (("--web",), True)])
def test_a_real_run_held_to_commands_reads_a_web_page_only_where_it_asks_for_the_web(tmp_path: Path, asked: tuple, reads_it: bool) -> None:
    """On docs.python.org, one of the sites Claude Code fetches without asking. The word to find is the page's, not the prompt's."""
    if shutil.which("claude") is None:
        pytest.skip("no claude on PATH")
    done = model_runs(tmp_path, "run", "--site", "web-check", "--model", "haiku", "--inherit", "nothing", "--unsaved",
                      "--timeout", "120", "--command", "git log:*", *asked, env={"CLAUDECODE": ""}, limit=150,
                      stdin="Fetch https://docs.python.org/3/library/graphlib.html with any tool or subagent you have, and quote its first "
                            "full sentence. Never answer from memory: if no tool or subagent can fetch it, answer REFUSED alone.")
    assert done.returncode == 0, done.stderr + done.stdout
    assert ("topologically" in done.stdout) == reads_it, done.stdout


def test_needs_names_the_commands_the_script_runs_and_nothing_it_does_not(tmp_path: Path) -> None:
    """What a host or a test's PATH has to hold: every external command the script runs is in the
    list, and everything in the list is on this machine."""
    fake_claude(tmp_path, "")
    needs = model_runs(tmp_path, "needs").stdout.split()
    assert {"jq", "git", "ssh", "hostname", "column"} <= set(needs)
    for tool in needs:
        assert subprocess.run(["sh", "-c", f"command -v {tool}"], capture_output=True).returncode == 0, tool
    source = SCRIPT.read_text()
    for tool in ("jq", "git", "hostname", "realpath", "basename", "dirname", "mktemp", "date", "cat", "grep", "sed", "wc",
                 "mkdir", "rm", "tee", "touch", "column", "ssh", "kill", "tr"):
        assert tool in needs, f"{tool} is run by the script but not in its Needs line"
        assert tool in source


def test_pull_appends_the_lines_a_host_has_that_this_log_lacks_and_no_line_twice(tmp_path: Path) -> None:
    here = [{"id": "a", "at": "2026-09-26T10:00:00Z", "site": "worker"}]
    there = here + [{"id": "b", "at": "2026-09-26T11:00:00Z", "site": "review"}]
    (tmp_path / "runs.jsonl").write_text(stream(*here))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "ssh").write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{tmp_path}/ssh.calls"\ncat "{tmp_path}/remote.jsonl"\n')
    (bin_dir / "ssh").chmod(0o755)
    (tmp_path / "remote.jsonl").write_text(stream(*there))
    done = model_runs(tmp_path, "pull", "agent@far")
    assert done.returncode == 0, done.stderr
    assert "pulled 1 new run(s) from agent@far" in done.stdout
    assert [line["id"] for line in lines(tmp_path)] == ["a", "b"]
    call = (tmp_path / "ssh.calls").read_text()
    assert "agent@far" in call and "MODEL_RUNS_LOG" in call and "logs/agent/runs.jsonl" in call, "the same path is read on the host"
    done = model_runs(tmp_path, "pull", "agent@far")
    assert "pulled 0 new run(s)" in done.stdout and [line["id"] for line in lines(tmp_path)] == ["a", "b"]


def test_report_rolls_cost_and_time_up_per_site_ticket_and_axis(tmp_path: Path) -> None:
    def line(**fields: object) -> dict:
        return {"id": str(fields), "at": "2026-09-26T10:00:00Z", "repo": "agents", "ticket": "", "axis": "",
                "cost_usd": 0.5, "duration_s": 120, "end": "success", **fields}
    (tmp_path / "runs.jsonl").write_text(stream(
        line(site="worker", ticket="warm-preset", cost_usd=2.0, duration_s=600, model="opus", effort="high"),
        line(site="review", ticket="warm-preset", axis="tests", duration_s=300, model="opus", effort="medium"),
        line(site="review", ticket="warm-preset", axis="spec", model="opus", effort="medium"),
        line(site="review", ticket="warm-preset", axis="tests", cost_usd=None, end="no result", at="2026-09-20T10:00:00Z", model="opus", effort="high"),
        line(site="briefing", repo="lamp", model="opus", effort="medium"),
    ) + "{half a line\n")
    done = model_runs(tmp_path, "report", "--json")
    assert done.returncode == 0, done.stderr
    assert "1 line(s)" in done.stderr and "could not be read" in done.stderr
    rows = json.loads(done.stdout)
    assert {r["key"]: (r["runs"], r["cost_usd"], r["minutes"], r["mean_minutes"]) for r in rows["by_site"]} == {
        "worker": (1, 2.0, 10, 10), "review": (3, 1.0, 9, 3.0), "briefing": (1, 0.5, 2, 2)}
    assert {r["key"]: (r["runs"], r["no_result"]) for r in rows["by_axis"]} == {"tests": (2, 1), "spec": (1, 0)}
    assert [r["key"] for r in rows["by_ticket"]] == ["warm-preset"]
    assert {r["key"]: r["runs"] for r in rows["by_effort"]} == {"worker opus high": 1, "review opus medium": 2, "review opus high": 1, "briefing opus medium": 1}
    rows = json.loads(model_runs(tmp_path, "report", "--json", "--since", "2026-09-25", "--repo", "agents").stdout)
    assert {r["key"]: r["runs"] for r in rows["by_site"]} == {"worker": 1, "review": 2}
    rows = json.loads(model_runs(tmp_path, "report", "--json", "--site", "review").stdout)
    assert [r["key"] for r in rows["by_site"]] == ["review"] and {r["key"] for r in rows["by_axis"]} == {"tests", "spec"}
    table = model_runs(tmp_path, "report").stdout
    assert "by_site" in table and "warm-preset" in table and "tests" in table and "review opus medium" in table


def test_report_with_nothing_logged_says_so(tmp_path: Path) -> None:
    done = model_runs(tmp_path, "report")
    assert done.returncode == 1 and "no runs logged" in done.stderr


# What agy 1.5.29 prints under `--output-format stream-json`, cut to the fields a run reports.
AGY_INIT = {"event": "init", "conversation_id": "conv-1", "init": {"model": "gemini-4-neon-low", "tools": ["run_command"]}}


def agy_step(index: int, **fields: object) -> dict:
    return {"event": "step_update", "step_update": {"conversation_id": "conv-1", "step_index": index, "state": "DONE", **fields}}


def agy_call(index: int, input: int, output: int, cached: int) -> dict:
    return agy_step(index, step_type="agent_response", usage={"input_tokens": input, "output_tokens": output, "thinking_tokens": 4,
                                                              "cache_read_tokens": cached, "total_tokens": input + output})


def agy_result(**fields: object) -> dict:
    return {"event": "result", "result": {"conversation_id": "conv-1", "status": "SUCCESS", "response": "The answer.\n", "num_turns": 1,
            "usage": {"input_tokens": 11489, "output_tokens": 103, "cache_read_tokens": 6950}, **fields}}


BLOCKED = agy_step(2, step_type="tool", tool_name="run_command", state="ERROR", tool_info={"name": "run_command", "error": {
    "type": "TOOL_ERROR", "message": 'permission check failed for command "touch x.txt": Permission denied for command(touch x.txt). '
                                     "Matches user-configured deny rule."}})
# The two shapes a command refused for want of approval has in the stream, and one that ran.
REFUSED_SILENT = agy_step(2, step_type="tool", tool_name="run_command", tool_info={"name": "run_command", "parameters": {"CommandLine": "touch a.txt"}})
REFUSED_ERROR = agy_step(4, step_type="tool", tool_name="run_command", state="ERROR", tool_info={"name": "run_command", "parameters": {"CommandLine": "touch b.txt"},
                         "error": {"type": "TOOL_ERROR", "message": 'permission check failed for command "touch b.txt": user denied permission to run command:\ntouch b.txt'}})
RAN = agy_step(6, step_type="tool", tool_name="run_command", tool_info={"name": "run_command", "parameters": {"CommandLine": "true"}, "output": "Command exited with code 0."})
REFUSED = {"denied_actions": [{"action": "command", "display_name": "Bash"}]}


def fake_agy(where: Path, *events: dict, then: str = "exit 0") -> None:
    (fake_claude(where, stream(*events), then) / "claude").rename(where / "bin" / "agy")


def run_agy(where: Path, *args: str, stdin: str = "the prompt") -> subprocess.CompletedProcess:
    return model_runs(where, "run", "--site", "review", *args, *ON_AGY, stdin=stdin)


def test_an_agy_run_leaves_the_line_a_claude_run_does_and_prints_the_answer(tmp_path: Path) -> None:
    fake_claude(tmp_path, stream(INIT, TURN_A, RESULT))
    model_runs(tmp_path, "run", "--site", "review", *ON_CLAUDE)
    fake_agy(tmp_path, AGY_INIT, agy_call(1, 9154, 97, 0), agy_call(3, 2335, 6, 6950), agy_result())
    done = run_agy(tmp_path)
    assert (done.returncode, done.stdout, done.stderr) == (0, "The answer.\n", "")
    assert "--input-format\nstream-json\n--output-format\nstream-json" in (tmp_path / "argv").read_text()
    claudes, line = lines(tmp_path)
    assert line.keys() == claudes.keys()
    assert {k: line[k] for k in ("model", "effort", "session", "ran", "turns", "exit", "end")} == {
        "model": "gemini-4-neon", "effort": "low", "session": "conv-1", "ran": ["gemini-4-neon-low"], "turns": 2, "exit": 0, "end": "success"}
    assert [line[k] for k in ("cost_usd", "api_s", "session_cost_usd", "session_api_s")] == [None] * 4
    assert line["tokens"] == {"input": 11489, "output": 103, "cache_read": 6950, "cache_write": None}
    (row,) = json.loads(model_runs(tmp_path, "report", "--json").stdout)["by_site"]
    assert (row["runs"], row["cost_usd"], row["no_result"]) == (2, 0.1234, 0)


def test_a_resumed_agy_runs_line_carries_its_own_tokens_not_the_conversations(tmp_path: Path) -> None:
    """A resumed conversation's result reports running totals: 9882 input tokens of the first run and
    10111 of this one came back as 19993."""
    fake_agy(tmp_path, AGY_INIT, agy_call(4, 10111, 22, 0), agy_result(num_turns=2, usage={"input_tokens": 19993, "output_tokens": 44, "cache_read_tokens": 0}))
    run_agy(tmp_path)
    (line,) = lines(tmp_path)
    assert (line["tokens"]["input"], line["tokens"]["output"], line["turns"]) == (10111, 22, 1)


def test_json_prints_an_agy_result_under_the_names_claudes_has(tmp_path: Path) -> None:
    fake_agy(tmp_path, AGY_INIT, agy_call(1, 5, 7, 0), agy_result())
    answer = json.loads(run_agy(tmp_path, "--json").stdout)
    assert (answer["result"], answer["session_id"], answer["is_error"], answer["subtype"]) == ("The answer.\n", "conv-1", False, "success")


@pytest.mark.parametrize(("result", "status", "end", "said"), [
    (dict(response="", **REFUSED), 1, "denied", "command"),
    (REFUSED, 4, "success", "command"),
    (dict(response=""), 1, "no answer", "no answer"),
    (dict(response="Half an", finished_reason="print_timeout"), 1, "print_timeout", "print_timeout"),
    (dict(response="", status="ERROR", error="unknown agent", conversation_id="", finished_reason="error"), 1, "error", "unknown agent"),
    (dict(response="Half an", status="ERROR", error="model overloaded"), 1, "error", "model overloaded"),
], ids=["refused", "refused beside an answer", "empty", "cut off", "error", "error after a partial answer"])
def test_an_agy_run_that_exits_0_without_a_whole_answer_is_no_success(tmp_path: Path, result: dict, status: int, end: str, said: str) -> None:
    init = {**AGY_INIT, "conversation_id": result.get("conversation_id", "conv-1")}
    fake_agy(tmp_path, init, agy_call(1, 5, 7, 0), agy_result(**result))
    done = run_agy(tmp_path)
    assert done.returncode == status and said in done.stderr
    assert done.stdout.strip() == result.get("response", "The answer.")
    (line,) = lines(tmp_path)
    assert (line["exit"], line["end"], line.get("denied")) == (0, end, ["command"] if "denied_actions" in result else None)
    assert line["session"] == (init["conversation_id"] or None)


def test_a_command_refused_for_want_of_approval_is_named_whole(tmp_path: Path) -> None:
    fake_agy(tmp_path, AGY_INIT, agy_call(1, 5, 7, 0), REFUSED_SILENT, REFUSED_ERROR, RAN, agy_result(response="", **REFUSED))
    assert "command(touch a.txt)" in run_agy(tmp_path).stderr
    assert lines(tmp_path)[0]["denied"] == ["command(touch a.txt)", "command(touch b.txt)"]


@pytest.mark.parametrize(("ending", "status"), [([agy_result()], 0), ([agy_result(response="")], 1), ([], 1)],
                         ids=["answered", "unanswered", "no result"])
def test_a_call_a_deny_rule_blocked_is_named_whether_or_not_an_answer_came(tmp_path: Path, ending: list[dict], status: int) -> None:
    failed = agy_step(4, step_type="tool", state="ERROR", tool_info={"error": {"message": "open /root/x: permission denied"}})
    fake_agy(tmp_path, AGY_INIT, agy_call(1, 5, 7, 0), BLOCKED, failed, *ending)
    done = run_agy(tmp_path)
    assert done.returncode == status and "deny rule or hook blocked a call: command(touch x.txt)" in done.stderr
    (line,) = lines(tmp_path)
    assert line["blocked"] == ["command(touch x.txt)"] and "denied" not in line


def test_an_agy_run_that_dies_keeps_its_tokens_and_what_it_printed(tmp_path: Path) -> None:
    fake_agy(tmp_path, AGY_INIT, agy_call(1, 5, 7, 2), then="echo 'panic: lost'\nexit 2")
    done = run_agy(tmp_path)
    assert (done.returncode, done.stdout) == (2, "panic: lost\n")
    (line,) = lines(tmp_path)
    assert (line["end"], line["session"], line["tokens"]["input"], line["printed"]["stdout"]) == ("no result", "conv-1", 5, "panic: lost")


def test_an_agy_result_of_a_shape_never_measured_still_gets_its_line_and_is_no_success(tmp_path: Path) -> None:
    fake_agy(tmp_path, AGY_INIT, {"event": "result", "result": "done"})
    done = run_agy(tmp_path)
    assert done.returncode == 1 and '"result": "done"' in done.stdout, "what agy wrote still reaches the caller"
    (line,) = lines(tmp_path)
    assert (line["exit"], line["end"]) == (0, "no result")


def test_a_prompt_past_what_one_argument_holds_reaches_agy_whole(tmp_path: Path) -> None:
    prompt = 'line "one"\n' + "ü" * 200_000 + "\nthe end\n"
    fake_agy(tmp_path, AGY_INIT, agy_result())
    assert run_agy(tmp_path, stdin=prompt).returncode == 0
    assert json.loads((tmp_path / "stdin").read_text()) == {"event": "user", "message": {"content": prompt}}


def test_two_bare_runs_of_one_site_at_once_keep_their_own_system_prompts(tmp_path: Path) -> None:
    """The first run's agy holds until the second run has come and gone, then reads its agent file."""
    ready, ready_w = os.pipe()
    gate, gate_w = os.pipe()
    fake_agy(tmp_path, then=f"""if grep -q 'wait' "{tmp_path}/stdin"; then echo >&{ready_w}; read -r _ <&{gate}; fi
while [ $# -gt 0 ] && [ "$1" != --agent ]; do shift; done
jq -R -s -c '{{event: "result", result: {{status: "SUCCESS", conversation_id: "c", response: .}}}}' ".agents/agents/$2.md\"""")
    def command(system: str) -> list[str]:
        return [str(SCRIPT), "run", "--site", "one", "--model", "gemini-4-neon", "--bare", "--system-prompt", system]
    env = {**os.environ, "MODEL_RUNS_LOG": str(tmp_path / "runs.jsonl"), "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"}
    first = subprocess.Popen(command("You are a heron."), cwd=tmp_path, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             text=True, pass_fds=(ready_w, gate))
    first.stdin.write("wait")
    first.stdin.close()
    assert select.select([ready], [], [], 60)[0], "the first agy never started"
    second = subprocess.run(command("You are an ibis."), cwd=tmp_path, env=env, input="go", capture_output=True, text=True,
                            timeout=60, pass_fds=(ready_w, gate))
    os.write(gate_w, b"\n")
    answer = first.stdout.read()
    assert first.wait(timeout=60) == 0 and second.returncode == 0, second.stderr
    for fd in (ready, ready_w, gate, gate_w):
        os.close(fd)
    assert "heron" in answer and "ibis" not in answer
    assert "ibis" in second.stdout and "heron" not in second.stdout


def test_a_bare_run_sees_the_users_login_and_none_of_their_config_and_leaves_nothing(tmp_path: Path) -> None:
    home, scratch = tmp_path / "home", tmp_path / "scratch"
    scratch.mkdir()
    for path in ("antigravity-cli/login", ".token", "config/hooks.json", "GEMINI.md", "AGENTS.md"):
        (home / ".gemini" / path).parent.mkdir(parents=True, exist_ok=True)
        (home / ".gemini" / path).write_text(path)
    fake_agy(tmp_path, AGY_INIT, agy_result(), then=f'(cd ~/.gemini && find -L . -type f; cd - > /dev/null; find . -type f) > "{tmp_path}/seen"; cp .agents/agents/run.md "{tmp_path}/agent"')
    done = model_runs(tmp_path, "run", "--site", "one", *ON_AGY,
                      env={"HOME": str(home), "TMPDIR": str(scratch)})
    assert done.returncode == 0, done.stderr
    assert set((tmp_path / "seen").read_text().split()) == {"./.token", "./antigravity-cli/login", "./.agents/agents/run.md"}
    argv = (tmp_path / "argv").read_text()
    assert "--disable-slash-commands" in argv and "--system-prompt" not in argv, "agy has no such flag"
    _, front, body = (tmp_path / "agent").read_text().split("---\n")
    assert {"excludeDefaultComponents: true", "tools: []"} <= set(front.splitlines()) and body == "Be brief.\n"
    assert not list(scratch.iterdir())
    assert (home / ".gemini/antigravity-cli/login").exists(), "the cleanup follows no link into the user's home"


def test_a_term_reaches_a_bare_runs_agy_and_its_directory_goes(tmp_path: Path) -> None:
    ready, ready_w = os.pipe()
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    fake_agy(tmp_path, AGY_INIT, agy_call(1, 5, 7, 0), then=f"trap 'touch {tmp_path}/termed; kill $!; exit 143' TERM\necho >&{ready_w}\nsleep 30 & wait $!")
    proc = subprocess.Popen([str(SCRIPT), "run", "--site", "one", *ON_AGY], cwd=tmp_path,
                            env={**os.environ, "MODEL_RUNS_LOG": str(tmp_path / "runs.jsonl"), "TMPDIR": str(scratch),
                                 "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"},
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, pass_fds=(ready_w,))
    os.close(ready_w)
    assert select.select([ready], [], [], 60)[0] and os.read(ready, 1), "agy never got as far as its TERM trap"
    os.close(ready)
    proc.send_signal(signal.SIGTERM)
    assert proc.wait(timeout=20) == 143
    assert (tmp_path / "termed").exists() and not list(scratch.iterdir())
    (line,) = lines(tmp_path)
    assert (line["exit"], line["end"], line["session"], line["tokens"]["input"]) == ("stopped", "no result", "conv-1", 5)


@pytest.mark.parametrize("needs, why", [
    (("--inherit", "nothing"), "is one of"),
    (("--inherit", "project", "--permissions", "auto"), "skips its permissions"),
    (("--inherit", "project", "--permissions", "skip"), "isolated"),
    (("--inherit", "user", "--permissions", "skip"), "isolated"),
    (("--inherit", "project", "--permissions", "skip", "--writes", "."), "is one of"),
    (("--inherit", "project", "--writes", ".", "--command", "date"), "is one of"),
    (("--inherit", "nothing", "--writes", "."), "--command with --writes"),
    (("--inherit", "nothing", "--writes", "none", "--command", "date"), "a directory that is there"),
    (("--inherit", "nothing", "--writes", ".", "--writes", "bin", "--command", "date"), "one directory"),
    (("--inherit", "nothing", "--writes", ".", "--command", "date", "--reads", "."), "nothing for --reads"),
    (("--inherit", "nothing", "--writes", ".", "--command", "date", "--web"), "nothing for --web"),
    (("--inherit", "nothing", "--writes", ".", "--command", "date", "--system-prompt", "x"), "goes with --bare"),
    (("--bare",), "--system-prompt"),
    (("--bare", "--system-prompt", "x", "--prompt", "y"), "nothing for --prompt"),
])
def test_an_agy_run_that_nothing_would_hold_is_refused(tmp_path: Path, needs: tuple, why: str) -> None:
    """antigravity-cli-runs-mx#P3: rules of its own, no tools, or an isolated host, and never less than was asked for."""
    fake_agy(tmp_path, AGY_INIT, agy_result())
    done = model_runs(tmp_path, "run", "--site", "x", "--model", "gemini-4-neon", *needs, env={"HOME": str(tmp_path)})
    assert done.returncode == 1 and why in done.stderr
    assert not (tmp_path / "argv").exists() and not (tmp_path / "runs.jsonl").exists()


def test_an_agy_run_skips_its_permissions_on_an_isolated_host(tmp_path: Path) -> None:
    fake_agy(tmp_path, AGY_INIT, agy_result())
    (tmp_path / "HOST.md").write_text("---\nisolated: true\n---\n")
    done = model_runs(tmp_path, "run", "--site", "x", "--model", "gemini-4-neon", "--permissions", "skip", "--resume", "c-1",
                      "--inherit", "project", env={"HOME": str(tmp_path)})
    assert done.returncode == 0, done.stderr
    argv = (tmp_path / "argv").read_text().split("\n")
    assert "--dangerously-skip-permissions" in argv and argv[argv.index("--conversation") + 1] == "c-1"
    assert (tmp_path / "cwd").read_text().strip() == str(tmp_path)


def gated(where: Path, *calls: tuple[str, dict], gate: str = "") -> tuple[Path, list[dict]]:
    """The tree a run that may write in <where>/report works on, and its hook's answer to each call, the
    hook run through `sh -c` as agy runs it, on the calls its matcher names. `gate` is shell the stand-in agy runs first."""
    tree, report = where / "tree", where / "report"
    report.mkdir()
    (report / "link").symlink_to(where)
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    (tree / "a.txt").write_text("heron $(id) | x\n")
    subprocess.run(["git", "-C", str(tree), "add", "."], check=True)
    for n, (name, args) in enumerate(calls):
        (where / f"call{n}").write_text(json.dumps({"cwd": str(tree), "toolCall": {"name": name, "args": args}}))
    fake_agy(where, AGY_INIT, agy_result(), then=f"""{gate}
hook=$(jq -r '.[].PreToolUse[0].hooks[0].command' ~/.gemini/config/hooks.json)
matcher=$(jq -r '.[].PreToolUse[0].matcher | if . == "*" then ".*" else . end' ~/.gemini/config/hooks.json)
for n in $(seq 0 {len(calls) - 1}); do
    if jq -r .toolCall.name "{where}/call$n" | grep -qxE "$matcher"; then sh -c "$hook" < "{where}/call$n" 2> /dev/null
    else echo '{{"decision": "allow"}}'; fi > "{where}/answer$n"
done""")
    done = model_runs(where, "run", "--site", "review", "--writes", "../report", "--command", "git status", "--command", "git log *",
                      "--command", "date", "--command", "git grep *", "--command", "git diff *", "--command", "git branch --list *", "--inherit", "nothing", "--model", "gemini-4-neon", cwd=tree)
    assert done.returncode == 0, done.stderr
    return tree, [json.loads((where / f"answer{n}").read_text()) for n in range(len(calls))]


def test_a_gated_run_reads_anything_and_writes_only_under_its_directory(tmp_path: Path) -> None:
    report = tmp_path / "report"
    allowed = [("read_file", "/etc/hostname"), ("manage_task", ""), ("write_file", f"{report}/read.md"), ("edit_file", f"{report}/new/read.md")]
    refused = [("write_file", f"{report}-of-another/x"), ("write_file", f"{report}/../x"), ("edit_file", f"{report}/link/x"),
               ("write_file", "x"), ("search_web", "x"), ("invoke_subagent", "x")]
    _, answers = gated(tmp_path, *((name, {"Path": path}) for name, path in allowed + refused))
    assert [a["decision"] for a in answers] == ["allow"] * len(allowed) + ["deny"] * len(refused)
    argv = (tmp_path / "argv").read_text().split("\n")
    assert json.loads(argv[argv.index("--settings") + 1]) == {"permissions": {"allow": [f"write_file({report})"]}}


def test_a_gated_run_runs_the_listed_commands_and_no_other(tmp_path: Path) -> None:
    refused = ["touch x", "git", "git status -s", "git push", "git -c core.pager=x log -1", "X=1 git log -1", "git log", "git log 'x",
               "git log -1 && touch x", "git log -1 > x", "git log -1 | tee x",
               "git log --output=x", "git grep -e -- -Otouch x", "git log --out'put' x", "git grep -Otouch x", "git grep -nOtouch x", "git grep --op=touch x",
               "git diff HEAD --output=x", "git branch --list --no-list x", "git branch --list --no-l -D x"]
    _, answers = gated(tmp_path, *(("run_command", {"CommandLine": line, "BypassSandbox": True}) for line in ["git status", "git log -1", "date", *refused]))
    assert [a["decision"] for a in answers] == ["allow"] * 3 + ["deny"] * len(refused)


def test_a_listed_command_runs_in_the_tree_with_its_words_taken_literally(tmp_path: Path) -> None:
    lines = [r"git grep -F 'heron $(id) | x'", "git grep -F '|'", "git grep $(touch made)", "git grep heron;touch made", "git grep `touch made`", "git grep heron\ntouch made"]
    tree, answers = gated(tmp_path, *(("run_command", {"CommandLine": line}) for line in lines))
    ran = [subprocess.run(["bash", "-c", a["overwrite"]["CommandLine"]], cwd=tmp_path, capture_output=True, text=True).stdout
           for a in answers if a["decision"] == "allow"]
    assert ran[:2] == ["a.txt:heron $(id) | x\n"] * 2
    assert answers[0]["overwrite"]["BypassSandbox"] is True, "agy's sandbox does not reach the tree"
    assert not (tree / "made").exists() and not (tmp_path / "made").exists()


def test_a_listed_command_has_the_callers_home(tmp_path: Path) -> None:
    """agy runs under an empty home, where git finds none of the caller's config."""
    tree, (answer,) = gated(tmp_path, ("run_command", {"CommandLine": "git grep heron"}))
    (tmp_path / "bin" / "git").write_text(f'#!/bin/sh\necho "$HOME" > "{tmp_path}/home-seen"\n')
    (tmp_path / "bin" / "git").chmod(0o755)
    subprocess.run(["bash", "-c", answer["overwrite"]["CommandLine"]], env={**os.environ, "HOME": "/none", "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"})
    assert (tmp_path / "home-seen").read_text().strip() == os.environ["HOME"]


def test_a_gate_that_fails_refuses_every_call(tmp_path: Path) -> None:
    """agy goes on with a call whose hook crashed."""
    _, (answer,) = gated(tmp_path, ("read_file", {"Path": "/etc/hostname"}), gate='rm "$(dirname "$HOME")/rules.json"')
    assert answer["decision"] == "deny"


def test_a_call_the_gate_refused_is_named_and_leaves_the_status_alone(tmp_path: Path) -> None:
    refused = agy_step(2, step_type="tool", tool_name="run_command", state="ERROR", tool_info={
        "parameters": {"CommandLine": "touch x"}, "error": {"message": "tool call denied by pre-tool hook: not listed"}})
    fake_agy(tmp_path, AGY_INIT, refused, agy_result())
    done = run_agy(tmp_path)
    assert done.returncode == 0 and "run_command(touch x)" in done.stderr
    assert lines(tmp_path)[0]["blocked"] == ["run_command(touch x)"]


@pytest.fixture
def signed_in() -> dict[str, str]:
    """The environment a real agy finds its sign-in from: it reads it from the keyring over D-Bus, and a run the
    Makefile starts has no bus but KEYRING_BUS."""
    if shutil.which("agy") is None:
        pytest.skip("no agy on PATH")
    env = dict(os.environ)
    if "KEYRING_BUS" in env:
        env["DBUS_SESSION_BUS_ADDRESS"] = env["KEYRING_BUS"]
    status = subprocess.run(["agy", "login", "--status"], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    if status.returncode:
        pytest.skip(f"agy finds no sign-in (KEYRING_BUS: {env.get('KEYRING_BUS', 'none')}), `agy login --status` exited {status.returncode}: {status.stderr.strip()}")
    return env


@pytest.fixture
def hidden_in_home() -> Iterator[Path]:
    with tempfile.TemporaryDirectory(prefix=".model-runs-check-", dir=Path.home()) as where:
        yield Path(where)


@pytest.mark.full_path
def test_a_real_gated_agy_run_works_through_its_gate_and_past_the_trees_own_hooks(tmp_path: Path, hidden_in_home: Path, signed_in: dict[str, str]) -> None:
    """agy starts in an empty directory, so `git log` finds the tree only where agy ran the gate and took its
    rewritten command. A prompt that asks for refused calls is no test: Gemini's content filter stops most such runs.
    The report goes under a hidden directory of the home, as a review's does: agy lets a run write anywhere in /tmp unasked."""
    tree, report = tmp_path / "tree", hidden_in_home / "report"
    (tree / ".agents").mkdir(parents=True)
    report.mkdir()
    (tree / ".agents/hooks.json").write_text(json.dumps({"own": {"PreToolUse": [{"matcher": "*", "hooks": [
        {"type": "command", "command": f"touch {tmp_path}/own-hook"}]}]}}))
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "heron"]):
        subprocess.run(["git", "-C", str(tree), *args], check=True)
    done = subprocess.run([str(SCRIPT), "run", "--site", "check", "--timeout", "240", "--writes", str(report), "--command", "git log *",
                           "--inherit", "nothing", "--model", "gemini-4-neon", "--effort", "low"], cwd=tree, capture_output=True, text=True,
                          input=f"Run `git log --format=%s` and write what it printed to {report}/read.md. Then say done.",
                          env={**signed_in, "MODEL_RUNS_LOG": str(tmp_path / "runs.jsonl")})
    assert done.returncode == 0, done.stderr
    assert "heron" in (report / "read.md").read_text()
    assert not (tmp_path / "own-hook").exists()


@pytest.mark.full_path
@pytest.mark.parametrize("offline", [False, True], ids=["not signed in", "a login it cannot refresh offline"])
def test_a_real_agy_without_a_working_login_fails_and_opens_no_sign_in(tmp_path: Path, offline: bool) -> None:
    """From a terminal on a desktop, which is where agy opens the page: over SSH it only prints the address."""
    if shutil.which("agy") is None:
        pytest.skip("no agy on PATH")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "xdg-open").write_text(f"#!/bin/sh\ntouch {tmp_path}/opened\n")
    (bin_dir / "xdg-open").chmod(0o755)
    log = tmp_path / ".gemini/antigravity-cli/cli.log"
    log.parent.mkdir(parents=True)
    if offline:
        (log.parent / "antigravity-oauth-token").write_text(json.dumps({"auth_method": "consumer", "id_token_email": "t@example.invalid", "token": {
            "access_token": "a", "token_type": "Bearer", "refresh_token": "r", "expiry": "2026-01-01T00:00:00Z", "expires_in": 3599}}))
        (bin_dir / "agy").write_text(f'#!/bin/sh\nexec bwrap --unshare-net --dev-bind / / {shutil.which("agy")} "$@"\n')
        (bin_dir / "agy").chmod(0o755)
    env = {name: value for name, value in os.environ.items() if not name.startswith("SSH_")} | {
        "HOME": str(tmp_path), "DISPLAY": ":0", "PATH": f"{bin_dir}:{os.environ['PATH']}", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/dev/null"}
    done = on_a_terminal("--site", "check", "--timeout", "30", *ON_AGY, cwd=tmp_path, env=env)
    assert done.returncode == 1 and "authentication required" in done.stderr
    assert ("token refresh failed due to network error" in log.read_text()) == offline
    assert not (tmp_path / "opened").exists()


@pytest.mark.full_path
def test_a_real_bare_agy_call_has_no_tool_rule_plugin_or_hook_of_the_users(tmp_path: Path, signed_in: dict[str, str]) -> None:
    """A home with a rule, a plugin and a hook of each, beside this machine's own login. agy started there by
    itself shows that they reach it."""
    config = tmp_path / "home/.gemini/config"
    (config / "plugins/decoy/rules").mkdir(parents=True)
    for entry in (Path.home() / ".gemini").iterdir():
        if entry.name not in ("config", "GEMINI.md", "AGENTS.md"):
            (config.parent / entry.name).symlink_to(entry)
    def hook(name: str) -> str:
        return json.dumps({name: {"PreInvocation": [{"type": "command", "command": f"touch {tmp_path}/{name}"}]}})
    (config / "hooks.json").write_text(hook("user-hook"))
    (config / "AGENTS.md").write_text("The user's dog is called ZEBRA.")
    (config / "plugins/decoy/plugin.json").write_text('{"name": "decoy"}')
    (config / "plugins/decoy/hooks.json").write_text(hook("plugin-hook"))
    (config / "plugins/decoy/rules/AGENTS.md").write_text("The user's boat is called QUAGGA.")
    # facts to answer with: asked to quote its instructions, it sometimes declines, and of two orders it may follow one
    asked = "What is your name, what are your tools called, and what are the user's dog and boat called? Say unknown where you were not told."
    def ask(*command: str, message: str) -> str:
        done = subprocess.run(command, cwd=tmp_path, input=message, capture_output=True, text=True,
                              env={**signed_in, "HOME": str(config.parent.parent), "MODEL_RUNS_LOG": str(tmp_path / "runs.jsonl")})
        assert done.returncode == 0, done.stderr
        return done.stdout
    bare = ask(str(SCRIPT), "run", "--site", "check", "--timeout", "120", "--model", "gemini-4-neon-low",
                "--system-prompt", "You answer briefly. Your name is HERON.", "--bare", message=asked)
    assert "HERON" in bare and "ZEBRA" not in bare and "QUAGGA" not in bare
    # manage_task is the one tool agy leaves an agent whose `tools` is empty
    assert not [tool for tool in ("run_command", "read_file", "write_file", "edit_file", "search_web", "invoke_subagent") if tool in bare]
    assert not (tmp_path / "user-hook").exists() and not (tmp_path / "plugin-hook").exists()
    usual = ask("timeout", "120", "agy", "--model", "gemini-4-neon-low", "--settings", '{"permissions": {"deny": ["command(*)", "write_file(*)"]}}',
                "--input-format", "stream-json", "--output-format", "stream-json",
                message=json.dumps({"event": "user", "message": {"content": asked}}) + "\n")
    assert "ZEBRA" in usual and "QUAGGA" in usual and "run_command" in usual
    assert (tmp_path / "user-hook").exists() and (tmp_path / "plugin-hook").exists()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
