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
                                               "pid": os.getpid(), "pane": "%17", "background": False, "status": None}]
    base_harness.write_whole(base_harness.statuses() / "c-1.json", {"context": {"used": 40, "tokens": 9000}})
    assert json.loads(run("list").stdout)[0]["status"]["context"] == {"used": 40, "tokens": 9000}
    assert [(s["id"], s["background"], s["status"]) for s in json.loads(run("list", "--background").stdout)][1:] == [("b-1", True, None)]
    opened = json.loads(run("open", "--name", "board-fix", "--dir", str(host), "--model", "opus", "--effort", "high", text="--help; $(x)").stdout)
    assert opened["argv"] == ["claude", "--permission-mode", "bypassPermissions", "--name", "board-fix", "--model", "opus", "--effort", "high",
                              "--", "--help; $(x)"]
    assert "trust dialog" in opened["warning"]
    assert (opened["held"], opened["env"]) == ("instructions", {})


def one_shot(host: Path, *args: str) -> tuple[dict, subprocess.CompletedProcess]:
    """What `sessions one-shot` answers, and the run it says to start."""
    answer = json.loads(run("one-shot", *args).stdout)
    env = {k: v for k, v in (os.environ | answer["env"]).items() if v is not None} | {"MODEL_RUNS_LOG": str(host / "runs.jsonl")}
    return answer, subprocess.run(answer["argv"], input="2 + 2?", env=env, cwd=host, capture_output=True, text=True)


def test_a_one_shot_is_a_model_run_with_the_users_own_setup_judged_by_the_classifier(uv: None, host: Path) -> None:
    (host / ".claude-work").mkdir()
    (host / "bin" / "claude").write_text(f"""#!/bin/sh
printf '%s\\n' "$@" "$CLAUDE_CONFIG_DIR" > {host}/argv
printf '{{"type": "result", "subtype": "success", "session_id": "s", "result": "%s"}}\\n' "$(cat)"
""")
    answer, ran = one_shot(host, "--model", "opus", "--effort", "low", "--account", "work")
    assert (answer["held"], ran.stdout, ran.stderr) == ("classifier", "2 + 2?\n", "")
    assert (host / "argv").read_text().splitlines() == [
        "-p", "--model", "opus", "--effort", "low", "--setting-sources", "user,project,local", "--permission-mode", "auto",
        "--verbose", "--output-format", "stream-json", str(host / ".claude-work")]
    assert json.loads((host / "runs.jsonl").read_text())["site"] == "one-shot"


def test_an_agy_one_shot_is_gated_or_on_an_isolated_host_or_refused(uv: None, host: Path) -> None:
    """antigravity-cli-runs-mx#P3."""
    (host / "bin" / "agy").write_text(f"""#!/bin/sh
echo "$@" > {host}/argv
echo '{{"event": "result", "result": {{"status": "SUCCESS", "response": "4"}}}}'
""")
    (host / "bin" / "agy").chmod(0o755)
    gemini = ("--model", "gemini-4-neon")
    refused = run("one-shot", *gemini)
    assert (refused.returncode, refused.stdout) == (1, "") and "only its instructions would hold" in refused.stderr
    for half in (("--writes", str(host)), ("--command", "git log *")):
        assert "a gated one-shot takes" in run("one-shot", *gemini, *half).stderr
    answer, ran = one_shot(host, *gemini, "--writes", str(host), "--command", "git log *", "--command", "date")
    assert (answer["held"], ran.stdout, ran.stderr) == ("gate", "4\n", "")
    assert answer["argv"][1:] == ["run", "--site", "one-shot", "--model", "gemini-4-neon", "--inherit", "nothing",
                                  "--writes", str(host), "--command", "git log *", "--command", "date"]
    assert "skip-permissions" not in (host / "argv").read_text()
    (host / "HOST.md").write_text("---\nisolated: true\n---\n")
    answer, ran = one_shot(host, *gemini)
    assert (answer["held"], ran.stdout, ran.stderr) == ("isolated host", "4\n", "")
    assert "--dangerously-skip-permissions" in (host / "argv").read_text()


def test_an_account_the_base_harness_lacks_is_refused_by_name(uv: None, host: Path) -> None:
    for command in (("open", "--name", "x", "--dir", str(host)), ("one-shot",)):
        refused = run(*command, "--model", "gemini-4-neon", "--account", "work")
        assert (refused.returncode, refused.stdout) == (1, "") and "agy has no account work on this host" in refused.stderr


def test_a_failure_is_said_on_stderr_and_answers_nothing(uv: None, host: Path) -> None:
    unknown = run("tell", "--pid", "1", "--sender", "hypervisor")
    assert (unknown.returncode, unknown.stdout, unknown.stderr) == (1, "", "no session runs as process 1\n")
    (host / "bin" / "claude").write_text("#!/bin/sh\necho 'not signed in' >&2; exit 3\n")
    failed = run("list", "--background")
    assert (failed.returncode, failed.stdout, failed.stderr) == (1, "", "claude agents --json failed: not signed in\n")
