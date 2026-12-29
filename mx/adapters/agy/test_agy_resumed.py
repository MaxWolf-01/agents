"""A job's end reaches an agy session exactly once, whether the session is open and idle or closes around the end: a real
agy in a tmux server of the test's own, with this checkout's plugin, on a stand-in for the Gemini API, so with no account.
Run: make test-full-path."""

import contextlib
import json
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import takewhile
from pathlib import Path

import pytest

import base_harness
import mailbox
from agy import LOG

ROOT = Path(__file__).resolve().parents[3]
COMMAND = "job run resumed-check -- sh -c 'read _ < go'"  # ends as a check writes to the pipe
NOTICE = "Job resumed-check ended with exit 0"

pytestmark = [pytest.mark.full_path, pytest.mark.skipif(not shutil.which("agy"), reason="needs agy")]


class Model(BaseHTTPRequestHandler):
    """Runs COMMAND when the user says so, never answers "take your time" while it is the latest prompt, and answers
    anything else with a word (https://ai.google.dev/api/generate-content)."""

    heard: list[str] = []  # the conversation, as each call gives it
    at_work = threading.Event()

    def do_GET(self) -> None:
        self.answer("application/json", {})

    def do_POST(self) -> None:
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        since = takewhile(lambda turn: turn["role"] != "model", reversed(asked.get("contents") or []))
        last = [part for turn in since for part in turn["parts"]]  # a hook's words come as a turn after the prompt's
        if asked.get("tools"):  # agy asks for a conversation's title without any
            self.heard.append(json.dumps(asked.get("contents")))
        if "take your time" in json.dumps(last) and "anything else?" not in json.dumps(last):  # a prompt cut short has no reply after it, so the next one's call holds both
            self.at_work.set()
            self.connection.recv(1)  # until agy hangs up
            return
        wants = "start the job" in json.dumps(last) and not any("functionResponse" in part for part in last)
        part = {"functionCall": {"name": "run_command", "args": {
            "CommandLine": COMMAND, "WaitMsBeforeAsync": 5000, "toolSummary": "Run it"}}} if wants else {"text": "noted"}
        self.answer("text/event-stream" if "stream" in self.path else "application/json", {
            "candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP", "index": 0}],
            "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 5, "totalTokenCount": 105}})

    def answer(self, kind: str, said: dict) -> None:
        text = json.dumps(said)
        data = (f"data: {text}\r\n\r\n" if kind == "text/event-stream" else text).encode()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_: object) -> None:
        pass


class Sessions:
    """agy in panes of one tmux server, each started in `cwd`."""

    def __init__(self, cwd: Path) -> None:
        self.cwd, self.pane, self.pid = cwd, "", ""
        self.terminal = base_harness.terminal(base_harness.state())

    def tmux(self, *args: str) -> str:
        run = subprocess.run(["tmux", *args], capture_output=True, text=True)
        assert run.returncode == 0, f"tmux {args[0]}: {run.stderr}"
        return run.stdout.strip()

    def start(self, *args: str) -> None:
        self.pane = self.tmux("new-session", "-d", "-P", "-F", "#{pane_id}", "-x", "160", "-y", "40", "-c", str(self.cwd),
                              "agy", "--no-server", "--dangerously-skip-permissions", *args)
        self.pid = self.tmux("display-message", "-p", "-t", self.pane, "#{pane_pid}")

    def close(self) -> None:
        self.tmux("kill-pane", "-t", self.pane)

    def until(self, done: Callable[[], object], what: str) -> None:
        """agy tells nothing of its screen changing."""
        deadline = time.monotonic() + 60
        while not done():
            assert time.monotonic() < deadline, f"no {what}:\n{self.terminal.screen(self.pane)}"
            time.sleep(0.2)


@pytest.fixture
def sessions(own_home: Path, monkeypatch: pytest.MonkeyPatch, awaited: Callable[..., None]) -> Iterator[Sessions]:
    Model.heard.clear()
    Model.at_work.clear()
    model = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    work, settings, sockets = own_home / "work", own_home / ".gemini/antigravity-cli", tempfile.mkdtemp(prefix="agy-")
    work.mkdir()
    (plugins := own_home / ".gemini/config/plugins").mkdir(parents=True)
    (plugins / "mx").symlink_to(ROOT / "mx")
    os.mkfifo(work / "go")
    (settings / "cache").mkdir(parents=True)
    (settings / "cache/onboarding.json").write_text('{"consumerOnboardingComplete": true, "onboardingComplete": true}')
    (settings / "settings.json").write_text(json.dumps({
        "modelProvider": "gemini", "trustedWorkspaces": [str(work)],
        "statusLine": {"type": "command", "command": str(ROOT / "agy/statusline.sh")}}))
    for name in ("TMUX", "TMUX_PANE", "JOB_TMUX_SOCKET"):
        monkeypatch.delenv(name, raising=False)
    for name, value in {"GEMINI_API_KEY": "none", "GOOGLE_GEMINI_BASE_URL": f"http://127.0.0.1:{model.server_port}",
                        "TMUX_TMPDIR": sockets,  # tmp_path is too long for a socket's path
                        "JOB_STATE_DIR": str(own_home / "jobs"), "PATH": f"{ROOT / 'mx/bin'}:{os.environ['PATH']}"}.items():
        monkeypatch.setenv(name, value)
    held = Sessions(work)
    held.tmux("new-session", "-d", "cat")  # or the server ends with the last pane, as another agy is started on it
    yield held
    panes = subprocess.run(["tmux", "list-panes", "-a", "-F", "#{pane_pid}"], capture_output=True, text=True).stdout.split()
    subprocess.run(["tmux", "kill-server"], capture_output=True)
    for pid in map(int, panes):  # agy can outlive the hangup of its terminal
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)
    model.shutdown()
    model.server_close()
    try:
        awaited(within=20)
    finally:
        shutil.rmtree(sockets)


def ends_then_closes(sessions: Sessions, job: Path) -> None:
    (sessions.cwd / "go").write_text("\n")
    sessions.until((job / "status").exists, "end of the job")
    sessions.close()


def closes_amid_a_turn(sessions: Sessions, job: Path) -> None:
    assert sessions.terminal.paste(sessions.pane, "take your time") == ""
    assert Model.at_work.wait(30)
    (sessions.cwd / "go").write_text("\n")
    sessions.until((job / "mailed").exists, "mail")
    sessions.close()


def closes_then_ends(sessions: Sessions, job: Path) -> None:
    sessions.close()
    sessions.until(lambda: not Path("/proc", sessions.pid).exists(), "end of agy")
    (sessions.cwd / "go").write_text("\n")


MOMENTS = {"as its job ends": ends_then_closes, "amid a turn, its mail waiting": closes_amid_a_turn, "before its job ends": closes_then_ends}


def with_a_job(sessions: Sessions, own_home: Path) -> tuple[Path, str]:
    """The directory of a job that a session has started, and the session's id in agy, once its turn is over."""
    job = own_home / "jobs/resumed-check"
    sessions.start()
    sessions.until(lambda: sessions.terminal.holds_nothing(sessions.pane), "input box")
    assert sessions.terminal.paste(sessions.pane, "start the job") == ""
    sessions.until((job / "agent").exists, "job whose session is known")
    sessions.until(lambda: any("functionResponse" in heard for heard in Model.heard), "end of the call")
    sessions.until(lambda: sessions.terminal.idle_in(sessions.pane), "end of the turn")
    _, agent = mailbox.job_session(mailbox.parse_meta(job / "meta") or {})
    assert agent
    return job, agent["session"]


def unread() -> list[dict]:
    return [message for _, message in mailbox.list_messages(mailbox.mail_root().glob("*"))]


def hears_once(sessions: Sessions) -> None:
    """The next prompt's call holds the notice once, and its turn leaves no mail."""
    assert sessions.terminal.paste(sessions.pane, "anything else?") == ""
    sessions.until(lambda: any("anything else?" in said for said in Model.heard), "turn after the prompt")
    sessions.until(lambda: not unread(), "empty mailbox")
    sessions.until(lambda: sessions.terminal.idle_in(sessions.pane), "end of the turn")
    assert [said.count(NOTICE) for said in Model.heard if "anything else?" in said] == [1]


@pytest.mark.starts_process
def test_an_idle_session_is_told_of_its_jobs_end_without_a_prompt(sessions: Sessions, own_home: Path) -> None:
    _, session = with_a_job(sessions, own_home)
    transcript = own_home / ".gemini/antigravity-cli/brain" / session / LOG
    (sessions.cwd / "go").write_text("\n")
    sessions.until(lambda: NOTICE in transcript.read_text(), "notice in the transcript")
    sessions.until(lambda: not unread(), "empty mailbox")
    sessions.until(lambda: sessions.terminal.idle_in(sessions.pane), "end of the turn")
    hears_once(sessions)


@pytest.mark.starts_process
@pytest.mark.parametrize("closing", MOMENTS.values(), ids=MOMENTS)
def test_a_session_closed_around_its_jobs_end_hears_of_it_with_its_next_prompt(sessions: Sessions, own_home: Path, closing: Callable[..., None]) -> None:
    job, session = with_a_job(sessions, own_home)
    closing(sessions, job)
    sessions.until((job / "mailed").exists, "mail")
    sessions.until(lambda: not Path("/proc", sessions.pid).exists(), "end of agy")
    before = len(Model.heard)
    sessions.start("--conversation", session)
    sessions.until(lambda: sessions.terminal.holds_nothing(sessions.pane), "input box")
    runner = (mailbox.parse_meta(job / "meta") or {})["pid"]
    sessions.until(lambda: not Path("/proc", runner).exists(), "end of the job's runner, which alone could wake the session")
    sessions.until(lambda: sessions.terminal.idle_in(sessions.pane), "session at rest")
    hears_once(sessions)
    assert "anything else?" in Model.heard[before], "a turn began before the prompt"
