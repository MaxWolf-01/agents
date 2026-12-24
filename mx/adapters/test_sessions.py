"""Checks for `sessions`, the command that lists the sessions of every base harness, gives one a message, and says how to
start one. Run: make test, or pytest on this file.

What each adapter says is held beside it; `agy/test_agy_sessions.py` lists an agy session beside a Claude Code one.
"""

import importlib.util
import io
import json
import os
import subprocess
import sys
from collections.abc import Callable
from importlib.machinery import SourceFileLoader
from pathlib import Path
from typing import NamedTuple

import pytest

import base_harness

SESSIONS = Path(__file__).resolve().parent / "sessions"
loader = SourceFileLoader("sessions", str(SESSIONS))
sessions = importlib.util.module_from_spec(importlib.util.spec_from_loader("sessions", loader))
loader.exec_module(sessions)


@pytest.fixture
def host(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home with a Claude Code session in it, held by this process."""
    (own_home / ".claude" / "sessions").mkdir(parents=True)
    (own_home / ".claude" / "sessions" / f"{os.getpid()}.json").write_text(json.dumps(
        {"pid": os.getpid(), "sessionId": "c-1", "name": "agents-46", "status": "idle", "cwd": "/srv/ledger", "tmux": "ledger:@3.%17"}))
    (own_home / "bin").mkdir()
    (own_home / "bin" / "claude").write_text("#!/bin/sh\necho '[{\"id\": \"b-1\", \"name\": \"fix tikz\", \"state\": \"blocked\"}]'\n")
    (own_home / "bin" / "claude").chmod(0o755)
    monkeypatch.setenv("PATH", f"{own_home / 'bin'}:{os.environ['PATH']}")
    return own_home


def test_a_process_that_has_ended_is_nowhere() -> None:
    gone = subprocess.Popen(["true"])
    gone.wait()
    session = base_harness.placed(base_harness.LiveSession("a-2", Path("/"), "", gone.pid, "", "idle", 0))
    assert (session.cwd, session.pane) == (None, "")


class Done(NamedTuple):
    returncode: int
    stdout: str
    stderr: str


@pytest.fixture
def run(host: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> Callable[..., Done]:
    """The command on the arguments given, with `text` on its stdin."""

    def call(*args: str, text: str = "") -> Done:
        monkeypatch.setattr(sys, "argv", ["sessions", *args])
        monkeypatch.setattr(sys, "stdin", io.StringIO(text))
        code = None
        try:
            sessions.main()
        except SystemExit as ended:
            code = ended.code
        out, err = capsys.readouterr()
        return Done(1, out, f"{err}{code}\n") if isinstance(code, str) else Done(code or 0, out, err)

    return call


def test_the_command_reads_text_on_stdin_and_answers_json(host: Path, run: Callable[..., Done]) -> None:
    listed = subprocess.run([SESSIONS, "list"], capture_output=True, text=True, check=True).stdout
    assert json.loads(listed) == [{"harness": "claude", "id": "c-1", "name": "agents-46", "state": "idle", "cwd": "/srv/ledger",
                                               "pid": os.getpid(), "pane": "%17", "background": False, "status": None}]
    base_harness.write_whole(base_harness.statuses() / "c-1.json", {"context": {"used": 40, "tokens": 9000}})
    assert json.loads(run("list").stdout)[0]["status"]["context"] == {"used": 40, "tokens": 9000}
    assert [(s["id"], s["background"], s["status"]) for s in json.loads(run("list", "--background").stdout)][1:] == [("b-1", True, None)]
    opened = json.loads(run("open", "--name", "board-fix", "--dir", str(host), "--model", "opus", "--effort", "high", text="--help; $(x)").stdout)
    assert opened["argv"] == ["claude", "--permission-mode", "bypassPermissions", "--name", "board-fix", "--model", "opus", "--effort", "high",
                              "--", "--help; $(x)"]
    assert "trust dialog" in opened["warning"]
    assert (opened["held"], opened["env"]) == ("instructions", {})


def test_a_one_shot_is_a_model_run_with_the_users_own_setup_judged_by_the_classifier(host: Path, run: Callable[..., Done]) -> None:
    (host / ".claude-work").mkdir()
    (host / "bin" / "claude").write_text(f"""#!/bin/sh
printf '%s\\n' "$@" "$CLAUDE_CONFIG_DIR" > {host}/argv
printf '{{"type": "result", "subtype": "success", "session_id": "s", "result": "%s"}}\\n' "$(cat)"
""")
    answer = json.loads(run("one-shot", "--model", "opus", "--effort", "low", "--account", "work").stdout)
    env = {k: v for k, v in (os.environ | answer["env"]).items() if v is not None} | {"MODEL_RUNS_LOG": str(host / "runs.jsonl")}
    ran = subprocess.run(answer["argv"], input="2 + 2?", env=env, cwd=host, capture_output=True, text=True)
    assert (answer["held"], ran.stdout, ran.stderr) == ("classifier", "2 + 2?\n", "")
    assert (host / "argv").read_text().splitlines() == [
        "-p", "--model", "opus", "--effort", "low", "--setting-sources", "user,project,local", "--permission-mode", "auto",
        "--verbose", "--output-format", "stream-json", str(host / ".claude-work")]
    assert json.loads((host / "runs.jsonl").read_text())["site"] == "one-shot"


def test_an_agy_one_shot_is_gated_or_on_an_isolated_host_or_refused(host: Path, run: Callable[..., Done]) -> None:
    """antigravity-cli-runs-mx#P3. What agy is started with on each is `model-runs`' own checks'."""
    gemini = ("--model", "gemini-4-neon")
    refused = run("one-shot", *gemini)
    assert (refused.returncode, refused.stdout) == (1, "") and "only its instructions would hold" in refused.stderr
    for half in (("--writes", str(host)), ("--command", "git log *")):
        assert "a gated one-shot takes" in run("one-shot", *gemini, *half).stderr
    gated = ("--writes", str(host), "--command", "git log *", "--command", "date")
    answer = json.loads(run("one-shot", *gemini, *gated).stdout)
    assert (answer["held"], answer["argv"][1:]) == ("gate", ["run", "--site", "one-shot", *gemini, "--inherit", "nothing", *gated])
    (host / "HOST.md").write_text("---\nisolated: true\n---\n")
    answer = json.loads(run("one-shot", *gemini).stdout)
    assert (answer["held"], answer["argv"][1:]) == ("isolated host", ["run", "--site", "one-shot", *gemini, "--inherit", "user", "--permissions", "skip"])


def test_an_account_the_base_harness_lacks_is_refused_by_name(host: Path, run: Callable[..., Done]) -> None:
    for command in (("open", "--name", "x", "--dir", str(host)), ("one-shot",)):
        refused = run(*command, "--model", "gemini-4-neon", "--account", "work")
        assert (refused.returncode, refused.stdout) == (1, "") and "agy has no account work on this host" in refused.stderr


def test_a_failure_is_said_on_stderr_and_answers_nothing(host: Path, run: Callable[..., Done]) -> None:
    unknown = run("tell", "--pid", "1", "--sender", "hypervisor")
    assert (unknown.returncode, unknown.stdout, unknown.stderr) == (1, "", "no session runs as process 1\n")
    (host / "bin" / "claude").write_text("#!/bin/sh\necho 'not signed in' >&2; exit 3\n")
    failed = run("list", "--background")
    assert (failed.returncode, failed.stdout, failed.stderr) == (1, "", "claude agents --json failed: not signed in\n")
