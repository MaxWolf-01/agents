"""A job's end reaches an agy session that closes around it exactly once, in the conversation or as the session is
resumed: a real agy in a tmux server of the test's own, on a stand-in for the Gemini API, so with no account. Run: make
test-full-path."""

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
from pathlib import Path

import pytest

import base_harness
from agy import LOG

ROOT = Path(__file__).resolve().parents[3]
COMMAND = "job run resumed-check -- sh -c 'read _ < go'"  # ends as a check writes to the pipe
NOTICE = "Job resumed-check ended with exit 0"

pytestmark = [pytest.mark.full_path, pytest.mark.skipif(not shutil.which("agy"), reason="needs agy")]


class Model(BaseHTTPRequestHandler):
    """Runs COMMAND when the user says so, never answers "take your time", and answers anything else with a word
    (https://ai.google.dev/api/generate-content)."""

    heard: list[str] = []  # the conversation, as each call gives it
    at_work = threading.Event()

    def do_GET(self) -> None:
        self.answer("application/json", {})

    def do_POST(self) -> None:
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        last = (asked.get("contents") or [{"parts": []}])[-1]["parts"]
        self.heard.append(json.dumps(asked.get("contents")))
        if "take your time" in json.dumps(last):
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
        return subprocess.run(["tmux", *args], capture_output=True, text=True, check=True).stdout.strip()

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
    yield Sessions(work)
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


def ends_then_closes(sessions: Sessions, own_home: Path, session: str) -> None:
    (sessions.cwd / "go").write_text("\n")
    sessions.close()


def closes_amid_a_turn(sessions: Sessions, own_home: Path, session: str) -> None:
    """agy keeps the message queued for as long as the model is at work."""
    assert sessions.terminal.paste(sessions.pane, "take your time") == ""
    assert Model.at_work.wait(30)
    (sessions.cwd / "go").write_text("\n")
    queue = own_home / ".gemini/antigravity-cli/brain" / session / LOG.parts[0] / "messages/undelivered"
    sessions.until(lambda: any(queue.glob("*")), "message")
    sessions.close()


def closes_then_ends(sessions: Sessions, own_home: Path, session: str) -> None:
    sessions.close()
    sessions.until(lambda: not Path("/proc", sessions.pid).exists(), "end of agy")
    (sessions.cwd / "go").write_text("\n")


MOMENTS = {"as its job ends": ends_then_closes, "amid a turn, its message queued": closes_amid_a_turn, "before its job ends": closes_then_ends}


def with_a_job(sessions: Sessions, own_home: Path) -> tuple[dict[str, str], Path]:
    """What the job's meta says once a session has started it, and the session's transcript."""
    meta = own_home / "jobs/resumed-check/meta"
    sessions.start()
    sessions.until(lambda: sessions.terminal.holds_nothing(sessions.pane), "input box")
    assert sessions.terminal.paste(sessions.pane, "start the job") == ""
    sessions.until((meta.parent / "agent").exists, "job whose session is known")
    said = dict(line.split("=", 1) for line in meta.read_text().splitlines())
    sessions.until(lambda: any("functionResponse" in heard for heard in Model.heard), "end of the call")
    return said, own_home / ".gemini/antigravity-cli/brain" / said["session"] / LOG


@pytest.mark.starts_process
def test_a_running_session_is_told_of_its_jobs_end_once_its_conversation_holds_it(sessions: Sessions, own_home: Path) -> None:
    meta, transcript = with_a_job(sessions, own_home)
    (sessions.cwd / "go").write_text("\n")
    sessions.until(lambda: not Path("/proc", meta["pid"]).exists(), "end of the job's runner")
    assert transcript.read_text().count(NOTICE) == 1
    assert not (own_home / "jobs/resumed-check/kept").exists()


@pytest.mark.starts_process
@pytest.mark.parametrize("closing", MOMENTS.values(), ids=MOMENTS)
def test_a_session_closed_around_its_jobs_end_hears_of_it_once(sessions: Sessions, own_home: Path, closing: Callable[..., None]) -> None:
    meta, transcript = with_a_job(sessions, own_home)
    closing(sessions, own_home, meta["session"])
    subprocess.run(["job", "wait", "resumed-check", "--deadline", "30"], check=True, capture_output=True)
    sessions.until(lambda: not Path("/proc", sessions.pid).exists(), "end of agy")
    sessions.start("--conversation", meta["session"])
    sessions.until(lambda: not Path("/proc", meta["pid"]).exists(), "end of the job's runner")
    sessions.until(lambda: NOTICE in transcript.read_text(), "end notice before any prompt")
    sessions.until(lambda: sessions.terminal.holds_nothing(sessions.pane), "input box")
    assert sessions.terminal.paste(sessions.pane, "anything else?") == ""  # its turn brings what agy still has queued
    sessions.until(lambda: any("anything else?" in said for said in Model.heard), "turn after it")
    assert max(said.count(NOTICE) for said in Model.heard if "anything else?" in said) == 1
    assert not (own_home / "jobs/resumed-check/kept").exists()
