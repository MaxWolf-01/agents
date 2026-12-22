"""Typing into an agy session's tmux pane, as its user would: a paste, then Enter, checked taken.

An open dialog of agy's takes the keys meant for the input box, and an Enter there picks its first choice, which runs
the command agy asked about. agy 1.6.2 shows the terminal's cursor inside its input box, and hides it while a dialog
or a list is open.
"""

import re

from agy import home
from agy_sessions import registered
from base_harness import NotTaken, Tmux, Typist, own_tmux, placed, runs

HOLDS = ("media attached",)

EMPTY = [">"]
ATTACHED = re.compile(r"^\s*▸ 📎 \d+ media attached")
"""The line over the input box that says which files go with the next message. An image's path pasted alone becomes one."""


def terminal(tmux: Tmux | None = None) -> "Terminal":
    return Terminal(tmux or own_tmux)


class Terminal(Typist):
    def paste(self, pane: str, text: str) -> str:
        """Nothing is typed where the input box holds anything or a dialog is open."""
        with self.typing:
            if failed := self.leave_copy_mode(pane):
                return failed
            if (box := self.box(pane)) is None:
                return f"tmux pane {pane} shows no input box, as while a dialog is open; answer it there first"
            if box != EMPTY:
                return f"the input box in tmux pane {pane} holds a draft; send or clear it there first"
            # a file name being completed would take the Enter; the space ends it
            if failed := self.insert(pane, f"{text} " if text.split()[-1].startswith("@") else text):
                return failed
            if not self.until(lambda: self.box(pane) not in (None, EMPTY)):
                return NotTaken(f"typed into tmux pane {pane}, but its input box does not show it")
            return self.entered(pane, self.held(pane), 2)

    def entered(self, pane: str, typed: str | None, presses: int) -> str:
        """`typed` is not asked for: agy took the message once the box is empty or gone."""
        for _ in range(presses):
            if self.box(pane) is None:
                return NotTaken(f"typed into tmux pane {pane}, but a dialog opened before Enter was pressed")
            if failed := self.press_enter(pane):
                return failed
            if self.until(lambda: self.box(pane) in (None, EMPTY)):
                return ""
        return NotTaken(f"typed into tmux pane {pane}, but agy did not take it after Enter was pressed {presses} time(s); "
                        "it waits in the session's input box")

    def held(self, pane: str) -> str | None:
        box = self.box(pane)
        return box[0] if box and box != EMPTY else None

    def empty(self, pane: str) -> bool:
        return self.box(pane) == EMPTY

    def holds_nothing(self, pane: str) -> bool:
        """agy draws no placeholder."""
        return self.empty(pane)

    def idle_in(self, pane: str) -> bool:
        return any(s.state in ("idle", "background") and runs(s) and placed(s).pane == pane for s in registered(home()))

    def quoted(self, command: str) -> str:
        """As it is: agy attaches a file only where its path is all that is pasted."""
        return command

    def box(self, pane: str) -> list[str] | None:
        """The input box's lines, between the rules around the cursor, after the files attached to it; None where it
        takes no input."""
        visible, _, row = self.tmux("display-message", "-p", "-t", pane, "#{cursor_flag} #{cursor_y}").stdout.strip().partition(" ")
        lines, at = [line.rstrip() for line in self.screen(pane).split("\n")], int(row or 0)
        rules = [i for i, line in enumerate(lines) if line.startswith("─")]
        above, below = [i for i in rules if i < at], [i for i in rules if i > at]
        if visible != "1" or not above or not below:
            return None
        attached = [line for line in lines[max(above[-1] - 1, 0):above[-1]] if ATTACHED.match(line)]
        return attached + lines[above[-1] + 1:below[0]]
