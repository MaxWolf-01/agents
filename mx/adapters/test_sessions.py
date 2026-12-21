"""Checks for `sessions`, the command that lists the sessions of every base harness, gives one a message, and says how to
start one. Run: make test, or pytest on this file.

What each adapter says is held beside it; `agy/test_agy_sessions.py` lists an agy session beside a Claude Code one.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

import base_harness

SESSIONS = Path(__file__).resolve().parent / "sessions"


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home with a Claude Code session in it, held by this process."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    for variable in ("CLAUDE_CONFIG_DIR", "ANTIGRAVITY_CONVERSATION_ID"):
        monkeypatch.delenv(variable, raising=False)
    (tmp_path / ".claude" / "sessions").mkdir(parents=True)
    (tmp_path / ".claude" / "sessions" / f"{os.getpid()}.json").write_text(json.dumps(
        {"pid": os.getpid(), "sessionId": "c-1", "name": "agents-46", "status": "idle", "cwd": "/srv/ledger", "tmux": "ledger:@3.%17"}))
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "claude").write_text("#!/bin/sh\necho '[{\"id\": \"b-1\", \"name\": \"fix tikz\", \"state\": \"blocked\"}]'\n")
    (tmp_path / "bin" / "claude").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    return tmp_path


def test_a_process_that_has_ended_is_nowhere() -> None:
    gone = subprocess.Popen(["true"])
    gone.wait()
    session = base_harness.placed(base_harness.LiveSession("a-2", Path("/"), "", gone.pid, "", "idle", 0))
    assert (session.cwd, session.pane) == (None, "")


def run(*args: str, text: str = "") -> subprocess.CompletedProcess:
    return subprocess.run([SESSIONS, *args], input=text, capture_output=True, text=True)


@pytest.fixture
def uv(monkeypatch: pytest.MonkeyPatch) -> None:
    """uv keeps its cache and its Pythons under HOME, which `host` moves."""
    for variable, what in (("UV_CACHE_DIR", "cache"), ("UV_PYTHON_INSTALL_DIR", "python")):
        monkeypatch.setenv(variable, subprocess.run(["uv", what, "dir"], capture_output=True, text=True, check=True).stdout.strip())


def test_the_command_reads_text_on_stdin_and_answers_json(uv: None, host: Path) -> None:
    assert json.loads(run("list").stdout) == [{"harness": "claude", "id": "c-1", "name": "agents-46", "state": "idle", "cwd": "/srv/ledger",
                                               "pid": os.getpid(), "pane": "%17", "background": False}]
    assert [(s["id"], s["background"]) for s in json.loads(run("list", "--background").stdout)] == [("c-1", False), ("b-1", True)]
    opened = json.loads(run("open", "--name", "board-fix", "--dir", str(host), text="--help; $(x)").stdout)
    assert (opened["argv"][0], opened["argv"][-1]) == ("claude", "--help; $(x)")
    assert "trust dialog" in opened["warning"]
    assert json.loads(run("one-shot", text="2 + 2?").stdout)["argv"][-1] == "2 + 2?"


def test_a_failure_is_said_on_stderr_and_answers_nothing(uv: None, host: Path) -> None:
    unknown = run("tell", "--pid", "1", "--sender", "hypervisor")
    assert (unknown.returncode, unknown.stdout, unknown.stderr) == (1, "", "no session runs as process 1\n")
    (host / "bin" / "claude").write_text("#!/bin/sh\necho 'not signed in' >&2; exit 3\n")
    failed = run("list", "--background")
    assert (failed.returncode, failed.stdout, failed.stderr) == (1, "", "claude agents --json failed: not signed in\n")
