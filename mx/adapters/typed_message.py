"""A message typed into a session's tmux pane once nothing of the user's is in its way, for an adapter whose base harness
has no other way in."""

import contextlib
import os
import select
import signal
import subprocess
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from base_harness import DEADLINE, NO_WAY, SENT, NotTaken, Terminal, Tmux, live_sessions, registries


@dataclass(frozen=True)
class Place:
    """Where a session is now."""

    pane: str  # the tmux pane it takes typed words in; empty where there is none
    why: str = ""  # why there is none
    closed: bool = False  # whether its process has ended, so that it may come back in another pane
    takes: bool = True  # whether its registry entry leaves it open to typed words: it is not starting, nor waiting on the user


COALESCE = 0.25  # seconds a wake-up waits for the rest of a burst of output (a spinner draws ~10 frames a second)
BACKSTOP = 5.0  # seconds between looks where no pane's output is heard: another pipe reads it, or the session is closed
CLOSING = 600.0  # seconds a session that closes has, on a busy machine, to end its process, once its pane or its conversation is gone
STOPS = {signal.SIGTERM, signal.SIGHUP}


def typed(text: str, find: Callable[[], Place], terminal: Terminal, deadline: float, by: float) -> tuple[int, str]:
    """Type the message into the pane `find` says the session is in, and say how that went, as `deliver` does. Nothing is
    typed while the input box holds anything, a draft or a dialog. For that to clear, and for a closed session to be
    resumed, it waits until the monotonic clock reads `by`, which is `deadline` seconds in all."""
    with Wake(terminal.tmux, by) as wake:
        while True:
            try:
                at = find()
                if not at.pane and not at.closed:
                    return NO_WAY, at.why
                with terminal.typing:  # a pane has one pipe, and a second message piping it at the same time would close it
                    wake.listen(at.pane)
                # A stop that lands between the paste and its Enter would leave the text in the box for the user's next Enter
                # to send as their own: it waits until the paste is done.
                signal.pthread_sigmask(signal.SIG_BLOCK, STOPS)
                try:
                    with terminal.typing:
                        if at.pane and at.takes and terminal.holds_nothing(at.pane):
                            failed = pasted(terminal, at.pane, text)
                            while signal.sigtimedwait(STOPS, 0):  # heard now, it would call a message unsent that has gone
                                pass
                            return (failed.code if isinstance(failed, NotTaken) else NO_WAY if failed else SENT), failed or at.pane
                finally:
                    signal.pthread_sigmask(signal.SIG_UNBLOCK, STOPS)
            except subprocess.TimeoutExpired:  # tmux was too slow to answer, on a loaded machine: it is asked again
                if time.monotonic() >= by:
                    return DEADLINE, f"tmux gave no answer as the {deadline:.0f}s ran out"
                continue
            if not wake.wait():
                return (DEADLINE, f"the input box in tmux pane {at.pane} held something for {deadline:.0f}s") if at.pane else (
                    NO_WAY, f"{at.why}; waited {deadline:.0f}s for it to come back")


def pasted(terminal: Terminal, pane: str, text: str) -> str:
    """Type the message and send it, as `Terminal.paste`. A tmux that gives no answer once it was told to paste may have
    typed it, so it is not typed again."""
    try:
        return terminal.paste(pane, text)
    except subprocess.TimeoutExpired:
        if not terminal.inserted:
            raise
        return NotTaken(f"tmux gave no answer as the message was typed into pane {pane}; it may wait in the session's input box")


def ends(pid: int, by: float) -> bool:
    """Whether the process has ended, or does within CLOSING seconds and before the monotonic clock reads `by`. One that
    runs on is no session that closes: it is out of reach where it is."""
    try:
        process = os.pidfd_open(pid)
    except ProcessLookupError:
        return True
    try:
        return bool(select.select([process], [], [], max(min(CLOSING, by - time.monotonic()), 0))[0])
    finally:
        os.close(process)


def turn_ends(address: dict, hold: float) -> None:
    """Wait until the session at the address is in no turn, as its registry has it, for `hold` seconds at most."""
    wait_while(lambda: in_turn(address), registries(), hold)


def in_turn(address: dict) -> bool:
    return any(live.state in ("busy", "waiting") and (live.pid == address["pid"] or live.id == address["session"]) for live in live_sessions())


IN_MODIFY, IN_CLOSE_WRITE, IN_MOVED_TO, IN_CREATE, IN_DELETE = 0x2, 0x8, 0x80, 0x100, 0x200


def watching(directories: Iterable[Path], changes: int | None = None) -> int:
    """A descriptor, `changes` where one is given, that is readable once something changes in one of the directories
    (inotify(7)). One that does not exist is passed over."""
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    if changes is None:
        changes = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    for directory in directories:
        libc.inotify_add_watch(changes, os.fsencode(directory), IN_MODIFY | IN_CLOSE_WRITE | IN_MOVED_TO | IN_CREATE | IN_DELETE)
    return changes


def wait_while(holds: Callable[[], bool], directories: Iterable[Path], seconds: float) -> None:
    """Wait until what `holds` reads in the directories does not hold, for `seconds` at most."""
    until, changes = time.monotonic() + seconds, watching(directories)
    try:
        while holds() and (left := until - time.monotonic()) > 0:
            if select.select([changes], [], [], left)[0]:
                time.sleep(COALESCE)
                os.read(changes, 65536)
    finally:
        os.close(changes)


class Wake:
    """What ends a wait for a clear input box, or for a closed session: output in the session's pane, which tmux copies
    to a FIFO here (`pipe-pane`), the end of that pane, and a change in a registry, which the kernel tells of (inotify(7))."""

    def __init__(self, tmux: Tmux, by: float) -> None:
        self.tmux, self.ends = tmux, by

    def __enter__(self):
        import tempfile
        self.dir = Path(tempfile.mkdtemp(prefix="mx-send-"))
        self.fifo = self.dir / "output"
        os.mkfifo(self.fifo)
        self.output = os.open(self.fifo, os.O_RDONLY | os.O_NONBLOCK)
        self.changes = watching(registries())
        self.piped = ""
        return self

    def listen(self, pane: str) -> None:
        """Have tmux copy the pane's output here, unless it already does, or the pane has a pipe of another's. Of no pane,
        nothing."""
        if pane == self.piped:
            return
        self.unpipe()
        if pane and self.tmux("display-message", "-p", "-t", pane, "#{pane_pipe}").stdout.strip() == "0":
            command = f"exec cat > {self.fifo}"
            if self.tmux("pipe-pane", "-o", "-O", "-t", pane, command).returncode == 0:
                self.piped = pane

    def wait(self) -> bool:
        """Whether there is reason to look again before the deadline."""
        if (seconds := self.ends - time.monotonic()) <= 0:
            return False
        heard = [self.changes, self.output] if self.piped else [self.changes]
        ready, _, _ = select.select(heard, [], [], seconds if self.piped else min(seconds, BACKSTOP))
        if not ready:
            return not self.piped and seconds > BACKSTOP
        time.sleep(COALESCE)
        for fd in ready:
            try:
                while os.read(fd, 65536):
                    pass
                self.reopen()
            except BlockingIOError:
                pass
        return True

    def reopen(self) -> None:
        """tmux's copy of the output has ended, as it does with the pane. A FIFO whose writer went reads as ended until it
        is opened anew."""
        os.close(self.output)
        self.output = os.open(self.fifo, os.O_RDONLY | os.O_NONBLOCK)
        self.piped = ""

    def unpipe(self) -> None:
        if self.piped:
            self.tmux("pipe-pane", "-t", self.piped)
            self.piped = ""

    def __exit__(self, *_) -> None:
        with contextlib.suppress(subprocess.TimeoutExpired):  # how the message went is known, and is what the caller hears
            self.unpipe()
        # The shell tmux started for the pipe may open the FIFO only now: with no reader it would wait for one for good, and
        # with the FIFO gone from its directory make a file there. So the path goes first, whole, and the reader last.
        gone = self.dir.rename(f"{self.dir}-ended")
        (gone / self.fifo.name).unlink()
        gone.rmdir()
        for fd in (self.output, self.changes):
            os.close(fd)
