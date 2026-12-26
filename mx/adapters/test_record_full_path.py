"""The record of a session on the real base harnesses, once for each: Claude Code, agy and pi in a tmux server of the
check's own, on one stand-in for their models' APIs, so with no account and no setup of the host's. Run: make
test-full-path TESTS=mx/adapters/test_record_full_path.py

What the stand-ins of `test_record.py` take for granted is held here: that each runs mx's hooks as its manifest says, runs
no model on a refused prompt, and leaves its text where the user has it back.
"""

import fcntl
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

import base_harness

ROOT = Path(__file__).resolve().parents[2]
PI = ROOT / "hypervisor/extension/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js"
KEY = "stand-in-key-0123456789"

pytestmark = pytest.mark.full_path


class Model(BaseHTTPRequestHandler):
    """Runs the command that a prompt "run: COMMAND" names, and answers anything else with a word. The path says whose API
    is meant: https://docs.claude.com/en/api/messages-streaming, else https://ai.google.dev/api/generate-content."""

    heard: list[str] = []  # each call's whole conversation

    def do_GET(self) -> None:
        self.answer("application/json", "{}")

    do_HEAD = do_GET

    def do_POST(self) -> None:
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        anthropic = "/v1/messages" in self.path
        turns = asked.get("messages" if anthropic else "contents") or [{}]
        self.heard.append(json.dumps(turns))
        last = json.dumps(turns[-1])
        ran = "tool_result" in last or "functionResponse" in last
        command = m[1] if (m := re.search(r"run: ([\w ./-]+)", last)) and not ran else ""
        if not anthropic:
            part = {"functionCall": {"name": "run_command", "args": {"CommandLine": command, "WaitMsBeforeAsync": 5000, "toolSummary": "Run it"}}} if command else {"text": "noted"}
            said = {"candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP", "index": 0}],
                    "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 5, "totalTokenCount": 105}}
            return self.answer("text/event-stream", f"data: {json.dumps(said)}\r\n\r\n") if "stream" in self.path else self.answer("application/json", json.dumps(said))
        shell = next((tool["name"] for tool in asked.get("tools") or [] if tool["name"].lower() == "bash"), "")
        block, delta = ({"type": "tool_use", "id": f"toolu_{len(self.heard)}", "name": shell, "input": {}}, {"type": "input_json_delta", "partial_json": json.dumps({"command": command})}
                        ) if command and shell else ({"type": "text", "text": ""}, {"type": "text_delta", "text": "noted"})
        usage = {"input_tokens": 17, "cache_read_input_tokens": 4321, "cache_creation_input_tokens": 0, "output_tokens": 5}
        events = [
            {"type": "message_start", "message": {"id": f"msg_{len(self.heard)}", "type": "message", "role": "assistant", "model": asked.get("model"), "content": [], "stop_reason": None, "usage": usage}},
            {"type": "content_block_start", "index": 0, "content_block": block}, {"type": "content_block_delta", "index": 0, "delta": delta},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": "tool_use" if block["type"] == "tool_use" else "end_turn"}, "usage": {"output_tokens": 5}}, {"type": "message_stop"}]
        self.answer("text/event-stream", "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events))

    def answer(self, kind: str, text: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(text.encode())))
        self.end_headers()
        with suppress(BrokenPipeError, ConnectionResetError):
            self.wfile.write(text.encode())

    def log_message(self, *_: object) -> None:
        pass


def tmux(*args: str) -> str:
    return subprocess.run(["tmux", *args], capture_output=True, text=True, check=True).stdout.strip()


def until[T](done: Callable[[], T], what: Callable[[], str], seconds: float = 20) -> T:
    """A base harness tells nothing of its screen or its files changing."""
    deadline = time.monotonic() + seconds
    while not (got := done()):
        assert time.monotonic() < deadline, what()
        time.sleep(0.1)
    return got


class Real:
    """A base harness in a tmux pane."""

    clear = "/clear"
    fork = "/fork"  # what forks the session in the process
    forked = ""  # what it shows once it has, before which it may empty the input box
    back = ()  # the key that brings a refused prompt back into the input box

    def __init__(self, home: Path, *resuming: str) -> None:
        self.home = home
        self.pane = tmux("new-session", "-d", "-P", "-F", "#{pane_id}", "-x", "150", "-y", "50", "-c", str(home / "work"), shlex.join([*self.command, *resuming]))
        self.pid = int(tmux("display-message", "-p", "-t", self.pane, "#{pane_pid}"))
        until(self.ready, lambda: f"it did not start:\n{self.screen()}")

    @classmethod
    def sets_up(cls, home: Path, url: str) -> dict[str, str]: ...
    command: tuple[str, ...] = ()
    resuming = ""  # the flag that resumes a context
    forking: tuple[str, ...] = ()  # the flags that begin a fork of the context named after them
    refuses = 5  # the status of a script's run that was refused

    @classmethod
    def runs(cls, home: Path, context: str, prompt: str) -> subprocess.CompletedProcess:
        """A script's run of the model on the context, started as mx's own scripts start one."""
        (home / "HOST.md").write_text("---\nisolated: true\n---\n")
        return subprocess.run([str(ROOT / "mx/skills/model-runs/model-runs"), "run", "--site", "check", *cls.scripted, "--resume", context, "--inherit",
                               "project", "--permissions", "skip"], input=prompt, capture_output=True, text=True, cwd=home / "work", timeout=60)

    scripted: tuple[str, ...] = ()  # what its run needs beside that
    effort = "low"  # that it then runs at

    def ready(self) -> bool: ...

    def screen(self) -> str:
        return tmux("capture-pane", "-p", "-J", "-S", "-200", "-t", self.pane)

    def shown(self) -> str:
        """The screen as one line, however its text was wrapped."""
        return " ".join(re.sub(r"[│▎∷⚠]", " ", self.screen()).split())

    def types(self, text: str, enter: bool = True) -> None:
        tmux("send-keys", "-t", self.pane, "-l", text)
        until(lambda: text in self.shown(), lambda: f"{text!r} is not in the box:\n{self.screen()}")
        if enter:
            tmux("send-keys", "-t", self.pane, "Enter")

    def says(self, text: str) -> bool:
        """Whether the model ran on the prompt, or else it was refused."""
        refused = lambda: len(re.findall(r"Not answered: session \w{5} ", self.shown()))
        refusals = refused()
        heard = len(Model.heard)
        self.types(text)
        until(lambda: any(text in said for said in Model.heard[heard:]) or refused() > refusals, lambda: f"nothing became of {text!r}:\n{self.screen()}")
        if any(text in said for said in Model.heard[heard:]):
            until(lambda: self.state() == "idle", lambda: f"its turn did not end:\n{self.screen()}")
            return True
        return False

    def entry(self) -> base_harness.LiveSession | None:
        return next((s for s in base_harness.live_sessions() if s.pid == self.pid), None)

    def state(self) -> str:
        return entry.state if (entry := self.entry()) else ""

    def context(self) -> str:
        return until(self.entry, lambda: f"it is in no registry:\n{self.screen()}").id

    def record(self) -> dict:
        return until(lambda: base_harness.by_context(self.context()), lambda: f"no record:\n{self.screen()}")

    def closes(self) -> None:
        with suppress(subprocess.CalledProcessError):
            tmux("kill-pane", "-t", self.pane)
        until(lambda: base_harness.began(self.pid) is None, lambda: "it still runs")


class Claude(Real):
    name = "claude"
    fork = "/branch"
    command = ("claude", "--model", "claude-opus-5-5", "--dangerously-skip-permissions", "--plugin-dir", str(ROOT / "mx"))
    resuming = "--resume"
    forking = ("--fork-session", "--resume")
    scripted = ("--model", "claude-opus-5-5", "--effort", "low", "--plugin", str(ROOT / "mx"))

    @classmethod
    def sets_up(cls, home: Path, url: str) -> dict[str, str]:
        (home / ".claude").mkdir()
        (home / ".claude/settings.json").write_text(json.dumps({
            "skipDangerousModePermissionPrompt": True, "statusLine": {"type": "command", "command": str(ROOT / "mx/adapters/status-line")}}))
        (home / ".claude.json").write_text(json.dumps({
            "hasCompletedOnboarding": True, "theme": "dark", "customApiKeyResponses": {"approved": [KEY[-20:]], "rejected": []},
            "projects": {str(home / "work"): {"hasTrustDialogAccepted": True, "hasCompletedProjectOnboarding": True}}}))
        return {"ANTHROPIC_BASE_URL": url, "ANTHROPIC_API_KEY": KEY, "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1"}

    def ready(self) -> bool:
        return self.state() == "idle" and "❯" in self.screen()


class Agy(Real):
    name = "agy"
    back = ("Up",)
    command = ("agy", "--no-server", "--dangerously-skip-permissions")
    resuming = "--conversation"
    scripted = ("--model", "gemini-3.1-pro", "--effort", "low")

    @classmethod
    def sets_up(cls, home: Path, url: str) -> dict[str, str]:
        own = home / ".gemini/antigravity-cli"
        (own / "cache").mkdir(parents=True)
        (own / "cache/onboarding.json").write_text('{"consumerOnboardingComplete": true, "onboardingComplete": true}')
        (own / "settings.json").write_text(json.dumps({"modelProvider": "gemini", "trustedWorkspaces": [str(home / "work")],
                                                       "statusLine": {"type": "command", "command": str(ROOT / "agy/statusline.sh")}}))
        (home / ".gemini/config/plugins").mkdir(parents=True)
        shutil.copytree(ROOT / "mx", home / ".gemini/config/plugins/mx", ignore=shutil.ignore_patterns("node_modules", "__pycache__", ".hypothesis"))
        return {"GEMINI_API_KEY": KEY, "GOOGLE_GEMINI_BASE_URL": url}

    def ready(self) -> bool:
        return "ctx" in self.screen()


class Pi(Real):
    name = "pi"
    clear = "/new"
    fork = "/clone"
    forked = "Cloned to new session"
    command = ("node", str(PI), "--offline", "--model", "stand-in/claude-opus-5-5")
    resuming = "--session"
    forking = ("--fork",)
    refuses = 1
    effort = "off"  # its stand-in model has no other

    @classmethod
    def runs(cls, home: Path, context: str, prompt: str) -> subprocess.CompletedProcess:
        return subprocess.run([*cls.command, "-p", cls.resuming, context, prompt], capture_output=True, text=True, cwd=home / "work", timeout=60)

    @classmethod
    def sets_up(cls, home: Path, url: str) -> dict[str, str]:
        (repo := home / "repos/github/MaxWolf-01/agents").parent.mkdir(parents=True)
        repo.symlink_to(ROOT)
        base_harness.ADAPTERS["pi"].Install().run()
        model = {"id": "claude-opus-5-5", "name": "stand-in", "reasoning": False, "input": ["text"], "contextWindow": 200000, "maxTokens": 8000,
                 "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}}
        (home / ".pi/agent/models.json").write_text(json.dumps({"providers": {"stand-in": {
            "baseUrl": url, "api": "anthropic-messages", "apiKey": KEY, "models": [model]}}}))
        (home / ".pi/agent/settings.json").write_text(json.dumps({"compaction": {"keepRecentTokens": 1}}))
        return {}

    def ready(self) -> bool:
        return "claude-opus-5-5" in self.screen() and self.state() == "idle"


HARNESSES = [pytest.param(kind, id=kind.name, marks=pytest.mark.skipif(not there, reason=f"needs {kind.name}"))
             for kind, there in ((Claude, shutil.which("claude")), (Agy, shutil.which("agy")), (Pi, PI.exists() and shutil.which("node")))]


@pytest.fixture(params=HARNESSES)
def kind(request: pytest.FixtureRequest) -> type[Real]:
    return request.param


@pytest.fixture
def start(own_home: Path, kind: type[Real], monkeypatch: pytest.MonkeyPatch, awaited: Callable[..., None]) -> Iterator[Callable[..., Real]]:
    Model.heard.clear()
    model = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    (own_home / "work").mkdir()
    # tmp_path is too long for a socket's path, and pi reads the state directory's place from the environment as mx does
    sockets = tempfile.mkdtemp(prefix="record-")
    for name in [name for name in os.environ if name.startswith(("CLAUDE", "ANTIGRAVITY", "ANTHROPIC", "PI_", "MX_", "TMUX"))]:
        monkeypatch.delenv(name)
    for name, value in ({"TMUX_TMPDIR": sockets} | kind.sets_up(own_home, f"http://127.0.0.1:{model.server_port}")).items():
        monkeypatch.setenv(name, value)
    started: list[Real] = []

    def begin(context: str = "", fork: bool = False) -> Real:
        started.append(kind(own_home, *(kind.forking if fork else (kind.resuming,)), context) if context else kind(own_home))
        return started[-1]

    try:
        yield begin
    finally:
        for one in started:
            one.closes()
        subprocess.run(["tmux", "kill-server"], capture_output=True)
        model.shutdown()
        model.server_close()
        awaited(within=20)
        shutil.rmtree(sockets)


@pytest.mark.starts_process
def test_a_second_process_is_refused_with_its_message_kept_and_the_session_keeps_its_id(start: Callable[..., Real]) -> None:
    first = start()
    assert first.says("said first")
    session, context = first.record()["id"], first.context()
    assert any(f"mx knows this session as {base_harness.short(session)}" in said for said in Model.heard), "the agent is told"
    until(lambda: base_harness.short(session) in " ".join(first.screen().split("\n")[-5:]), lambda: f"its last lines do not name it:\n{first.screen()}")
    assert first.says("run: sessions id")
    assert any(re.search(rf"(tool_result|functionResponse).*{session}", said) for said in Model.heard), "a shell of the session prints its id"

    second = start(context)
    assert not second.says("said in the second")
    assert f"session {base_harness.short(session)}" in second.shown()
    assert f"is open in process {first.pid} in tmux pane {first.pane}" in second.shown()
    assert not any("said in the second" in said for said in Model.heard), "the model ran on it"
    if second.back:
        tmux("send-keys", "-t", second.pane, *second.back)
    until(lambda: "said in the second" in second.shown().rsplit("sessions free", 1)[1], lambda: f"the message is lost:\n{second.screen()}")
    tmux("send-keys", "-t", second.pane, "C-u")

    assert first.says("said first again")
    first.closes()
    assert not second.says("said later")
    assert "is missing here" in second.shown()
    tmux("send-keys", "-t", second.pane, "C-u")
    assert second.says("said once more")
    second.types(second.clear)
    until(lambda: second.context() != context, lambda: f"it did not clear:\n{second.screen()}")
    assert second.says("said after the clear")
    record = second.record()
    assert (record["id"], [c["why"] for c in record["contexts"]]) == (session, ["new", "clear"])
    assert (record["machine"]["host"], record["cwd"], bool(record["runs_on"]["model"])) == (os.uname().nodename, str(second.home / "work"), True)
    left = second.context()
    second.types(second.fork)
    until(lambda: second.context() != left and second.forked in second.shown(), lambda: f"it did not fork:\n{second.screen()}")
    assert second.says("said in the fork")
    assert (second.record()["id"] != session, second.record()["origin"]) == (True, {"session": session, "context": left})
    second.closes()
    assert {r["state"] for r in base_harness.every_session(time.time())[1]} == {"ended"}


@pytest.mark.starts_process
def test_a_scripts_run_on_a_session_that_is_open_fails_and_says_why(start: Callable[..., Real], kind: type[Real], own_home: Path) -> None:
    first = start()
    assert first.says("said first")
    session, context = first.record()["id"], first.context()
    refused = kind.runs(own_home, context, "said by a script")
    assert (refused.returncode, refused.stdout.strip()) == (kind.refuses, ""), refused
    assert f"Not answered: session {base_harness.short(session)}" in refused.stderr and "input box" not in refused.stderr
    assert not any("said by a script" in said for said in Model.heard), "the model ran on it"
    assert first.says("said first again")
    first.closes()
    ran = kind.runs(own_home, context, "said by a script")
    assert (ran.returncode, ran.stdout) == (0, "noted\n"), ran
    record = base_harness.by_context(context)
    assert (record["id"], bool(record["runs_on"]["model"]), record["runs_on"]["effort"]) == (session, True, kind.effort)


@pytest.mark.starts_process
def test_of_two_processes_that_resume_a_session_at_once_one_goes_on(start: Callable[..., Real]) -> None:
    first = start()
    assert first.says("said first")
    context = first.context()
    first.closes()
    two = [start(context), start(context)]
    waiting = f"-> FLOCK .*:{base_harness.records().stat().st_ino} "
    lock = os.open(base_harness.records(), os.O_RDONLY)
    fcntl.flock(lock, fcntl.LOCK_EX)
    with ThreadPoolExecutor() as pool:
        ran = [pool.submit(one.says, f"said by {n}") for n, one in enumerate(two)]
        try:
            until(lambda: len(re.findall(waiting, Path("/proc/locks").read_text())) == 2, lambda: "the two never waited for the record together")
        finally:
            os.close(lock)
        assert sorted(one.result() for one in ran) == [False, True]


@pytest.mark.starts_process
def test_a_session_goes_on_through_a_resume_a_compaction_and_a_handoff_and_a_fork_names_it(start: Callable[..., Real], own_home: Path) -> None:
    first = start()
    assert first.says("said first")
    assert first.says("said next")
    session, context = first.record()["id"], first.context()
    first.closes()
    second = start(context)
    second.types("/compact")
    compacted = lambda: "compact" in [c["why"] for c in second.record()["contexts"]]
    if second.name == "agy":  # which says it at the next prompt
        assert second.says("said after")
    until(compacted, lambda: f"the compaction is not recorded:\n{second.screen()}")

    (handoff := own_home / "work/agent/handoffs/next.md").parent.mkdir(parents=True)
    handoff.write_text(f"---\nsession: {context}\npurpose: continuation\n---\n\n# Next\n\nGo on.\n")
    (own_home / "work/pickup").symlink_to(ROOT / "mx/skills/handoff/pickup.py")
    (own_home / ".gitconfig").write_text("[user]\n\tname = a\n\temail = a@b.c\n")
    for does in (("init", "-q"), ("add", "handoffs"), ("commit", "-qm", "a handoff")):
        subprocess.run(["git", "-C", str(handoff.parents[1]), *does], check=True)
    third = start()
    assert third.says("said before the pickup")
    assert third.says("run: ./pickup agent/handoffs/next.md")
    until(lambda: third.record()["id"] == session, lambda: "\n".join(said for said in Model.heard if "tool_result" in said or "functionResponse" in said))
    assert [c["why"] for c in third.record()["contexts"]] == ["new", "compact", "handoff"]

    if third.forking:
        fork = start(context, fork=True)
        assert fork.says("said in the fork")
        assert (fork.record()["id"] != session, fork.record()["origin"]) == (True, {"session": session, "context": context})


@pytest.mark.starts_process
def test_where_no_record_can_be_kept_the_session_goes_on_and_says_so(start: Callable[..., Real]) -> None:
    base_harness.records().parent.mkdir(parents=True, exist_ok=True)
    base_harness.records().write_text("no directory")
    first = start()
    assert first.says("said first")
    until(lambda: "goes on without" in first.shown(), lambda: f"it is not said:\n{first.screen()}")
