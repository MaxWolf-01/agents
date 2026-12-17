"""A job an agent starts messages it by typing into its tmux pane (`job --help`, Messages): checked against a real,
interactive Claude Code session running this checkout's mx plugin in a tmux server of the test's own. They need a
`job` that has `call --as` and `claude-pane` on PATH, a logged-in claude, and several minutes each."""

import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import pytest
from plugin_session import claude_shell, logged_job, settings_env

MX = Path(__file__).resolve().parent.parent
CONFIG = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))

pytestmark = [pytest.mark.full_path,
              pytest.mark.skipif(not claude_shell(), reason="needs a `job` on PATH with call, and the shell beside it")]


def claude_pane():
    """claude-pane's module, to read an input box as the messages do."""
    loader = importlib.machinery.SourceFileLoader("claude_pane", str(Path(shutil.which("job")).parent / "claude-pane"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("claude_pane", loader))
    loader.exec_module(module)
    return module


class Session:
    """An interactive Claude Code session in a pane of a tmux server of its own, typed into as its user would."""

    def __init__(self, cwd: Path, jobs: Path, *flags: str, env: dict | None = None) -> None:
        self.cwd, self.jobs, self.flags = cwd, jobs, flags
        self.socket = f"jm-{uuid.uuid4().hex[:8]}"
        self.session = str(uuid.uuid4())
        self.panes = claude_pane()
        self.panes.tmux = lambda command, *args, given=None: subprocess.run(
            ["tmux", "-L", self.socket, command, *args], input=given, capture_output=True, text=True, timeout=10)
        # What a session running these checks set for itself, its entrypoint (`sdk-cli` for `claude -p`) included,
        # stays out: the session started here is a terminal's.
        self.env = {k: v for k, v in os.environ.items() if k not in {"CLAUDECODE", "CLAUDE_PID", "MX_SPAWNED", "TMUX",
                    "TMUX_PANE", "AI_AGENT"} and not (k.startswith("CLAUDE_CODE_") and k != "CLAUDE_CODE_OAUTH_TOKEN")}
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
        pid = int(self.tmux("display-message", "-p", "-t", self.pane, "#{pane_pid}"))
        for path in CONFIG.glob("sessions/*.json"):
            try:
                entry = json.loads(path.read_text())
            except (OSError, ValueError):  # one written as it was read
                continue
            if entry.get("pid") and self.panes.descends(int(entry["pid"]), pid):
                return entry
        return None

    def type(self, text: str, enter: bool = True) -> None:
        self.tmux("send-keys", "-t", self.pane, "-l", text)
        if enter:
            time.sleep(0.5)
            self.tmux("send-keys", "-t", self.pane, "Enter")

    def turn(self, prompt: str) -> None:
        """Send a prompt, and wait for the turn it starts to end."""
        before = len(self.lines())
        self.type(prompt)
        self.until(lambda: len(self.lines()) > before and self.idle(), 300, "the turn's end")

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


def results(lines: list[str]) -> list[str]:
    """What each tool call of the transcript returned, as JSON."""
    return [json.dumps(block.get("content")) for line in lines
            for block in (json.loads(line).get("message") or {}).get("content") or []
            if isinstance(block, dict) and block.get("type") == "tool_result"]


def said(lines: list[str], at: int) -> str:
    """What the user line at `at` holds, as text."""
    content = (json.loads(lines[at]).get("message") or {}).get("content")
    return content if isinstance(content, str) else json.dumps(content)


@pytest.fixture
def jobs(tmp_path: Path):
    state = tmp_path / "jobs"
    state.mkdir()
    yield state
    for job in state.glob("*"):
        subprocess.run(["job", "rm", job.name], env=os.environ | {"JOB_STATE_DIR": str(state)}, capture_output=True)


def test_a_session_hears_its_jobs_end_mid_turn_idle_after_a_clear_and_resumed_in_another_pane(
        tmp_path: Path, jobs: Path) -> None:
    s = Session(tmp_path, jobs, "--permission-mode", "default", "--allowedTools", "Bash")
    try:
        s.turn("Run exactly these Bash commands, each as its own call, and no other command: "
               "`sleep 40; echo $((123456*1000))`, then `sleep 20; echo a`, then `sleep 20; echo b`. The first comes "
               "back as a job while it still runs: go straight on to the next command, without waiting for it or "
               "reading its log. Then reply with one line.")
        lines = s.lines()
        name = re.search(r"job (sleep-\w+) is still running", "\n".join(lines))[1]
        assert {'"a"', '"b"'} <= set(results(lines)), "a 20 s call returns its output in place"
        last_result = max(at for at, line in enumerate(lines) if '"tool_result"' in line)
        at = notice_in(lines, name)
        assert at is not None and at < last_result, "the end notice reached the session while its turn ran"
        assert "`sleep 40; echo $((123456*1000))`" in lines[at], "the notice names the command as the agent wrote it"
        assert "123456000" not in lines[at], "and holds nothing of its log"

        s.turn("Run `job run idle-check -- sleep 15` with Bash, then reply with one word, and stop.")
        at = s.until(lambda: notice_in(s.lines(), "idle-check"), 120, "end notice for an idle session", "idle-check")
        s.until(lambda: s.idle() and any('"assistant"' in line for line in s.lines()[at:]), 300, "the turn it woke")

        s.turn("Run `job run cleared-check -- sleep 30` with Bash, then reply with one word, and stop.")
        s.type("/clear")
        cleared = s.until(lambda: (e := s.entry()) and e["sessionId"] != s.session and e["sessionId"], 60, "a new session")
        s.ended("cleared-check")
        s.until(lambda: notice_in(s.lines(cleared), "cleared-check") is not None, 120, "end notice after a /clear", "cleared-check")
        s.session = cleared

        s.turn("Run `job run resumed-check -- sleep 40` with Bash, then reply with one word, and stop.")
        s.tmux("kill-pane", "-t", s.pane)
        s.start("--resume", s.session)
        s.ended("resumed-check")
        s.until(lambda: notice_in(s.lines(), "resumed-check") is not None, 120, "end notice in the resumed pane", "resumed-check")
    finally:
        s.close()


def test_a_session_whose_every_line_moves_to_job_starts_as_in_place(tmp_path: Path, jobs: Path) -> None:
    """Claude Code's own lines run under `job call` too: its shell snapshot is built, its environment reads give the
    session its own pane, and a `cd` carries to the next call."""
    (tmp_path / "sub").mkdir()
    path, log = logged_job(tmp_path)
    started_ms = time.time_ns() // 1_000_000
    s = Session(tmp_path, jobs, "--permission-mode", "default", "--allowedTools", "Bash", env={"PATH": path})
    try:
        s.turn("Run exactly these Bash commands, each as its own call after the one before has returned, and no other "
               "command: `cd sub`, then `echo \"$TMUX_PANE\"; pwd`. Then reply with one line.")
        assert json.dumps(f"{s.pane}\n{tmp_path / 'sub'}") in results(s.lines()), results(s.lines())
        snapshots = [p for p in (CONFIG / "shell-snapshots").glob("snapshot-bash-*.sh")
                     if int(p.name.split("-")[2]) >= started_ms and p.stat().st_size]
        assert snapshots, "the session built its shell snapshot"
        assert "a shell call" in log.read_text().splitlines(), "Claude Code's own lines ran under `job call`"
    finally:
        s.close()


def test_a_draft_in_the_box_or_an_open_dialog_holds_the_notice_back_until_it_clears(tmp_path: Path, jobs: Path) -> None:
    # The permission rule matches `job run` as the agent writes it, though Claude Code's shell runs it under `job call`.
    s = Session(tmp_path, jobs, "--permission-mode", "default", "--allowedTools", "Bash(job run:*)")
    try:
        # Each job ends on the test's word, once the draft or the dialog is in place: a file it waits for.
        s.turn("Run `job run drafted-check -- sh -c 'until [ -e go ]; do sleep 1; done'` with Bash, then reply with "
               "one word, and stop.")
        s.type("half typed", enter=False)
        (tmp_path / "go").touch()
        s.ended("drafted-check")
        time.sleep(8)  # an absence: claude-pane, which types it, starts in well under a second
        assert notice_in(s.lines(), "drafted-check") is None, "nothing is typed while the box holds a draft"
        assert s.panes.prompt_box(s.screen())[0].replace("\xa0", " ") == "❯ half typed"
        for _ in "half typed":
            s.tmux("send-keys", "-t", s.pane, "BSpace")
        at = s.until(lambda: notice_in(s.lines(), "drafted-check"), 120, "end notice once the box is empty", "drafted-check")
        assert said(s.lines(), at).startswith("Job drafted-check ended with exit 0") and "half typed" not in said(s.lines(), at)

        s.type("Run `job run dialog-check -- sh -c 'until [ -e go-on ]; do sleep 1; done'` with Bash. Then run "
               "`touch dialog-file` with Bash. Then reply with one word.")
        s.until(lambda: (s.entry() or {}).get("status") == "waiting", 120, "the permission dialog")
        (tmp_path / "go-on").touch()
        s.ended("dialog-check")
        time.sleep(8)
        assert notice_in(s.lines(), "dialog-check") is None, "nothing is typed while a dialog is open"
        s.tmux("send-keys", "-t", s.pane, "Enter")
        s.until(lambda: notice_in(s.lines(), "dialog-check") is not None, 120, "end notice once the dialog is answered", "dialog-check")
        assert (tmp_path / "dialog-file").exists(), "the dialog took the Enter, not the notice"
    finally:
        s.close()
