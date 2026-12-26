"""Give a session a message from outside it."""

import contextlib
import json
import os
from pathlib import Path

from base_harness import holding, implementing
from operation_hook import current
from operation_sessions import LiveSession

ADAPTER_DEFINES = ("send", "address", "deliver")

# How a message to an address went: taken or in the session's inbox, no way to the session, still in its way as the
# deadline passed, or handed over but not taken.
SENT, NO_WAY, DEADLINE, NOT_TAKEN = 0, 3, 5, 6


class Unreachable(Exception):
    """Why a session was given no message."""


def send(session: LiveSession, text: str, sender: str) -> None:
    """Give the session `text` as a message from `sender`; raises Unreachable where it took none."""
    adapter = holding("sessions", session.home)
    if "send" not in adapter.IMPLEMENTS:
        raise Unreachable(f"{adapter.name} takes none")
    adapter.send(session, text, sender)


def address() -> str:
    """Where a message reaches the session this process runs in, from now until the session ends: one line, for
    `deliver`. Empty outside a session, and in one that takes none."""
    adapter = current()
    if not adapter.present() or "send" not in adapter.IMPLEMENTS:
        return ""
    unattended = bool(os.environ.get("MX_SPAWNED")) or adapter.print_mode()
    return json.dumps({"base": adapter.name, "unattended": unattended, **adapter.address()})


def is_at(to: str) -> bool:
    """Whether the session this process runs in is the one at the address `to`: a resume gives it another process, and a
    `/clear` another id. Of a process that had several sessions open, the id alone tells."""
    mine, theirs = json.loads(address() or "{}"), json.loads(to)
    if not mine or mine["base"] != theirs["base"]:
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


def deliver(text: str, address: str, deadline: float, sender: str = "", subject: str = "", hold: float = 0) -> tuple[int, str]:
    """Give the session at `address` a message once nothing of the user's is in its way, for `deadline` seconds at
    most: SENT and where to, or another of the codes above and why. One that has closed is waited for as long, unless
    it ran unattended: that one ends with its turn, and nobody is there to resume it. An adapter whose sessions have an
    inbox leaves the message there instead, with its sender and its subject, and waits for nothing. For `hold` seconds a
    stop still takes the message back: a session amid a turn is not given it before, and an inbox loses it again. In the
    environment `address` was asked in: the way to a session can be known to its own commands alone."""
    to = json.loads(address)
    base, unattended = to.pop("base"), to.pop("unattended", False)  # a job outlives an update of mx, and its address may lack it
    adapter = next(adapter for adapter in implementing("send") if adapter.name == base)
    return adapter.deliver(text, to, deadline, sender=sender, subject=subject, returns=not unattended, hold=hold)
