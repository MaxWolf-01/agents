"""A message for a pi session, deposited in its mailbox (`mail/<session id>/`), which `inbox.ts` watches directly."""

import os

from base_harness import began
from pi_hook import print_mode, session_id

LETTERS = True


def address() -> dict:
    pid = int(os.environ["MX_PI_PID"])
    return {"pid": pid, "started": began(pid), "session": session_id(), "terminal": not print_mode()}


def wake(text: str, address: dict, msg_id: str = "", sender: str = "") -> tuple[bool, str]:
    """pi's extension (`inbox.ts`) watches the session's mailbox directly, so depositing already wakes it."""
    return True, f"the mailbox of pi session {address.get('session', '')}"
