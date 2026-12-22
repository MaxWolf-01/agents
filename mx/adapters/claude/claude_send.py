"""A message to a live Claude Code session."""

import json
import socket

from base_harness import LiveSession, Unreachable
from claude_sessions import registry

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
    So one in auto mode, which Claude Code counts as prompting, takes this message at once, and one that bypasses
    permissions holds it.
    """
    content = f'<cross-session-message from-name="{sender}" from-mode="prompting">\n{text}\n</cross-session-message>'
    return json.dumps({"type": "user", "message": {"role": "user", "content": content}, "priority": "next"}) + "\n"
