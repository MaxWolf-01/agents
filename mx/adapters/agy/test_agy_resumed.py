"""A job's end reaches an agy session that was closed as it ended, once the session is resumed: a real agy in a tmux
server of the test's own, on a stand-in for the Gemini API, so with no account. Run: make test-full-path."""

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

import base_harness

ROOT = Path(__file__).resolve().parents[3]
COMMAND = "job run resumed-check -- sh -c 'until [ -e go ]; do sleep 0.2; done'"
NOTICE = "Job resumed-check ended with exit 0"

pytestmark = [pytest.mark.full_path, pytest.mark.skipif(not shutil.which("agy"), reason="needs agy")]


class Model(BaseHTTPRequestHandler):
    """Runs COMMAND when the user says so, and answers anything else with a word
    (https://ai.google.dev/api/generate-content)."""

    heard: list[str] = []  # the conversation, as each call gives it

    def do_GET(self) -> None:
        self.answer("application/json", {})

    def do_POST(self) -> None:
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        last = (asked.get("contents") or [{"parts": []}])[-1]["parts"]
        self.heard.append(json.dumps(asked.get("contents")))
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
        self.cwd, self.pane = cwd, ""
        self.terminal = base_harness.terminal(base_harness.state())

    def tmux(self, *args: str) -> str:
        return subprocess.run(["tmux", *args], capture_output=True, text=True, check=True).stdout.strip()

    def start(self, *args: str) -> None:
        self.pane = self.tmux("new-session", "-d", "-P", "-F", "#{pane_id}", "-x", "160", "-y", "40", "-c", str(self.cwd),
                              "agy", "--no-server", "--dangerously-skip-permissions", *args)

    def until(self, done: Callable[[], object], what: str) -> None:
        """agy tells nothing of its screen changing."""
        deadline = time.monotonic() + 60
        while not done():
            assert time.monotonic() < deadline, f"no {what}:\n{self.terminal.screen(self.pane)}"
            time.sleep(0.2)


@pytest.fixture
def sessions(own_home: Path, monkeypatch: pytest.MonkeyPatch, awaited: Callable[..., None]) -> Iterator[Sessions]:
    model = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    work, settings, sockets = own_home / "work", own_home / ".gemini/antigravity-cli", tempfile.mkdtemp(prefix="agy-")
    work.mkdir()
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
    subprocess.run(["tmux", "kill-server"], capture_output=True)
    model.shutdown()
    model.server_close()
    try:
        awaited(within=20)
    finally:
        shutil.rmtree(sockets)


@pytest.mark.starts_process
def test_a_session_closed_before_its_job_ends_hears_of_it_once_resumed(sessions: Sessions, own_home: Path) -> None:
    job = own_home / "jobs/resumed-check"
    sessions.start()
    sessions.until(lambda: sessions.terminal.holds_nothing(sessions.pane), "input box")
    assert sessions.terminal.paste(sessions.pane, "start the job") == ""
    sessions.until((job / "meta").exists, "job")
    session = next(line.removeprefix("session=") for line in (job / "meta").read_text().splitlines() if line.startswith("session="))
    agy = sessions.tmux("display-message", "-p", "-t", sessions.pane, "#{pane_pid}")
    sessions.tmux("kill-pane", "-t", sessions.pane)
    # As agy 1.6.2 has it, a message it accepts while it closes goes with it.
    sessions.until(lambda: not Path("/proc", agy).exists(), "end of agy")
    (sessions.cwd / "go").touch()
    subprocess.run(["job", "wait", "resumed-check", "--deadline", "30"], check=True, capture_output=True)
    sessions.start("--conversation", session)
    sessions.until(lambda: any(NOTICE in said for said in Model.heard), "end notice")
    runner = next(line.removeprefix("pid=") for line in (job / "meta").read_text().splitlines() if line.startswith("pid="))
    sessions.until(lambda: not Path("/proc", runner).exists(), "end of the job's runner")
    sessions.until(lambda: sessions.terminal.holds_nothing(sessions.pane), "input box")
    assert max(said.count(NOTICE) for said in Model.heard) == 1
    assert not (job / "kept").exists()
