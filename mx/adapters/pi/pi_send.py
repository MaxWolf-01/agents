"""A message for a pi session, left in a file that mx's extension in pi gives the session from inside (`inbox.ts`), at
once where the session is open and as it is resumed where it is closed."""

import json
import os
import secrets
import time
from pathlib import Path

from base_harness import NO_WAY, SENT, LiveSession, Unreachable, began, state
from pi_hook import print_mode, session_id
from typed_message import wait_while

HOLDS = ("pi-inbox",)


def send(session: LiveSession, text: str, sender: str) -> None:
    to = {"pid": session.pid, "started": began(session.pid), "session": session.id, "terminal": session.interactive}
    code, why = deliver(text, to, 0, sender=sender, subject=text.partition("\n")[0][:80])
    if code != SENT:
        raise Unreachable(why)


def address() -> dict:
    pid = int(os.environ["MX_PI_PID"])
    return {"pid": pid, "started": began(pid), "session": session_id(), "terminal": not print_mode()}


def deliver(text: str, address: dict, deadline: float, *, sender: str = "", subject: str = "", returns: bool = True,
            hold: float = 0) -> tuple[int, str]:
    """The message waits for as long as it takes, whatever `deadline` says. Who has it is in the name of its file, which
    `inbox.ts` reads. A stop within `hold` seconds removes the file."""
    pid, started, session = address["pid"], address["started"], address["session"]
    if not address["terminal"]:
        return NO_WAY, f"pi process {pid} runs without a terminal, where mx gives a session no message"
    if not returns and began(pid) != started:
        return NO_WAY, f"pi process {pid} has ended, and nobody resumes its session {session}"
    message = {"id": f"{time.time_ns()}-{secrets.token_hex(4)}", "from": sender, "to": [session], "subject": subject, "body": text}
    inbox = state() / "pi-inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    whole = inbox / f"{message['id']}.new"
    whole.write_text(json.dumps(message))
    try:
        whole.rename(inbox / f"{session}@{pid}@{started}@{message['id']}.json")
        wait_while(lambda: any(inbox.glob(f"*@{message['id']}.json")), [inbox], hold)
    except SystemExit:
        for file in inbox.glob(f"*@{message['id']}.json"):
            file.unlink(missing_ok=True)
        raise
    return SENT, f"the inbox of pi session {session}"
