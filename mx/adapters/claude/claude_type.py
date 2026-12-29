"""Typing into a Claude Code session's tmux pane, as its user would: a paste, then Enter, checked taken.

A session is found by its process while that runs, else by its id in Claude Code's registry: a `/clear` keeps the
process and changes the id, a close and a resume keep the id and change the process and its pane.
"""

import re
import time
from collections.abc import Callable

from base_harness import STYLE, NotTaken, Tmux, Typist, began, holds, own_tmux, pane_started_in
from claude import homes
from claude_sessions import pane_of, registry_entries


def terminal(tmux: Tmux | None = None) -> "Terminal":
    return Terminal(tmux or own_tmux)


DIM = re.compile(r"\x1b\[2m.*?(?:\x1b\[(?:0|22)?m|$)")
IMAGE_PATH = re.compile(r"((?<!\S)/\S+\.(?:png|jpe?g|gif|webp)(?!\S))", re.IGNORECASE)
"""A path Claude Code reads a paste of as an image to attach: an absolute one, set apart by whitespace, whose name ends
as an image's does."""
SETTLED = 0.2  # seconds a pane's screen stays the same once a paste has changed it
SETTLE_LIMIT = 3.0
PASTING = "Pasting\u2026"  # Claude Code's footer while it reads a pasted image


class Terminal(Typist):
    # ---- which pane holds a session

    def find(self, pid: int, started: str | None, session: str, pane: str) -> tuple[str, dict, str]:
        """The pane the session takes typed words in, with its process's registry entry, empty for a process the
        registry does not list: the one holding its process while that runs, `pane` where it does, else the one its
        entry names for `session`; or why there is none."""
        running = processes()
        if runs(pid, started):
            if not (pane and holds(pane, pid, self.tmux)):
                listed = self.tmux("list-panes", "-a", "-F", "#{pane_id}").stdout.split()
                pane = next((p for p in listed if holds(p, pid, self.tmux)), "")
            why = "" if pane else f"no tmux pane holds the session's process {pid}"
            return pane, next((p for p in running if int(p["pid"]) == pid), {}), why
        for p in (p for p in running if str(p["sessionId"]) == session):
            if (named := pane_named(p)) and holds(named, int(p["pid"]), self.tmux):
                return named, p, ""
        ended = f"process {pid} has ended, and " if pid else ""
        return "", {}, f"{ended}no tmux pane holds session {session or '(none recorded)'}"

    # ---- typing

    def paste(self, pane: str, text: str) -> str:
        """Type the text into the pane and press Enter; why tmux refused, else nothing.

        A text naming images goes in a piece at a time, each image's path a paste of its own, and each piece waits for
        the pane to settle. Claude Code attaches an image whose path is pasted, but it finds a path's start only after
        a space or a line feed, and tmux pastes a line break as a carriage return: the line before a path goes in with
        it as one path that cannot be read, and is lost. It also drops an Enter that arrives while it still reads an
        image, which it shows as PASTING in its footer: a large screenshot holds that still on screen for longer than
        SETTLED.

        The Enter is checked: Claude Code took the message once the first line of its input box is no longer the one
        the paste left there (the box empties, holds a placeholder for a queued message, or gives way to a dialog). An
        Enter it lost, during a state of its own no wait above foresaw, leaves that line, and sometimes a newline under
        it. Enter goes once more where the line is still there and the session still idle, right before, so it cannot
        land on a permission prompt, which only a running turn opens; a second that is lost too is said, not reported
        as sent. A pane showing no input box (an unknown layout, a program other than Claude Code) is typed into
        unchecked, as is one too low for the box with the text in it; one whose box stays as it was gets no Enter."""
        with self.typing:
            return self.pasted(pane, text)

    def pasted(self, pane: str, text: str) -> str:
        # the space between two images is Claude Code's to put in; pasted alone, it would change nothing to settle on
        images = bool(IMAGE_PATH.search(text))
        pieces = [p for p in IMAGE_PATH.split(text) if p.strip()] if images else [text]
        if failed := self.leave_copy_mode(pane):
            return failed
        before = prompt_box(self.screen(pane))
        for piece in pieces:
            shown = self.screen(pane) if images else ""
            if failed := self.insert(pane, piece):
                return failed
            if images:
                self.settle(pane, shown)
        shown = lambda box: box not in (None, before, ["❯"])  # a box drawn only once its prompt starts too
        if not (shows := self.box_until(pane, shown)) and before is not None:
            if not self.box_until(pane, lambda box: box not in (before, ["❯"]), late=True):
                return NotTaken(f"typed into tmux pane {pane}, but its input box does not show it")
            shows = shown(prompt_box(self.screen(pane)))
        return self.entered(pane, self.held(pane) if shows else None, 2)

    def entered(self, pane: str, typed: str | None, presses: int) -> str:
        """Press Enter in the pane until Claude Code takes the message whose box's first line is `typed`, `presses`
        times at most, a second only while the session is still idle; why it did not, else nothing. With no `typed` to
        look for, Enter goes once, unchecked."""
        taken = lambda box: box is None or box[0] != typed
        for pressed in range(1, presses + 1):
            if failed := self.press_enter(pane):
                return failed
            if typed is None or self.box_until(pane, taken):
                return ""
            if not self.idle_in(pane):
                break
        if self.box_until(pane, taken, late=True):
            return ""
        return NotTaken(f"typed into tmux pane {pane}, but Claude Code did not take it after Enter was pressed {pressed} "
                        "time(s); it waits in the session's input box")

    def quoted(self, command: str) -> str:
        return IMAGE_PATH.sub(r"'\1'", command)

    # ---- reading the input box

    def held(self, pane: str) -> str | None:
        box = prompt_box(self.screen(pane))
        return box[0] if box and box != ["❯"] else None

    def empty(self, pane: str) -> bool:
        return prompt_box(self.screen(pane)) == ["❯"]

    def holds_nothing(self, pane: str) -> bool:
        """The pane's input box is empty, or shows only a placeholder: Claude Code draws one in an empty box, a
        suggestion in dim text (SGR 2), where what the user types is drawn plain."""
        if (box := prompt_box(self.screen(pane))) is None or len(box) != 1:
            return False
        styled = [line for line in self.tmux("capture-pane", "-p", "-e", "-t", pane).stdout.split("\n") if "❯" in line]
        return bool(styled) and not STYLE.sub("", DIM.sub("", styled[-1].split("❯", 1)[1])).strip()

    def idle_in(self, pane: str) -> bool:
        """A session the registry places in the pane is idle: no turn of its runs, so no permission prompt is open."""
        return any(p.get("status") in ("idle", "shell") and pane_named(p) == pane for p in processes())

    def box_until(self, pane: str, done: Callable[[list[str] | None], bool], late: bool = False) -> bool:
        """Whether `done` came to hold in time for the pane's input box, None where it shows none."""
        return self.until(lambda: done(prompt_box(self.screen(pane))), late)

    def settle(self, pane: str, shown: str) -> None:
        """Wait until the pane shows something other than `shown`, without PASTING, and has stayed the same for SETTLED
        seconds, or for SETTLE_LIMIT seconds where it never does."""
        start = time.monotonic()
        last, since = shown, start
        while (now := time.monotonic()) - start < SETTLE_LIMIT:
            time.sleep(0.05)
            if (current := self.screen(pane)) != last:
                last, since = current, time.monotonic()
            elif last != shown and PASTING not in last and now - since >= SETTLED:
                return


def prompt_box(shown: str) -> list[str] | None:
    """Claude Code's input box on a pane's screen, the last one drawn: its lines from the one opening on `❯` down to
    the rule under them, a rule above them too; None where the screen shows no such box."""
    lines = [line.rstrip() for line in shown.rstrip("\n").split("\n")]
    for i in range(len(lines) - 2, 0, -1):
        if lines[i].startswith("❯") and lines[i - 1].startswith("─"):
            end = next((j for j in range(i + 1, len(lines)) if lines[j].startswith("─")), None)
            return lines[i:end] if end else None
    return None


# --------------------------------------------------------------------------
# sessions and processes
# --------------------------------------------------------------------------

def processes() -> list[dict]:
    """Every running process's entry in Claude Code's registry."""
    return [entry for home in dict.fromkeys(homes()) for entry in registry_entries(home)
            if runs(int(entry["pid"]), str(entry.get("procStart") or "") or None)]


def pane_named(entry: dict) -> str:
    """The pane the entry names, else the one its process's environment does."""
    return pane_of(entry) or pane_started_in(int(entry["pid"]))


def runs(pid: int, started: str | None) -> bool:
    now = began(pid)
    return now is not None and started in (None, now)
