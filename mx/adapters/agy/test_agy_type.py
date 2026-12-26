"""The user's words typed into an agy session's tmux pane: what reaches the session, and what is said where nothing may
be typed. The pane is a stand-in that draws agy 1.6.2's screen and answers tmux's commands, as research/27
(typing-into-agy-measured) has them. Run: make test, or pytest on this file."""

import json
import os
import re
import subprocess
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest

import agy_send
import base_harness
import operation_type

RULE, SENT_RULE = "─" * 110, "─" * 60
STATUS = "63d68a78-92f9-423b-b801-3ea325a8547c │ [pc] agent in work with Gemini 3.1 Pro (Low) │ master\nctx ────── 100\n"
TASKS = f"  ● [07:27:15] sleep 300 running\n{RULE}\n"
HINTS = ["Auto mode: edits & safe commands auto-approved (shift+tab to cycle)", "Plan mode: research & plan only (shift+tab to cycle)",
         "Accept-edits mode: file edits auto-approved (shift+tab to cycle)"]
THEMES = {"dark": ("38;5;111", "38;5;109"), "light": ("38;5;69", "38;5;241"), "terminal": ("94", "90")}
"""The colours of the `>` and of the hint, recorded from a signed-in agy 1.6.2 with `tmux capture-pane -e`."""
SELECTED = "\x1b[38;5;16m\x1b[48;5;111m"
PERMISSION = "Requesting permission for:\n   touch probe\n\nRun this command?\n> 1. Yes, run command\n  2. No, cancel\n\n  ↑/↓ Navigate\n"


class Pane:
    """A tmux server whose one pane `%7` runs an agy session."""

    def __init__(self) -> None:
        self.box, self.attached, self.dialog, self.tasks = "", 0, False, False
        self.hint, self.theme, self.selected = "", "dark", False
        self.sent: list[str] = []
        self.ran = 0  # commands an Enter approved
        self.loses = 0  # how many Enters the session loses
        self.lags = 0  # screens it takes to draw what was typed or sent
        self.behind, self.drew = 0, ""
        self.opens_at = ""  # the tmux command a dialog opens under
        self.copy_mode, self.refuses, self.buffer = False, "", ""

    def __call__(self, command: str, *args: str, given: str | None = None) -> subprocess.CompletedProcess:
        if command == self.refuses:
            return subprocess.CompletedProcess([], 1, "", f"no {command}")
        return subprocess.CompletedProcess([], 0, getattr(self, command.replace("-", "_"))(args, given) or "", "")

    def drawn(self) -> tuple[list[str], int | None]:
        """The screen's lines, and the one its cursor shows on."""
        said = ["", SENT_RULE, "> run touch probe", "", "● Ran (touch probe)", ""]
        if self.dialog:
            return [*said, "Command", RULE, "", *PERMISSION.split("\n"), RULE, *STATUS.split("\n")], None
        media = [f"  ▸ 📎 {self.attached} media attached (file, 75 B, image/png)  (ctrl+o to expand)"] if self.attached else []
        box = self.styled_box().split("\n")
        below = (TASKS if self.tasks else "") + STATUS
        return [*said, *media, RULE, *box, RULE, *below.split("\n")], len(said) + len(media) + len(box)

    def styled_box(self) -> str:
        sign, grey = THEMES[self.theme]
        shown = self.drew if self.behind else self.box
        self.behind = max(self.behind - 1, 0)
        if not shown and self.hint:
            shown = f"\x1b[{grey}m{self.hint}\x1b[39m"
        elif self.selected:
            shown = f"{SELECTED}{shown}\x1b[39m\x1b[49m"
        elif command := re.match(r"/clear\b", shown):
            shown = f"\x1b[{sign}m{command[0]}\x1b[39m{shown[command.end():]}"
        return f"\x1b[{sign}m>\x1b[39m {shown}"

    def display_message(self, args, given) -> str:
        if ";" not in args:
            return {"#{pane_in_mode}": str(int(self.copy_mode)), "#{pane_pid}": str(os.getpid()), "#{pane_pipe}": "1"}[args[-1]]
        assert [a for a in args[3:] if a != "-e"] == ["#{cursor_flag} #{cursor_y}", ";", "capture-pane", "-p", "-t", "%7"]
        lines, cursor = self.drawn()
        screen = "\n".join(lines)
        return ("0 14" if cursor is None else f"1 {cursor}") + "\n" + (screen if "-e" in args else base_harness.STYLE.sub("", screen))

    def load_buffer(self, args, given) -> None:
        self.buffer = given

    def paste_buffer(self, args, given) -> None:
        assert not self.copy_mode and "-p" in args  # without it a newline sends what is before it
        self.behind, self.drew = self.lags, self.box
        if self.opens_at == "paste-buffer":
            self.dialog = True
        elif self.buffer.startswith("/") and self.buffer.endswith(".png"):
            self.attached += 1
        else:
            self.box += self.buffer.replace("\n", "\n  ")

    def delete_buffer(self, args, given) -> None:
        self.buffer = ""

    def send_keys(self, args, given) -> None:
        if args[-1] == "cancel":
            self.copy_mode = False
        elif self.dialog or self.opens_at == "send-keys":
            self.dialog = True
            self.ran += 1
        elif self.loses:
            self.loses -= 1
        elif self.box.split()[-1:] and self.box.split()[-1].startswith("@") and not self.box.endswith(" "):
            self.box += "completed "
        elif self.box or self.attached:
            self.behind, self.drew = self.lags, self.box
            self.sent.append(self.box if not self.attached else f"{self.attached} attached")
            self.box, self.attached = "", 0


@pytest.fixture
def pane(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> Pane:
    monkeypatch.setattr(operation_type, "TAKEN_WAIT", 0.06)
    monkeypatch.setattr(operation_type, "LATE_WAIT", 0.12)
    monkeypatch.setattr(operation_type, "LOCK", own_home / "lock")
    return Pane()


@pytest.fixture(scope="module")
def process() -> Iterator[subprocess.Popen]:
    """A process in the pane %7."""
    started = subprocess.Popen(["sleep", "infinity"], env=os.environ | {"TMUX_PANE": "%7"})
    yield started
    started.kill()
    started.wait()


@pytest.fixture
def session(pane: Pane, process: subprocess.Popen) -> Callable[[str], None]:
    """Puts the state it is given in the registry of the pane's session, idle until then."""
    [registry] = [r for r in base_harness.registries() if r.is_relative_to(base_harness.state())]
    registry.mkdir(parents=True)

    def does(state: str) -> None:
        (registry / f"{process.pid}.json").write_text(json.dumps(
            {"session": "s", "began": base_harness.began(process.pid), "state": state, "interactive": True, "changed": 1, "updated": 1}))
    does("idle")
    return does


@pytest.fixture
def terminal(pane: Pane, session: Callable[[str], None]) -> base_harness.Terminal:
    return base_harness.terminal(base_harness.state(), pane)


@pytest.mark.starts_process
def test_the_words_go_as_one_message_whatever_agy_draws_around_its_input_box(pane: Pane, terminal: base_harness.Terminal) -> None:
    assert terminal.paste("%7", "go on, but\nleave the tests") == ""
    pane.tasks = pane.copy_mode = True
    assert terminal.paste("%7", "and lint") == ""
    assert pane.sent == ["go on, but\n  leave the tests", "and lint"]


@pytest.mark.starts_process
@pytest.mark.parametrize("theme, hint", [*zip(THEMES, HINTS, strict=True)])
def test_agys_own_hint_is_no_draft(pane: Pane, terminal: base_harness.Terminal, theme: str, hint: str) -> None:
    pane.hint, pane.theme = hint, theme
    assert (terminal.empty("%7"), terminal.held("%7"), terminal.holds_nothing("%7")) == (True, None, True)
    assert terminal.paste("%7", "go on") == ""
    assert pane.sent == ["go on"]


@pytest.mark.starts_process
@pytest.mark.parametrize("draft, held", [
    ({"box": HINTS[0]}, f"> {HINTS[0]}"), ({"box": "/clear"}, "> /clear"), ({"box": "half typed", "selected": True}, "> half typed"),
    ({"attached": 1}, "  ▸ 📎 1 media attached (file, 75 B, image/png)  (ctrl+o to expand)")])
def test_a_draft_that_looks_like_the_hint_is_not_typed_over(pane: Pane, terminal: base_harness.Terminal, draft: dict, held: str) -> None:
    vars(pane).update(draft, hint=HINTS[0])
    assert "holds a draft" in terminal.paste("%7", "go on")
    assert (terminal.empty("%7"), terminal.held("%7"), terminal.holds_nothing("%7")) == (False, held, False)
    assert (pane.sent, pane.box) == ([], draft.get("box", ""))


@pytest.mark.starts_process
@pytest.mark.parametrize("in_the_way, said", [
    ({"box": "half typed"}, "holds a draft"), ({"box": "\n  two"}, "holds a draft"), ({"attached": 1}, "holds a draft"),
    ({"dialog": True}, "a dialog is open")])
def test_nothing_is_typed_over_a_draft_or_into_a_dialog(pane: Pane, terminal: base_harness.Terminal, in_the_way: dict, said: str) -> None:
    vars(pane).update(in_the_way)
    failed = terminal.paste("%7", "go on")
    assert said in failed and not isinstance(failed, base_harness.NotTaken)
    assert (pane.sent, pane.ran, pane.box) == ([], 0, in_the_way.get("box", ""))
    assert not terminal.empty("%7") and not terminal.holds_nothing("%7")


@pytest.mark.starts_process
def test_a_dialog_that_opens_under_the_words_gets_no_enter(pane: Pane, terminal: base_harness.Terminal) -> None:
    pane.opens_at = "paste-buffer"
    assert isinstance(terminal.paste("%7", "go on"), base_harness.NotTaken)
    assert isinstance(terminal.entered("%7", "> go on", 1), base_harness.NotTaken)
    assert pane.ran == 0


@pytest.mark.starts_process
def test_an_enter_a_running_turns_dialog_took_is_no_message_sent(pane: Pane, terminal: base_harness.Terminal, session: Callable[[str], None]) -> None:
    pane.opens_at = "send-keys"
    assert terminal.paste("%7", "/model") == ""
    pane.box, pane.dialog = "", False
    session("busy")
    assert "a dialog opened as Enter was pressed" in terminal.paste("%7", "go on")


@pytest.mark.starts_process
def test_an_enter_agy_loses_goes_once_more_while_the_session_is_idle(pane: Pane, terminal: base_harness.Terminal, session: Callable[[str], None]) -> None:
    pane.loses = 1
    assert terminal.paste("%7", "go on") == ""
    pane.loses = 2
    assert "after Enter was pressed 2 time(s)" in terminal.paste("%7", "again")
    assert (pane.sent, terminal.held("%7")) == (["go on"], "> again")
    assert terminal.entered("%7", terminal.held("%7"), 1) == ""
    assert (pane.sent, terminal.held("%7")) == (["go on", "again"], None)
    session("busy")
    pane.loses = 1
    assert "after Enter was pressed 1 time(s)" in terminal.paste("%7", "more")


@pytest.mark.parametrize("idle", [True, False])
def test_a_session_slow_to_draw_is_waited_for(pane: Pane, monkeypatch: pytest.MonkeyPatch, idle: bool) -> None:
    monkeypatch.setattr(operation_type, "LATE_WAIT", 30)
    monkeypatch.setattr(agy_send.Terminal, "idle_in", lambda self, pane: idle)
    pane.lags = 6
    assert agy_send.Terminal(pane).paste("%7", "go on") == ""
    assert pane.sent == ["go on"]


@pytest.mark.starts_process
def test_a_last_word_agy_would_complete_is_sent_as_it_is(pane: Pane, terminal: base_harness.Terminal) -> None:
    assert terminal.paste("%7", "ask @max") == ""
    assert pane.sent == ["ask @max "]


@pytest.mark.starts_process
def test_an_image_pasted_alone_is_sent_as_the_file_it_became(pane: Pane, terminal: base_harness.Terminal) -> None:
    assert terminal.paste("%7", "/drops/a.png") == ""
    assert pane.sent == ["1 attached"]
    assert terminal.quoted("feh /drops/a.png") == "feh /drops/a.png"


@pytest.mark.starts_process
@pytest.mark.parametrize("refuses, waits", [("paste-buffer", ""), ("send-keys", "go on")])
def test_a_tmux_that_refuses_is_said(pane: Pane, terminal: base_harness.Terminal, refuses: str, waits: str) -> None:
    pane.refuses = refuses
    assert terminal.paste("%7", "go on") == f"tmux {refuses} into %7: no {refuses}"
    assert pane.box == waits
    pane.copy_mode, pane.refuses = True, "send-keys"
    assert terminal.paste("%7", "again") == "tmux send-keys into %7: no send-keys"


@pytest.mark.starts_process
@pytest.mark.parametrize("state, idle", [("idle", True), ("background", True), ("busy", False), ("waiting", False)])
def test_a_pane_is_idle_where_its_session_is(terminal: base_harness.Terminal, session: Callable[[str], None], state: str, idle: bool) -> None:
    session(state)
    assert (terminal.idle_in("%7"), terminal.idle_in("%8")) == (idle, False)


def test_a_message_to_a_closed_session_goes_into_the_pane_it_is_resumed_in(pane: Pane, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agy_send, "placed", lambda session: replace(session, pane="%7"))
    [registry] = [r for r in base_harness.registries() if r.is_relative_to(base_harness.state())]
    registry.mkdir(parents=True)
    (registry / f"{os.getpid()}.json").write_text(json.dumps(
        {"session": "s", "began": base_harness.began(os.getpid()), "state": "idle", "interactive": True, "changed": 1, "updated": 1}))
    closed = {"pid": 2**22 + 1, "started": "1", "session": "s", "alone": True}  # past the highest pid Linux gives
    assert agy_send.deliver("Job build ended.", closed, 0, pane) == (base_harness.SENT, "%7")
    assert pane.sent == ["Job build ended."]
