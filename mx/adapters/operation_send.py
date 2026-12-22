"""Give a live session a message."""

from base_harness import holding
from operation_sessions import LiveSession

ADAPTER_DEFINES = ("send",)


class Unreachable(Exception):
    """Why a session was given no message."""


def send(session: LiveSession, text: str, sender: str) -> None:
    """Give the session `text` as a message from `sender`; raises Unreachable where it took none."""
    adapter = holding("sessions", session.home)
    if "send" not in adapter.IMPLEMENTS:
        raise Unreachable(f"{adapter.name} sessions take no message from outside")
    adapter.send(session, text, sender)
