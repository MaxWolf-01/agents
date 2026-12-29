"""A message for a pi session, deposited in its mailbox (`mail/<session id>/`), which `inbox.ts` watches directly."""

import os
import secrets
import time

import mailbox
from base_harness import LiveSession, Unreachable, began
from pi_hook import print_mode, session_id


def send(session: LiveSession, text: str, sender: str) -> None:
    if not session.interactive:
        raise Unreachable(f"pi process {session.pid} runs without a terminal, where mx gives a session no message")
    mailbox.deposit(session.id, {
        "id": f"{time.time_ns()}-{secrets.token_hex(4)}",
        "about": "",
        "from": sender,
        "subject": text.partition("\n")[0][:80],
        "body": text,
        "at": time.time(),
        "wake": True,
    })


def address() -> dict:
    pid = int(os.environ["MX_PI_PID"])
    return {"pid": pid, "started": began(pid), "session": session_id(), "terminal": not print_mode()}


def wake(text: str, address: dict, msg_id: str = "") -> tuple[bool, str]:
    """pi's extension (`inbox.ts`) watches the session's mailbox directly, so depositing already wakes it."""
    return True, f"the mailbox of pi session {address.get('session', '')}"
