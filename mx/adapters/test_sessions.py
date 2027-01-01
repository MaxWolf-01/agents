"""Checks for `sessions`, the command that lists the sessions of every base harness, gives one a message, and says how to
start one. Run: make test, or pytest on this file.

What each adapter says is held beside it; `agy/test_agy_sessions.py` lists an agy session beside a Claude Code one.
"""

import importlib.util
import json
import os
import subprocess
import time
from collections.abc import Callable, Iterator
from functools import partial
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace

import pytest

import base_harness
import operation_hook
import start_place
import start_session

SESSIONS = Path(__file__).resolve().parent / "sessions"
loader = SourceFileLoader("sessions", str(SESSIONS))
sessions = importlib.util.module_from_spec(importlib.util.spec_from_loader("sessions", loader))
loader.exec_module(sessions)


@pytest.fixture
def host(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home with a Claude Code session in it, held by this process."""
    (own_home / ".claude" / "sessions").mkdir(parents=True)
    (own_home / ".claude" / "sessions" / f"{os.getpid()}.json").write_text(json.dumps(
        {"pid": os.getpid(), "sessionId": "c-1", "name": "agents-46", "status": "idle", "cwd": "/srv/ledger", "tmux": "ledger:@3.%17"}))
    (own_home / "bin").mkdir()
    (own_home / "bin" / "claude").write_text("#!/bin/sh\necho '[{\"id\": \"b-1\", \"name\": \"fix tikz\", \"state\": \"blocked\"}]'\n")
    (own_home / "bin" / "claude").chmod(0o755)
    monkeypatch.setenv("PATH", f"{own_home / 'bin'}:{os.environ['PATH']}")
    return own_home


@pytest.mark.starts_process
def test_a_process_that_has_ended_is_nowhere() -> None:
    gone = subprocess.Popen(["true"])
    gone.wait()
    session = base_harness.placed(base_harness.LiveSession("a-2", Path("/"), "", gone.pid, "", "idle", 0))
    assert (session.cwd, session.pane) == (None, "")


@pytest.fixture
def run(host: Path, in_process: Callable[..., subprocess.CompletedProcess]) -> Callable[..., subprocess.CompletedProcess]:
    """The command on the arguments given, with `stdin`."""
    return partial(in_process, sessions.main)


@pytest.mark.starts_process
def test_the_command_reads_text_on_stdin_and_answers_json(host: Path, run: Callable[..., subprocess.CompletedProcess]) -> None:
    listed = subprocess.run([SESSIONS, "list"], capture_output=True, text=True, check=True).stdout
    assert json.loads(listed) == [{"session": None, "code": None, "names": [], "ids": [], "harness": "claude", "id": "c-1", "name": "agents-46", "state": "idle", "cwd": "/srv/ledger",
                                               "pid": os.getpid(), "pane": "%17", "background": False, "status": None}]
    base_harness.write_whole(base_harness.statuses() / "c-1.json", {"context": {"used": 40, "tokens": 9000}})
    assert json.loads(run("list").stdout)[0]["status"]["context"] == {"used": 40, "tokens": 9000}
    assert [(s["id"], s["background"], s["status"]) for s in json.loads(run("list", "--background").stdout)][1:] == [("b-1", True, None)]
    opened = json.loads(run("open", "--name", "board-fix", "--dir", str(host), "--model", "opus", "--effort", "high", stdin="--help; $(x)").stdout)
    assert opened["argv"] == ["claude", "--permission-mode", "bypassPermissions", "--name", "board-fix", "--model", "opus", "--effort", "high",
                              "--", "--help; $(x)"]
    assert "trust dialog" in opened["warning"]
    assert (opened["held"], opened["env"]) == ("instructions", {})


@pytest.mark.starts_process
def test_a_one_shot_is_a_model_run_with_the_users_own_setup_judged_by_the_classifier(host: Path, run: Callable[..., subprocess.CompletedProcess]) -> None:
    (host / ".claude-work").mkdir()
    (host / "bin" / "claude").write_text(f"""#!/bin/sh
printf '%s\\n' "$@" "$CLAUDE_CONFIG_DIR" > {host}/argv
printf '{{"type": "result", "subtype": "success", "session_id": "s", "result": "%s"}}\\n' "$(cat)"
""")
    answer = json.loads(run("one-shot", "--model", "opus", "--effort", "low", "--account", "work", "--kind", "check").stdout)
    env = {k: v for k, v in (os.environ | answer["env"]).items() if v is not None} | {"MODEL_RUNS_LOG": str(host / "runs.jsonl")}
    ran = subprocess.run(answer["argv"], input="2 + 2?", env=env, cwd=host, capture_output=True, text=True)
    assert (answer["held"], ran.stdout, ran.stderr) == ("classifier", "2 + 2?\n", "")
    assert (host / "argv").read_text().splitlines() == [
        "-p", "--model", "opus", "--effort", "low", "--setting-sources", "user,project,local", "--permission-mode", "auto",
        "--verbose", "--output-format", "stream-json", str(host / ".claude-work")]
    logged = json.loads((host / "runs.jsonl").read_text())
    assert (logged["site"], logged["kind"], logged["because"]) == ("one-shot", "check", "first")


def test_an_agy_one_shot_is_gated_or_on_an_isolated_host_or_refused(host: Path, run: Callable[..., subprocess.CompletedProcess]) -> None:
    """antigravity-cli-runs-mx#P3. What agy is started with on each is `model-runs`' own checks'."""
    gemini = ("--model", "gemini-4-neon")
    refused = run("one-shot", *gemini)
    assert (refused.returncode, refused.stdout) == (1, "") and "only its instructions would hold" in refused.stderr
    for half in (("--writes", str(host)), ("--command", "git log *")):
        assert "a gated one-shot takes" in run("one-shot", *gemini, *half).stderr
    gated = ("--writes", str(host), "--command", "git log *", "--command", "date")
    answer = json.loads(run("one-shot", *gemini, *gated).stdout)
    assert (answer["held"], answer["argv"][1:]) == ("gate", ["run", "--site", "one-shot", "--because", "first", *gemini, "--inherit", "nothing", *gated])
    (host / "HOST.md").write_text("---\nisolated: true\n---\n")
    answer = json.loads(run("one-shot", *gemini).stdout)
    assert (answer["held"], answer["argv"][1:]) == ("isolated host", ["run", "--site", "one-shot", "--because", "first", *gemini, "--inherit", "user", "--permissions", "skip"])


def test_an_account_the_base_harness_lacks_is_refused_by_name(host: Path, run: Callable[..., subprocess.CompletedProcess]) -> None:
    for command in (("open", "--name", "x", "--dir", str(host)), ("one-shot",)):
        refused = run(*command, "--model", "gemini-4-neon", "--account", "work")
        assert (refused.returncode, refused.stdout) == (1, "") and "agy has no account work on this host" in refused.stderr


@pytest.mark.starts_process
def test_a_failure_is_said_on_stderr_and_answers_nothing(host: Path, run: Callable[..., subprocess.CompletedProcess]) -> None:
    unknown = run("tell", "--pid", "1", "--sender", "hypervisor")
    assert (unknown.returncode, unknown.stdout, unknown.stderr) == (1, "", "no session runs as process 1\n")
    (host / "bin" / "claude").write_text("#!/bin/sh\necho 'not signed in' >&2; exit 3\n")
    failed = run("list", "--background")
    assert (failed.returncode, failed.stdout, failed.stderr) == (1, "", "claude agents --json failed: not signed in\n")


def test_a_message_goes_to_the_session_named_and_the_answer_is_how_it_went(host: Path, run: Callable[..., subprocess.CompletedProcess], monkeypatch: pytest.MonkeyPatch) -> None:
    given = []
    monkeypatch.setattr(base_harness, "tell", lambda to, text, sender, wake, attach, answer: given.append(([(one.record, one.session.id) for one in to], text, sender, wake)) or ["woke board"])
    monkeypatch.delenv("TMUX_PANE", raising=False)
    monkeypatch.setattr(base_harness, "session_id", lambda: "")
    me = ("tell", "--pid", str(os.getpid()))
    assert run(*me, "--wake", stdin="needs you\n").stdout == "woke board\n"
    run(*me, "--sender", "board", stdin="merged")
    assert given == [([(None, "c-1")], "needs you", str(Path.cwd()), True), ([(None, "c-1")], "merged", "board", False)]
    assert run(*me).stderr == "the message on stdin is empty\n"
    assert run(*me, "--answer-wakes", stdin="which port?").stderr.startswith("--answer-wakes wakes the session it is sent from, and this runs in none")
    assert len(given) == 2, "a question nobody can be woken by is not sent"
    assert run("tell", stdin="merged").stderr == "say which session, by --to or by --pid\n"
    monkeypatch.setattr(base_harness, "tell", lambda *_: (_ for _ in ()).throw(base_harness.Unreachable("agents-46 cannot be messaged: its pane is gone")))
    assert run(*me, stdin="merged").stderr == "agents-46 cannot be messaged: its pane is gone\n"


def test_a_line_for_each_session_says_where_it_is(host: Path, run: Callable[..., subprocess.CompletedProcess], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(base_harness, "own_tmux", lambda *_: subprocess.CompletedProcess((), 0, "%17 ledger:board\n", ""))
    assert run("list", "--plain").stdout == "agents-46 · claude · idle · /srv/ledger · ledger:board\n"
    starter, mine = (base_harness.DEFAULTS | {"id": code * 4, "code": code, "names": [name], "contexts": [{"id": context, "harness": "claude", "since": 1.0, "why": "new"}]}
                     for code, name, context in (("k7m4", "hypervisor", "c-0"), ("wf99", "board", "c-1")))
    for record in (starter, mine | {"started_by": starter["id"]}):
        base_harness.save(record)
    monkeypatch.setattr(base_harness, "own_tmux", lambda *_: subprocess.CompletedProcess((), 0, "", ""))
    assert run("list", "--plain").stdout == "wf99 (board) · claude · idle · /srv/ledger · no tmux window · started by k7m4 (hypervisor)\n"


class Windows:
    """A tmux with the windows of one session, `ledger`."""

    def __init__(self, *names: str) -> None:
        self.names, self.opened = names, []

    def __call__(self, command: str, *args: str) -> subprocess.CompletedProcess:
        if command == "list-windows":
            return subprocess.CompletedProcess(args, 0, "\n".join(self.names), "")
        if command.startswith("new-"):
            self.opened = [command, *args]
        return subprocess.CompletedProcess(args, 0 if self.names or command != "has-session" else 1, "%9 4242\n", "")


PLACE = start_session.Place("claude-opus-5-6", "low", "", "claude-opus-5-6 at low effort")
UP_TO_DATE = lambda _: ""
RECORD = base_harness.DEFAULTS | {"id": "k7m4xfrtwy246792", "code": "k7m4", "names": ["Board fix!"]}
AT_ONCE = lambda _pid, _seconds: RECORD
NEVER = lambda _pid, _seconds: None


def test_a_started_session_is_a_window_of_its_repo_that_runs_the_session_itself(host: Path) -> None:
    worktree = host / "ledger-board"
    (host / "ledger" / ".git").mkdir(parents=True)
    worktree.mkdir()
    (worktree / ".git").write_text(f"gitdir: {host}/ledger/.git/worktrees/ledger-board\n")
    tmux = Windows("other")
    [said, code, on, *_] = start_session.start("Board fix!", worktree, "--help", PLACE, "", tmux, UP_TO_DATE, AT_ONCE)
    assert (said, on) == (f"Started ledger:Board-fix on {base_harness.host()} in {worktree}. Step in from the hub, or there with: tmux switch-client -t %9", PLACE.says)
    assert code == "It is session k7m4 (Board fix!): `sessions tell --to k7m4` reaches it."
    assert tmux.opened[:7] == ["new-window", "-d", "-t", "=ledger:", "-n", "Board-fix", "-c"]
    assert tmux.opened[tmux.opened.index("env") :][-4:] == ["--effort", "low", "--", "--help"]
    start_session.start("board", worktree, "fix it", PLACE, "", empty := Windows(), UP_TO_DATE, AT_ONCE)
    assert empty.opened[:4] == ["new-session", "-d", "-s", "ledger"]
    start_session.start("board", host / "ledger", "fix it", PLACE, "", beside := Windows("other"), UP_TO_DATE, AT_ONCE)
    assert beside.opened[:4] == ["new-window", "-d", "-t", "=ledger:"]


def test_a_start_says_what_kept_its_checkout_behind(host: Path) -> None:
    (host / "ledger").mkdir()
    tmux, asked = Windows("other"), []
    said = start_session.start("board", host / "ledger", "fix it", PLACE, "", tmux, lambda at: asked.append((at, list(tmux.opened))) or "it is on no branch", AT_ONCE)
    assert "it is on no branch" in said and asked == [(host / "ledger", [])], "before its window opens"


def has_process(pid: int, home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A table of processes with this one alone."""
    (stat := home / "proc" / str(pid) / "stat").parent.mkdir(parents=True)
    stat.write_text(f"{pid} (claude) S 1 {'0 ' * 17}77")
    monkeypatch.setattr(operation_hook, "PROC", home / "proc")


def test_a_start_that_no_first_prompt_follows_says_that_the_session_has_no_code_and_why(host: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (host / "ledger").mkdir()
    has_process(4242, host, monkeypatch)
    waited = []
    starts = lambda: start_session.start("the board", host / "ledger", "fix it", PLACE, "", Windows("other"), UP_TO_DATE, lambda pid, seconds: waited.append((pid, seconds)))
    (off := base_harness.records() / "off").parent.mkdir(parents=True)
    off.touch()
    unrecorded = f"It has no code, since {off} stops mx's records on this machine."
    assert starts()[1].startswith(f"{unrecorded} Claude Code has no record of being trusted in") and waited == []
    off.unlink()
    said = starts()[1]
    assert said.startswith("It has no code yet, since mx heard of no first prompt within 15 s. Claude Code has no record of being trusted in")
    assert said.endswith("From its first prompt on, `sessions tell --to 'the board'` reaches it.")
    (host / ".claude.json").write_text(json.dumps({"projects": {str(host): {"hasTrustDialogAccepted": True}}}))
    assert "Its window shows what holds it." in starts()[1]
    assert waited == [(4242, 15)] * 2
    off.touch()
    assert starts()[1] == unrecorded


def test_a_session_that_ends_as_it_starts_was_not_started(host: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (host / "ledger").mkdir()
    has_process(1, host, monkeypatch)
    with pytest.raises(start_session.NotStarted, match="claude ended as it started, and its window ledger:board closed"):
        start_session.start("board", host / "ledger", "fix it", PLACE, "", Windows("other"), UP_TO_DATE, NEVER)


@pytest.mark.parametrize(("name", "where", "why"), [
    ("other", "ledger", "ledger:other exists already"), ("!", "ledger", "leaves no tmux name"),
    ("board", "gone", "is no directory"), ("board", "a#b", "reads the # in it as a format")])
def test_a_session_that_cannot_get_its_window_is_not_started(host: Path, name: str, where: str, why: str) -> None:
    (host / "ledger").mkdir()
    (host / "a#b").mkdir()
    tmux = Windows("other")
    with pytest.raises(start_session.NotStarted, match=why):
        start_session.start(name, host / where, "fix it", PLACE, "", tmux, UP_TO_DATE, AT_ONCE)
    assert tmux.opened == []


def test_a_window_tmux_refuses_is_said_in_tmuxs_words(host: Path) -> None:
    (host / "ledger").mkdir()

    def refuses(*args: str) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(args, 1, "", "no space for new pane\n")
    with pytest.raises(start_session.NotStarted, match="tmux: no space for new pane"):
        start_session.start("board", host / "ledger", "fix it", PLACE, "", refuses, UP_TO_DATE, AT_ONCE)


def test_a_variable_the_session_must_not_have_is_unset_in_its_window() -> None:
    opening = base_harness.Opening(["claude", "fix it"], "classifier", {"CLAUDE_CONFIG_DIR": "/srv/work", "ANTHROPIC_API_KEY": None}, "")
    assert start_session.command(opening) == ["env", "-u", "ANTHROPIC_API_KEY", "CLAUDE_CONFIG_DIR=/srv/work", "claude", "fix it"]


def pick(**given: object) -> dict:
    return {"model": "claude-opus-5-6", "effort": "low", "why": "the default for code", "subscription": "claude/work", "account": "work", "held": "classifier",
            "wait": None, "readings": {}} | given


@pytest.fixture
def in_vienna(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("TZ", "Europe/Vienna")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.mark.usefixtures("in_vienna")
def test_the_work_goes_where_pick_model_says_unless_that_is_nowhere_yet() -> None:
    assert start_session.placed_by(pick(), "") == start_session.Place(
        "claude-opus-5-6", "low", "work", "claude-opus-5-6 at low effort on claude/work, held by: classifier; the default for code.")
    unread = start_session.placed_by(pick(readings={"claude/work": {"standing": "unread", "why": "no answer"}}), "high")
    assert unread.effort == "high" and unread.says.endswith("What claude/work has left could not be read: no answer.")
    with pytest.raises(start_session.NotStarted, match="claude/work full, and the work waits until Wed 30 Dec 18:00, in 2 h"):
        start_session.placed_by(pick(wait={"until": "2026-12-30T17:00:00Z", "hours": 2}, readings={"claude/work": {"standing": "full"}}), "")
    with pytest.raises(start_session.NotStarted, match="nothing started: no such model"):
        start_session.placed_by(pick(model="", why="no such model"), "")


def test_sessions_start_asks_pick_model_and_has_the_session_report_to_the_one_that_starts_it(
        host: Path, run: Callable[..., subprocess.CompletedProcess], monkeypatch: pytest.MonkeyPatch) -> None:
    asked, by = [], []
    answers = [json.dumps(pick())] * 3 + [""]
    monkeypatch.setattr(start_session, "subprocess", SimpleNamespace(run=lambda argv, **_: asked.append(argv[1:]) or SimpleNamespace(stdout=answers.pop(0), stderr="no kind x\n")))
    monkeypatch.setattr(start_session, "starts", lambda pid, name, me: by.append((pid, name, me)))
    monkeypatch.setattr(start_session, "interactive", lambda _name, _where, prompt, *_: base_harness.Opening(["claude", prompt], "classifier", {}, ""))
    monkeypatch.setattr(base_harness, "own_tmux", tmux := Windows("other"))
    monkeypatch.setattr(start_place, "brought_up", UP_TO_DATE)
    monkeypatch.setattr(base_harness, "first_prompted", AT_ONCE)
    monkeypatch.setattr(sessions, "own_record", lambda: None)
    begins = ("start", "--name", "board", "--dir", str(host), "--kind", "code")
    assert run(*begins, "--account", "work", stdin="fix it").stdout.startswith("Started ")
    assert (asked, tmux.opened[-1], by) == ([["code", "--runs=window", "--account=work", "--json"]], "fix it", [(4242, "board", "")])
    monkeypatch.setattr(sessions, "own_record", lambda: base_harness.DEFAULTS | {"id": "k7m4xyz", "code": "k7m4", "names": ["hypervisor"]})
    run(*begins, stdin="fix it")
    assert "`sessions tell --to k7m4`" in tmux.opened[-1] and by[-1] == (4242, "board", "k7m4xyz")
    run(*begins, "--here", "--by", "wf99abc", stdin="fix it")
    assert (tmux.opened[-1], by[-1]) == ("fix it", (4242, "board", "wf99abc")), "handed over from another machine, where its report was asked for"
    assert run(*begins, stdin="fix it").stderr == "no kind x\n"
    assert run(*begins).stderr == "the first message, on stdin, is empty\n"


class Pc:
    """Another machine at the end of ssh, which answers a start as given, or not at all."""

    def __init__(self, code: int = 0, out: str = "", err: str = "", silent: bool = False) -> None:
        mark = "" if silent else "job answers\na word of the login shell\njob answers\n"
        self.answer, self.asked = (code, mark + out, mark + err), []

    def __call__(self, argv: list[str], prompt: str) -> tuple[int, str, str]:
        self.asked.append((argv, prompt))
        return self.answer


@pytest.fixture
def laptop(host: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """This machine, in a list where pc comes first of those that run sessions."""
    (listed := host / "machines.json").write_text(json.dumps([{"name": "xmg19", "ssh": "xmg"}, {"name": "pc", "ssh": "max@pc", "sessions": True},
                                                              {"name": "laptop", "ssh": "here", "sessions": True}]))
    monkeypatch.setattr(base_harness, "host", lambda: "laptop")
    monkeypatch.setattr(start_session, "host", lambda: "laptop")
    monkeypatch.setenv("MACHINES_FILE", str(listed))
    monkeypatch.setattr(sessions, "own_record", lambda: base_harness.DEFAULTS | {"id": "k7m4xyz", "code": "k7m4", "names": []})


@pytest.fixture
def on_pc(run: Callable[..., subprocess.CompletedProcess], monkeypatch: pytest.MonkeyPatch) -> Callable[..., subprocess.CompletedProcess]:
    """`sessions start` where pc is as given."""
    def start(pc: Pc, *more: str) -> subprocess.CompletedProcess:
        real = start_session.start_on
        with monkeypatch.context() as patched:
            patched.setattr(start_session, "start_on", partial(real, run=pc))
            return run("start", "--name", "board", "--dir", "/srv/no/ledger", "--kind", "code", *more, stdin="fix it")
    return start


@pytest.mark.usefixtures("laptop")
def test_a_start_with_no_machine_picked_goes_to_the_first_that_runs_sessions_and_names_the_session_that_asked(on_pc: Callable[..., subprocess.CompletedProcess]) -> None:
    done = on_pc(pc := Pc(out="Started ledger:board on pc\n"), "--effort", "high")
    assert (done.stdout, done.returncode) == ("Started ledger:board on pc\n", 0)
    [(argv, prompt)] = pc.asked
    assert argv[-2] == "max@pc"
    assert argv[-1].endswith("sessions start --here --name=board --dir=/srv/no/ledger --kind=code --effort=high --by=k7m4xyz")
    assert prompt.startswith("fix it\n") and "`sessions tell --to k7m4`" in prompt


@pytest.mark.parametrize(("pc", "said"), [
    (Pc(255, err="ssh: connect to host pc: No route to host\n", silent=True), "nothing started: pc does not answer: ssh: connect to host pc: No route to host"),
    (Pc(3, err="nothing started: /srv/no/ledger is no directory on pc\n"), "nothing started: /srv/no/ledger is no directory on pc")])
@pytest.mark.usefixtures("laptop")
def test_a_start_that_pc_cannot_take_starts_nothing_and_offers_the_laptop(on_pc: Callable[..., subprocess.CompletedProcess], pc: Pc, said: str) -> None:
    done = on_pc(pc)
    assert (done.returncode, done.stderr) == (3, f"{said}\nTo start it on laptop instead, add --host laptop\n")
    assert on_pc(pc, "--host", "pc").stderr == f"{said}\n", "pc was picked, so nothing else is offered"


@pytest.mark.usefixtures("laptop")
def test_pc_itself_offers_the_laptop_where_it_lacks_the_directory(on_pc: Callable[..., subprocess.CompletedProcess], monkeypatch: pytest.MonkeyPatch) -> None:
    for module in (base_harness, start_session):
        monkeypatch.setattr(module, "host", lambda: "pc")
    done = on_pc(pc := Pc())
    assert (done.returncode, done.stderr, pc.asked) == (3, "nothing started: /srv/no/ledger is no directory on pc\nTo start it on laptop instead, add --host laptop\n", [])


@pytest.mark.parametrize(("pc", "said"), [
    (Pc(1, err="ledger:board exists already\n"), "ledger:board exists already"), (Pc(1), "pc started nothing, and did not say why"),
    (Pc(255, err="client_loop: send disconnect\n"), "the line to pc was lost, so the session may have started there: look for it in the hub")])
@pytest.mark.usefixtures("laptop")
def test_a_start_that_another_machine_would_not_help_offers_none(on_pc: Callable[..., subprocess.CompletedProcess], pc: Pc, said: str) -> None:
    done = on_pc(pc)
    assert (done.returncode, done.stderr) == (1, f"{said}\n")


@pytest.mark.usefixtures("laptop")
def test_a_start_on_this_machine_by_word_stays_here_and_a_machine_without_sessions_takes_none(on_pc: Callable[..., subprocess.CompletedProcess], monkeypatch: pytest.MonkeyPatch) -> None:
    pc = Pc()
    for word in (("--host", "laptop"), ("--here",)):
        here = on_pc(pc, *word)
        assert (here.returncode, here.stderr) == (3, "nothing started: /srv/no/ledger is no directory on laptop\n")
    assert on_pc(pc, "--host", "pc", "--here").stderr == "say --host or --here, not both\n"
    assert on_pc(pc, "--host", "xmg19").stderr == "xmg19 is no machine that sessions start on; there is pc, laptop\n"
    assert pc.asked == []


def test_holds_skips_registry_scan_when_pane_owns_pid_or_live_pids_given(monkeypatch: pytest.MonkeyPatch) -> None:
    import operation_type

    calls = 0

    def fake_live() -> list[SimpleNamespace]:
        nonlocal calls
        calls += 1
        return [SimpleNamespace(pid=200)]

    monkeypatch.setattr(operation_type, "live_sessions", fake_live)
    monkeypatch.setattr(operation_type, "parents", lambda pid: [200, 100])
    tmux = lambda *_: SimpleNamespace(returncode=0, stdout="300\n")
    assert base_harness.holds("%1", 300, tmux) is True
    assert calls == 0  # pane_pid == pid: nothing lies between them

    tmux_unrelated = lambda *_: SimpleNamespace(returncode=0, stdout="999\n")
    assert base_harness.holds("%1", 300, tmux_unrelated) is False
    assert calls == 0

    tmux_parent = lambda *_: SimpleNamespace(returncode=0, stdout="100\n")
    assert base_harness.holds("%1", 300, tmux_parent, live_pids={300}) is True
    assert base_harness.holds("%1", 300, tmux_parent, live_pids={200, 300}) is False
    assert calls == 0  # caller supplied live_pids

    assert base_harness.holds("%1", 300, tmux_parent) is False
    assert calls == 1  # falls back to live_sessions() when live_pids omitted and ancestors lie between
