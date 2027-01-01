"""Full-path checks of durable job mail across real Claude Code, Antigravity, and pi sessions in tmux, against a local
stand-in model endpoint (zero credentials required). Run: make test-full-path TESTS=mx/adapters/test_mail_full_path.py

Covers:
- Closed session hears of its job's end when resumed, once, on Claude Code, Antigravity, and pi.
- Killed tmux server tells unended job as cut off and unmailed ended job as ended.
- Session that went through `/clear` (or `/new`) or a handoff (`pickup.py`) hears of its job's end.
- Idle session is woken immediately with no waiting process left beside the job.
"""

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
from contextlib import suppress
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

import base_harness
import mailbox
from mailbox_checks import notes_open

ROOT = Path(__file__).resolve().parents[2]
PI = ROOT / "hypervisor/extension/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js"
KEY = "stand-in-key-0123456789"

pytestmark = pytest.mark.full_path


class Model(BaseHTTPRequestHandler):
    """Runs the shell command named after `run: ` in the last turn, and answers anything else with `noted`."""

    heard: list[str] = []

    def do_GET(self) -> None:
        self.answer("application/json", "{}")

    do_HEAD = do_GET

    def do_POST(self) -> None:
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        anthropic = "/v1/messages" in self.path
        turns = asked.get("messages" if anthropic else "contents") or [{}]
        if asked.get("tools"):
            self.heard.append(json.dumps(turns))
        last_one = json.dumps(turns[-1])
        ran = "tool_result" in last_one or "functionResponse" in last_one
        if not ran and turns[-1].get("role") == "user":
            trailing = []
            for turn in reversed(turns):
                if turn.get("role") != "user":
                    break
                trailing.append(json.dumps(turn))
            last = "\n".join(reversed(trailing))
        else:
            last = last_one
        command = ""
        # Multi-step turn: `steps: cmd1 | cmd2` runs each command on its own step of the same turn.
        for idx in range(len(turns) - 1, -1, -1):
            raw = json.dumps(turns[idx])
            if "tool_result" in raw or "functionResponse" in raw or "Job step-job ended" in raw:
                continue
            if turns[idx].get("role") == "user" and (ms := re.search(r"steps: ([^\n\"\\]+)", raw)):
                cmds = [c.strip() for c in ms[1].split("|")]
                done = sum(1 for t in turns[idx + 1:] if "tool_result" in json.dumps(t) or "functionResponse" in json.dumps(t))
                if done < len(cmds):
                    command = cmds[done]
                break
            if turns[idx].get("role") == "user":
                break
        if not command:
            command = m[1] if (m := re.search(r"run: ((?:\./|job |sh )[^\n\"\\]+)", last)) and not ran else ""
        if not anthropic:
            part = (
                {"functionCall": {"name": "run_command", "args": {"CommandLine": command, "WaitMsBeforeAsync": 10000, "toolSummary": "Run it"}}}
                if command else {"text": "noted"}
            )
            said = {"candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP", "index": 0}],
                    "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 5, "totalTokenCount": 105}}
            return self.answer("text/event-stream", f"data: {json.dumps(said)}\r\n\r\n") if "stream" in self.path else self.answer("application/json", json.dumps(said))
        shell = next((tool["name"] for tool in asked.get("tools") or [] if tool["name"].lower() == "bash"), "")
        block, delta = (
            ({"type": "tool_use", "id": f"toolu_{len(self.heard)}", "name": shell, "input": {}},
             {"type": "input_json_delta", "partial_json": json.dumps({"command": command})})
            if command and shell else ({"type": "text", "text": ""}, {"type": "text_delta", "text": "noted"})
        )
        usage = {"input_tokens": 17, "cache_read_input_tokens": 4321, "cache_creation_input_tokens": 0, "output_tokens": 5}
        events = [
            {"type": "message_start", "message": {"id": f"msg_{len(self.heard)}", "type": "message", "role": "assistant", "model": asked.get("model"), "content": [], "stop_reason": None, "usage": usage}},
            {"type": "content_block_start", "index": 0, "content_block": block}, {"type": "content_block_delta", "index": 0, "delta": delta},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": "tool_use" if block["type"] == "tool_use" else "end_turn"}, "usage": {"output_tokens": 5}},
            {"type": "message_stop"},
        ]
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


def until[T](done: Callable[[], T], what: Callable[[], str], seconds: float = 30) -> T:
    """Polls until a real base harness's screen, transcript, or state file reflects an action."""
    deadline = time.monotonic() + seconds
    while not (got := done()):
        assert time.monotonic() < deadline, what()
        time.sleep(0.1)
    return got


class Real:
    name = ""
    clear = "/clear"
    command: tuple[str, ...] = ()
    resuming = ""

    def __init__(self, home: Path, *resuming: str) -> None:
        self.home = home
        self.pane = tmux("new-session", "-d", "-P", "-F", "#{pane_id}", "-x", "150", "-y", "50", "-c", str(home / "work"), shlex.join([*self.command, *resuming]))
        self.pid = int(tmux("display-message", "-p", "-t", self.pane, "#{pane_pid}"))
        until(self.ready, lambda: f"{self.name} did not start:\n{self.screen()}")

    @classmethod
    def sets_up(cls, home: Path, url: str) -> dict[str, str]: ...
    def ready(self) -> bool: ...

    def screen(self) -> str:
        return tmux("capture-pane", "-p", "-J", "-S", "-200", "-t", self.pane)

    def shown(self) -> str:
        return " ".join(re.sub(r"[│▎∷⚠]", " ", self.screen()).split())

    def types(self, text: str) -> None:
        tmux("send-keys", "-t", self.pane, "-l", text)
        until(lambda: text in self.shown(), lambda: f"{text!r} is not in the box:\n{self.screen()}")
        tmux("send-keys", "-t", self.pane, "Enter")

    def says(self, text: str) -> None:
        heard = len(Model.heard)
        self.types(text)
        until(lambda: any(text in said for said in Model.heard[heard:]), lambda: f"model did not hear {text!r}:\n{self.screen()}")
        until(lambda: self.state() in ("idle", "background"), lambda: f"turn did not end (state={self.state()!r}):\n{self.screen()}")

    def entry(self) -> base_harness.LiveSession | None:
        return next((s for s in base_harness.live_sessions() if s.pid == self.pid), None)

    def state(self) -> str:
        return entry.state if (entry := self.entry()) else ""

    def context(self) -> str:
        return until(self.entry, lambda: f"no registry entry:\n{self.screen()}").id

    def record(self) -> dict:
        return until(lambda: base_harness.by_context(self.context()), lambda: f"no record:\n{self.screen()}")

    def closes(self) -> None:
        with suppress(subprocess.CalledProcessError):
            tmux("kill-pane", "-t", self.pane)
        until(lambda: base_harness.began(self.pid) is None, lambda: f"{self.name} pid {self.pid} still runs")


class Claude(Real):
    name = "claude"
    command = ("claude", "--model", "claude-opus-5-5", "--dangerously-skip-permissions", "--plugin-dir", str(ROOT / "mx"))
    resuming = "--resume"

    @classmethod
    def sets_up(cls, home: Path, url: str) -> dict[str, str]:
        (home / ".claude").mkdir()
        (home / ".claude/settings.json").write_text(json.dumps({
            "skipDangerousModePermissionPrompt": True, "crossSessionInbound": "accept", "statusLine": {"type": "command", "command": str(ROOT / "mx/adapters/status-line")}}))
        (home / ".claude.json").write_text(json.dumps({
            "hasCompletedOnboarding": True, "theme": "dark", "customApiKeyResponses": {"approved": [KEY[-20:]], "rejected": []},
            "projects": {str(home / "work"): {"hasTrustDialogAccepted": True, "hasCompletedProjectOnboarding": True}}}))
        return {"ANTHROPIC_BASE_URL": url, "ANTHROPIC_API_KEY": KEY, "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1"}

    def ready(self) -> bool:
        return self.state() == "idle" and "❯" in self.screen()


class Agy(Real):
    name = "agy"
    command = ("agy", "--no-server", "--dangerously-skip-permissions")
    resuming = "--conversation"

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
    command = ("node", str(PI), "--offline", "--model", "stand-in/claude-opus-5-5")
    resuming = "--session"

    @classmethod
    def sets_up(cls, home: Path, url: str) -> dict[str, str]:
        (repo := home / "repos/github/MaxWolf-01/agents").parent.mkdir(parents=True)
        repo.symlink_to(ROOT)
        base_harness.ADAPTERS["pi"].Install().run()
        model = {"id": "claude-opus-5-5", "name": "stand-in", "reasoning": False, "input": ["text", "image"], "contextWindow": 200000, "maxTokens": 8000,
                 "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}}
        (home / ".pi/agent/models.json").write_text(json.dumps({"providers": {"stand-in": {
            "baseUrl": url, "api": "anthropic-messages", "apiKey": KEY, "models": [model]}}}))
        (home / ".pi/agent/settings.json").write_text(json.dumps({"quietStartup": True}))
        return {}

    def ready(self) -> bool:
        return "claude-opus-5-5" in self.screen() and self.state() == "idle"

    def says(self, text: str) -> None:
        super().says(text)
        if base_harness.records().is_dir():
            idle = json.loads((base_harness.state() / f"pi/running/{self.pid}.json").read_text())["changed"]
            until(lambda: self.record()["held"]["last"] >= idle, lambda: "pi turn end not recorded")


THERE = {Claude: shutil.which("claude"), Agy: shutil.which("agy"), Pi: PI.exists() and shutil.which("node")}
HARNESSES = [pytest.param(kind, id=kind.name, marks=pytest.mark.skipif(not there, reason=f"needs {kind.name}")) for kind, there in THERE.items()]


@pytest.fixture(params=HARNESSES)
def kind(request: pytest.FixtureRequest) -> type[Real]:
    return request.param


@pytest.fixture
def env_setup(own_home: Path, monkeypatch: pytest.MonkeyPatch, awaited: Callable[..., None]) -> Iterator[tuple[Callable[..., Real], Path, Path]]:
    """Starts a stand-in model server, isolated tmux server, isolated `JOB_STATE_DIR`, and helper scripts in `work/`."""
    Model.heard.clear()
    model = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    work = own_home / "work"
    work.mkdir()
    jobs = own_home / "jobs"
    jobs.mkdir()
    sockets = tempfile.mkdtemp(prefix="mail-")
    job_sock = Path(sockets) / "jobs.sock"
    for name in [n for n in os.environ if n.startswith(("CLAUDE", "ANTIGRAVITY", "ANTHROPIC", "PI_", "MX_", "TMUX", "DISPATCH", "JOB_"))]:
        monkeypatch.delenv(name)
    (opener := own_home / "bin/xdg-open").parent.mkdir()
    opener.write_text("#!/bin/sh\n")
    opener.chmod(0o755)
    # Helper scripts that the stand-in model invokes by short `run: ./script ...` prompts.
    (work / "start-job").write_text("#!/bin/sh -e\nexec job run \"$1\" -- sh -c 'until [ -e \"$0\" ]; do sleep 0.1; done' \"$2\"\n")
    (work / "start-job").chmod(0o755)
    (work / "start-sleep").write_text("#!/bin/sh -e\nexec job run \"$1\" -- sh -c 'echo $$ > \"$0\"; exec sleep 300' \"$2\"\n")
    (work / "start-sleep").chmod(0o755)
    (work / "end-and-wait").write_text(
        "#!/bin/sh -e\n"
        ": > \"$2\"\n"
        "i=0; until [ -e \"$JOB_STATE_DIR/$1/mailed\" ]; do sleep 0.05; i=$((i+1)); [ $i -lt 400 ] || exit 1; done\n"
        "echo step1-done\n"
    )
    (work / "end-and-wait").chmod(0o755)
    (work / "end-and-fail").write_text(
        "#!/bin/sh -e\n"
        ": > \"$2\"\n"
        "i=0; until [ -e \"$JOB_STATE_DIR/$1/mailed\" ]; do sleep 0.05; i=$((i+1)); [ $i -lt 400 ] || exit 1; done\n"
        "echo step1-failed\n"
        "exit 1\n"
    )
    (work / "end-and-fail").chmod(0o755)
    (work / "step-two").write_text("#!/bin/sh -e\necho step2-done\n")
    (work / "step-two").chmod(0o755)
    (work / "show-in-step").write_text("#!/bin/sh -e\njob run \"$1\" -- true\njob wait \"$1\"\n")
    (work / "show-in-step").chmod(0o755)
    (work / "big-output").write_text("#!/bin/sh -e\nhead -c 220000 /dev/zero | tr '\\0' x\necho\n")
    (work / "big-output").chmod(0o755)
    (work / "agent/tickets").mkdir(parents=True)
    (own_home / ".gitconfig").write_text("[user]\n\tname = a\n\temail = a@b.c\n")
    subprocess.run(["git", "init", "-q", str(work / "agent")], check=True)
    (work / "pickup").symlink_to(ROOT / "mx/skills/handoff/pickup.py")
    (work / "hand-off").write_text(
        "#!/bin/sh -e\nmkdir -p agent/handoffs\n"
        "printf -- '---\\nsession: %s\\n---\\n\\n# Next\\n\\nGo on.\\n' \"$(session-page --id)\" > \"agent/handoffs/$1.md\"\n"
        "git -C agent add handoffs\ngit -C agent commit -qm \"hand off $1\"\n"
    )
    (work / "hand-off").chmod(0o755)

    env = {
        "TMUX_TMPDIR": sockets,
        "JOB_STATE_DIR": str(jobs),
        "JOB_TMUX_SOCKET": str(job_sock),
        "PATH": f"{ROOT / 'mx/bin'}:{opener.parent}:{os.environ['PATH']}",
    }
    for k in (k for k, there in THERE.items() if there):
        env |= k.sets_up(own_home, f"http://127.0.0.1:{model.server_port}")
    for name, value in env.items():
        monkeypatch.setenv(name, value)

    started: list[Real] = []

    def begin(k: type[Real], context: str = "") -> Real:
        started.append(k(own_home, k.resuming, context) if context else k(own_home))
        return started[-1]

    try:
        yield begin, jobs, job_sock
    finally:
        for one in started:
            one.closes()
        subprocess.run(["tmux", "kill-server"], capture_output=True)
        subprocess.run(["tmux", "-S", str(job_sock), "kill-server"], capture_output=True)
        model.shutdown()
        model.server_close()
        awaited(within=20)
        shutil.rmtree(sockets, ignore_errors=True)


def await_agent_known(jobs: Path, name: str) -> int:
    """Waits until `job`'s meta has `agent=` populated and returns its runner PID."""
    until(lambda: (jobs / name / "agent").exists(), lambda: f"agent never learned for {name}; dirs={[p.name for p in jobs.iterdir()]}; last_heard={Model.heard[-2:]}")
    meta = mailbox.parse_meta(jobs / name / "meta")
    assert meta and meta.get("agent")
    return int(meta["pid"])


def await_runner_gone(pid: int) -> None:
    until(lambda: base_harness.began(pid) is None, lambda: f"runner pid {pid} still alive (waiting process left?)")


@pytest.mark.starts_process
def test_closed_session_hears_its_jobs_end_once_on_resume(
    env_setup: tuple[Callable[..., Real], Path, Path], kind: type[Real], own_home: Path
) -> None:
    """Closed session hears of its job's end once on resume, with no waiting process beside the job."""
    begin, jobs, _ = env_setup
    start = partial(begin, kind)
    work = own_home / "work"

    first = start()
    first.says("said first")
    session_id, ctx = first.record()["id"], first.context()
    first.says(f"run: ./start-job closed-job {work / 'go-closed'}")
    runner_pid = await_agent_known(jobs, "closed-job")
    first.closes()

    (work / "go-closed").write_text("")
    until(lambda: (jobs / "closed-job" / "mailed").exists(), lambda: "closed-job was never mailed")
    await_runner_gone(runner_pid)
    assert len(mailbox.list_messages([mailbox.mail_dir(session_id)])) == 1

    before_resume = len(Model.heard)
    resumed = start(ctx)
    if kind is Pi:
        until(lambda: "Job closed-job ended with exit 0" in resumed.screen(), lambda: f"pi did not show waiting mail:\n{resumed.screen()}")
        assert len(Model.heard) == before_resume, "pi started a turn for mail from before its process started"
    resumed.says("continue after resume")
    assert any("Job closed-job ended with exit 0" in s for s in Model.heard[before_resume:]), f"{kind.name} did not hear end"
    until(lambda: not mailbox.list_messages([mailbox.mail_dir(session_id)]), lambda: f"{kind.name} mailbox not cleared")

    # Follow-up turn must NOT deliver a second copy.
    resumed.says("follow up check")
    assert Model.heard[-1].count("Job closed-job ended with exit 0") == 1, "end message appeared more than once"


@pytest.mark.starts_process
def test_killed_tmux_server_tells_cut_off_and_written_end_on_resume(
    env_setup: tuple[Callable[..., Real], Path, Path], kind: type[Real]
) -> None:
    """After killing the job tmux server, an unended job is told as cut off and an unmailed ended job as ended."""
    begin, jobs, job_sock = env_setup
    start = partial(begin, kind)

    first = start()
    first.says("said first")
    session_id, ctx = first.record()["id"], first.context()

    # Start a running job, then stop deliveries and start a second job that ends AFTER `job run` returns (so `shown` does not suppress it) without `mailed`.
    sleep_pid_file = first.home / "work" / "sleep.pid"
    unsent_go = first.home / "work" / "go-unsent"
    first.says(f"run: ./start-sleep cut-job {sleep_pid_file}")
    cut_pid = await_agent_known(jobs, "cut-job")
    until(sleep_pid_file.exists, lambda: "sleep pid file not written")
    mailbox.stop_deliveries()
    first.says(f"run: ./start-job unsent-job {unsent_go}")
    unsent_pid = await_agent_known(jobs, "unsent-job")
    unsent_go.write_text("")
    until(lambda: (jobs / "unsent-job" / "status").exists(), lambda: "unsent-job wrote no status")
    await_runner_gone(unsent_pid)
    assert not (jobs / "unsent-job" / "mailed").exists()
    assert not (jobs / "unsent-job" / "told").exists()

    # Hard-kill the job tmux server and the runner's whole process group (including its `remind` subshell and sleep)
    # so no status line or runner-lost message is written before recovery sweeps the job.
    server_pid = int((jobs / "cut-job" / "tmux").read_text().split()[0])
    sleep_pid = int(sleep_pid_file.read_text().strip())
    with suppress(ProcessLookupError):
        os.killpg(cut_pid, 9)
    for pid in (cut_pid, server_pid, sleep_pid):
        with suppress(ProcessLookupError):
            os.kill(pid, 9)
    await_runner_gone(cut_pid)
    await_runner_gone(server_pid)
    await_runner_gone(sleep_pid)
    assert not (jobs / "cut-job" / "status").exists()
    assert not (jobs / "cut-job" / "mailed").exists()
    first.closes()
    mailbox.start_deliveries()

    before_resume = len(Model.heard)
    resumed = start(ctx)
    if kind is Pi:
        until(lambda: "Job cut-job was cut off" in resumed.screen(), lambda: f"pi did not show recovery mail:\n{resumed.screen()}")
        assert len(Model.heard) == before_resume, "pi started a turn for pre-process recovery mail"
    resumed.says("check after tmux crash")
    assert any("Job cut-job was cut off" in s for s in Model.heard[before_resume:]), "cut-off job not told"
    assert any("its tmux server died" in s for s in Model.heard[before_resume:]), "cut-off reason missing"
    assert any("Job unsent-job ended with exit 0" in s for s in Model.heard[before_resume:]), "written end not told"
    until(lambda: not mailbox.list_messages([mailbox.mail_dir(session_id)]), lambda: "mailbox not cleared after recovery")


@pytest.mark.starts_process
def test_idle_wake_clear_and_handoff_deliver_job_ends(
    env_setup: tuple[Callable[..., Real], Path, Path], kind: type[Real], own_home: Path
) -> None:
    """Idle session is woken without a waiting process; ends also reach across /clear and handoff."""
    begin, jobs, _ = env_setup
    start = partial(begin, kind)
    work = own_home / "work"

    first = start()
    first.says("said first")
    session_id = first.record()["id"]

    # 1. Idle session wake: job ends while session is idle, wakes without any user prompt, runner exits immediately.
    first.says(f"run: ./start-job idle-job {work / 'go-idle'}")
    idle_pid = await_agent_known(jobs, "idle-job")
    until(lambda: first.state() == "idle", lambda: f"{kind.name} never went idle")
    if kind is Agy:
        until(lambda: base_harness.ADAPTERS["agy"].terminal().holds_nothing(first.pane), lambda: f"agy input box not ready:\n{first.screen()}")
    (work / "go-idle").write_text("")
    await_runner_gone(idle_pid)
    until(lambda: any("Job idle-job ended with exit 0" in s for s in Model.heard), lambda: f"idle {kind.name} not woken:\n{first.screen()}")
    until(lambda: first.state() in ("idle", "background") and not mailbox.list_messages([mailbox.mail_dir(session_id)]), lambda: "idle wake did not finish cleanly")
    assert Model.heard[-1].count("Job idle-job ended with exit 0") == 1, "idle wake doubled the end message"

    # 2. Across /clear (or /new on pi).
    first.says(f"run: ./start-job clear-job {work / 'go-clear'}")
    clear_pid = await_agent_known(jobs, "clear-job")
    old_ctx = first.context()
    first.types(first.clear)
    until(lambda: first.context() != old_ctx, lambda: f"{kind.name} did not clear:\n{first.screen()}")
    (work / "go-clear").write_text("")
    await_runner_gone(clear_pid)
    if kind is Pi:
        until(lambda: any("Job clear-job ended with exit 0" in s for s in Model.heard), lambda: f"pi missed mail after /new:\n{first.screen()}")
    else:
        # Either woken automatically in the cleared process or delivered on first prompt in the new context.
        if not any("Job clear-job ended with exit 0" in s for s in Model.heard):
            first.says("after clear")
        assert any("Job clear-job ended with exit 0" in s for s in Model.heard), f"{kind.name} missed mail after /clear"
    until(lambda: first.state() in ("idle", "background") and not mailbox.list_messages([mailbox.mail_dir(session_id)]), lambda: "clear mail not cleared")

    # 3. Across handoff (`pickup.py`).
    # On pi after `/new`, wait until the new context's record exists before running a new job, or start the job on the new context.
    first.says(f"run: ./start-job handoff-job {work / 'go-handoff'}")
    handoff_pid = await_agent_known(jobs, "handoff-job")
    first.says("run: ./hand-off next")
    first.closes()

    second = start()
    second.says("before pickup")
    second.says("run: ./pickup agent/handoffs/next.md")
    until(lambda: second.record()["id"] == session_id, lambda: f"pickup did not link to {session_id}")
    (work / "go-handoff").write_text("")
    await_runner_gone(handoff_pid)
    until(lambda: any("Job handoff-job ended with exit 0" in s for s in Model.heard), lambda: f"{kind.name} missed mail after handoff:\n{second.screen()}")
    until(lambda: second.state() in ("idle", "background") and not mailbox.list_messages([mailbox.mail_dir(session_id)]), lambda: "handoff mail not cleared")


@pytest.mark.starts_process
@pytest.mark.parametrize("gap_kind", [p for p in HARNESSES if p.values[0] in (Claude, Agy)])
def test_message_arriving_in_turn_end_gap_wakes_session(
    env_setup: tuple[Callable[..., Real], Path, Path], gap_kind: type[Real], own_home: Path
) -> None:
    """A job end deposited after the turn-end hook looked and before the session shows idle still wakes it once."""
    begin, jobs, _ = env_setup
    work = own_home / "work"
    arm, entered, release = work / "gap-arm", work / "in-gap", work / "gap-release"
    hook = work / "gap-hook"
    hook.write_text(
        f"#!/bin/sh\n"
        f'if [ -e "{arm}" ]; then\n'
        f'  touch "{entered}"\n'
        f'  until [ -e "{release}" ]; do sleep 0.05; done\n'
        f"fi\n"
        f'if [ "$#" -gt 0 ]; then exec "$@"; fi\n'
    )
    hook.chmod(0o755)

    if gap_kind is Claude:
        settings_path = own_home / ".claude/settings.json"
        settings = json.loads(settings_path.read_text())
        settings["hooks"] = {"Stop": [{"hooks": [{"type": "command", "command": str(hook), "timeout": 30}]}]}
        settings_path.write_text(json.dumps(settings))
    else:
        hooks_path = own_home / ".gemini/config/plugins/mx/hooks.json"
        hooks = json.loads(hooks_path.read_text())
        hooks["sessions"]["Stop"][0]["command"] = f"env -u CLAUDE_CODE_SESSION_ID {hook} ./adapters/agy/agy_registry.py"
        hooks_path.write_text(json.dumps(hooks))

    first = begin(gap_kind)
    first.says("said first")
    session_id = first.record()["id"]
    first.says(f"run: ./start-job gap-job {work / 'go-gap'}")
    gap_pid = await_agent_known(jobs, "gap-job")

    last_before = first.record()["held"]["last"]
    arm.write_text("")
    first.types("enter turn-end gap")
    def record_hook_running() -> bool:
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            with suppress(OSError):
                if "record_hook.py" in (entry / "cmdline").read_text(errors="replace"):
                    return True
        return False
    try:
        until(
            lambda: entered.exists() and first.record()["held"]["last"] > last_before and not record_hook_running(),
            lambda: f"{gap_kind.name} never reached turn-end gap:\n{first.screen()}",
        )
        assert first.state() == "busy", f"expected busy in turn-end gap, got {first.state()!r}"

        # End the job inside the gap: record_hook.py already looked, and the harness is still `busy`.
        (work / "go-gap").write_text("")
        until(lambda: (jobs / "gap-job" / "mailed").exists(), lambda: "gap-job was never mailed")
        assert first.state() == "busy"
    finally:
        arm.unlink(missing_ok=True)
        release.write_text("")

    await_runner_gone(gap_pid)
    until(lambda: any("Job gap-job ended with exit 0" in s for s in Model.heard), lambda: f"{gap_kind.name} left asleep after turn-end gap:\n{first.screen()}")
    until(lambda: first.state() in ("idle", "background") and not mailbox.list_messages([mailbox.mail_dir(session_id)]), lambda: "gap wake did not clear mail")
    assert Model.heard[-1].count("Job gap-job ended with exit 0") == 1, "turn-end gap wake doubled the end message"


@pytest.mark.starts_process
def test_agent_at_work_hears_jobs_end_at_next_step(
    env_setup: tuple[Callable[..., Real], Path, Path], kind: type[Real], own_home: Path
) -> None:
    """An agent at work hears of a job's end before its next step on Claude Code, Antigravity, and pi, once."""
    begin, jobs, _ = env_setup
    work = own_home / "work"

    first = begin(kind)
    first.says("said first")
    session_id = first.record()["id"]
    first.says(f"run: ./start-job step-job {work / 'go-step'}")
    step_pid = await_agent_known(jobs, "step-job")

    before = len(Model.heard)
    first.says(f"steps: ./end-and-wait step-job {work / 'go-step'} | ./step-two")
    await_runner_gone(step_pid)

    turn_reqs = Model.heard[before:]
    # Find the request right after step 1 (before step 2 has run): it must already hold the job's end.
    after_step1 = [r for r in turn_reqs if "step1-done" in r and "step2-done" not in r]
    assert after_step1, f"{kind.name} never made a step-2 request after step 1; reqs={turn_reqs}"
    assert any("Job step-job ended with exit 0" in r for r in after_step1), (
        f"{kind.name} did not deliver step-job's end before step 2; after_step1={after_step1}"
    )
    assert any("step2-done" in r for r in turn_reqs), f"{kind.name} did not run step 2"

    # Follow-up turn confirms it was told once and the mailbox is empty.
    first.says("after mid-turn delivery")
    assert Model.heard[-1].count("Job step-job ended with exit 0") == 1, f"{kind.name} doubled mid-turn end message"
    until(lambda: not mailbox.list_messages([mailbox.mail_dir(session_id)]), lambda: f"{kind.name} mailbox not cleared")


@pytest.mark.starts_process
@pytest.mark.parametrize("claude_kind", [p for p in HARNESSES if p.values[0] is Claude])
def test_claude_same_step_shown_and_large_output_fast_path(
    env_setup: tuple[Callable[..., Real], Path, Path], claude_kind: type[Real], own_home: Path
) -> None:
    """On Claude Code, a job shown in the same step is not told again by PostToolUse, and a >200 KB tool output
    with no mail waiting hits the pure-shell fast path without error."""
    begin, jobs, _ = env_setup
    first = begin(claude_kind)
    first.says("said first")
    session_id = first.record()["id"]

    # 1. Job started and waited on in the same Bash step -> `shown` clears mailbox before PostToolUse runs.
    before = len(Model.heard)
    first.says("run: ./show-in-step same-step-job")
    meta = mailbox.parse_meta(jobs / "same-step-job" / "meta")
    assert meta is not None
    await_runner_gone(int(meta["pid"]))
    assert any("done same-step-job" in r for r in Model.heard[before:])
    assert not any("Job same-step-job ended with exit 0" in r for r in Model.heard[before:]), "PostToolUse doubled same-step shown end"
    assert not mailbox.list_messages([mailbox.mail_dir(session_id)])

    # 2. Large (>200 KB) tool response with empty mailbox completes cleanly with no EPIPE/hook error.
    before_big = len(Model.heard)
    first.says("run: ./big-output")
    assert any("xxxxxxxx" in r for r in Model.heard[before_big:])
    tpath = base_harness.transcript_of(own_home / ".claude", first.context())
    assert tpath is not None and "hook_non_blocking_error" not in tpath.read_text()

    # 3. Failed tool call (PostToolUseFailure) also delivers a job's end before the next step, once.
    work = own_home / "work"
    first.says(f"run: ./start-job fail-job {work / 'go-fail'}")
    fail_pid = await_agent_known(jobs, "fail-job")
    before_fail = len(Model.heard)
    first.says(f"steps: ./end-and-fail fail-job {work / 'go-fail'} | ./step-two")
    await_runner_gone(fail_pid)
    fail_reqs = Model.heard[before_fail:]
    after_fail = [r for r in fail_reqs if "step1-failed" in r and "step2-done" not in r]
    assert after_fail and any("Job fail-job ended with exit 0" in r for r in after_fail), f"PostToolUseFailure missed end; after_fail={after_fail}"
    assert any("step2-done" in r for r in fail_reqs)
    first.says("after failed step")
    assert Model.heard[-1].count("Job fail-job ended with exit 0") == 1
    until(lambda: not mailbox.list_messages([mailbox.mail_dir(session_id)]), lambda: "fail-job mailbox not cleared")


@pytest.mark.starts_process
def test_claude_mail_shell_fast_path(own_home: Path, tmp_path: Path) -> None:
    """`claude_mail.sh` exits silently without Python when no mail waits for this session, and hands off to
    `record_hook.py --mail-only` when mail waits under canonical, context, or given-up ids, including over a Unix
    socketpair stdin (as Node/Bun passes to hooks, where opening `/dev/stdin` returns ENXIO on Linux)."""
    import socket

    session = "y6m6w6kymk7k779w"
    ctx = "ctx-fast-path"
    script = Path(__file__).resolve().parent / "claude" / "claude_mail.sh"
    transcript = tmp_path / "t.jsonl"
    transcript.write_text("")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY", "PI_", "MX_", "DISPATCH"))} | {
        "HOME": str(own_home), "XDG_STATE_HOME": str(own_home / "state"),
    }

    # Minimal PATH holding only bash, cat, and env (no python3/uv) to prove silent fast paths never start Python.
    minimal_bin = tmp_path / "minimal-bin"
    minimal_bin.mkdir()
    for tool in ("bash", "cat", "env"):
        found = shutil.which(tool)
        assert found is not None
        (minimal_bin / tool).symlink_to(found)
    assert shutil.which("python3", path=str(minimal_bin)) is None
    assert shutil.which("uv", path=str(minimal_bin)) is None
    no_py_env = env | {"PATH": str(minimal_bin)}

    def run(payload: dict, *, use_env: dict[str, str] = env) -> subprocess.CompletedProcess[str]:
        return subprocess.run([str(script)], input=json.dumps(payload), text=True, capture_output=True, env=use_env, check=True)

    base = {"session_id": ctx, "transcript_path": str(transcript), "cwd": str(own_home), "hook_event_name": "PostToolUse"}

    # 1. No mailbox directory -> silent, without Python on PATH.
    assert run(base, use_env=no_py_env).stdout == ""

    # 2. Mail waiting only for another session -> silent, without Python on PATH (even on a 1 MB payload).
    other = "m24679fkmrtwxy24"
    mailbox.deposit(other, {"id": "jid-other", "about": "job:jid-other", "from": "job o", "subject": "s", "body": "other", "at": 1.0, "wake": True})
    assert run(base, use_env=no_py_env).stdout == ""
    assert run({**base, "tool_response": "x" * (1024 * 1024)}, use_env=no_py_env).stdout == ""

    mailbox.deposit(ctx, {"id": "1-letter", "about": "", "from": "k7m4", "subject": "s", "body": "s", "at": 1.0, "wake": False, "letter": True})
    assert run(base, use_env=no_py_env).stdout == "", "no step brings a letter"

    # 3. Mail under context id directly, behind a letter (no record yet) -> delivered, including PostToolUseFailure and escaped session_id.
    mailbox.deposit(ctx, {"id": "jid-ctx", "about": "job:jid-ctx", "from": "job c", "subject": "s", "body": "ctx done", "at": 2.0, "wake": True})
    tricky = {"tool_response": '{"session_id": "wrong-id"}', **base, "hook_event_name": "PostToolUseFailure"}
    out = json.loads(run(tricky).stdout)
    assert out["hookSpecificOutput"]["hookEventName"] == "PostToolUseFailure"
    assert "[mx-mail:jid-ctx]" in out["hookSpecificOutput"]["additionalContext"]
    # Also test fallback when `session_id` sits past the 4 KB head.
    late = {"tool_response": "y" * 6000, **base}
    out_late = json.loads(run(late).stdout)
    assert "[mx-mail:jid-ctx]" in out_late["hookSpecificOutput"]["additionalContext"]
    mailbox.remove_message(ctx, "jid-ctx")

    # 4. Mail under canonical id reached through `sessions/ids/<ctx>` -> delivered.
    ids_dir = own_home / "state" / "mx" / "sessions" / "ids"
    ids_dir.mkdir(parents=True, exist_ok=True)
    (ids_dir / ctx).write_text(session)
    mailbox.deposit(session, {"id": "jid-canon", "about": "job:jid-canon", "from": "job k", "subject": "s", "body": "canon done", "at": 3.0, "wake": True})
    out = json.loads(run(base).stdout)
    assert "[mx-mail:jid-canon]" in out["hookSpecificOutput"]["additionalContext"]

    # 5. Deliveries stopped -> silent even with mail waiting, without Python on PATH.
    mailbox.stop_deliveries()
    assert run(base, use_env=no_py_env).stdout == ""
    mailbox.start_deliveries()
    mailbox.remove_message(session, "jid-canon")

    # 6. Mail under a given-up session id over a Unix socketpair stdin (including >4 KB body streamed to Python) -> delivered.
    given_up_id = "k24679fkmrtwxy24"
    (ids_dir / given_up_id).write_text(session)  # no trailing newline, as operation_record writes it
    mailbox.deposit(given_up_id, {"id": "jid-old", "about": "job:jid-old", "from": "job g", "subject": "s", "body": "old done", "at": 4.0, "wake": True})
    big_socket_payload = json.dumps({**base, "tool_response": "z" * 20000}).encode()
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        writer = threading.Thread(target=lambda: (a.sendall(big_socket_payload), a.shutdown(socket.SHUT_WR)))
        writer.start()
        done = subprocess.run([str(script)], stdin=b, text=True, capture_output=True, env=env, check=True)
        writer.join(10)
    finally:
        a.close()
        b.close()
    out = json.loads(done.stdout)
    assert "[mx-mail:jid-old]" in out["hookSpecificOutput"]["additionalContext"]


@pytest.mark.starts_process
def test_restarted_sessions_with_reboot_cut_off_jobs_begin_no_turn_until_next_prompt(
    env_setup: tuple[Callable[..., Real], Path, Path], own_home: Path
) -> None:
    """Several sessions brought back after a restart, each with a job the restart cut off, begin no turn
    on any base harness; each hears of its job with its next prompt, and a new end beside an idle session still wakes it."""
    available = [k for k, there in THERE.items() if there]
    assert available
    begin, jobs, _ = env_setup
    work = own_home / "work"

    # Open one session per available harness, record their ids, then close all to simulate a reboot.
    saved: list[tuple[type[Real], str, str]] = []
    for k in available:
        s = begin(k)
        s.says(f"before restart {k.name}")
        saved.append((k, s.record()["id"], s.context()))
        s.closes()

    # Seed one reboot-cut-off job per session from a previous boot.
    started = mailbox.iso(time.time() - 60)
    dead_pid = 2**22 + 1
    for k, sid, ctx in saved:
        jdir = jobs / f"reboot-{k.name}"
        jdir.mkdir(parents=True)
        (jdir / "meta").write_text(
            f"pid={dead_pid}\nborn=boot-before-restart 10\nid=jid-reb-{k.name}\nstarted={started}\n"
            f"cwd={work}\nawake=0\nwaits=\nasks=\ntty=0\nuntil_stopped=0\nonly_failure=0\nsession={sid}\n"
            f"agent={json.dumps({'base': k.name, 'pid': dead_pid, 'started': '1', 'session': ctx, 'pane': ''})}\n"
            "unknown=\norigin=\ncall=0\nas=\ncmd=sleep 300\n"
        )
        notes_open(jobs, f"reboot-{k.name}", f"jid-reb-{k.name}")

    # Bring all sessions back at once (as after a restart).
    before_restart = len(Model.heard)
    restored = [(k, sid, begin(k, ctx)) for k, sid, ctx in saved]

    # Wait until every reboot-cut-off job has been swept and stored with `wake: false`.
    for k, sid, s in restored:
        until(lambda name=f"reboot-{k.name}": (jobs / name / "mailed").exists(), lambda name=f"reboot-{k.name}": f"{name} never swept")
        msgs = [m for _, m in mailbox.list_messages([mailbox.mail_dir(sid)])]
        assert all(m["wake"] is False for m in msgs), f"{k.name} stored reboot cut-off with wake!=False: {msgs}"
        if k is Pi:
            until(lambda name=f"reboot-{k.name}", sess=s: f"Job {name} was cut off" in sess.screen(), lambda sess=s: f"pi did not show cut-off:\n{sess.screen()}")
        else:
            assert len(msgs) == 1, f"{k.name} missing reboot cut-off in mailbox"

    # None of the restored sessions may have started a turn.
    assert len(Model.heard) == before_restart, f"restored session started a turn automatically: {Model.heard[before_restart:]}"

    # Each session hears of its cut-off job on its next prompt, once.
    for k, sid, s in restored:
        before_prompt = len(Model.heard)
        s.says(f"continue {k.name}")
        assert any(f"Job reboot-{k.name} was cut off" in r and "the machine restarted" in r for r in Model.heard[before_prompt:]), (
            f"{k.name} did not hear reboot cut-off on next prompt"
        )
        until(lambda sid=sid: not mailbox.list_messages([mailbox.mail_dir(sid)]), lambda k=k: f"{k.name} mailbox not cleared")

    # Every request since restart belongs to one of the explicit `continue <name>` prompts (no unsolicited turn arrived).
    assert all(any(f"continue {k.name}" in r for k, _, _ in restored) for r in Model.heard[before_restart:]), (
        f"unexpected turn arrived after restart: {Model.heard[before_restart:]}"
    )

    # Meanwhile, an open, idle session is still woken immediately by a job that ends now.
    k0, sid0, s0 = restored[0]
    s0.says(f"run: ./start-job live-after-restart {work / 'go-live'}")
    live_pid = await_agent_known(jobs, "live-after-restart")
    until(lambda: s0.state() == "idle", lambda: f"{k0.name} never went idle")
    if k0 is Agy:
        until(lambda: base_harness.ADAPTERS["agy"].terminal().holds_nothing(s0.pane), lambda: f"agy box not ready:\n{s0.screen()}")
    before_live = len(Model.heard)
    (work / "go-live").write_text("")
    await_runner_gone(live_pid)
    until(lambda: any("Job live-after-restart ended with exit 0" in r for r in Model.heard[before_live:]), lambda: f"idle {k0.name} not woken after restart")
    until(lambda: s0.state() in ("idle", "background") and not mailbox.list_messages([mailbox.mail_dir(sid0)]), lambda: "live wake mail not cleared")



@pytest.mark.starts_process
def test_a_session_is_told_of_a_letter_once_opens_it_when_it_chooses_and_a_wake_starts_a_turn_on_the_message(
    env_setup: tuple[Callable[..., Real], Path, Path], kind: type[Real], own_home: Path
) -> None:
    begin, _, _ = env_setup
    (reads := own_home / "work/open-mail").write_text("#!/bin/sh -e\nexec sessions inbox --all\n")
    reads.chmod(0o755)
    (report := own_home / "report.csv").write_text("loss,0.25\n")
    first = begin(kind)
    first.says("said first")
    code = first.record()["code"]

    def tell(text: str, *flags: str) -> str:
        return subprocess.run(["sessions", "tell", "--to", code, "--sender", "k7m4 (board)", *flags], input=text, capture_output=True, text=True, check=True).stdout

    before = len(Model.heard)
    assert "is told of it at its next turn" in tell("the board renders\nand the grid too", "--attach", str(report))
    first.says("go on")
    [asked] = Model.heard[before:]
    assert "go on" in asked, "nothing began a turn before the user did"
    assert re.search(rf"from k7m4 \(board\) to {code}[^:]*: the board renders", asked) and "the grid too" not in asked
    first.says("run: ./open-mail")
    assert "the grid too" in Model.heard[-1]
    assert (own_home / re.search(r"Attached: `~/([^`]+)`", Model.heard[-1])[1]).read_text() == "loss,0.25\n"
    first.says("and on")
    assert Model.heard[-1].count("(board) to") == 2, "told once, and opened once"

    if kind is Agy:
        until(lambda: base_harness.ADAPTERS["agy"].terminal().holds_nothing(first.pane), lambda: f"agy box not ready:\n{first.screen()}")
    woken = len(Model.heard)
    answer = tell("it needs you\nnow", "--wake")
    # agy's status line calls a session at work for a moment after its Stop hook called it idle; the wake then follows that.
    assert re.fullmatch(rf"woke {code}.*\n", answer) or kind is Agy and "is busy" in answer
    until(lambda: any("it needs you" in said for said in Model.heard[woken:]), lambda: f"{kind.name} not woken:\n{first.screen()}")
    until(lambda: first.state() in ("idle", "background") and not mailbox.list_messages([mailbox.mail_dir(first.record()["id"])]), lambda: "the message still waits")
    assert Model.heard[-1].count("it needs you") == 1


@pytest.mark.starts_process
def test_an_answer_by_the_line_a_question_ends_in_starts_a_turn_in_the_session_that_asked(
    env_setup: tuple[Callable[..., Real], Path, Path], kind: type[Real], own_home: Path
) -> None:
    begin, _, _ = env_setup
    asker, other = begin(kind), begin(kind)
    asker.says("said first")
    other.says("said second")
    (ask := own_home / "work/ask").write_text(f"#!/bin/sh -e\necho 'which port?' | sessions tell --to {other.record()['code']} --answer-wakes\n")
    ask.chmod(0o755)
    (own_home / "work/answer").write_text("#!/bin/sh -e\nline=$(sessions inbox --all | sed -n 's/^(To answer: `\\(.*\\)`.*/\\1/p')\necho 'port 8080' | $line\n")
    (own_home / "work/answer").chmod(0o755)
    asker.says("run: ./ask")
    if kind is Agy:
        until(lambda: base_harness.ADAPTERS["agy"].terminal().holds_nothing(asker.pane), lambda: f"agy box not ready:\n{asker.screen()}")
    other.says("go on")  # the turn that tells of the question, whose notice would hide a `run: ` from the stand-in model
    before = len(Model.heard)
    other.says("run: ./answer")
    until(lambda: any("said first" in said and "port 8080" in said for said in Model.heard[before:]), lambda: f"{kind.name} not woken:\n{asker.screen()}\n{other.screen()}")
