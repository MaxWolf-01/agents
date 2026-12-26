"""Give a session a message from outside it."""

import json
import os

from base_harness import holding, implementing
from operation_hook import current
from operation_sessions import LiveSession

ADAPTER_DEFINES = ("send", "address", "deliver")

# How a message to an address went: taken or in the session's inbox, no way to the session, still in its way as the deadline passed, or handed
# over but not taken.
SENT, NO_WAY, DEADLINE, NOT_TAKEN = 0, 3, 5, 6


class Unreachable(Exception):
    """Why a session was given no message."""


def send(session: LiveSession, text: str, sender: str) -> None:
    """Give the session `text` as a message from `sender`; raises Unreachable where it took none."""
    holding("sessions", session.home).send(session, text, sender)


def address() -> str:
    """Where a message reaches the session this process runs in, from now until the session ends: one line, for
    `deliver`. Empty outside a session."""
    adapter = current()
    if not adapter.present():
        return ""
    unattended = bool(os.environ.get("MX_SPAWNED")) or adapter.print_mode()
    return json.dumps({"base": adapter.name, "unattended": unattended, **adapter.address()})


def deliver(text: str, address: str, deadline: float, sender: str = "", subject: str = "") -> tuple[int, str]:
    """Give the session at `address` a message once nothing of the user's is in its way, for `deadline` seconds at
    most: SENT and where to, or another of the codes above and why. One that has closed is waited for as long, unless
    it ran unattended: that one ends with its turn, and nobody is there to resume it. An adapter whose sessions have an
    inbox leaves the message there instead, with its sender and its subject, and waits for nothing. In the environment
    `address` was asked in: the way to a session can be known to its own commands alone."""
    to = json.loads(address)
    base, unattended = to.pop("base"), to.pop("unattended", False)  # a job outlives an update of mx, and its address may lack it
    adapter = next(adapter for adapter in implementing("send") if adapter.name == base)
    return adapter.deliver(text, to, deadline, sender=sender, subject=subject, returns=not unattended)
