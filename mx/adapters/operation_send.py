"""Give a session a message from outside it: store it in the session's mailbox and wake the session if idle."""

import contextlib
import json
import os
import secrets
import time
from pathlib import Path

import mailbox
from base_harness import holding, implementing
from operation_hook import current
from operation_record import by_context, is_open, record_in, records
from operation_sessions import LiveSession, began

ADAPTER_DEFINES = ("send", "address", "wake")

# How a message to an address went: in the session's mailbox, or no way to reach the session.
SENT, NO_WAY, DEADLINE, NOT_TAKEN = 0, 3, 5, 6


class Unreachable(Exception):
    """Why a session was given no message."""


def send(session: LiveSession, text: str, sender: str) -> None:
    """Give the session `text` as a message from `sender`; raises Unreachable where it took none."""
    adapter = holding("sessions", session.home)
    adapter.send(session, text, sender)


def address() -> str:
    """Where a message reaches the session this process runs in, from now until the session ends: one line, for
    `deliver`. Empty outside a session."""
    adapter = current()
    if not adapter.present():
        return ""
    unattended = bool(os.environ.get("MX_SPAWNED")) or adapter.print_mode()
    return json.dumps({"base": adapter.name, "unattended": unattended, **adapter.address()})


def is_at(to: str) -> bool:
    """Whether the session this process runs in is the one at the address `to`: a resume gives it another process, a
    `/clear` or a handoff another context id. Of a process that had several sessions open, the id alone tells."""
    mine, theirs = json.loads(address() or "{}"), json.loads(to)
    if not mine:
        return False
    my_rec = by_context(mine["session"]) if mine.get("session") else None
    their_rec = by_context(theirs["session"]) if theirs.get("session") else None
    if my_rec and their_rec and my_rec["id"] == their_rec["id"]:
        return True
    if mine["base"] != theirs["base"]:
        return False
    same_process = mine["pid"] and all(mine[key] == theirs[key] for key in ("pid", "started"))
    return mine["session"] == theirs["session"] or bool(same_process and mine.get("alone", True) and theirs.get("alone", True))


def reads(fd: int) -> bool:
    """Whether the session this process runs in is given what is written to `fd`, as a command's output: its base harness
    has the same file or pipe open, or the other end of the terminal."""
    own, ours = Path(f"/proc/{json.loads(address())['pid']}"), os.fstat(fd)
    if os.path.samestat(ours, os.stat(os.devnull)):
        return False
    terminal = f"tty-index:\t{os.path.basename(os.ttyname(fd))}\n" if os.isatty(fd) else None
    for entry in (own / "fd").glob("*"):
        with contextlib.suppress(OSError):  # closed since the glob
            if terminal in (own / "fdinfo" / entry.name).read_text() if terminal else os.path.samestat(entry.stat(), ours):
                return True
    return False


def wake_session(session_id: str, fallback_address: dict | None, text: str, msg_id: str = "") -> tuple[bool, str]:
    """Wake an idle session on this machine once, without waiting.

    Where a session record says which base harness and process currently holds the session (including after a `/clear`,
    resume or handoff), that adapter wakes it; otherwise falls back to `fallback_address`. Skips waking when `msg_id`
    is no longer unread in the session's mailbox or already stands in its transcript.
    """
    fallback_ctx = str(fallback_address.get("session") or "") if fallback_address else ""
    if msg_id and not mailbox.is_unread(session_id, msg_id, fallback_ctx):
        return False, "already delivered"
    rec = record_in(records(), session_id)
    if rec and is_open(rec):
        held = rec["held"]
        harness_name = next((c["harness"] for c in reversed(rec["contexts"]) if c["id"] == held["context"]), "")
        adapter = next((a for a in implementing("send") if a.name == harness_name), None)
        if adapter is not None:
            current_addr: dict = {
                "pid": held["pid"], "started": held["began"], "session": held["context"], "pane": held["pane"], "alone": True,
            }
            if fallback_address and fallback_address.get("base") == harness_name and fallback_address.get("pid") == held["pid"]:
                current_addr = fallback_address | current_addr
            return adapter.wake(text, current_addr, msg_id)
    if fallback_address:
        base = fallback_address.get("base")
        adapter = next((a for a in implementing("send") if a.name == base), None)
        if adapter is not None:
            return adapter.wake(text, fallback_address, msg_id)
    return False, "session is closed"


def deliver(
    text: str,
    address: str,
    deadline: float = 0,
    sender: str = "",
    subject: str = "",
    hold: float = 0,
    *,
    msg_id: str = "",
    about: str = "",
    job_dir: Path | None = None,
    wake: bool = True,
) -> tuple[int, str]:
    """Deliver a message to the session at `address` by storing it in the session's mailbox and waking it if idle.

    `deadline` and `hold` are accepted for callers from earlier releases and do not block: the mailbox keeps the message
    until the session reads it, and waking an idle session is immediate.
    """
    to = json.loads(address)
    base, unattended = to.get("base", ""), to.get("unattended", False)
    if unattended and (not (live_began := began(int(to.get("pid") or 0))) or live_began != to.get("started")):
        return NO_WAY, f"process {to.get('pid')} has ended, and nobody resumes an unattended session"
    if base == "pi" and not to.get("terminal", True):
        return NO_WAY, f"pi process {to.get('pid')} runs without a terminal, where mx gives a session no message"
    raw_session = str(to.get("session") or "")
    target = mailbox.resolve_session(raw_session)
    if not target:
        return NO_WAY, "no session id in address"
    if not msg_id:
        msg_id = f"{time.time_ns()}-{secrets.token_hex(4)}"
    if not about and sender.startswith("job "):
        about = f"job:{mailbox.job_id_of(msg_id)}"
    at = time.time()
    message = {"id": msg_id, "about": about, "from": sender, "subject": subject, "body": text, "at": at, "wake": wake}
    if job_dir is not None and not mailbox.is_reminder(msg_id):
        claimed, reason = mailbox.deliver_job_end(job_dir, target, message, at, raw_session=raw_session)
        if not claimed:
            return SENT, reason
    else:
        if job_dir is not None and (job_dir / "told").exists():
            return SENT, "already shown"
        mailbox.deposit(target, message)
    if wake and not mailbox.is_stopped():
        wake_session(target, to, text, msg_id)
    return SENT, f"the mailbox of session {target}"
