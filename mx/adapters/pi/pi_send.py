"""A message for a live pi session, typed into its tmux pane: pi has no way in from another process."""

import os
import re
import time
from pathlib import Path

from base_harness import STYLE, LiveSession, NotTaken, Tmux, Typist, Unreachable, began, holds, loaded_json, own_tmux
from pi import home
from pi_hook import print_mode, session_id
from typed_message import Place, ends, typed

HOLDS = ("pi-running",)


def send(session: LiveSession, text: str, sender: str) -> None:
    raise Unreachable("mx lists no pi session")


def address() -> dict:
    pid = int(os.environ["MX_PI_PID"])
    return {"pid": pid, "started": began(pid), "session": session_id(), "terminal": not print_mode()}


def deliver(text: str, address: dict, deadline: float, tmux: Tmux = own_tmux, *, returns: bool = True) -> tuple[int, str]:
    by = time.monotonic() + deadline
    return typed(text, lambda: place(address, tmux, returns, by), Editor(tmux), deadline, [entries()])


def place(address: dict, tmux: Tmux, returns: bool, by: float) -> Place:
    """Where the session is now: with its process while that runs, whichever session a `/new` has put in it, else with the
    process that resumed it."""
    pid = address["pid"]
    if not address["terminal"]:
        return Place("", f"pi process {pid} runs without a terminal to type into")
    runs = began(pid) == address["started"]
    if pane := next(filter(None, (pane_of(p, tmux) for p in ([pid] if runs else holding(address["session"])))), ""):
        return Place(pane)
    why = f"no tmux pane holds pi process {pid}" if runs else f"pi process {pid} has ended, and no tmux pane holds session {address['session']}"
    return Place("", why, closed=returns and (not runs or ends(pid, by)))


def entries() -> Path:
    return home() / "pi-running"


def holding(session: str) -> list[int]:
    """The running processes that hold the session, each by the entry `job.ts` keeps of it."""
    kept = ((int(path.stem), loaded_json(path)) for path in entries().glob("*.json"))
    return [pid for pid, entry in kept if entry.get("session") == session and entry["began"] == began(pid)]


def pane_of(pid: int, tmux: Tmux) -> str:
    listed = tmux("list-panes", "-a", "-F", "#{pane_id}").stdout.split()
    return next((pane for pane in listed if holds(pane, pid, tmux)), "")


EMPTY = [""]
BORDER = re.compile(r"((?:\x1b\[[\d;]*m)+)─")
UNCOLOURED = {"", "0", "7", "39", "49"}  # SGR codes that reset the style, or show the cursor


class Editor(Typist):
    """pi's editor in a tmux pane, as pi 1.11.0 draws it: between the last two rules on the screen, the upper of which
    also carries the working indicator. A dialog takes its place there. pi draws its rules in a colour or dim, and a
    draft in the terminal's own style, which tells them from a rule the draft holds."""

    def holds_nothing(self, pane: str) -> bool:
        return self.box(pane) == EMPTY

    def paste(self, pane: str, text: str) -> str:
        """Enter goes a second time where the text still waits in the editor, so no dialog is there to take it."""
        if failed := self.leave_copy_mode(pane) or self.insert(pane, text):
            return failed
        if not self.until(lambda: self.box(pane) not in (None, EMPTY)):
            return NotTaken(f"typed into tmux pane {pane}, but its editor does not show it")
        waits = self.box(pane)
        for _ in range(2):
            if failed := self.press_enter(pane):
                return failed
            if self.until(lambda: self.box(pane) != waits):
                return ""
        return NotTaken(f"typed into tmux pane {pane}, but pi did not take it after Enter was pressed 2 times; it waits in the session's editor")

    def box(self, pane: str) -> list[str] | None:
        """The lines in the editor's place; None where the screen shows none."""
        lines = self.tmux("capture-pane", "-p", "-e", "-t", pane).stdout.split("\n")
        rules = [i for i, line in enumerate(lines) if (at := BORDER.match(line)) and set(re.split(r"\D+", at[1])) - UNCOLOURED]
        return [STYLE.sub("", line).rstrip() for line in lines[rules[-2] + 1:rules[-1]]] if len(rules) > 1 else None
