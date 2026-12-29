"""A message for a Claude Code session, and the user's words, typed into its tmux pane: what reaches the session, and
what is said where it does not. The pane is a stand-in that draws Claude Code 2.1.354's input box and answers tmux's
commands; `mx/hooks/test_job_messages.py` types into the real one. Run: make test, or pytest on this file."""

import json
import os
import select
import subprocess
import time
from pathlib import Path

import pytest

import base_harness
import claude_send
import claude_type
import operation_hook
import operation_type
import typed_message
from base_harness import DEADLINE, NO_WAY, NOT_TAKEN, SENT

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
        self.typed: list[str] = []  # what the user makes of the box next, each once the one before was looked at
        self.dies = False  # once its output is listened to
        self.fifo, self.piped = "", False

    def __call__(self, command: str, *args: str, given: str | None = None) -> subprocess.CompletedProcess:
        if command == self.refuses:
            return subprocess.CompletedProcess([], 1, "", f"no {command}")
        return subprocess.CompletedProcess([], 0, getattr(self, command.replace("-", "_"))(args, given) or "", "")

    def list_panes(self, args, given) -> str:
        return "%3\n%7\n"

    def display_message(self, args, given) -> str:
        shows = {"#{pane_pid}": str(self.pid if "%7" in args else 1), "#{pane_in_mode}": str(int(self.copy_mode)), "#{pane_pipe}": "0"}
        return shows[args[-1]]

    def capture_pane(self, args, given) -> str:
        if self.dialog:
            return " Run this command?\n\n ❯ 1. Yes\n   2. No\n"
        box = self.drew if self.behind else self.box
        self.behind = max(self.behind - 1, 0)
        held = f"\x1b[2m{self.placeholder}\x1b[0m" if "-e" in args and not box else box or self.placeholder
        if self.piped and self.typed:
            self.box = self.typed.pop(0)
            with open(self.fifo, "w") as output:  # the pane's output, as tmux copies it to who listens
                output.write("drawn")
        if self.piped and self.dies:
            open(self.fifo, "w").close()  # tmux ends the command it copies the output to
            self.pid = 1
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

    def pipe_pane(self, args, given) -> None:
        if "-O" in args:
            self.fifo, self.piped = args[-1].rpartition("> ")[2], True
        else:
            self.piped = False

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
    monkeypatch.setattr(typed_message, "COALESCE", 0)
    monkeypatch.setattr(operation_type, "LOCK", own_home / "lock")
    register(own_home)
    return Pane()


def register(home: Path, pid: int = 0, **fields: object) -> None:
    pid = pid or os.getpid()
    (home / ".claude" / "sessions").mkdir(parents=True, exist_ok=True)
    (home / ".claude" / "sessions" / f"{pid}.json").write_text(json.dumps(
        {"pid": pid, "sessionId": SESSION, "tmux": "work:@0.%7", "status": "idle", "entrypoint": "cli"} | fields))


def send(tmux: Pane, text: str = "Job build ended.", /, deadline: float = 0, **address: object) -> tuple[int, str]:
    to = {"pid": os.getpid(), "started": base_harness.began(os.getpid()), "session": SESSION, "pane": "%7"} | address
    return claude_send.deliver(text, to, deadline, tmux)


def test_a_message_goes_alone_into_an_empty_box_or_one_with_a_placeholder(pane: Pane) -> None:
    assert send(pane) == (SENT, "%7")
    pane.placeholder = 'Try "fix the build"'
    assert send(pane, "Job lint ended.") == (SENT, "%7")
    assert pane.sent == ["Job build ended.", "Job lint ended."]


@pytest.mark.parametrize("in_the_way", [{"box": "half typed"}, {"box": "\n  two"}, {"dialog": True}])
def test_what_the_user_has_open_holds_a_message_back_until_the_deadline(pane: Pane, in_the_way: dict) -> None:
    vars(pane).update(in_the_way)
    code, why = send(pane)
    assert (code, pane.sent, pane.box) == (DEADLINE, [], in_the_way.get("box", ""))
    assert why == "the input box in tmux pane %7 held something for 0s"


def test_a_pane_that_cannot_be_heard_is_waited_on_all_the_same(pane: Pane) -> None:
    pane.box, pane.refuses = "half typed", "pipe-pane"
    assert send(pane, deadline=0.1)[0] == DEADLINE


def test_a_message_goes_once_the_draft_does_and_the_pane_draws(pane: Pane) -> None:
    pane.box, pane.typed = "half typed", ["half", ""]
    assert send(pane, deadline=30) == (SENT, "%7")
    assert pane.sent == ["Job build ended."] and not pane.piped


def test_a_message_goes_once_the_registry_says_a_dialog_is_closed_where_another_listens_to_the_pane(pane: Pane, tmp_path: Path) -> None:
    register(tmp_path, status="waiting")
    assert send(pane)[0] == DEADLINE
    pane.fifo = ""

    def piped_already(args, given) -> str:
        if args[-1] != "#{pane_pipe}":
            return Pane.display_message(pane, args, given)
        register(tmp_path, status="idle")  # the last thing asked before the wait
        return "1"
    pane.display_message = piped_already
    assert send(pane, deadline=typed_message.BACKSTOP - 2) == (SENT, "%7")  # so the registry woke it
    assert not pane.fifo, "the pipe is another's"


@pytest.mark.parametrize("stalls, code, sent, box", [
    ("display-message", SENT, ["Job build ended."], ""), ("capture-pane", SENT, ["Job build ended."], ""), ("load-buffer", SENT, ["Job build ended."], ""),
    ("paste-buffer", NOT_TAKEN, [], ""), ("send-keys", NOT_TAKEN, [], "Job build ended.")])
def test_a_message_outlasts_a_tmux_that_stalls_before_its_paste_and_is_never_pasted_twice(
    pane: Pane, stalls: str, code: int, sent: list[str], box: str
) -> None:
    """tmux gives no answer in time on a loaded machine."""
    stalled = []

    def tmux(command: str, *args: str, given: str | None = None) -> subprocess.CompletedProcess:
        if command == stalls and not stalled:
            stalled.append(command)
            raise subprocess.TimeoutExpired(["tmux", command], 10)
        return pane(command, *args, given=given)

    assert (send(tmux, deadline=30)[0], pane.sent, pane.box) == (code, sent, box)


def held(pane: Pane, hold: float, deadline: float = 30) -> tuple[int, str]:
    to = {"pid": os.getpid(), "started": base_harness.began(os.getpid()), "session": SESSION, "pane": "%7"}
    return claude_send.deliver("Job build ended.", to, deadline, pane, hold=hold)


def test_a_message_that_can_be_taken_back_waits_for_the_turn_to_end(pane: Pane, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    register(tmp_path, status="waiting")
    wait, turn = select.select, ["busy", "idle"]  # once its dialog is answered

    def turn_ends(reads: list, writes: list, others: list, seconds: float) -> tuple:
        assert not pane.sent, "nothing is typed amid the turn"
        register(tmp_path, status=turn.pop(0))
        if not turn:
            monkeypatch.setattr(typed_message.select, "select", wait)
        return wait(reads, writes, others, seconds)
    monkeypatch.setattr(typed_message.select, "select", turn_ends)
    began = time.monotonic()
    assert held(pane, 20) == (SENT, "%7")
    assert not turn, "it was typed once the turn was over"
    assert time.monotonic() - began < 20, "the registry woke it"


def test_a_turn_that_goes_on_is_given_the_message_once_it_can_no_longer_be_taken_back(pane: Pane, tmp_path: Path) -> None:
    register(tmp_path, status="busy")
    began = time.monotonic()
    assert held(pane, 0.05) == (SENT, "%7")
    pane.box = "half typed"
    assert held(pane, 20, deadline=0.05)[0] == DEADLINE
    assert time.monotonic() - began < 20, "it waits no longer than the message does"


def test_a_message_is_taken_back_amid_the_turn(pane: Pane, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    register(tmp_path, pid=os.getppid(), status="busy")  # the session, resumed

    def stopped(*_: object) -> tuple:
        raise SystemExit
    monkeypatch.setattr(typed_message.select, "select", stopped)
    with pytest.raises(SystemExit):
        held(pane, 20)
    assert not pane.sent


def test_a_session_is_found_by_its_process_then_by_its_id(pane: Pane, tmp_path: Path) -> None:
    register(tmp_path, sessionId="the one a /clear began")
    assert send(pane) == (SENT, "%7")
    assert send(pane, pane="") == (SENT, "%7")
    register(tmp_path)
    assert send(pane, started="1", session="gone")[0] == NO_WAY, "another process, given the pid of the session's"
    assert send(pane, **CLOSED, pane="") == (SENT, "%7")
    assert send(pane, **CLOSED, session="gone") == (
        NO_WAY, f"process {2**22 + 1} has ended, and no tmux pane holds session gone; waited 0s for it to come back")
    pane.pid = 1
    assert send(pane) == (NO_WAY, f"no tmux pane holds the session's process {os.getpid()}")
    assert send(pane, **CLOSED)[0] == NO_WAY
    assert not base_harness.holds("%7", 2**22 + 1, pane)
    pane.refuses = "display-message"
    assert send(pane)[0] == NO_WAY


@pytest.fixture
def resumed_amid_the_wait(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    waits = typed_message.Wake.wait
    monkeypatch.setattr(typed_message.Wake, "wait", lambda wake: register(tmp_path) or waits(wake))


@pytest.mark.usefixtures("resumed_amid_the_wait")
def test_a_message_goes_into_the_pane_a_closed_session_is_resumed_in(pane: Pane, tmp_path: Path) -> None:
    register(tmp_path, sessionId="another")
    assert send(pane, deadline=typed_message.BACKSTOP - 2, **CLOSED, pane="%3") == (SENT, "%7")  # so the registry woke it
    assert pane.sent == ["Job build ended."]


@pytest.mark.usefixtures("resumed_amid_the_wait")
def test_a_registry_made_after_the_wait_began_is_seen(pane: Pane, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The kernel tells of no directory that was not there to be watched."""
    monkeypatch.setattr(typed_message, "BACKSTOP", 0.05)
    (tmp_path / ".claude").rename(tmp_path / "none")
    assert send(pane, deadline=20, **CLOSED, pane="") == (SENT, "%7")


def test_a_pane_that_dies_over_a_draft_ends_the_wait_for_its_box(pane: Pane) -> None:
    """No registry entry need change with it: a killed process leaves its own."""
    pane.box, pane.dies = "half typed", True
    to = {"pid": os.getpid(), "started": base_harness.began(os.getpid()), "session": SESSION, "pane": "%7"}
    code, said = claude_send.deliver("Job build ended.", to, typed_message.BACKSTOP - 2, pane, returns=False)
    assert code == NO_WAY and "no tmux pane holds" in said


def test_a_session_that_is_starting_takes_no_message_yet(pane: Pane, tmp_path: Path) -> None:
    """Claude Code lost the Enter of a prompt pasted into it then (2.1.316)."""
    register(tmp_path, status=None)
    assert send(pane, **CLOSED)[0] == DEADLINE and not pane.box


def test_only_a_session_known_to_have_closed_is_waited_for(pane: Pane, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:

    def waited(**address: object) -> bool:
        code, why = send(pane, **address)
        assert code == NO_WAY
        return "come back" in why

    register(tmp_path, sessionId="another")
    assert waited(**CLOSED)
    assert not waited(**CLOSED, session=""), "there is nothing to know it by"
    assert not waited(pid=0, started=None), "its process was never known, so it may run"
    pane.pid = 1
    assert not waited(), "it runs, in no pane"
    monkeypatch.setattr(claude_send, "ends", lambda pid, by: pid == os.getpid() and by <= time.monotonic())
    assert waited(), "its pane closed, and its process was on its way out"


@pytest.mark.parametrize("env, waited", [({}, True), ({"CLAUDE_CODE_SESSION_ATTENDED": "1"}, True),
                                         ({"CLAUDE_CODE_SESSION_ATTENDED": "0"}, False), ({"MX_SPAWNED": "1"}, False)],
                         ids=["no word", "attended", "claude -p", "spawned by mx"])
def test_a_closed_session_that_ran_unattended_is_not_waited_for(own_home: Path, monkeypatch: pytest.MonkeyPatch, env: dict, waited: bool) -> None:
    for name, value in ({"CLAUDE_CODE_SESSION_ID": SESSION, "CLAUDE_PID": str(CLOSED["pid"])} | env).items():
        monkeypatch.setenv(name, value)
    code, why = base_harness.deliver("Job build ended.", base_harness.address(), 0)
    assert (code, "come back" in why) == (NO_WAY, waited)


def test_an_unattended_session_still_open_takes_a_message(pane: Pane) -> None:
    to = {"pid": os.getpid(), "started": base_harness.began(os.getpid()), "session": SESSION, "pane": "%7"}
    assert claude_send.deliver("Job build ended.", to, 0, pane, returns=False) == (SENT, "%7")


def test_a_session_resumed_without_a_terminal_is_waited_for_still(pane: Pane, tmp_path: Path) -> None:
    register(tmp_path, entrypoint="sdk-cli")
    assert send(pane, **CLOSED) == (NO_WAY, "the session in tmux pane %7 runs without a terminal to type into; waited 0s for it to come back")


def test_a_session_nested_in_anothers_pane_takes_nothing_there(pane: Pane, tmp_path: Path) -> None:
    pane.pid = os.getppid()
    assert send(pane)[0] == SENT
    register(tmp_path, os.getppid(), sessionId="outer")
    assert send(pane)[0] == NO_WAY


def test_a_session_without_a_terminal_takes_nothing(pane: Pane, tmp_path: Path) -> None:
    register(tmp_path, entrypoint="sdk-cli")
    assert send(pane) == (NO_WAY, "the session in tmux pane %7 runs without a terminal to type into")


def test_an_enter_the_session_loses_goes_once_more_and_no_third_time(pane: Pane, tmp_path: Path) -> None:
    pane.loses = 1
    assert send(pane)[0] == SENT
    pane.loses = 9
    code, why = send(pane)
    assert code == NOT_TAKEN and "after Enter was pressed 2 time(s)" in why
    pane.box, pane.loses = "", 9
    register(tmp_path, status="busy")  # a turn can open a permission prompt, which would take the Enter
    assert "after Enter was pressed 1 time(s)" in send(pane)[1]


def test_a_session_whose_registry_names_no_pane_is_typed_into_as_one_whose_does(pane: Pane, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    process = tmp_path / "proc" / "42"
    process.mkdir(parents=True)
    (process / "stat").write_text(f"42 (claude) S {' '.join(['0'] * 40)}")
    (process / "environ").write_text("TMUX=/tmp/tmux,1,0\0TMUX_PANE=%7\0")
    monkeypatch.setattr(operation_hook, "PROC", tmp_path / "proc")
    register(tmp_path, 42, tmux=None)
    pane.pid, pane.loses = 42, 1
    assert send(pane, **CLOSED, pane="") == (SENT, "%7"), "found by its id, and idle, so the Enter it lost goes once more"


@pytest.mark.parametrize("status", ["idle", "busy"])
def test_a_session_slow_to_draw_is_waited_for(pane: Pane, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: str) -> None:
    monkeypatch.setattr(operation_type, "LATE_WAIT", 30)
    register(tmp_path, status=status)
    pane.lags = 6
    assert send(pane) == (SENT, "%7")
    assert pane.sent == ["Job build ended."]


def test_a_pane_too_low_for_the_words_is_typed_into_unchecked(pane: Pane) -> None:
    pane.low = True
    assert send(pane) == (SENT, "%7")
    assert pane.sent == ["Job build ended."]


def test_a_box_that_never_shows_the_words_gets_no_enter_and_that_is_said(pane: Pane) -> None:
    pane.lags = 1000
    assert send(pane) == (NOT_TAKEN, "typed into tmux pane %7, but its input box does not show it")
    assert pane.sent == [] and pane.loses == 0


@pytest.mark.parametrize("refuses, code, waits", [("paste-buffer", NO_WAY, ""), ("send-keys", NOT_TAKEN, "Job build ended.")])
def test_a_tmux_that_refuses_is_said(pane: Pane, refuses: str, code: int, waits: str) -> None:
    pane.refuses = refuses
    assert (*send(pane), pane.box) == (code, f"tmux {refuses} into %7: no {refuses}", waits)


def test_a_message_that_names_an_image_attaches_none(pane: Pane) -> None:
    assert send(pane, "Job conv ended: `convert /drops/a.png out`.")[0] == SENT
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
    env = os.environ | {"CLAUDE_CONFIG_DIR": str(tmp_path), "CLAUDE_CODE_SESSION_ID": SESSION, "CLAUDE_PID": str(os.getpid()), "TMUX_PANE": "%7",
                        "PATH": f"{tmp_path}:{os.environ['PATH']}", "CLAUDE_CODE_SESSION_ATTENDED": "1", "MX_SPAWNED": ""}
    run = lambda *args: subprocess.run([message, *args], capture_output=True, text=True, env=env)
    session, printed = run("address").stdout.splitlines()
    address = json.loads(printed)
    assert (session, address["pid"], address["session"], address["pane"]) == (SESSION, os.getpid(), SESSION, "%7")
    assert address["started"] == base_harness.began(os.getpid())
    assert [run("is", at).returncode for at in (printed, json.dumps(address | {"pid": 1, "session": "other"}))] == [0, 1]
    sent = run("send", "Job build ended.", "--to", printed, "--deadline", "0")
    assert (sent.returncode, sent.stderr) == (NO_WAY, f"no tmux pane holds the session's process {os.getpid()}\n")
