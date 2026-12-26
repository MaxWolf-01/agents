"""A message for a pi session, left in a file that mx's extension in pi gives the session from inside (`inbox.ts`), at
once where the session is open and as it is resumed where it is closed."""

import json
import os
import secrets
import time
from pathlib import Path

from base_harness import NO_WAY, SENT, LiveSession, Unreachable, began, state
from pi_hook import print_mode, session_id

HOLDS = ("pi-inbox",)


def send(session: LiveSession, text: str, sender: str) -> None:
    raise Unreachable("mx lists no pi session")


def address() -> dict:
    pid = int(os.environ["MX_PI_PID"])
    return {"pid": pid, "started": began(pid), "session": session_id(), "terminal": not print_mode()}


def deliver(text: str, address: dict, deadline: float, *, sender: str = "", subject: str = "", returns: bool = True) -> tuple[int, str]:
    """The message waits for as long as it takes, whatever `deadline` says. Who has it is in the name of its file, which
    `inbox.ts` reads."""
    pid, started, session = address["pid"], address["started"], address["session"]
    if not address["terminal"]:
        return NO_WAY, f"pi process {pid} runs without a terminal, where mx gives a session no message"
    if not returns and began(pid) != started:
        return NO_WAY, f"pi process {pid} has ended, and nobody resumes its session {session}"
    message = {"id": f"{time.time_ns()}-{secrets.token_hex(4)}", "from": sender, "to": [session], "subject": subject, "body": text}
    inbox().mkdir(parents=True, exist_ok=True)
    whole = inbox() / f"{message['id']}.new"
    whole.write_text(json.dumps(message))
    whole.rename(inbox() / f"{session}@{pid}@{started}@{message['id']}.json")
    return SENT, f"the inbox of pi session {session}"


def inbox() -> Path:
    return state() / "pi-inbox"
