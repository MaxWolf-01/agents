"""Give a session a message from outside it."""

import json

from base_harness import holding, implementing
from operation_hook import current
from operation_sessions import LiveSession

ADAPTER_DEFINES = ("send", "address", "deliver")

# How a message to an address went: taken, no way to the session, still in its way as the deadline passed, or typed but
# not taken.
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
    return json.dumps({"base": adapter.name, **adapter.address()}) if adapter.present() and "send" in adapter.IMPLEMENTS else ""


def deliver(text: str, address: str, deadline: float) -> tuple[int, str]:
    """Give the session at `address` a message once nothing of the user's is in its way, for `deadline` seconds at
    most: SENT and where to, or another of the codes above and why. In the environment `address` was asked in: the way
    to a session can be known to its own commands alone."""
    to = json.loads(address)
    base = to.pop("base")
    return next(adapter for adapter in implementing("send") if adapter.name == base).deliver(text, to, deadline)
