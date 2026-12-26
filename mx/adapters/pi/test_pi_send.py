"""A message to a pi session: where it goes as the session moves between processes and panes, and what is in its way. The
pane is a stand-in that draws pi 1.11.0's screen and answers tmux's commands; `job.full.ts` has the real ones. Run: make
test, or pytest on this file."""

import json
import os
import subprocess
from pathlib import Path

import pytest

import base_harness
import operation_type
import pi_send
import typed_message
from base_harness import NO_WAY, NOT_TAKEN, SENT
from operation_type import STYLE

RULE = "─" * 80
BORDER, WORKING = (f"\x1b[38;5;4m{line}\x1b[39m" for line in (RULE, "── ⠦ Working ───" + "─" * 64))
FOOTER = ["/work", "↑17 ↓5 $0.004 2.2%/200k (auto)          claude-opus-5-5"]
SETTINGS = ["→ Auto-compact        true", "  Show images         true", "", "  Enter/Space to change · Esc to cancel"]
ENDED = 2**22 + 1  # past the highest pid Linux gives
MESSAGE = "Job build ended with exit 0."


class Pane:
    """A tmux server whose one pane `%7` runs this process as its pi."""

    def __init__(self) -> None:
        self.editor, self.working, self.loses = [""], False, 0
        self.copy_mode, self.refuses, self.buffer = False, "", ""
        self.sent: list[str] = []

    def __call__(self, command: str, *args: str, given: str | None = None) -> subprocess.CompletedProcess:
        if command == self.refuses:
            return subprocess.CompletedProcess([], 1, "", f"no {command}")
        return subprocess.CompletedProcess([], 0, getattr(self, command.replace("-", "_"))(args, given) or "", "")

    def list_panes(self, args, given) -> str:
        return "%7\n"

    def display_message(self, args, given) -> str:
        return {"#{pane_in_mode}": str(int(self.copy_mode)), "#{pane_pid}": str(os.getpid()), "#{pane_pipe}": "1"}[args[-1]]

    def capture_pane(self, args, given) -> str:
        lines = ["", BORDER, " a table the model drew", BORDER, "", WORKING if self.working else BORDER, *self.editor, BORDER, *FOOTER, ""]
        screen = "\n".join(lines)
        return screen if "-e" in args else STYLE.sub("", screen)

    def load_buffer(self, args, given) -> None:
        self.buffer = given

    def delete_buffer(self, args, given) -> None:
        self.buffer = ""

    def paste_buffer(self, args, given) -> None:
        assert not self.copy_mode and "-p" in args  # without it a newline sends what is before it
        self.editor = f"{self.editor[0]}{self.buffer}".split("\n")

    def send_keys(self, args, given) -> None:
        if args[-1] == "cancel":
            self.copy_mode = False
        elif self.loses:
            self.loses -= 1
        else:
            self.sent.append("\n".join(self.editor))
            self.editor = [""]


@pytest.fixture
def pane(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> Pane:
    monkeypatch.setattr(operation_type, "TAKEN_WAIT", 0.06)
    monkeypatch.setattr(operation_type, "LOCK", own_home / "lock")
    return Pane()


def of(pid: int, session: str = "s", terminal: bool = True) -> dict:
    return {"pid": pid, "started": base_harness.began(pid) or "1", "session": session, "terminal": terminal}


def held_here(session: str, began: str | None = None) -> None:
    """The entry `job.ts` keeps of this process."""
    at = base_harness.state() / "pi-running" / f"{os.getpid()}.json"
    at.parent.mkdir(parents=True)
    at.write_text(json.dumps({"session": session, "began": began or base_harness.began(os.getpid())}))


def test_a_message_goes_to_the_process_that_ran_the_call_whatever_session_it_holds_by_now(pane: Pane) -> None:
    held_here("the one after a /new")
    pane.working = pane.copy_mode = True
    assert pi_send.deliver(MESSAGE, of(os.getpid()), 0, pane) == (SENT, "%7")
    assert pane.sent == [MESSAGE]


def test_a_message_to_a_closed_session_goes_into_the_pane_it_is_resumed_in(pane: Pane) -> None:
    held_here("s")
    assert pi_send.deliver(MESSAGE, of(ENDED), 0, pane) == (SENT, "%7")
    assert pane.sent == [MESSAGE]


@pytest.mark.parametrize("entry", [("another",), ("s", "1")], ids=["another session", "an earlier process of the same pid"])
def test_a_closed_session_is_waited_for_and_no_other_takes_its_message(pane: Pane, entry: tuple[str, ...]) -> None:
    held_here(*entry)
    code, why = pi_send.deliver(MESSAGE, of(ENDED), 0, pane)
    assert (code, pane.sent) == (NO_WAY, []) and "waited 0s for it to come back" in why


def test_an_unattended_session_that_ended_is_not_waited_for(pane: Pane) -> None:
    code, why = pi_send.deliver(MESSAGE, of(ENDED), 60, pane, returns=False)
    assert code == NO_WAY and why.endswith("no tmux pane holds session s")


def test_a_pi_without_a_terminal_is_typed_into_nowhere(pane: Pane) -> None:
    code, why = pi_send.deliver(MESSAGE, of(os.getpid(), terminal=False), 60, pane)
    assert (code, pane.sent) == (NO_WAY, []) and "without a terminal" in why


def test_a_pi_that_left_tmux_is_out_of_reach(pane: Pane, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pane, "list_panes", lambda *_: "")
    assert pi_send.deliver(MESSAGE, of(os.getpid()), 0, pane) == (NO_WAY, f"no tmux pane holds pi process {os.getpid()}")


def test_a_pi_that_was_closing_is_waited_for_too(pane: Pane, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pane, "list_panes", lambda *_: "")
    monkeypatch.setattr(pi_send, "ends", lambda *_: True)
    assert pi_send.deliver(MESSAGE, of(os.getpid()), 0, pane)[1].endswith("waited 0s for it to come back")


def test_a_resumed_session_is_heard_of_as_it_registers_and_not_at_the_next_look(pane: Pane, monkeypatch: pytest.MonkeyPatch) -> None:
    """Within the last BACKSTOP seconds of the deadline there is no next look."""
    held_here("another")
    entry = base_harness.state() / "pi-running" / f"{os.getpid()}.json"
    resumed = json.dumps({"session": "s", "began": base_harness.began(os.getpid())})
    waits = typed_message.Wake.wait
    monkeypatch.setattr(typed_message.Wake, "wait", lambda wake: entry.write_text(resumed) and waits(wake))
    assert pi_send.deliver(MESSAGE, of(ENDED), typed_message.BACKSTOP - 1, pane) == (SENT, "%7")


@pytest.mark.parametrize("in_the_way", [["half typed"], ["", "below a blank line"], ["", ""], ["my notes", RULE, ""], [RULE, ""], SETTINGS],
                         ids=["a draft", "a draft whose first line is blank", "a newline alone", "a draft that ends in a rule", "a rule alone", "a dialog"])
def test_nothing_is_typed_while_the_editor_holds_a_draft_or_gives_way_to_a_dialog(pane: Pane, in_the_way: list[str]) -> None:
    pane.editor = in_the_way
    assert pi_send.deliver(MESSAGE, of(os.getpid()), 0, pane)[0] == base_harness.DEADLINE
    assert (pane.sent, pane.editor) == ([], in_the_way)


def test_a_screen_without_an_editor_is_not_typed_into(pane: Pane, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pane, "capture_pane", lambda *_: "$ \n")
    assert pi_send.deliver(MESSAGE, of(os.getpid()), 0, pane)[0] == base_harness.DEADLINE


def test_an_enter_pi_loses_goes_once_more(pane: Pane) -> None:
    pane.loses = 1
    assert pi_send.deliver(MESSAGE, of(os.getpid()), 0, pane) == (SENT, "%7")
    assert pane.sent == [MESSAGE]
    pane.loses = 2
    code, why = pi_send.deliver(MESSAGE, of(os.getpid()), 0, pane)
    assert code == NOT_TAKEN and "it waits in the session's editor" in why


def test_a_paste_that_never_shows_gets_no_enter(pane: Pane, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pane, "paste_buffer", lambda *_: None)
    assert pi_send.deliver(MESSAGE, of(os.getpid()), 0, pane)[0] == NOT_TAKEN
    assert pane.sent == []


@pytest.mark.parametrize("refuses, code", [("paste-buffer", NO_WAY), ("send-keys", NOT_TAKEN)])
def test_a_tmux_that_refuses_is_said(pane: Pane, refuses: str, code: int) -> None:
    pane.refuses = refuses
    assert pi_send.deliver(MESSAGE, of(os.getpid()), 0, pane) == (code, f"tmux {refuses} into %7: no {refuses}")


# ---- what a call of the session is told by its environment -------------------


PI = {"MX_PI_PID": str(os.getppid()), "MX_PI_MODE": "tui", "MX_PI_PANE": "/tmp/tmux-1/default,1,0 %3", "PI_SESSION_ID": "s-pi",
      "TMUX": "/tmp/tmux-1/default,1,0", "TMUX_PANE": "%3"}
CLAUDE = {"CLAUDE_PID": str(2**22 + 1), "CLAUDE_CODE_SESSION_ID": "s-claude"}
AGY = {"ANTIGRAVITY_CONVERSATION_ID": "s-agy"}
"""What a base harness puts in the environment of its calls. Neither of the last two's processes is above this one, as in a
job, whose command runs in its caller's environment under a tmux server."""
OTHER_PANE = {"TMUX_PANE": "%9"}


@pytest.fixture
def call(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for variable, value in PI.items():
        monkeypatch.setenv(variable, value)
    return monkeypatch


def test_a_call_names_its_pi(call: pytest.MonkeyPatch) -> None:
    assert json.loads(base_harness.address()) == {
        "base": "pi", "unattended": False, "pid": os.getppid(), "started": base_harness.began(os.getppid()), "session": "s-pi", "terminal": True}
    assert base_harness.resume_command("s-pi") == "pi --session s-pi"


@pytest.mark.parametrize("more, base, session", [
    (CLAUDE | {"CLAUDE_PID": str(os.getppid()), "MX_PI_PID": "1"}, "claude", "s-claude"),
    (CLAUDE | {"MX_PI_PID": "1"}, "claude", "s-claude"),
    (AGY | {"MX_PI_PID": "1"}, "agy", "s-agy"),
    ({"MX_PI_PID": "1"}, "pi", "s-pi"),
    ({"TMUX": "", "TMUX_PANE": ""}, "pi", "s-pi"),
    (OTHER_PANE, None, ""),
    (OTHER_PANE | {"TMUX_PANE": "%3", "TMUX": "/tmp/tmux-1/other,2,0"}, None, ""),
    (OTHER_PANE | AGY, "agy", "s-agy"),
], ids=["claude started from a pi call", "a job of such a claude's", "a job of an agy's started from a pi call", "a job of pi's own",
        "a call that left tmux", "a shell in a tmux server a pi call started", "the same pane of another server", "agy started in such a server"])
def test_a_message_is_for_the_innermost_session(call: pytest.MonkeyPatch, more: dict, base: str | None, session: str) -> None:
    for variable, value in more.items():
        call.setenv(variable, value)
    assert (json.loads(base_harness.address() or "{}").get("base"), base_harness.session_id()) == (base, session)


@pytest.mark.parametrize("variable, value, terminal", [("MX_PI_MODE", "print", False), ("MX_SPAWNED", "1", True)])
def test_a_pi_that_ends_with_its_turn_is_unattended(call: pytest.MonkeyPatch, variable: str, value: str, terminal: bool) -> None:
    call.setenv(variable, value)
    said = json.loads(base_harness.address())
    assert (said["unattended"], said["terminal"]) == (True, terminal)


def test_a_run_apart_from_a_pi_session_is_none_of_its_calls(tmp_path: Path) -> None:
    env = base_harness.launch(base_harness.Ask((("model", "opus"), ("inherit", "nothing"), ("apart", "")), "check", tmp_path)).env
    assert {name: env.get(name, "carried on") for name in PI if name not in OTHER_PANE and name != "TMUX"} == {
        "MX_PI_PID": None, "MX_PI_MODE": None, "MX_PI_PANE": None, "PI_SESSION_ID": None}


def test_a_pi_session_keeps_its_pages_with_mxs_own_files_and_is_not_on_the_hub(call: pytest.MonkeyPatch) -> None:
    assert base_harness.home() == base_harness.state()
    assert (base_harness.on_the_hub(), base_harness.named_account()) == (False, "")


def test_a_pi_session_takes_no_message_from_another() -> None:
    with pytest.raises(base_harness.Unreachable, match="mx lists no pi session"):
        pi_send.send(None, "ship it", "hypervisor")
