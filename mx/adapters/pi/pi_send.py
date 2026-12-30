"""A message for a pi session, left in a file that mx's extension in pi gives the session from inside (`inbox.ts`), at
once where the session is open and as it is resumed where it is closed."""

import json
import os
import secrets
import time

from base_harness import NO_WAY, SENT, LiveSession, Unreachable, began, state
from operation_send import subject as subject_of
from pi_hook import print_mode, session_id
from typed_message import wait_while

INBOX = "pi-inbox"
HOLDS = (INBOX,)


def send(session: LiveSession, text: str, sender: str, wake: bool) -> None:
    to = {"pid": session.pid, "started": began(session.pid), "session": session.id, "terminal": session.interactive}
    code, why = deliver(text, to, 0, sender=sender, subject=subject_of(text), wake=wake)
    if code != SENT:
        raise Unreachable(why)


def address() -> dict:
    pid = int(os.environ["MX_PI_PID"])
    return {"pid": pid, "started": began(pid), "session": session_id(), "terminal": not print_mode()}


def deliver(text: str, address: dict, deadline: float, *, sender: str = "", subject: str = "", returns: bool = True,
            hold: float = 0, wake: bool = True) -> tuple[int, str]:
    """The message waits for as long as it takes, whatever `deadline` says. Who has it is in the name of its file, which
    `inbox.ts` reads. One that is not to `wake` the session says so. A stop within `hold` seconds removes the file."""
    pid, started, session = address["pid"], address["started"], address["session"]
    if not address["terminal"]:
        return NO_WAY, f"pi process {pid} runs without a terminal, where mx gives a session no message"
    if not returns and began(pid) != started:
        return NO_WAY, f"pi process {pid} has ended, and nobody resumes its session {session}"
    message = {"id": f"{time.time_ns()}-{secrets.token_hex(4)}", "from": sender, "to": [session], "subject": subject, "body": text} | ({} if wake else {"wake": False})
    inbox = state() / INBOX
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
