"""Type the user's words into a session's terminal."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Protocol

from base_harness import holding
from operation_hook import above
from operation_send import NOT_TAKEN
from operation_sessions import live_sessions

ADAPTER_DEFINES = ("terminal",)


class NotTaken(str):
    """Why words typed into a session's terminal wait in its input box: they were typed, but not sent."""

    code = NOT_TAKEN


class Terminal(Protocol):
    """What types into the tmux panes of a base harness's sessions. Each `str` it answers is why it failed, empty where
    it did not."""

    typing: AbstractContextManager  # held while one thing is typed; taken around a look at the screen and what is typed on its word

    def paste(self, pane: str, text: str) -> str:
        """Type the words and send them; a NotTaken where they were typed alone."""

    def held(self, pane: str) -> str | None:
        """The first line of what waits in the input box, None where it is empty or shows none."""

    def empty(self, pane: str) -> bool:
        """Whether the screen shows an input box with nothing in it, not even a placeholder."""

    def holds_nothing(self, pane: str) -> bool:
        """Whether the input box holds nothing of the user's: empty, or showing a placeholder alone."""

    def idle_in(self, pane: str) -> bool:
        """Whether no turn runs in the pane's session, so nothing but its input box takes an Enter."""

    def entered(self, pane: str, typed: str | None, presses: int) -> str:
        """Send what waits in the input box, whose first line is `typed`, in that many tries at most; with None for
        that line, in one try, unchecked."""

    def quoted(self, command: str) -> str:
        """The shell command, worded so that pasting it attaches none of the files it names."""


def terminal(home: Path, tmux: Callable | None = None) -> Terminal | None:
    """What types into the sessions of `home`, through `tmux` where that is given (called as `subprocess.run` answers,
    with a tmux command's words, and `given` for its stdin); None where its base harness has none."""
    adapter = holding("sessions", home)
    return adapter.terminal(tmux) if "type" in adapter.IMPLEMENTS else None


def holds(pane: str, pid: int, tmux: Callable) -> bool:
    """Whether what is typed into the pane reaches the session of the process: the pane's own process is the process or
    one above it, and no other session's process lies between them. A pane id is reused once tmux restarts, so the id
    a registry names is not enough. A session started from another's tool call inherits its $TMUX_PANE and registers
    its pane, yet what is typed there reaches the outer session."""
    shown = tmux("display-message", "-p", "-t", pane, "#{pane_pid}")
    if shown.returncode != 0 or not shown.stdout.strip().isdigit():
        return False
    line, own = [pid, *(over for over, _ in above(pid))], int(shown.stdout)
    return own in line and not {s.pid for s in live_sessions()} & set(line[1:line.index(own) + 1])
