"""A message to a Claude Code session: to its inbox, or to the address one of its commands was given."""

import json
import os
import select
import signal
import socket
import subprocess
import time
from contextlib import suppress
from pathlib import Path

from base_harness import DEADLINE, NO_WAY, SENT, LiveSession, NotTaken, Tmux, Unreachable, began, own_tmux
from claude import homes
from claude_hook import session_id
from claude_sessions import registry
from claude_type import Terminal

HOLDS = ("messagingSocketPath",)

INBOX_SECONDS = 5  # how long a session has to take a message


def send(session: LiveSession, text: str, sender: str) -> None:
    """Write the message to the session's inbox socket."""
    try:
        inbox = json.loads((registry(session.home) / f"{session.pid}.json").read_text()).get("messagingSocketPath")
    except (OSError, ValueError):
        inbox = None
    if not inbox:
        raise Unreachable("it has no inbox socket")
    try:
        with socket.socket(socket.AF_UNIX) as connection:
            connection.settimeout(INBOX_SECONDS)
            connection.connect(inbox)
            connection.sendall(framed(text, sender).encode())
            connection.shutdown(socket.SHUT_WR)
            while connection.recv(4096):  # it closes the connection once it has read the message
                pass
    except OSError as error:
        raise Unreachable(f"{inbox}: {error}") from error


def framed(text: str, sender: str) -> str:
    """The line an inbox takes: a user message wrapped as Claude Code wraps a cross-session message, with no address to
    reply to.

    `from-mode` is the sender's permission class, `prompting` or `bypass`.
    A session delivers a message whose class matches its own, or that names none while it prompts, and holds any other
    for the user's approval.
    So one that bypasses permissions takes this message only where its `crossSessionInbound` setting is `accept`
    (https://code.claude.com/docs/en/cross-session-messaging).
    """
    content = f'<cross-session-message from-name="{sender}" from-mode="prompting">\n{text}\n</cross-session-message>'
    return json.dumps({"type": "user", "message": {"role": "user", "content": content}, "priority": "next"}) + "\n"


def address() -> dict:
    pid = int(os.environ.get("CLAUDE_PID") or 0)
    return {"pid": pid, "started": began(pid), "session": session_id(), "pane": os.environ.get("TMUX_PANE", "")}


COALESCE = 0.25  # seconds a wake-up waits for the rest of a burst of output (a spinner draws ~10 frames a second)
BACKSTOP = 5.0  # seconds between looks where the pane's output cannot be heard: another pipe already reads it


def deliver(text: str, address: dict, deadline: float, tmux: Tmux = own_tmux) -> tuple[int, str]:
    """Type the message into the session's pane, as its user would. Nothing is typed while the input box holds anything,
    a draft or a dialog, nor while the registry says the session waits on something in its terminal. Until then it
    waits, woken by the pane's output or a change in the registry's directories."""
    ends = time.monotonic() + deadline
    terminal = Terminal(tmux)
    with Wake(tmux) as wake:
        while True:
            try:
                pane, entry, why = terminal.find(**address)
                if not pane:
                    return NO_WAY, why
                if str(entry.get("entrypoint", "")).startswith("sdk"):
                    return NO_WAY, f"the session in tmux pane {pane} runs without a terminal to type into"
                with terminal.typing:  # a pane has one pipe, and a second message piping it at the same time would close it
                    wake.listen(pane)
                # A TERM that lands between the paste and its Enter would leave the text in the box for the user's next
                # Enter to send as their own: it waits until the paste is done.
                signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
                try:
                    with terminal.typing:
                        if entry.get("status") != "waiting" and terminal.holds_nothing(pane):
                            failed = typed(terminal, pane, text)
                            return (failed.code if isinstance(failed, NotTaken) else NO_WAY if failed else SENT), failed or pane
                finally:
                    signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM})
            except subprocess.TimeoutExpired:  # tmux was too slow to answer, on a loaded machine: it is asked again
                if time.monotonic() >= ends:
                    return DEADLINE, f"tmux gave no answer for {deadline:.0f}s"
                continue
            if (left := ends - time.monotonic()) <= 0 or not wake.wait(left):
                return DEADLINE, f"the input box in tmux pane {pane} held something for {deadline:.0f}s"


def typed(terminal: Terminal, pane: str, text: str) -> str:
    """Type the message and send it, as `Terminal.paste`; once only, since a tmux that gave no answer may have typed it."""
    try:
        return terminal.paste(pane, terminal.quoted(text))
    except subprocess.TimeoutExpired:
        return NotTaken(f"tmux gave no answer as the message was typed into pane {pane}; it may wait in the session's input box")


IN_MODIFY, IN_CLOSE_WRITE, IN_MOVED_TO, IN_CREATE, IN_DELETE = 0x2, 0x8, 0x80, 0x100, 0x200


class Wake:
    """What wakes a wait for a clear input box: output in the session's pane, which tmux copies to a FIFO here
    (`pipe-pane`), and a change in a registry directory, which the kernel tells of (inotify(7))."""

    def __init__(self, tmux: Tmux) -> None:
        self.tmux = tmux

    def __enter__(self):
        import ctypes
        import tempfile
        self.dir = Path(tempfile.mkdtemp(prefix="mx-send-"))
        self.fifo = self.dir / "output"
        os.mkfifo(self.fifo)
        self.output = os.open(self.fifo, os.O_RDONLY | os.O_NONBLOCK)
        # Held open by this process too, so the FIFO never reads as ended once tmux's copy of the output goes.
        self.holder = os.open(self.fifo, os.O_WRONLY)
        libc = ctypes.CDLL(None, use_errno=True)
        self.changes = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        for directory in map(registry, homes()):
            libc.inotify_add_watch(self.changes, os.fsencode(directory), IN_MODIFY | IN_CLOSE_WRITE | IN_MOVED_TO | IN_CREATE | IN_DELETE)
        self.piped = ""
        return self

    def listen(self, pane: str) -> None:
        """Have tmux copy the pane's output here, unless it already does, or the pane has a pipe of another's."""
        if pane == self.piped:
            return
        self.unpipe()
        if self.tmux("display-message", "-p", "-t", pane, "#{pane_pipe}").stdout.strip() == "0":
            command = f"exec cat > {self.fifo}"
            if self.tmux("pipe-pane", "-o", "-O", "-t", pane, command).returncode == 0:
                self.piped = pane

    def wait(self, seconds: float) -> bool:
        """Whether something changed within `seconds`."""
        ready, _, _ = select.select([self.output, self.changes], [], [], min(seconds, BACKSTOP) if not self.piped else seconds)
        if not ready:
            return not self.piped and seconds > BACKSTOP
        time.sleep(COALESCE)
        for fd in (self.output, self.changes):
            try:
                while True:
                    os.read(fd, 65536)
            except BlockingIOError:
                pass
        return True

    def unpipe(self) -> None:
        if self.piped:
            self.tmux("pipe-pane", "-t", self.piped)
            self.piped = ""

    def __exit__(self, *_) -> None:
        with suppress(subprocess.TimeoutExpired):  # how the message went is known, and is what the caller hears
            self.unpipe()
        for fd in (self.output, self.holder, self.changes):
            os.close(fd)
        self.fifo.unlink(missing_ok=True)
        self.dir.rmdir()
