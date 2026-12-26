"""A message to a Claude Code session: to its inbox, or to the address one of its commands was given."""

import json
import os
import socket
import time
from pathlib import Path

from base_harness import LiveSession, Tmux, Unreachable, began, own_tmux
from claude_hook import session_id
from claude_sessions import registry
from claude_type import Terminal, runs
from typed_message import Place, ends, turn_ends, typed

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


def deliver(text: str, address: dict, deadline: float, tmux: Tmux = own_tmux, *, sender: str = "", subject: str = "",
            returns: bool = True, hold: float = 0) -> tuple[int, str]:
    """Type the message into the session's pane, as its user would: the one it is resumed in, where it was closed. Amid a
    turn, Claude Code queues what is typed, and nothing takes it out of there."""
    terminal, by = Terminal(tmux), time.monotonic() + deadline
    turn_ends(address, min(hold, deadline))
    return typed(terminal.quoted(text), lambda: place(terminal, address, returns, by), terminal, max(by - time.monotonic(), 0))


def place(terminal: Terminal, address: dict, returns: bool, by: float) -> Place:
    """An entry has no status while Claude Code starts, when it loses the Enter of a prompt pasted into it."""
    pane, entry, why = terminal.find(**address)
    pid, known = address["pid"], bool(address["pid"] and address["session"])
    closed = returns and known and (not runs(pid, address["started"]) or not pane and ends(pid, by))
    if pane and str(entry.get("entrypoint", "")).startswith("sdk"):
        pane, why = "", f"the session in tmux pane {pane} runs without a terminal to type into"
    return Place(pane, why, closed and not pane, takes=not entry or entry.get("status") not in (None, "waiting"))
