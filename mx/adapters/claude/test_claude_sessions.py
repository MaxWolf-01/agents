"""Checks for Claude Code's sessions as the interface gives them: which run and what each is doing, which are recorded,
the command that resumes one, how one is given a message, and how one is started. Run: make test, or pytest on this file.

The registry entries are in the shape Claude Code 2.1.354 writes them.
"""

import json
import os
import re
import socket
import subprocess
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import base_harness
import claude_send
from transcripts import MAIL_CAME
import operation_hook

RUNNING = "3ee16d82-d5b5-4b53-8601-7cc46fc4966f"
ENDED = "a1f3c9e2-4b7d-4e21-9c35-7d2e8f1b6a04"
HERE = {"pid": os.getpid(), "started": base_harness.began(os.getpid()), "session": RUNNING}


@pytest.fixture
def profile(own_home: Path) -> Path:
    """The profile this process runs under, one of the check's own home."""
    (own_home / ".claude" / "sessions").mkdir(parents=True)
    return own_home / ".claude"


def started(pid: int) -> str:
    return subprocess.run(["cut", "-d ", "-f22", f"/proc/{pid}/stat"], capture_output=True, text=True, check=True).stdout.strip()


def register(profile: Path, pid: int, session: str, **fields: object) -> None:
    (profile / "sessions" / f"{pid}.json").write_text(json.dumps(
        {"pid": pid, "sessionId": session, "name": "agents-46", "status": "busy", "updatedAt": 1797885870238} | fields))


def transcript(profile: Path, project: str, session: str) -> Path:
    path = profile / "projects" / project / f"{session}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"type": "user", "cwd": "/srv/ledger"}\n')
    return path


@pytest.mark.starts_process
def test_a_session_runs_while_the_process_that_registered_it_does(profile: Path) -> None:
    """An entry left by a process that died names none, nor one whose pid another process has taken since, nor one half
    written."""
    register(profile, os.getpid(), RUNNING, procStart=started(os.getpid()))
    register(profile, os.getppid(), ENDED, procStart="1")
    gone = subprocess.Popen(["true"])
    gone.wait()
    register(profile, gone.pid, ENDED)
    (profile / "sessions" / "7.json").write_text('{"pid": 7, "sess')

    (live,) = base_harness.live_sessions()

    assert (live.id, live.name, live.state, live.home) == (RUNNING, "agents-46", "busy", profile)
    assert live.resume == f"claude --resume {RUNNING}"


@pytest.mark.parametrize("status, state", [("busy", "busy"), ("shell", "background"), ("waiting", "waiting"), ("idle", "idle")])
def test_a_running_session_says_what_it_is_doing(profile: Path, status: str, state: str) -> None:
    register(profile, os.getpid(), RUNNING, status=status)
    assert [s.state for s in base_harness.live_sessions()] == [state]


@pytest.mark.parametrize("kind, entrypoint, sat_at", [("interactive", "cli", True), ("sdk-cli", "", False), ("interactive", "sdk-cli", False)])
def test_a_running_session_says_where_it_runs_since_when_and_whether_someone_sits_at_it(profile: Path, kind: str, entrypoint: str, sat_at: bool) -> None:
    register(profile, os.getpid(), RUNNING, kind=kind, entrypoint=entrypoint, tmux="agents:1.%7", cwd="/srv/ledger", startedAt=1797885000500, statusUpdatedAt=1797885870250)
    [live] = base_harness.live_sessions()
    assert (live.interactive, live.window, live.pane, live.cwd, live.since, live.changed) == (sat_at, "agents:1", "%7", Path("/srv/ledger"), 1797885000.5, 1797885870.25)


def test_every_profile_that_holds_a_session_is_read_and_its_registry_watched(profile: Path, tmp_path: Path) -> None:
    work = tmp_path / ".claude-work"
    here, there = transcript(profile, "-srv-ledger", RUNNING), transcript(work, "-srv-ledger", ENDED)
    (tmp_path / ".claude-unused").mkdir()
    transcript(tmp_path / ".config" / "claude", "-srv-ledger", ENDED)
    (tmp_path / ".claude.json").write_text("{}")

    homes = base_harness.recording_homes()

    assert sorted(homes) == [profile, work]
    assert {(s.id, s.home, s.transcript) for home in homes for s in base_harness.recorded_sessions(home)} == {
        (RUNNING, profile, here), (ENDED, work, there)}
    assert base_harness.own_homes() == [profile, tmp_path / "state" / "mx", tmp_path / "state" / "mx" / "pi"]
    assert {profile / "sessions", work / "sessions"} <= set(base_harness.registries())


def test_a_profile_whose_directory_is_not_there_yet_is_still_this_sessions(profile: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(profile / "none" / ".claude-new"))
    assert (profile / "none" / ".claude-new" / "sessions") in base_harness.registries()


def test_a_session_resumed_in_another_directory_is_read_from_its_newest_transcript(profile: Path) -> None:
    old, new = transcript(profile, "-srv-zebra", RUNNING), transcript(profile, "-srv-ledger", RUNNING)
    os.utime(old, (1, 1))
    assert base_harness.transcript_of(profile, RUNNING) == new
    os.utime(new, (0, 0))
    assert base_harness.transcript_of(profile, RUNNING) == old


def test_a_home_of_a_base_harness_that_says_nothing_of_permissions_has_none(profile: Path, tmp_path: Path) -> None:
    """mx's own state directory, where an Antigravity session's pages are, is no profile to ask Claude Code about."""
    assert base_harness.permissions(tmp_path / "state" / "mx", cwd=tmp_path) == {}


def listing(path: Path, monkeypatch: pytest.MonkeyPatch, *agents: dict) -> None:
    """A `claude` on PATH whose `agents` lists these."""
    path.mkdir()
    (path / "claude").write_text(f"#!/bin/sh\n[ \"$*\" = 'agents --json' ] && cat <<'EOF'\n{json.dumps(agents)}\nEOF\n")
    (path / "claude").chmod(0o755)
    monkeypatch.setenv("PATH", f"{path}:{os.environ['PATH']}")


@pytest.mark.starts_process
def test_the_background_sessions_are_those_claude_lists_beside_the_running_ones(profile: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    register(profile, os.getpid(), RUNNING)
    listing(tmp_path / "bin", monkeypatch, {"pid": os.getpid(), "name": "agents-46", "status": "busy"},
            {"id": "38c26b54", "cwd": "/srv/ledger", "kind": "background", "name": "fix tikz", "state": "blocked"})
    ((harness, found),) = base_harness.background_sessions(base_harness.live_sessions())
    assert (harness, found.id, found.name, found.state, found.cwd) == ("claude", "38c26b54", "fix tikz", "blocked", Path("/srv/ledger"))


@pytest.mark.starts_process
def test_a_host_without_claude_has_no_background_sessions(profile: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(profile))
    assert base_harness.background_sessions([]) == []


def test_a_session_is_where_its_registry_says(profile: Path) -> None:
    register(profile, os.getpid(), RUNNING, cwd="/srv/ledger", tmux="ledger:@3.%17")
    (live,) = map(base_harness.placed, base_harness.live_sessions())
    assert (live.cwd, live.pane) == (Path("/srv/ledger"), "%17")
    register(profile, os.getpid(), RUNNING, tmux="ledger:@3.%17")
    (live,) = map(base_harness.placed, base_harness.live_sessions())
    assert (live.cwd, live.pane) == (Path.cwd(), "%17"), "the directory its process is in, where the registry names none"


@pytest.mark.parametrize("tmux, pane", [("", ""), ("TMUX=/tmp/tmux,1,0", "%21")], ids=["outside tmux, though a pane started it", "in tmux"])
def test_a_session_whose_registry_names_no_pane_is_in_the_one_its_environment_names(
        profile: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tmux: str, pane: str) -> None:
    process = tmp_path / "proc" / "42"
    process.mkdir(parents=True)
    (process / "stat").write_text(f"42 (claude) S {' '.join(['0'] * 40)}")
    (process / "environ").write_text(f"PATH=/bin\0{tmux}\0TMUX_PANE=%21\0")
    monkeypatch.setattr(operation_hook, "PROC", tmp_path / "proc")
    register(profile, 42, RUNNING, cwd="/srv/ledger")
    assert [base_harness.placed(s).pane for s in base_harness.live_sessions()] == [pane]


# Claude Code's own reading of a cross-session message, transcribed from its bundle (2.1.288, unchanged in 2.1.299):
# the envelope's optional attributes in their fixed order, then the body on the lines between the tags.
ENVELOPE = re.compile(
    r'<cross-session-message(?: from="([A-Za-z0-9%:_/.\\-]+)")?(?: from-session="([A-Za-z0-9_-]{1,80})")?(?: hop-chain="([0-9a-f,]+)")?'
    r'(?: from-name="([^"<>\n\r]+)")?(?: from-mode="(bypass|prompting)")?(?: from-plugin="([^"<>\n\r]+)")?>\n(.*)\n</cross-session-message>', re.S)


@contextmanager
def inbox(profile: Path, path: Path, read: Callable[[str], None], answer: bytes = b"", becomes: str = "busy") -> Iterator[None]:
    """This process registered as a session whose inbox answers each message with `answer`, hands it to `read`, then closes the connection, and is then what it `becomes`."""
    with socket.socket(socket.AF_UNIX) as listening:
        listening.bind(str(path))
        listening.listen()

        def take() -> None:
            while True:
                try:
                    connection, _ = listening.accept()
                except OSError:  # shut down
                    return
                with connection, connection.makefile(newline="", encoding="utf-8") as message:
                    text = message.read()
                    connection.sendall(answer)
                    read(text)
                    register(profile, os.getpid(), RUNNING, status=becomes, messagingSocketPath=str(path))

        taking = threading.Thread(target=take, daemon=True)
        taking.start()
        register(profile, os.getpid(), RUNNING, status="idle", messagingSocketPath=str(path))
        try:
            yield
        finally:
            listening.shutdown(socket.SHUT_RDWR)
            taking.join(timeout=120)


def test_a_message_reaches_the_inbox_as_one_line_claude_code_reads_as_a_cross_session_message(profile: Path, tmp_path: Path) -> None:
    received: list[str] = []
    with inbox(profile, tmp_path / "inbox.sock", received.append):
        @given(text=st.text())
        def holds(text: str) -> None:
            register(profile, os.getpid(), RUNNING, status="idle", messagingSocketPath=str(tmp_path / "inbox.sock"))
            assert claude_send.wake(text, HERE, "m-1", sender="hypervisor") == (True, str(tmp_path / "inbox.sock"))
            line = received.pop()
            assert line.index("\n") == len(line) - 1
            sent = json.loads(line)
            assert (sent["type"], sent["priority"]) == ("user", "next"), "queued for the session's next turn, as Claude Code's own sends are"
            address, _, _, name, mode, _, body = ENVELOPE.fullmatch(sent["message"]["content"]).groups()
            assert (address, name, body) == (None, "hypervisor", f"{text}\n[mx-mail:m-1]"), "by whose mark the mailbox knows that it came"
            assert mode == "prompting", "so a session that prompts delivers it"

        holds()


@pytest.mark.parametrize("becomes, why", [("waiting", "it holds the message until its user lets it through"), ("idle", "it took the message, and began no turn in 0.3 s")])
def test_a_session_that_took_a_message_and_began_no_turn_was_not_woken_and_is_given_it_once(
        profile: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, becomes: str, why: str) -> None:
    monkeypatch.setattr(claude_send, "BEGINS_SECONDS", 0.3)
    received: list[str] = []
    with inbox(profile, tmp_path / "inbox.sock", received.append, becomes=becomes):
        woke, said = claude_send.wake("needs you", HERE, "m-1", sender="hypervisor")
    assert (woke, said, isinstance(said, base_harness.NotTaken), len(received)) == (False, why, True, 1)


@pytest.mark.parametrize("answer", [b"", b"ok"], ids=["a silent inbox", "one that answers first"])
def test_sending_ends_once_the_session_has_read_the_message(profile: Path, tmp_path: Path, answer: bytes) -> None:
    returned = threading.Event()
    early: list[bool] = []
    # The clock is how long a `send` that waits for nobody has to give itself away.
    with inbox(profile, tmp_path / "inbox.sock", lambda _: early.append(returned.wait(0.2)), answer):
        claude_send.wake("ship it", HERE, "m-1", sender="hypervisor")
        returned.set()
    assert early == [False]


def test_that_a_message_came_is_typed_where_no_inbox_takes_it_and_a_jobs_end_is_always_typed(
        profile: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    typed: list[str] = []
    monkeypatch.setattr(claude_send.Terminal, "find", lambda *_: ("%7", {"status": "idle"}, ""))
    monkeypatch.setattr(claude_send.Terminal, "wake", lambda _self, pane, text: typed.append(text) or (True, pane))
    received: list[str] = []
    with inbox(profile, tmp_path / "inbox.sock", received.append):
        assert claude_send.wake("Job build ended.", HERE, "j-1") == (True, "%7")
    for fields in ({}, {"messagingSocketPath": str(tmp_path / "gone.sock")}):
        register(profile, os.getpid(), RUNNING, status="idle", **fields)
        assert claude_send.wake("merged", HERE, "m-1", sender="hypervisor") == (True, "%7")
    assert (typed, received) == (["Job build ended.", MAIL_CAME, MAIL_CAME], []), "what another sent never comes as the user's own words do"


def test_a_busy_sessions_inbox_is_given_nothing_that_its_next_step_brings(profile: Path, tmp_path: Path) -> None:
    received: list[str] = []
    with inbox(profile, tmp_path / "inbox.sock", received.append):
        register(profile, os.getpid(), RUNNING, status="busy", messagingSocketPath=str(tmp_path / "inbox.sock"))
        assert not claude_send.wake("merged", HERE, "m-1", sender="hypervisor", tmux=lambda *_, **__: subprocess.CompletedProcess([], 1, "", ""))[0]
    assert received == []


@settings(deadline=None)  # an example reads the trust Claude Code recorded
@given(prompt=st.text())
def test_a_session_starts_with_permissions_bypassed_whatever_its_prompt_says(prompt: str) -> None:
    with pytest.MonkeyPatch.context() as host:
        host.setenv("HOME", "/nowhere")  # no HOST.md there says the host is isolated
        opening = base_harness.interactive("board-fix", Path("/srv/ledger"), prompt, "claude-opus-5-6", "high")
    assert opening.argv == ["claude", "--permission-mode", "bypassPermissions", "--name", "board-fix",
                            "--model", "claude-opus-5-6", "--effort", "high", "--", prompt]
    assert opening.held == "instructions"
    plain = base_harness.interactive("board-fix", Path("/srv/ledger"), prompt).argv
    assert plain == ["claude", "--permission-mode", "bypassPermissions", "--name", "board-fix", "--", prompt]


def test_an_account_is_the_profile_its_session_starts_in_and_the_login_it_has(
        profile: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    work, ledger = tmp_path / ".claude-work", tmp_path / "ledger"
    work.mkdir()
    (work / ".claude.json").write_text(json.dumps({"projects": {str(ledger): {"hasTrustDialogAccepted": True}}}))
    for variable, callers in (("CLAUDE_CONFIG_DIR", str(work)), ("CLAUDE_ACCOUNT", "other"), ("CLAUDE_CODE_OAUTH_TOKEN", "others")):
        monkeypatch.setenv(variable, callers)
    unset = {"CLAUDE_ACCOUNT": None, "CLAUDE_CODE_OAUTH_TOKEN": None}
    on_work, on_personal = (base_harness.interactive("x", ledger, "", account=account) for account in ("work", "personal"))
    assert (on_work.env, on_work.warning) == (unset | {"CLAUDE_CONFIG_DIR": str(work)}, ""), "trust is read from that profile"
    assert on_personal.env == unset | {"CLAUDE_CONFIG_DIR": None} and "trust dialog" in on_personal.warning
    with pytest.raises(base_harness.Refused, match="no account zoo on this host; it has work, personal"):
        base_harness.interactive("x", ledger, "", account="zoo")


def test_a_directory_claude_code_was_never_trusted_in_may_hold_the_prompt(profile: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config, ledger = tmp_path / ".claude.json", tmp_path / "ledger"
    assert "trust dialog" in base_harness.interactive("x", ledger, "").warning, "no config at all"
    config.write_text(json.dumps({"projects": {str(tmp_path): {"hasTrustDialogAccepted": False}, str(tmp_path / "other"): {"hasTrustDialogAccepted": True}}}))
    assert str(ledger) in base_harness.interactive("x", ledger, "").warning
    config.write_text(json.dumps({"projects": {str(tmp_path): {"hasTrustDialogAccepted": True}}}))
    assert base_harness.interactive("x", ledger, "").warning == "", "a directory below a trusted one is trusted"
    ledger.mkdir()
    monkeypatch.chdir(ledger)
    assert base_harness.interactive("x", Path("."), "").warning == "", "the directory as the caller's shell names it"
    (elsewhere := tmp_path.with_name("elsewhere")).symlink_to(ledger)
    assert base_harness.interactive("x", elsewhere, "").warning == "", "Claude Code records where a link leads"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(profile))
    assert "trust dialog" in base_harness.interactive("x", ledger, "").warning, "a profile named in the environment keeps a config of its own"
    config.rename(profile / ".claude.json")
    assert base_harness.interactive("x", ledger, "").warning == ""
