"""Waking an idle Claude Code session in its tmux pane, and typing into its input box. The pane is a stand-in that
draws Claude Code 2.1.354's input box and answers tmux's commands. Run: make test, or pytest on this file."""

import json
import os
import subprocess
from functools import partial
from pathlib import Path

import pytest

import base_harness
import claude_send
import claude_type
import mailbox
import operation_hook
import operation_send
import operation_type
from base_harness import NO_WAY, SENT

SESSION = "3ee16d82-d5b5-4b53-8601-7cc46fc4966f"
RULE = "─" * 40
CLOSED = {"pid": 2**22 + 1, "started": "1"}  # past the highest pid Linux gives
FOOTER = "  b8a010af │ max in scratch with Opus 5.5 (high)\n  ⏵⏵ auto mode on (shift+tab to cycle)\n"


class Pane:
    """A tmux server whose one pane `%7` runs a Claude Code session."""

    def __init__(self) -> None:
        self.box, self.placeholder, self.dialog = "", "", False
        self.sent: list[str] = []
        self.loses = 0  # how many Enters the session loses
        self.copy_mode = False
        self.refuses = ""  # the tmux command that fails
        self.reading = 0  # screens an image is still being read for
        self.low = False  # so few lines that a box with a text in it is drawn without its top
        self.lags = 0  # screens it takes to draw what was typed or sent, and loses an Enter until then
        self.behind, self.drew = 0, ""
        self.buffer, self.pid = "", os.getpid()

    def __call__(self, command: str, *args: str, given: str | None = None) -> subprocess.CompletedProcess:
        if command == self.refuses:
            return subprocess.CompletedProcess([], 1, "", f"no {command}")
        return subprocess.CompletedProcess([], 0, getattr(self, command.replace("-", "_"))(args, given) or "", "")

    def list_panes(self, args, given) -> str:
        return "%3\n%7\n"

    def display_message(self, args, given) -> str:
        shows = {"#{pane_pid}": str(self.pid if "%7" in args else 1), "#{pane_in_mode}": str(int(self.copy_mode))}
        return shows[args[-1]]

    def capture_pane(self, args, given) -> str:
        if self.dialog:
            return " Run this command?\n\n ❯ 1. Yes\n   2. No\n"
        box = self.drew if self.behind else self.box
        self.behind = max(self.behind - 1, 0)
        held = f"\x1b[2m{self.placeholder}\x1b[0m" if "-e" in args and not box else box or self.placeholder
        if self.low and box:
            return f"  {held}\n{RULE}\n{FOOTER}"
        reading, self.reading = self.reading, max(self.reading - 1, 0)
        return f"❯ /model\n\n{RULE}\n❯ {held}\n{RULE}\n{claude_type.PASTING if reading else FOOTER}"

    def load_buffer(self, args, given) -> None:
        self.buffer = given

    def paste_buffer(self, args, given) -> None:
        assert not self.copy_mode and "-p" in args  # without it a newline sends what is before it
        self.behind, self.drew = self.lags, self.box
        self.box += self.buffer.replace("\n", "\n  ")
        self.reading = 20 if self.buffer.endswith("slow.png") else 0

    def delete_buffer(self, args, given) -> None:
        self.buffer = ""

    def send_keys(self, args, given) -> None:
        if args[-1] == "cancel":
            self.copy_mode = False
        elif self.loses or self.reading or self.behind:
            self.loses -= 1
        else:
            self.behind, self.drew = self.lags, self.box
            self.sent.append(self.box)
            self.box = ""


@pytest.fixture
def pane(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> Pane:
    monkeypatch.setattr(operation_type, "TAKEN_WAIT", 0.06)
    monkeypatch.setattr(operation_type, "LATE_WAIT", 0.12)
    monkeypatch.setattr(claude_type, "SETTLED", 0.06)
    monkeypatch.setattr(operation_type, "LOCK", own_home / "lock")
    register(own_home)
    return Pane()


def register(home: Path, pid: int = 0, **fields: object) -> None:
    pid = pid or os.getpid()
    (home / ".claude" / "sessions").mkdir(parents=True, exist_ok=True)
    (home / ".claude" / "sessions" / f"{pid}.json").write_text(json.dumps(
        {"pid": pid, "sessionId": SESSION, "tmux": "work:@0.%7", "status": "idle", "entrypoint": "cli"} | fields))


def wake(tmux: Pane, text: str = "Job build ended.", /, **address: object) -> tuple[bool, str]:
    to = {"pid": os.getpid(), "started": base_harness.began(os.getpid()), "session": SESSION, "pane": "%7"} | address
    return claude_send.wake(text, to, tmux=tmux)


def test_an_idle_session_is_woken_into_an_empty_box_or_one_with_a_placeholder(pane: Pane) -> None:
    assert wake(pane) == (True, "%7")
    pane.placeholder = 'Try "fix the build"'
    assert wake(pane, "Job lint ended.") == (True, "%7")
    assert pane.sent == ["Job build ended.", "Job lint ended."]


@pytest.mark.parametrize("in_the_way", [{"box": "half typed"}, {"box": "\n  two"}, {"dialog": True}])
def test_a_draft_or_dialog_skips_waking_immediately_without_touching_the_box(pane: Pane, in_the_way: dict) -> None:
    vars(pane).update(in_the_way)
    ok, why = wake(pane)
    assert (ok, pane.sent, pane.box) == (False, [], in_the_way.get("box", ""))
    assert why == "the input box in tmux pane %7 holds something"


@pytest.mark.parametrize("status", ["busy", "waiting", None])
def test_a_busy_waiting_or_starting_session_is_not_woken(pane: Pane, tmp_path: Path, status: str | None) -> None:
    register(tmp_path, status=status)
    ok, why = wake(pane)
    assert ok is False and not pane.sent and (status or "starting") in why


@pytest.mark.parametrize("stalls, why, sent, box", [
    ("display-message", "%7", ["Job build ended."], ""), ("capture-pane", "%7", ["Job build ended."], ""), ("load-buffer", "%7", ["Job build ended."], ""),
    ("paste-buffer", "it may wait in the session's input box", [], ""), ("send-keys", "it may wait in the session's input box", [], "Job build ended.")])
def test_a_wake_outlasts_a_tmux_that_stalls_before_its_paste_and_never_pastes_twice(
    pane: Pane, monkeypatch: pytest.MonkeyPatch, stalls: str, why: str, sent: list[str], box: str
) -> None:
    """tmux gives no answer in time on a loaded machine."""
    stalled = []

    def tmux(command: str, *args: str, given: str | None = None) -> subprocess.CompletedProcess:
        if command == stalls and not stalled:
            stalled.append(command)
            raise subprocess.TimeoutExpired(["tmux", command], 10)
        return pane(command, *args, given=given)

    monkeypatch.setattr(base_harness.ADAPTERS["claude"], "wake", partial(claude_send.wake, tmux=tmux))
    to = {"base": "claude", "pid": os.getpid(), "started": base_harness.began(os.getpid()), "session": SESSION, "pane": "%7"}
    ok, said = operation_send.wake_session(SESSION, to, "Job build ended.", wait=30)
    assert (ok, said.endswith(why), pane.sent, pane.box) == (bool(sent), True, sent, box)
    stalled.clear()
    pane.box = ""
    assert operation_send.wake_session(SESSION, to, "Job build ended.", wait=0)[0] is False, "nobody waits for it"


def test_a_session_is_found_by_its_process_then_by_its_id(pane: Pane, tmp_path: Path) -> None:
    register(tmp_path, sessionId="the one a /clear began")
    assert wake(pane) == (True, "%7")
    assert wake(pane, pane="") == (True, "%7")
    register(tmp_path)
    assert wake(pane, started="1", session="gone")[0] is False, "another process, given the pid of the session's"
    assert wake(pane, **CLOSED, pane="") == (True, "%7")
    assert wake(pane, **CLOSED, session="gone") == (
        False, f"process {2**22 + 1} has ended, and no tmux pane holds session gone")
    pane.pid = 1
    assert wake(pane) == (False, f"no tmux pane holds the session's process {os.getpid()}")
    assert wake(pane, **CLOSED)[0] is False
    assert not base_harness.holds("%7", 2**22 + 1, pane)
    pane.refuses = "display-message"
    assert wake(pane)[0] is False


@pytest.mark.parametrize("env, accepted", [({}, True), ({"CLAUDE_CODE_SESSION_ATTENDED": "1"}, True),
                                           ({"CLAUDE_CODE_SESSION_ATTENDED": "0"}, False), ({"MX_SPAWNED": "1"}, False)],
                         ids=["no word", "attended", "claude -p", "spawned by mx"])
def test_a_closed_session_gets_mail_unless_it_ran_unattended(own_home: Path, monkeypatch: pytest.MonkeyPatch, env: dict, accepted: bool) -> None:
    for name, value in ({"CLAUDE_CODE_SESSION_ID": SESSION, "CLAUDE_PID": str(CLOSED["pid"])} | env).items():
        monkeypatch.setenv(name, value)
    code, why = base_harness.deliver("Job build ended.", base_harness.address(), 0)
    assert code == (SENT if accepted else NO_WAY)
    assert bool(mailbox.list_messages([mailbox.mail_dir(SESSION)])) is accepted


def test_a_session_nested_in_anothers_pane_is_not_woken_there(pane: Pane, tmp_path: Path) -> None:
    pane.pid = os.getppid()
    assert wake(pane)[0] is True
    register(tmp_path, os.getppid(), sessionId="outer")
    assert wake(pane)[0] is False


def test_a_session_without_a_terminal_is_not_woken(pane: Pane, tmp_path: Path) -> None:
    register(tmp_path, entrypoint="sdk-cli")
    assert wake(pane) == (False, "the session in tmux pane %7 runs without a terminal to type into")


def test_an_enter_the_session_loses_goes_once_more_and_no_third_time(pane: Pane, tmp_path: Path) -> None:
    pane.loses = 1
    assert wake(pane)[0] is True
    pane.loses = 9
    ok, why = wake(pane)
    assert ok is False and "after Enter was pressed 2 time(s)" in why
    pane.box, pane.loses = "", 9
    register(tmp_path, status="busy")  # a turn can open a permission prompt, which would take the Enter
    assert "after Enter was pressed 1 time(s)" in claude_type.Terminal(pane).paste("%7", "Job build ended.")


def test_a_session_whose_registry_names_no_pane_is_typed_into_as_one_whose_does(pane: Pane, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    process = tmp_path / "proc" / "42"
    process.mkdir(parents=True)
    (process / "stat").write_text(f"42 (claude) S {' '.join(['0'] * 40)}")
    (process / "environ").write_text("TMUX=/tmp/tmux,1,0\0TMUX_PANE=%7\0")
    monkeypatch.setattr(operation_hook, "PROC", tmp_path / "proc")
    register(tmp_path, 42, tmux=None)
    pane.pid, pane.loses = 42, 1
    assert wake(pane, **CLOSED, pane="") == (True, "%7"), "found by its id, and idle, so the Enter it lost goes once more"


def test_a_session_slow_to_draw_is_waited_for_during_paste(pane: Pane, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(operation_type, "LATE_WAIT", 30)
    pane.lags = 6
    assert wake(pane) == (True, "%7")
    assert pane.sent == ["Job build ended."]


def test_a_pane_too_low_for_the_words_is_typed_into_unchecked(pane: Pane) -> None:
    pane.low = True
    assert wake(pane) == (True, "%7")
    assert pane.sent == ["Job build ended."]


def test_a_box_that_never_shows_the_words_gets_no_enter_and_that_is_said(pane: Pane) -> None:
    pane.lags = 1000
    assert wake(pane) == (False, "typed into tmux pane %7, but its input box does not show it")
    assert pane.sent == [] and pane.loses == 0


@pytest.mark.parametrize("refuses, waits", [("paste-buffer", ""), ("send-keys", "Job build ended.")])
def test_a_tmux_that_refuses_is_said(pane: Pane, refuses: str, waits: str) -> None:
    pane.refuses = refuses
    assert (*wake(pane), pane.box) == (False, f"tmux {refuses} into %7: no {refuses}", waits)


def test_a_message_that_names_an_image_attaches_none(pane: Pane) -> None:
    assert wake(pane, "Job conv ended: `convert /drops/a.png out`.")[0] is True
    assert pane.sent == ["Job conv ended: `convert '/drops/a.png' out`."]


def test_a_pane_in_copy_mode_leaves_it_for_the_words(pane: Pane) -> None:
    pane.copy_mode = True
    terminal = claude_type.Terminal(pane)
    assert terminal.paste("%7", "go on, but\nleave the tests") == ""
    assert pane.sent == ["go on, but\n  leave the tests"]
    pane.copy_mode, pane.refuses = True, "send-keys"
    assert terminal.paste("%7", "again") == "tmux send-keys into %7: no send-keys"


def test_the_enter_waits_until_an_image_is_read(pane: Pane, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    terminal = base_harness.terminal(tmp_path / ".claude", pane)
    assert terminal.paste("%7", "look at\n/drops/a.png /drops/slow.png") == ""
    assert pane.sent == ["look at\n  /drops/a.png/drops/slow.png"]
    monkeypatch.setattr(claude_type, "SETTLE_LIMIT", 0.1)
    assert "did not take it" in terminal.paste("%7", "/drops/slow.png"), "it waits no longer than it says"


def test_a_pane_that_shows_no_box_is_typed_into_unchecked(pane: Pane) -> None:
    pane.dialog = True
    assert claude_type.Terminal(pane).paste("%7", "hello") == ""
    assert pane.sent == ["hello"]


def test_what_a_box_holds_is_read_off_the_screen() -> None:
    shows = lambda *lines: claude_type.Terminal(lambda *_a, **_k: subprocess.CompletedProcess(
        [], 0, f"❯ /reload-plugins\n  ⎿  Reloaded: 2 plugins\n\n{RULE}\n" + "\n".join(lines) + f"\n{RULE}\n{FOOTER}", ""))
    assert (shows("❯ ").empty("%7"), shows("❯ ").held("%7")) == (True, None)
    assert (shows("❯ one", "  two").empty("%7"), shows("❯ one", "  two").held("%7")) == (False, "❯ one")
    other = [" Is this a project you trust?\n\n ❯ No, exit\n   Yes, I trust this folder\n",
             f"{RULE}\nsome output\n❯\nmore output\n{RULE}\n", f"{RULE}\n❯ no rule under it\n"]
    for screen in other:
        terminal = claude_type.Terminal(lambda *_a, screen=screen, **_k: subprocess.CompletedProcess([], 0, screen, ""))
        assert (terminal.empty("%7"), terminal.held("%7"), terminal.holds_nothing("%7")) == (False, None, False)


def test_a_command_is_quoted_so_that_its_images_paste_as_text() -> None:
    assert claude_type.Terminal().quoted("feh /drops/a.PNG x.png") == "feh '/drops/a.PNG' x.png"


@pytest.mark.starts_process
def test_the_address_a_command_of_the_session_prints_finds_it(tmp_path: Path) -> None:
    (tmp_path / "tmux").write_text("#!/bin/sh\nexit 1\n")  # no server runs
    (tmp_path / "tmux").chmod(0o755)
    message = Path(__file__).resolve().parents[2] / "bin" / "session-message"
    env = os.environ | {
        "HOME": str(tmp_path), "XDG_STATE_HOME": str(tmp_path / "state"),
        "CLAUDE_CONFIG_DIR": str(tmp_path), "CLAUDE_CODE_SESSION_ID": SESSION, "CLAUDE_PID": str(os.getpid()), "TMUX_PANE": "%7",
        "PATH": f"{tmp_path}:{os.environ['PATH']}", "CLAUDE_CODE_SESSION_ATTENDED": "1", "MX_SPAWNED": "",
    }
    run = lambda *args: subprocess.run([message, *args], capture_output=True, text=True, env=env)
    session, printed = run("address").stdout.splitlines()
    address = json.loads(printed)
    assert (session, address["pid"], address["session"], address["pane"]) == (SESSION, os.getpid(), SESSION, "%7")
    assert address["started"] == base_harness.began(os.getpid())
    assert [run("is", at).returncode for at in (printed, json.dumps(address | {"pid": 1, "session": "other"}))] == [0, 1]
    sent = run("send", "Job build ended.", "--to", printed, "--deadline", "0")
    assert sent.returncode == SENT and f"the mailbox of session {SESSION}" in sent.stdout
