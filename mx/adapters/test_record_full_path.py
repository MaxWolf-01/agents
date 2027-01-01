"""The record of a session on the real base harnesses, once for each: Claude Code, agy and pi in a tmux server of the
check's own, on one stand-in for their models' APIs, so with no account and no setup of the host's. Run: make
test-full-path TESTS=mx/adapters/test_record_full_path.py

What the stand-ins of `test_record.py` take for granted is held here: that each runs mx's hooks as its manifest says, runs
no model on a refused prompt, and leaves its text where the user has it back.
"""

import base64
import fcntl
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import pairwise
from pathlib import Path

import pytest

import base_harness

ROOT = Path(__file__).resolve().parents[2]
PI = ROOT / "hypervisor/extension/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js"
KEY = "stand-in-key-0123456789"
PNG = base64.b64decode(  # 64 by 64 blue pixels
    "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAIAAAAlC+aJAAAAeklEQVR4nO3PUQkAIBTAwBfJqEY0iiH8OITBAtxm7fN1wwUNaEEDWtCAFjSgBQ1oQQNa0IAWNKAFDWhBA1rQgBY0oAUNaEEDWtCAFjSg"
    "BQ1oQQNa0IAWNKAFDWhBA1rQgBY0oAUNaEEDWtCAFjSgBQ1oQQNa0IAWPHYB8ncBh25vPpkAAAAASUVORK5CYII=")

pytestmark = pytest.mark.full_path


class Model(BaseHTTPRequestHandler):
    """Runs the command that a prompt "run: COMMAND" names, and answers anything else with a word. The path says whose API
    is meant: https://docs.claude.com/en/api/messages-streaming, else https://ai.google.dev/api/generate-content."""

    heard: list[str] = []  # the whole conversation at each call of a session's
    opened: list[tuple] = []  # what each of Anthropic's prompts begins with: the model, the tools on offer, and the system prompt but the line for its bill
    usage = {"input_tokens": 17, "cache_read_input_tokens": 4321, "cache_creation_input_tokens": 0, "output_tokens": 5}  # that each answer of Anthropic's reports

    def do_GET(self) -> None:
        self.answer("application/json", "{}")

    do_HEAD = do_GET

    def do_POST(self) -> None:
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        anthropic = "/v1/messages" in self.path
        turns = asked.get("messages" if anthropic else "contents") or [{}]
        if asked.get("tools"):  # a session's own call, where the one that titles it is offered none
            self.heard.append(json.dumps(turns))
            self.opened.append((asked.get("model"), asked["tools"], [text for part in asked.get("system") or [] if "x-anthropic-billing-header" not in (text := part["text"])]))
        # All that was said since the model spoke, as a job's message can stand in a turn of its own after the prompt. A
        # function's response is a turn of the model's for agy.
        spoke = lambda turn: turn.get("role") == "assistant" or turn.get("role") == "model" and "functionResponse" not in json.dumps(turn)
        told = turns[max((n for n, turn in enumerate(turns, 1) if spoke(turn)), default=0):]
        last = json.dumps([turn for turn in told if turn.get("role") != "system"])  # Claude Code sends its reminders after the prompt
        ran = "tool_result" in last or "functionResponse" in last
        command = m[1] if (m := re.search(r"run: ((?:\./|sessions )[\w ./-]+)", last)) and not ran else ""
        if not anthropic:
            part = {"functionCall": {"name": "run_command", "args": {"CommandLine": command, "WaitMsBeforeAsync": 5000, "toolSummary": "Run it"}}} if command else {"text": "noted"}
            said = {"candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP", "index": 0}],
                    "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 5, "totalTokenCount": 105}}
            return self.answer("text/event-stream", f"data: {json.dumps(said)}\r\n\r\n") if "stream" in self.path else self.answer("application/json", json.dumps(said))
        shell = next((tool["name"] for tool in asked.get("tools") or [] if tool["name"].lower() == "bash"), "")
        block, delta = ({"type": "tool_use", "id": f"toolu_{len(self.heard)}", "name": shell, "input": {}}, {"type": "input_json_delta", "partial_json": json.dumps({"command": command})}
                        ) if command and shell else ({"type": "text", "text": ""}, {"type": "text_delta", "text": "noted"})
        events = [
            {"type": "message_start", "message": {"id": f"msg_{len(self.heard)}", "type": "message", "role": "assistant", "model": asked.get("model"), "content": [], "stop_reason": None, "usage": self.usage}},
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


def until[T](done: Callable[[], T], what: Callable[[], str], seconds: float = 120) -> T:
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
    attached = ""  # what stands where an image's path was pasted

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
                               "project", "--permissions", "skip"], input=prompt, capture_output=True, text=True, cwd=home / "work", timeout=120)

    scripted: tuple[str, ...] = ()  # what its run needs beside that
    effort = "low"  # that it then runs at
    asks_again = ""  # what it shows after a Ctrl-C, for as long as another one ends it; agy and pi show nothing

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
        refused = lambda: len(re.findall(r"Not answered: session \w{4,16} ", self.shown()))
        refusals = refused()
        heard = len(Model.heard)
        self.types(text)
        until(lambda: any(text in said for said in Model.heard[heard:]) or refused() > refusals, lambda: f"nothing became of {text!r}:\n{self.screen()}")
        if any(text in said for said in Model.heard[heard:]):
            until(lambda: self.state() == "idle", lambda: f"its turn did not end:\n{self.screen()}")
            return True
        return False

    def resumes(self, context: str, said: str) -> None:
        """A /resume in the running process, of the context that opens with what was `said`."""
        self.types(f"/resume {context}")

    def resends(self, text: str, context: str) -> None:
        """Sends a refused message again, of which its user types and attaches nothing anew, once what was said in the other
        window since is here too."""
        tmux("send-keys", "-t", self.pane, "C-s")
        self.resumes(context, "said first")
        until(lambda: text in self.shown().rsplit("said meanwhile", 1)[-1] and "said meanwhile" in self.shown(), lambda: f"the message is lost:\n{self.screen()}")
        tmux("send-keys", "-t", self.pane, "Enter")

    def pastes_image(self, path: Path) -> None:
        until(lambda: tmux("display-message", "-p", "-t", self.pane, "#{bracket_paste_flag}") == "1", lambda: f"it takes no paste yet:\n{self.screen()}")
        tmux("set-buffer", str(path))
        for _ in range(5):  # claude leaves the path in the box as text where it took too long to read the image, as the first on a busy machine
            tmux("paste-buffer", "-p", "-t", self.pane)
            until(lambda: self.attached in self.shown() or path.name in self.shown(), lambda: f"nothing is pasted:\n{self.screen()}")
            if self.attached in self.shown():
                return
            tmux("send-keys", "-t", self.pane, "C-u")
            until(lambda: path.name not in self.shown(), lambda: f"the path stays in the box:\n{self.screen()}")
        pytest.fail(f"the image is not in the box:\n{self.screen()}")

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
    attached = "[Image #1]"
    command = ("claude", "--model", "claude-opus-5-5", "--dangerously-skip-permissions", "--plugin-dir", "../mx")
    resuming = "--resume"
    asks_again = "again to exit"
    forking = ("--fork-session", "--resume")
    scripted = ("--model", "claude-opus-5-5", "--effort", "low", "--plugin", "../mx")

    @classmethod
    def sets_up(cls, home: Path, url: str) -> dict[str, str]:
        (home / ".claude").mkdir()
        (home / ".claude/settings.json").write_text(json.dumps({
            "skipDangerousModePermissionPrompt": True, "statusLine": {"type": "command", "command": str(ROOT / "mx/adapters/status-line")}}))
        (home / ".claude.json").write_text(json.dumps({
            "hasCompletedOnboarding": True, "theme": "dark", "customApiKeyResponses": {"approved": [KEY[-20:]], "rejected": []},
            "projects": {str(home / "work"): {"hasTrustDialogAccepted": True, "hasCompletedProjectOnboarding": True}}}))
        # the hooks of a session's end have 1.5 s between them, whatever limit a plugin gives its own
        return {"CLAUDE_CODE_SESSIONEND_HOOKS_TIMEOUT_MS": "120000", "ANTHROPIC_BASE_URL": url, "ANTHROPIC_API_KEY": KEY, "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1"}

    def ready(self) -> bool:
        return self.state() == "idle" and "❯" in self.screen()


class Agy(Real):
    name = "agy"
    back = ("Up",)
    attached = "1 media attached"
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
        shutil.copytree(home / "mx", home / ".gemini/config/plugins/mx")
        return {"GEMINI_API_KEY": KEY, "GOOGLE_GEMINI_BASE_URL": url}

    def ready(self) -> bool:
        return "ctx" in self.screen()

    def resends(self, text: str, context: str) -> None:
        """A `/resume` of the conversation it has open reads nothing anew, and a new process knows nothing of the message."""
        for refusal in ("sessions free", "go on here without."):
            until(lambda: refusal in self.shown(), lambda: f"it is not refused:\n{self.screen()}")
            tmux("send-keys", "-t", self.pane, *self.back)
            until(lambda: text in self.shown().rsplit(refusal, 1)[1], lambda: f"the message is lost:\n{self.screen()}")
            tmux("send-keys", "-t", self.pane, "Enter")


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
        return subprocess.run([*cls.command, "-p", cls.resuming, context, prompt], capture_output=True, text=True, cwd=home / "work", timeout=120)

    @classmethod
    def sets_up(cls, home: Path, url: str) -> dict[str, str]:
        (repo := home / "repos/github/MaxWolf-01/agents").mkdir(parents=True)
        for one in ROOT.iterdir():
            (repo / one.name).symlink_to(home / "mx" if one.name == "mx" else one)
        base_harness.ADAPTERS["pi"].Install().run()
        model = {"id": "claude-opus-5-5", "name": "stand-in", "reasoning": False, "input": ["text", "image"], "contextWindow": 200000, "maxTokens": 8000,
                 "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}}
        (home / ".pi/agent/models.json").write_text(json.dumps({"providers": {"stand-in": {
            "baseUrl": url, "api": "anthropic-messages", "apiKey": KEY, "models": [model]}}}))
        (home / ".pi/agent/settings.json").write_text(json.dumps({"compaction": {"keepRecentTokens": 1}}))
        return {}

    def ready(self) -> bool:
        return "claude-opus-5-5" in self.screen() and self.state() == "idle"

    def says(self, text: str) -> bool:
        """pi is idle before the turn's end is in the record, and a process started in between misses the turn by it."""
        if not (answered := super().says(text)) or not base_harness.records().is_dir():
            return answered
        idle = json.loads((base_harness.state() / f"pi/running/{self.pid}.json").read_text())["changed"]
        until(lambda: self.record()["held"]["last"] >= idle, lambda: "the turn's end is not in the record")
        return answered

    def resends(self, text: str, context: str) -> None:
        tmux("send-keys", "-t", self.pane, "C-c")
        self.resumes(context, "said first")
        until(lambda: "Resumed session" in self.shown(), lambda: f"it is not resumed:\n{self.screen()}")
        self.types(text)

    def resumes(self, context: str, said: str) -> None:
        self.types("/resume")
        until(lambda: f"› {said}" in self.shown(), lambda: f"it lists none:\n{self.screen()}")  # an Enter before the list is read is lost
        self.types(said)


def unhurried(mx: Path) -> None:
    """mx as a plugin at this path, whose hooks and starts have two minutes. A prompt goes on without its record after the seconds they
    have elsewhere, which a busy machine takes to start one."""
    shutil.copytree(ROOT / "mx", mx, ignore=shutil.ignore_patterns("node_modules", "__pycache__", ".hypothesis"))
    for path, limit, longer in (("hooks/hooks.json", r'"timeout": \d+', '"timeout": 120'), ("hooks.json", r'"timeout": \d+', '"timeout": 120'),
                                ("hooks/record_hook.py", r"(?m)^DEADLINE = \d+", "DEADLINE = 100"),
                                ("adapters/start_session.py", r"(?m)^CODE_WAIT = \d+", "CODE_WAIT = 120"),
                                ("adapters/pi/session.ts", r"(?m)^const DEADLINE = \d+_000", "const DEADLINE = 120_000")):
        text, found = re.subn(limit, longer, (mx / path).read_text())
        assert found, f"{path} sets no limit"
        (mx / path).write_text(text)


THERE = {Claude: shutil.which("claude"), Agy: shutil.which("agy"), Pi: PI.exists() and shutil.which("node")}
HARNESSES = [pytest.param(kind, id=kind.name, marks=pytest.mark.skipif(not THERE[Pi], reason="needs pi") if kind is Pi else pytest.mark.needs(kind.name)) for kind in THERE]


@pytest.fixture(params=HARNESSES)
def kind(request: pytest.FixtureRequest) -> type[Real]:
    return request.param


@pytest.fixture
def host(own_home: Path, monkeypatch: pytest.MonkeyPatch, awaited: Callable[..., None]) -> Iterator[Callable[..., Real]]:
    """Starts a base harness on a host that has each one installed here set up."""
    Model.heard.clear()
    Model.opened.clear()
    model = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    (own_home / "work").mkdir()
    # tmp_path is too long for a socket's path, and pi reads the state directory's place from the environment as mx does
    sockets = tempfile.mkdtemp(prefix="record-")
    for name in [name for name in os.environ if name.startswith(("CLAUDE", "ANTIGRAVITY", "ANTHROPIC", "PI_", "MX_", "TMUX", "DISPATCH"))]:
        monkeypatch.delenv(name)
    (opener := own_home / "bin/xdg-open").parent.mkdir()  # which a session's first page would open in the user's browser
    opener.write_text("#!/bin/sh\n")
    opener.chmod(0o755)
    # A pickup starts the thread reader as a job, whose end would wake the session in the middle of a check.
    env = {"TMUX_TMPDIR": sockets, "PATH": f"{opener.parent}:{os.environ['PATH']}", "MX_THREAD_READER": "off"}
    unhurried(own_home / "mx")
    for kind in (kind for kind, there in THERE.items() if there):
        env |= kind.sets_up(own_home, f"http://127.0.0.1:{model.server_port}")
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    started: list[Real] = []

    def begin(kind: type[Real], context: str = "", *more: str, fork: bool = False) -> Real:
        started.append(kind(own_home, *(kind.forking if fork else (kind.resuming,)), context, *more) if context else kind(own_home))
        return started[-1]

    try:
        yield begin
    finally:
        for one in started:
            one.closes()
        subprocess.run(["tmux", "kill-server"], capture_output=True)
        model.shutdown()
        model.server_close()
        awaited()
        shutil.rmtree(sockets)


@pytest.fixture
def start(host: Callable[..., Real], kind: type[Real]) -> Callable[..., Real]:
    return partial(host, kind)


@pytest.fixture
def agent_repo(own_home: Path) -> Path:
    """The agent repo of the project the sessions work in, with what a session runs there to write a handoff and to pick one up."""
    work = own_home / "work"
    (work / "agent/tickets").mkdir(parents=True)
    (own_home / ".gitconfig").write_text("[user]\n\tname = a\n\temail = a@b.c\n")
    subprocess.run(["git", "init", "-q", str(work / "agent")], check=True)
    (work / "pickup").symlink_to(ROOT / "mx/skills/handoff/pickup.py")
    (work / "hand-off").write_text("""#!/bin/sh -e
mkdir -p agent/handoffs
printf -- '---\\nsession: %s\\ngoes-on: here\\n---\\n\\n# Next\\n\\nGo on.\\n' "$(session-page --id)" > "agent/handoffs/$1.md"
git -C agent add handoffs
git -C agent commit -qm "hand off $1"
""")
    (work / "hand-off").chmod(0o755)
    return work / "agent"


def hands_off(session: Real, agent_repo: Path, to: str) -> None:
    """The session writes the handoff and commits it, which agy answers the model without where it takes longer than seconds."""
    assert session.says(f"run: ./hand-off {to}")
    until(lambda: subprocess.run(["git", "-C", str(agent_repo), "cat-file", "-e", f"HEAD:handoffs/{to}.md"], capture_output=True).returncode == 0,
          lambda: f"no handoff:\n{session.screen()}")


@pytest.mark.starts_process
def test_a_second_process_is_refused_with_its_message_kept_and_the_session_keeps_its_id(start: Callable[..., Real]) -> None:
    first = start()
    assert first.says("said first")
    session, code, context = first.record()["id"], first.record()["code"], first.context()
    assert any(f"mx knows this session as {code}" in said for said in Model.heard), "the agent is told"
    until(lambda: code in " ".join(first.screen().split("\n")[-5:]), lambda: f"its last lines do not name it:\n{first.screen()}")
    assert first.says("run: sessions id")
    assert any(re.search(rf"(tool_result|functionResponse).*{session}", said) for said in Model.heard), "a shell of the session prints its id"

    way = f"open in another window: `tmux switch-client -t {first.pane}` goes there"
    second, running = start(context), start()
    running.resumes(context, "said first")
    for window in (second, running):
        until(lambda: way in window.shown() and code in window.shown(), lambda: f"it is not told as it opens:\n{window.screen()}")
    running.closes()
    assert not second.says("said in the second")
    assert way in second.shown().rsplit("Not answered: ", 1)[1]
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


def with_mx(home: Path) -> None:
    """Has a `claude` that is given no plugin load this mx."""
    (claude := home / "bin/claude").write_text(f'#!/bin/sh\ncase "$*" in *--plugin-dir*) ;; *) set -- --plugin-dir {home}/mx "$@" ;; esac\nexec {shutil.which("claude")} "$@"\n')
    claude.chmod(0o755)


@pytest.mark.starts_process
@pytest.mark.needs("claude")
def test_a_session_that_one_starts_stands_in_a_window_of_its_repo_and_its_record_names_that_one(host: Callable[..., Real], own_home: Path) -> None:
    with_mx(own_home)
    work = own_home / "work"
    (work / ".git").mkdir()
    (begin := work / "start-board").write_text(f"#!/bin/sh\necho 'draw the board' | {ROOT}/mx/bin/sessions start --name board --dir {work} --kind code\n")
    begin.chmod(0o755)
    boss = host(Claude)
    assert boss.says("run: ./start-board")
    drawn = lambda: next((r for r in base_harness.recorded_under(base_harness.records()) if r["started_by"] == boss.record()["id"]), None)
    record = until(drawn, lambda: f"no record names it; the windows are {tmux('list-windows', '-a')}, and it said:\n{boss.screen()}")
    pane = tmux("list-panes", "-t", "=work:=board", "-F", "#{pane_id} #{pane_pid}").split()
    assert [record["held"]["pane"], str(record["held"]["pid"])] == pane
    report = f"sessions tell --to {boss.record()['code']}"
    until(lambda: any("draw the board" in said and report in said for said in Model.heard), lambda: f"it was not asked:\n{tmux('capture-pane', '-p', '-t', pane[0])}")


STARTED = {"claude": "claude-opus-5-5", "agy": "gemini-3.1-pro"}  # pi is no base harness that `sessions start` opens
OPENED = [pytest.param(name, id=name, marks=pytest.mark.needs(name)) for name in STARTED]


@pytest.fixture
def sessions_at(host: Callable[..., Real], own_home: Path, tmp_path_factory: pytest.TempPathFactory) -> Callable[..., subprocess.CompletedProcess]:
    """The `sessions` command on this host, or on a desk that reaches it by ssh as the machine `away`: a home, a state directory and a host's name apart."""
    with_mx(own_home)
    (own_home / ".local/bin").mkdir(parents=True)
    (own_home / ".local/bin/job").symlink_to(own_home / "mx/bin/job")
    desk = tmp_path_factory.mktemp("desk")
    (ssh := desk / "bin/ssh").parent.mkdir()
    ssh.write_text(f"""#!/bin/sh
for line; do :; done
exec bwrap --dev-bind / / --unshare-user --unshare-uts --hostname away env HOME={own_home} XDG_STATE_HOME={own_home}/state SHELL=/bin/sh sh -c "$line"
""")
    ssh.chmod(0o755)
    (listed := desk / "machines.json").write_text(json.dumps([{"name": "away", "ssh": "max@away", "sessions": True}]))
    at_desk = {"HOME": str(desk), "XDG_STATE_HOME": str(desk / "state"), "MACHINES_FILE": str(listed), "PATH": f"{ssh.parent}:{os.environ['PATH']}"}

    def run(*args: str, stdin: str, elsewhere: bool = False, mx: Path = own_home / "mx") -> subprocess.CompletedProcess:
        return subprocess.run([mx / "bin/sessions", *args], input=stdin, capture_output=True, text=True, timeout=300, check=False,
                              env=os.environ | (at_desk if elsewhere else {}))
    return run


@pytest.mark.starts_process
@pytest.mark.parametrize("elsewhere", [False, True], ids=["here", "elsewhere"])
@pytest.mark.parametrize("name", OPENED)
def test_a_message_to_the_code_that_a_start_printed_finds_the_session_at_once(
        sessions_at: Callable[..., subprocess.CompletedProcess], own_home: Path, awaited: Callable[..., None], name: str, elsewhere: bool) -> None:
    started = sessions_at("start", "--name", "board", "--dir", str(own_home / "work"), "--kind", "code", "--model", STARTED[name], stdin="draw the board", elsewhere=elsewhere)
    assert started.returncode == 0, started.stderr
    code = re.search(r"^It is session (\w+) \(board\)", started.stdout, re.M)
    assert code, f"{started.stdout}\n{tmux('capture-pane', '-p', '-t', '=work:=board')}"
    told = sessions_at("tell", "--to", code[1], stdin="the ink is blue", elsewhere=elsewhere)
    awaited("link.py", kill=True)
    assert told.returncode == 0, told.stderr
    assert told.stdout.startswith(f"on its way to {code[1]} (board), which is on " if elsewhere else f"waits for {code[1]} (board), which is told of it at its next turn"), told.stdout


@pytest.mark.starts_process
@pytest.mark.parametrize("name", OPENED)
def test_a_start_that_a_trust_dialog_holds_answers_without_a_code_and_says_so(sessions_at: Callable[..., subprocess.CompletedProcess], own_home: Path, name: str) -> None:
    (own_home / "strange").mkdir()
    started = sessions_at("start", "--name", "board", "--dir", str(own_home / "strange"), "--kind", "code", "--model", STARTED[name], stdin="draw the board",
                          mx=ROOT / "mx")
    assert started.returncode == 0, started.stderr
    screen = tmux("capture-pane", "-p", "-t", "=strange:=board")
    assert "It has no code yet" in started.stdout and "its trust dialog may hold the prompt" in started.stdout, f"{started.stdout}\n{screen}"
    assert "trust" in screen.lower(), screen


@pytest.mark.starts_process
def test_a_refused_message_is_sent_again_with_its_image_and_nothing_pasted_twice(start: Callable[..., Real], own_home: Path) -> None:
    (image := own_home / "work/blue.png").write_bytes(PNG)
    first = start()
    assert first.says("said first")
    context = first.context()
    if first.attached:
        second = start(context)
        second.pastes_image(image)
        second.types(" what is this")
    else:  # pi takes an image by its path in the message, or beside the first one from its command line
        second = start(context, f"@{image}", "what is this")
    until(lambda: "Not answered: " in second.shown(), lambda: f"it is not refused:\n{second.screen()}")
    assert first.says("said meanwhile")
    first.closes()
    second.resends("what is this", context)
    until(lambda: any("what is this" in said for said in Model.heard), lambda: f"it is not sent:\n{second.screen()}")
    assert any("what is this" in said and base64.b64encode(PNG).decode() in said for said in Model.heard), "the model has no image"


@pytest.mark.starts_process
def test_a_scripts_run_on_a_session_that_is_open_fails_and_says_why(start: Callable[..., Real], kind: type[Real], own_home: Path) -> None:
    first = start()
    assert first.says("said first")
    session, context = first.record()["id"], first.context()
    refused = kind.runs(own_home, context, "said by a script")
    assert (refused.returncode, refused.stdout.strip()) == (kind.refuses, ""), refused
    assert f"Not answered: session {first.record()['code']}" in refused.stderr and "input box" not in refused.stderr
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
def test_a_session_goes_on_through_a_resume_a_compaction_and_a_handoff_and_a_fork_names_it(start: Callable[..., Real], agent_repo: Path) -> None:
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

    assert second.says("said with what a new context is told")  # which the model hears after it
    hands_off(second, agent_repo, "next")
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
def test_a_context_cleared_after_a_handoff_is_offered_it(start: Callable[..., Real], agent_repo: Path) -> None:
    window = start()
    assert window.says("said first")
    hands_off(window, agent_repo, "next")
    session, wrote = window.record()["id"], window.context()
    window.types(window.clear)
    until(lambda: window.context() != wrote, lambda: f"it did not clear:\n{window.screen()}")
    assert window.says("said after the clear")
    offered = f"Continue from {agent_repo}/handoffs/next.md: first run"
    assert any(offered in said for said in Model.heard), "the model is not told of it"
    assert window.record()["id"] == session


@pytest.mark.starts_process
@pytest.mark.skipif(not THERE[Claude], reason="needs claude")
def test_a_session_goes_on_in_a_fresh_context_when_it_judges_so_with_nobody_pressing(host: Callable[..., Real], agent_repo: Path, own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """With a hub that runs by its path, and a context under every mark."""
    socket = Path(os.environ["TMUX_TMPDIR"]) / "hub"
    monkeypatch.setenv("CONTAINER_HUB_SOCKET", str(socket))
    with (own_home / "hub.log").open("w") as log:
        hub = subprocess.Popen([ROOT / "mx/bin/container-hub", "--socket", socket, "--url", "http://hub.invalid"], stderr=log)
    try:
        until(socket.exists, lambda: (own_home / "hub.log").read_text())
        window = host(Claude)
        assert window.says("said first")
        session, wrote = window.record()["id"], window.context()
        hands_off(window, agent_repo, "next")
        told = lambda of: next((said for said in Model.heard if of in said), "")
        until(lambda: told(f"Continue from {agent_repo}/handoffs/next.md: first run"), lambda: f"it does not go on:\n{window.screen()}\n{(own_home / 'hub.log').read_text()}")
        assert told("can go on in a fresh context whenever you judge it worth it"), "it was not told that it may"
        assert "said first" not in told(f"Continue from {agent_repo}/handoffs/next.md: first run"), "the context is not a fresh one"
        assert (window.record()["id"], [c["id"] for c in window.record()["contexts"]]) == (session, [wrote, window.context()])
        units = lambda: [u["unit"] for u in json.loads(subprocess.run(["curl", "-s", "--unix-socket", socket, "http://hub/api/hub"], capture_output=True, text=True).stdout)["units"] if u["unit"] != "loose"]
        until(lambda: units() == [window.context()], lambda: f"the hub does not list the one session: {units()}")
    finally:
        hub.terminate()
        hub.wait()


@pytest.mark.starts_process
@pytest.mark.parametrize("then", HARNESSES[1:])
@pytest.mark.needs("claude")
def test_a_session_goes_on_in_another_program_and_back(host: Callable[..., Real], agent_repo: Path, own_home: Path, then: type[Real]) -> None:
    first = host(Claude)
    assert first.says("said first")
    page = lambda context: next(iter(own_home.glob(f"**/session-pages/{context}/index.html")), None)
    began = first.record()
    until(lambda: page(first.context()), lambda: "it has no page")
    page(first.context()).with_name("session.md").write_text("# Ledger import\n")
    ran: list[Real] = [first]
    for kind in (then, Claude):
        hands_off(ran[-1], agent_repo, f"to-{kind.name}")
        ran.append(host(kind))
        assert ran[-1].says("said before the pickup")
        assert ran[-1].says(f"run: ./pickup agent/handoffs/to-{kind.name}.md")
        until(lambda: ran[-1].record()["id"] == began["id"], lambda: f"it is another session:\n{ran[-1].screen()}")
        assert not ran[-2].says("said after the handoff"), "the one that wrote it goes on too"
        assert f"tmux switch-client -t {ran[-1].pane}" in ran[-2].shown()
    record = ran[-1].record()
    assert [(c["harness"], c["id"]) for c in record["contexts"]] == [(one.name, one.context()) for one in ran]
    assert (record["code"], record["names"]) == (began["code"], ["Ledger import"])
    listed = lambda: [(one["id"], one["state"]) for one in base_harness.every_session(time.time())[1]]
    until(lambda: listed() == [(began["id"], "idle")], lambda: f"not the one session, idle: {listed()}")
    paged = [context for one in ran if page(context := one.context())]
    assert paged == [one.context() for one in ran if one.name != "pi"], "pi draws none"
    for earlier, later in pairwise(paged):
        until(lambda: page(earlier).as_uri() in page(later).read_text(), lambda: f"{later} does not link {earlier}")
        until(lambda: page(later).as_uri() in page(earlier).read_text(), lambda: f"{earlier} does not link {later}")


@pytest.mark.starts_process
def test_where_no_record_can_be_kept_the_session_goes_on_and_says_so(start: Callable[..., Real]) -> None:
    base_harness.records().parent.mkdir(parents=True, exist_ok=True)
    base_harness.records().write_text("no directory")
    first = start()
    assert first.says("said first")
    until(lambda: "goes on without" in first.shown(), lambda: f"it is not said:\n{first.screen()}")


@pytest.mark.needs("claude")
@pytest.mark.starts_process
def test_a_renewal_reads_the_whole_of_an_idle_session_and_leaves_no_trace_in_it(host: Callable[..., Real], own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`idle-caches renew` by its path. The API's cache is of a prompt's beginning, so a fork that begins as the session did reads it."""
    monkeypatch.setattr(Model, "usage", {"input_tokens": 2, "cache_read_input_tokens": 90_000, "cache_creation_input_tokens": 50, "output_tokens": 5,
                                         "cache_creation": {"ephemeral_1h_input_tokens": 50, "ephemeral_5m_input_tokens": 0}})
    settings, hooked = own_home / ".claude/settings.json", own_home / "hooked"
    events = ("SessionStart", "UserPromptSubmit", "Stop", "SessionEnd")
    settings.write_text(json.dumps(json.loads(settings.read_text()) | {"hooks": {event: [{"hooks": [{"type": "command", "command": f"echo {event} >> {hooked}"}]}] for event in events}}))
    session = host(Claude)
    assert session.says("said first")
    assert hooked.read_text().split() == ["SessionStart", "UserPromptSubmit", "Stop"]
    kept = lambda: {path: path.read_bytes() for place in (hooked, own_home / ".claude/projects", own_home / ".claude/session-pages", base_harness.records(), base_harness.state() / "hooks.jsonl")
                    for path in (place.rglob("*") if place.is_dir() else [place]) if path.is_file()}
    command = [str(ROOT / "mx/bin/idle-caches")]
    until(lambda: any(b'"turn_duration"' in text for text in kept().values()), lambda: "the turn's last line is not in the transcript")
    record, before, heard = session.record(), kept(), len(Model.heard)
    renewed = subprocess.run([*command, "renew", "--every", "0.0001"], capture_output=True, text=True, timeout=120)
    assert renewed.stdout.startswith(f"{record['code']}: ") and "renewed: read 90,000, wrote 50" in renewed.stdout, renewed
    [asked] = Model.heard[heard:]
    assert "said first" in asked and "Reply with ok" in asked
    assert Model.opened[-1] == Model.opened[-2]
    after = kept()
    assert {str(path): (before.get(path, b"")[-400:], after.get(path, b"")[-400:]) for path in before.keys() | after.keys() if before.get(path) != after.get(path)} == {}
    [pause] = json.loads(subprocess.run([*command, "show", "--json"], capture_output=True, text=True, check=True).stdout)["open"]
    assert (pause["session"], pause["size"], [one["read"] for one in pause["renewals"]]) == (record["id"], 90_052, [90_000])


@pytest.mark.needs("claude")
@pytest.mark.starts_process
def test_an_idle_session_past_its_last_renewal_is_asked_to_hand_off_in_its_own_pane(host: Callable[..., Real], agent_repo: Path, own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Model, "usage", {"input_tokens": 2, "cache_read_input_tokens": 310_000, "cache_creation_input_tokens": 50, "output_tokens": 5,
                                         "cache_creation": {"ephemeral_1h_input_tokens": 50, "ephemeral_5m_input_tokens": 0}})
    session = host(Claude)
    assert session.says("said first")
    record, command = session.record(), [str(ROOT / "mx/bin/idle-caches")]
    renew = lambda: subprocess.run([*command, "renew", "--times", "0", "--every", "0.0001"], capture_output=True, text=True, timeout=120).stdout
    with tempfile.TemporaryDirectory(prefix="hub-") as there, socket.socket(socket.AF_UNIX) as hub:
        hub.bind(f"{there}/hub.sock")
        hub.listen()
        monkeypatch.setenv("CONTAINER_HUB_SOCKET", f"{there}/hub.sock")
        session.types("half a thought", enter=False)
        assert "not handed off: the input box" in renew()
        tmux("send-keys", "-t", session.pane, "C-u")
        until(lambda: "half a thought" not in session.shown(), lambda: f"the draft stays:\n{session.screen()}")
        assert renew().startswith(f"{record['code']}: ")
    until(lambda: any("asked by idle-caches" in said and "A handoff is the conversation compacted" in said for said in Model.heard), lambda: f"the skill did not run:\n{session.screen()}")
    until(lambda: session.state() == "idle", lambda: f"its turn did not end:\n{session.screen()}")
    renew()
    [pause] = json.loads(subprocess.run([*command, "show", "--json"], capture_output=True, text=True, check=True).stdout)["ended"]
    assert (pause["session"], pause["how"]) == (record["id"], "asked to hand off")
    assert pause["came_of"]["spent_usd"] != 0, "the request reads as its user's own prompt, before the first call of the handoff"


@pytest.fixture
def watching(host: Callable[..., Real]) -> Iterator[None]:
    """`killed-sessions` runs, as its user service has it run."""
    service = subprocess.Popen([ROOT / "mx/services/killed-sessions"], stderr=subprocess.DEVNULL)
    try:
        until((base_harness.state() / "watched-sessions.json").exists, lambda: "it did not start")
        yield
    finally:
        service.kill()
        service.wait()


def killed_ones() -> list[dict]:
    return json.loads(subprocess.run([ROOT / "mx/adapters/sessions", "killed"], capture_output=True, text=True, check=True).stdout)


@pytest.mark.starts_process
def test_a_session_its_user_ends_in_any_way_is_not_listed_and_those_of_a_killed_tmux_server_are(watching: None, start: Callable[..., Real]) -> None:
    def twice(one: Real) -> None:
        tmux("send-keys", "-t", one.pane, "C-c")
        if one.asks_again:
            until(lambda: one.asks_again in one.shown(), lambda: f"it does not ask for another:\n{one.screen()}")
        tmux("send-keys", "-t", one.pane, "C-c")
    ways = [lambda one: one.types("/quit" if one.name == "pi" else "/exit"), twice, Real.closes]
    if start.args[0] is not Agy:  # agy ends at no Ctrl-D
        ways.append(lambda one: tmux("send-keys", "-t", one.pane, "C-d", "C-d"))
    each = [start() for _ in ways]
    left = start()
    for one in (*each, left):
        assert one.says("said first")
    context = left.context()
    for one, end in zip(each, ways, strict=True):
        end(one)
        until(lambda one=one: base_harness.began(one.pid) is None, lambda one=one: f"it still runs:\n{one.screen()}")
    os.kill(int(tmux("display-message", "-p", "#{pid}")), signal.SIGKILL)
    [record] = until(killed_ones, lambda: "the one the server took with it is not listed")
    assert (record["id"], record["cause"]) == (context, "its tmux ended from outside (SIGKILL)")


@pytest.mark.starts_process
def test_a_killed_session_is_listed_until_the_command_it_is_listed_with_has_resumed_it(watching: None, start: Callable[..., Real], own_home: Path) -> None:
    (own_home / "bin/pi").write_text(f'#!/bin/sh\nexec {shlex.join(Pi.command)} "$@"\n')
    (own_home / "bin/pi").chmod(0o755)
    closed, killed = start(), start()
    assert closed.says("said first") and killed.says("said to the other")
    context, name = killed.context(), killed.record()["names"]
    closed.closes()
    os.kill(killed.pid, signal.SIGKILL)
    [record] = until(killed_ones, lambda: "it is not listed")
    assert (record["id"], record["harness"], record["cwd"], record["cause"]) == (context, killed.name, str(own_home / "work"), "ended from outside (SIGKILL)")
    assert not name or record["name"] == name[0]
    tmux("new-session", "-d", record["resume"])
    until(lambda: not killed_ones(), lambda: f"it is still listed:\n{tmux('list-panes', '-a')}")
    assert [s.id for s in base_harness.live_sessions()] == [context]


@pytest.mark.needs("agy")
@pytest.mark.starts_process
def test_agy_does_not_run_a_call_that_messages_another_session(host: Callable[..., Real]) -> None:
    other, own = host(Agy), host(Agy)
    assert other.says("said first")
    assert own.says(f"run: ./agentapi send-message {other.context()} merged")
    assert any("denied by pre-tool hook" in said and f"sessions tell --to {other.record()['code']}" in said for said in Model.heard)


# The tools each base harness offers a session, looked through for one that messages another session.
LOOKED_THROUGH = {
    "claude": {
        "Agent", "AskUserQuestion", "Bash", "CronCreate", "CronDelete", "CronList", "Edit", "EnterPlanMode", "EnterWorktree", "ExitPlanMode", "ExitWorktree",
        "ListAgents", "McpTaskCheck", "Monitor", "NotebookEdit", "Read", "ReportFindings", "ScheduleWakeup", "SendMessage", "Skill", "TaskStop", "WebFetch",
        "WebSearch", "Workflow", "Write"},
    "agy": {
        "ask_question", "define_subagent", "edit_file", "invoke_subagent", "manage_subagents", "manage_task", "read_file", "run_command", "run_workflow",
        "schedule", "search_web", "send_message", "swarm", "update_steps", "write_file"},
    "pi": {"bash", "edit", "read", "write"},
}


@pytest.mark.starts_process
def test_a_tool_that_a_new_version_brings_is_looked_at_for_messages_to_another_session(start: Callable[..., Real], kind: type[Real], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENABLE_TOOL_SEARCH", "false")  # Claude Code otherwise leaves some tools out of its request
    assert start().says("said first")
    groups = [tool for _, tools, _ in Model.opened for tool in tools]
    offered = {tool["name"] for group in groups for tool in group.get("functionDeclarations", [group])}
    adapter = base_harness.ADAPTERS[kind.name]
    assert set(adapter.MESSAGES_BY) <= offered
    assert offered - LOOKED_THROUGH[kind.name] == set(), (
        f"{kind.name} has tools it did not offer in {adapter.LOOKED_UP_IN}. One that messages another session goes into MESSAGES_BY in "
        f"mx/adapters/{kind.name}/{kind.name}.py, with a hook that refuses it; then name each in LOOKED_THROUGH and the version in LOOKED_UP_IN.")
