"""A real `claude -p` session running this checkout's mx plugin, for the hooks' full-path checks."""

import json
import os
import shutil
import subprocess
import tempfile
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

import base_harness

MX = Path(__file__).resolve().parent.parent
CONFIG = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))


def job_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, awaited: Callable[..., None]) -> Iterator[Path]:
    """The state directory of the jobs a test starts, on a tmux server of the test's own: a server several tests share
    belongs to the one that started it, and ends with it. Afterwards every job is removed, and what the test started
    is waited for: a session whose pane closed still runs its SessionEnd hooks."""
    state = tmp_path / "jobs"
    state.mkdir()
    sockets = tempfile.mkdtemp(prefix="jobs-")  # tmp_path is too long for a socket's path
    for name in ("TMUX", "TMUX_PANE", "JOB_TMUX_SOCKET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TMUX_TMPDIR", sockets)
    monkeypatch.setenv("JOB_STATE_DIR", str(state))
    # `job` finds `session-message` on the PATH the session was started with, where the dotfiles' zsh/exports puts mx's
    # bin/; the plugin's own reaches only the inside of a call.
    monkeypatch.setenv("PATH", f"{MX / 'bin'}:{os.environ['PATH']}")
    yield state
    for job in state.glob("*"):
        subprocess.run(["job", "rm", job.name], capture_output=True)
    try:
        awaited(within=20)
    finally:
        shutil.rmtree(sockets)


def claude_p(prompt: str, env: dict, cwd: Path,
             mode: str = "bypassPermissions") -> tuple[list[str], list[tuple[int, str]]]:
    """A `claude -p` session on this checkout's mx plugin and the env of the user settings (claude/settings.json), as
    a session the user starts has them: its transcript's lines, and each tool result with the line it is on."""
    session = str(uuid.uuid4())
    ran = subprocess.run(
        ["claude", "-p", "--setting-sources", "", "--strict-mcp-config", "--plugin-dir", str(MX),
         "--settings", json.dumps({"env": settings_env()}), "--permission-mode", mode, "--model", "sonnet",
         "--session-id", session, prompt],
        capture_output=True, text=True, env=env, cwd=cwd, timeout=600, stdin=subprocess.DEVNULL)
    assert ran.returncode == 0, ran.stderr
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
    lines = next(config.glob(f"projects/*/{session}.jsonl")).read_text().splitlines()
    results = [(at, json.dumps(block.get("content"))) for at, line in enumerate(lines)
               for block in (json.loads(line).get("message") or {}).get("content") or []
               if isinstance(block, dict) and block.get("type") == "tool_result"]
    return lines, results


def settings_env() -> dict:
    """The env of the user settings, with the shell they name where this host has it, and bash where it has none: the
    settings name the shell by a path on max's machines."""
    env = json.loads((MX.parent / "claude" / "settings.json").read_text())["env"]
    return env | {"CLAUDE_CODE_SHELL": str(claude_shell() or "bash")}


def claude_shell() -> Path | None:
    """Claude Code's shell that moves a long Bash call to `job`: the one $CLAUDE_CODE_SHELL names, else the dotfiles'."""
    shell = Path(os.environ.get("CLAUDE_CODE_SHELL") or Path.home() / ".dotfiles/bin/claude-shell/bash")
    return shell if shell.parent.name == "claude-shell" and shell.exists() else None


def unspawned(env: dict) -> dict:
    return {k: v for k, v in env.items() if k not in {"CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "MX_SPAWNED"}}


def bash_results(lines: list[str]) -> list[tuple[str, str]]:
    """Each Bash call's command as the agent wrote it, and its result's text."""
    blocks = [block for line in lines for block in (json.loads(line).get("message") or {}).get("content") or []
              if isinstance(block, dict)]
    results = {b["tool_use_id"]: b["content"] for b in blocks if b.get("type") == "tool_result"}
    def text(content) -> str:
        return content if isinstance(content, str) else "".join(part.get("text", "") for part in content or [])
    return [(b["input"].get("command"), text(results.get(b["id"]))) for b in blocks
            if b.get("type") == "tool_use" and b["name"] == "Bash"]


def logged_job(tmp_path: Path) -> tuple[str, Path]:
    """A PATH whose `job` is the one on PATH with the command each `job call` names (its --as) noted in a log, and
    that log."""
    real = Path(shutil.which("job"))
    (tmp_path / "logged").mkdir()
    log = tmp_path / "logged" / "calls"
    (tmp_path / "logged" / "job").write_text(
        f'#!/bin/sh\n[ "$1" = call ] && for a; do [ "$as" = 1 ] && printf \'%s\\n\' "$a" >> {log}; '
        f'[ "$a" = --as ] && as=1 || as=; done\nexec {real} "$@"\n')
    (tmp_path / "logged" / "job").chmod(0o755)
    return f"{tmp_path / 'logged'}:{os.environ['PATH']}", log


class Session:
    """An interactive Claude Code session in a pane of a tmux server of its own, typed into as its user would."""

    def __init__(self, cwd: Path, jobs: Path, *flags: str, env: dict | None = None) -> None:
        self.cwd, self.jobs, self.flags = cwd, jobs, flags
        self.socket = f"jm-{uuid.uuid4().hex[:8]}"
        self.session = str(uuid.uuid4())
        self.panes = base_harness.terminal(CONFIG, lambda command, *args, given=None: subprocess.run(
            ["tmux", "-L", self.socket, command, *args], input=given, capture_output=True, text=True, timeout=10))
        # What a session running these checks set for itself, its entrypoint (`sdk-cli` for `claude -p`) included,
        # stays out: the session started here is a terminal's.
        self.env = {k: v for k, v in os.environ.items() if k not in {"CLAUDECODE", "CLAUDE_PID", "MX_SPAWNED", "TMUX",
                    "TMUX_PANE", "AI_AGENT"} and not (k.startswith("CLAUDE_CODE_") and k != "CLAUDE_CODE_OAUTH_TOKEN")}
        # Claude Code keeps its state, the finished onboarding in it, in another file where this names the default.
        if CONFIG == Path.home() / ".claude":
            self.env.pop("CLAUDE_CONFIG_DIR", None)
        self.env |= {"JOB_STATE_DIR": str(jobs)} | (env or {})
        try:
            self.start("--session-id", self.session)
        except BaseException:
            self.close()
            raise

    def start(self, *which: str) -> None:
        settings = {"env": settings_env()}
        command = ["claude", "--setting-sources", "", "--strict-mcp-config", "--plugin-dir", str(MX), "--settings",
                   json.dumps(settings), "--model", "sonnet", *self.flags, *which]
        name = f"s{uuid.uuid4().hex[:6]}"
        self.tmux("new-session", "-d", "-s", name, "-x", "200", "-y", "50", "-c", str(self.cwd), *command)
        self.pane = self.tmux("display-message", "-p", "-t", f"={name}:", "#{pane_id}").strip()
        self.until(self.ready, 90, "the session's input box")

    def tmux(self, *args: str) -> str:
        return subprocess.run(["tmux", "-L", self.socket, *args], capture_output=True, text=True, env=self.env,
                              check=True).stdout

    def screen(self) -> str:
        return self.tmux("capture-pane", "-p", "-t", self.pane)

    def ready(self) -> bool:
        """Its input box is drawn and empty; a first start's dialogs are answered on the way."""
        shown = self.screen()
        if "Yes, I trust this folder" in shown:
            self.tmux("send-keys", "-t", self.pane, "Down", "Enter")
        return self.panes.holds_nothing(self.pane)

    def idle(self) -> bool:
        entry = self.entry()
        return bool(entry) and entry.get("status") == "idle" and self.panes.holds_nothing(self.pane)

    def entry(self) -> dict | None:
        """Its process's entry in Claude Code's session registry."""
        for path in CONFIG.glob("sessions/*.json"):
            try:
                entry = json.loads(path.read_text())
            except (OSError, ValueError):  # one written as it was read
                continue
            if entry.get("pid") and base_harness.holds(self.pane, int(entry["pid"]), self.panes.tmux):
                return entry
        return None

    def type(self, text: str, enter: bool = True) -> None:
        self.tmux("send-keys", "-t", self.pane, "-l", text)
        self.until(lambda: self.shows(text), 60, "text typed into the box")
        if enter:
            self.tmux("send-keys", "-t", self.pane, "Enter")

    def shows(self, text: str) -> bool:
        """The input box holds the text, however its lines are broken."""
        words, first = "".join(text.split()), "".join((self.panes.held(self.pane) or "").removeprefix("❯").split())
        return bool(first) and words.startswith(first) and words in "".join(self.screen().split())

    def turn(self, prompt: str) -> None:
        """Send a prompt, and wait for the turn it starts to end. A turn that a message woke may still run before."""
        self.until(self.idle, 300, "end of the turn before")
        before = len(self.lines())
        self.type(prompt)
        self.until(lambda: self.answered(prompt, before) and self.idle(), 300, "the turn's end")

    def answered(self, prompt: str, since: int) -> bool:
        """Whether the transcript, from line `since` on, holds the prompt and something the agent said after it."""
        lines, words = self.lines()[since:], json.dumps(prompt, ensure_ascii=False)[1:-1]
        at = next((at for at, line in enumerate(lines) if words in line), len(lines))
        return any('"assistant"' in line for line in lines[at:])

    def lines(self, session: str | None = None) -> list[str]:
        found = next(CONFIG.glob(f"projects/*/{session or self.session}.jsonl"), None)
        return found.read_text().splitlines() if found else []

    def until(self, done, within: float, what: str, job: str | None = None):
        """Claude Code tells nothing of its screen or its transcript changing: both are looked at every second."""
        deadline = time.monotonic() + within
        while not (got := done()):
            if time.monotonic() > deadline:
                kept = self.jobs / (job or "-") / "kept"
                pytest.fail(f"no {what} within {within}s\n{kept.read_text() if kept.exists() else ''}\n"
                            f"{self.screen()[-1500:]}")
            time.sleep(1)
        return got

    def ended(self, job: str) -> Path:
        status = self.jobs / job / "status"
        self.until(status.exists, 300, f"end of job {job}")
        return status

    def close(self) -> None:
        subprocess.run(["tmux", "-L", self.socket, "kill-server"], capture_output=True)


def notice_in(lines: list[str], job: str) -> int | None:
    """The transcript line the job's end notice reached the session on."""
    return next((at for at, line in enumerate(lines) if f"Job {job} ended with exit" in line), None)
