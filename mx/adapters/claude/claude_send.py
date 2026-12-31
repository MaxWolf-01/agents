"""A message to a Claude Code session: to its inbox socket, or waking an idle session in its tmux pane."""

import json
import os
import socket
import time

from base_harness import NotTaken, Tmux, began, own_tmux
from claude_hook import session_id
from claude_type import Terminal, processes
from mailbox import MAIL_MARK
from transcripts import MAIL_CAME

HOLDS = ("messagingSocketPath", "statusUpdatedAt")

INBOX_SECONDS = 5  # how long a session has to take a message
BEGINS_SECONDS = 5  # and then to begin a turn on it


def pushed(inbox: str, text: str, sender: str) -> bool:
    """Whether a session took the message from its inbox socket."""
    try:
        with socket.socket(socket.AF_UNIX) as connection:
            connection.settimeout(INBOX_SECONDS)
            connection.connect(inbox)
            connection.sendall(framed(text, sender).encode())
            connection.shutdown(socket.SHUT_WR)
            while connection.recv(4096):  # it closes the connection once it has read the message
                pass
    except OSError:
        return False
    return True


def kept_from(entry: dict) -> str:
    """Why the session whose registry entry was `entry` as it took a message began no turn on it, else nothing."""
    deadline = time.monotonic() + BEGINS_SECONDS
    was = {name: entry.get(name) for name in ("status", "statusUpdatedAt")}
    while time.monotonic() < deadline:
        now = next((p for p in processes() if p["pid"] == entry["pid"]), {})
        if {name: now.get(name) for name in was} != was:
            return "it holds the message until its user lets it through" if now.get("status") == "waiting" else ""
        time.sleep(0.05)  # as `Typist.until` asks
    return f"it took the message, and began no turn in {BEGINS_SECONDS} s"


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


def wake(text: str, address: dict, msg_id: str = "", tmux: Tmux = own_tmux, sender: str = "") -> tuple[bool, str]:
    """Wake an idle Claude Code session once, without waiting: by its inbox socket where another's message has a `sender`,
    which Claude Code then tells apart from what its user types, else by typing into its tmux pane, MAIL_CAME for such a message.

    Returns `(True, pane)` when pasted, or `(False, why)` when the session is closed, busy, waiting on a dialog,
    starting, outside tmux, or has a draft in its input box (the mailbox delivers at its next prompt or turn end).
    """
    entry = next((p for p in processes() if int(p["pid"]) == address["pid"]), {})
    inbox = entry.get("messagingSocketPath")
    if sender and inbox and entry.get("status") in ("idle", "shell") and pushed(inbox, f"{text}\n{MAIL_MARK.format(id=msg_id)}", sender):
        why = kept_from(entry)
        return not why, NotTaken(why) if why else inbox
    terminal = Terminal(tmux)
    pane, entry, why = terminal.find(address["pid"], address.get("started"), address.get("session", ""), address.get("pane", ""))
    if not pane:
        return False, why
    if str(entry.get("entrypoint", "")).startswith("sdk"):
        return False, f"the session in tmux pane {pane} runs without a terminal to type into"
    if entry and entry.get("status") not in ("idle", "shell"):
        return False, f"the session in tmux pane {pane} is {entry.get('status') or 'starting'}"
    return terminal.wake(pane, MAIL_CAME if sender else terminal.quoted(text))
