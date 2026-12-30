"""Type the user's words into a session's terminal."""

import fcntl
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Protocol

from base_harness import holding
from operation_hook import parents
from operation_send import NotTaken
from operation_sessions import live_sessions

ADAPTER_DEFINES = ("terminal",)

Tmux = Callable[..., subprocess.CompletedProcess]
LOCK = Path("/tmp") / f"mx-type-{os.getuid()}.lock"  # one path, whatever the caller's environment and its version of mx
STYLE = re.compile(r"\x1b\[[0-9;]*m")  # in a screen tmux captured with `-e`
TAKEN_WAIT = 2.0  # seconds after which an idle session that shows no sign of an Enter is taken to have lost it
LATE_WAIT = 30.0  # seconds a session, on a machine without a free moment, has to show what was typed into it or that it took it


def own_tmux(command: str, *args: str, given: str | None = None) -> subprocess.CompletedProcess:
    """A command to the tmux server of this process's environment."""
    return subprocess.run([shutil.which("tmux") or "tmux", command, *args], input=given, capture_output=True,
                          text=True, check=False, timeout=10)


class Typing:
    """One paste into a pane at a time, whoever types it, in this process or another: a lock a thread takes again
    as often as it likes, over a lock on a file every process typing takes, while holding off termination signals
    so a paste is never cut off before its Enter."""

    _HELD = frozenset({signal.SIGTERM, signal.SIGHUP, signal.SIGALRM})

    def __init__(self) -> None:
        self.held = threading.RLock()
        self.depth = 0
        self.file = None
        self.mask: set[int] = set()

    def __enter__(self):
        self.held.acquire()
        if self.depth == 0:
            self.file = open(LOCK, "a")
            fcntl.flock(self.file, fcntl.LOCK_EX)
            self.mask = signal.pthread_sigmask(signal.SIG_BLOCK, self._HELD)
        self.depth += 1
        return self

    def __exit__(self, *_) -> None:
        self.depth -= 1
        if self.depth == 0:
            self.file.close()
            signal.pthread_sigmask(signal.SIG_SETMASK, self.mask)
        self.held.release()


class Typist:
    """What typing into any base harness's pane takes: a `Terminal` builds on it."""

    typing = Typing()

    def __init__(self, tmux: Tmux = own_tmux) -> None:
        self.tmux = tmux
        self.inserted = False  # whether tmux was told to paste a text, which may then be in the input box

    def wake(self, pane: str, text: str) -> tuple[bool, str]:
        """Give the session in the pane the text as its next prompt, unless something waits in its input box: whether it
        went, and the pane or why not.
        A tmux that gives no answer raises before the paste; after it the text may be in the box, which is a NotTaken."""
        with self.typing:
            if not self.holds_nothing(pane):
                return False, f"the input box in tmux pane {pane} holds something"
            try:
                failed = self.paste(pane, text)
            except subprocess.TimeoutExpired:
                if not self.inserted:
                    raise
                failed = NotTaken(f"tmux gave no answer as the message was typed into pane {pane}; it may wait in the session's input box")
        return (False, failed) if failed else (True, pane)

    def screen(self, pane: str) -> str:
        return self.tmux("capture-pane", "-p", "-t", pane).stdout

    def leave_copy_mode(self, pane: str) -> str:
        """A paste would reach the program in a pane in copy mode, but copy mode would take the Enter."""
        if self.tmux("display-message", "-p", "-t", pane, "#{pane_in_mode}").stdout.strip() == "1":
            if (run := self.tmux("send-keys", "-t", pane, "-X", "cancel")).returncode != 0:
                return f"tmux send-keys into {pane}: {run.stderr.strip()}"
        return ""

    def insert(self, pane: str, text: str) -> str:
        """Paste the text, without sending it. As a paste, a newline stays a newline rather than sending the message
        early; tmux types it as plain keys where the program asked for no bracketed paste."""
        import secrets  # here, since the live hook never needs it
        buffer = f"mx-typing-{secrets.token_hex(4)}"
        for args, given in [(("load-buffer", "-b", buffer, "-"), text), (("paste-buffer", "-p", "-d", "-b", buffer, "-t", pane), None)]:
            self.inserted |= args[0] == "paste-buffer"
            if (run := self.tmux(*args, given=given)).returncode != 0:
                self.tmux("delete-buffer", "-b", buffer)
                return f"tmux {args[0]} into {pane}: {run.stderr.strip()}"
        return ""

    def press_enter(self, pane: str) -> str:
        run = self.tmux("send-keys", "-t", pane, "Enter")
        return "" if run.returncode == 0 else NotTaken(f"tmux send-keys into {pane}: {run.stderr.strip()}")

    def until(self, done: Callable[[], bool], late: bool = False) -> bool:
        """Whether `done` came to hold within TAKEN_WAIT seconds, or LATE_WAIT where a `late` answer counts too.
        Asked every 50 ms: a pipe that would tell of each change of the pane may be another's."""
        deadline = time.monotonic() + (LATE_WAIT if late else TAKEN_WAIT)
        while not done():
            if time.monotonic() > deadline:
                return False
            time.sleep(0.05)
        return True


class Terminal(Protocol):
    """What types into the tmux panes of a base harness's sessions. Each `str` it answers is why it failed, empty where
    it did not."""

    tmux: Tmux
    typing: AbstractContextManager  # held while one thing is typed; taken around a look at the screen and what is typed on its word

    def paste(self, pane: str, text: str) -> str:
        """Type the words and send them; a NotTaken where they were typed alone."""

    def held(self, pane: str) -> str | None:
        """The first line of what waits in the input box, None where it is empty or shows none."""

    def empty(self, pane: str) -> bool:
        """Whether the screen shows an input box with nothing in it.
        An adapter may count a placeholder as something; `holds_nothing` never does."""

    def holds_nothing(self, pane: str) -> bool:
        """Whether the input box holds nothing of the user's: empty, or showing a placeholder alone."""

    def idle_in(self, pane: str) -> bool:
        """Whether no turn runs in the pane's session, so nothing but its input box takes an Enter."""

    def entered(self, pane: str, typed: str | None, presses: int) -> str:
        """Send what waits in the input box, in that many tries at most. `typed` is its first line, for an adapter that
        tells by it whether the message went; None where that is not known."""

    def quoted(self, command: str) -> str:
        """The shell command, worded so that pasting it attaches none of the files it names."""


def terminal(home: Path, tmux: Tmux | None = None) -> Terminal | None:
    """What types into the sessions of `home`, through `tmux` where that is given (called as `subprocess.run` answers,
    with a tmux command's words, and `given` for its stdin); None where its base harness has none."""
    adapter = holding("sessions", home)
    return adapter.terminal(tmux) if "type" in adapter.IMPLEMENTS else None


def holds(pane: str, pid: int, tmux: Tmux, live_pids: set[int] | None = None) -> bool:
    """Whether what is typed into the pane reaches the session of the process: the pane's own process is the process or
    one above it, and no other session's process lies between them. A pane id is reused once tmux restarts, so the id
    a registry names is not enough. A session started from another's tool call inherits its $TMUX_PANE and registers
    its pane, yet what is typed there reaches the outer session. Pass `live_pids` where the caller already read the
    running sessions, to avoid scanning the registry a second time."""
    shown = tmux("display-message", "-p", "-t", pane, "#{pane_pid}")
    if shown.returncode != 0 or not shown.stdout.strip().isdigit():
        return False
    line, own = [pid, *parents(pid)], int(shown.stdout)
    if own not in line:
        return False
    between = set(line[1:line.index(own) + 1])
    return not (between and (({s.pid for s in live_sessions()} if live_pids is None else live_pids) & between))
