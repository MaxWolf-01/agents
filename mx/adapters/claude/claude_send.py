"""A message to a Claude Code session: to its inbox socket, or waking an idle session in its tmux pane."""

import json
import os
import socket

from base_harness import LiveSession, Tmux, Unreachable, began, own_tmux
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


def wake(text: str, address: dict, msg_id: str = "", tmux: Tmux = own_tmux) -> tuple[bool, str]:
    """Wake an idle Claude Code session once, without waiting, by typing into its tmux pane.

    Returns `(True, pane)` when pasted, or `(False, why)` when the session is closed, busy, waiting on a dialog,
    starting, outside tmux, or has a draft in its input box (the mailbox delivers at its next prompt or turn end).
    """
    terminal = Terminal(tmux)
    pane, entry, why = terminal.find(address["pid"], address.get("started"), address.get("session", ""), address.get("pane", ""))
    if not pane:
        return False, why
    if str(entry.get("entrypoint", "")).startswith("sdk"):
        return False, f"the session in tmux pane {pane} runs without a terminal to type into"
    if entry and entry.get("status") not in ("idle", "shell"):
        return False, f"the session in tmux pane {pane} is {entry.get('status') or 'starting'}"
    with terminal.typing:
        if not terminal.holds_nothing(pane):
            return False, f"the input box in tmux pane {pane} holds something"
        failed = terminal.paste(pane, terminal.quoted(text))
    return (False, failed) if failed else (True, pane)
