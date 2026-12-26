"""Which running jobs each running session has, from what `job running --json` lists (`job --help`).

A job names the session that started it, and the one its starter was spawned for, by the address each had then (`session-message address`).
A clear gives the session another id while its process and its jobs run on, so a job is had by the session the address's process holds now, where a message goes too, and by the session of the address's id where the process has ended.
"""

from collections.abc import Collection
from typing import NamedTuple


class Held(NamedTuple):
    """A process that holds a session."""

    session: str
    pid: int
    began: str | None  # as `base_harness.began` gives it; None where its registry does not say


def session_jobs(jobs: list[dict], processes: Collection[Held]) -> dict[str, list[dict]]:
    """The jobs of each session, in the order given, each with `tells`: whether the session is told of its end.
    One started by an agent spawned for a session is that session's, and tells the agent alone."""
    by_pid = {held.pid: held for held in processes}
    found: dict[str, list[dict]] = {}
    for job in jobs:
        own, origin = holder(job["agent"], by_pid) or job["session"], holder(job["origin"], by_pid)
        for session in dict.fromkeys(filter(None, (own, origin))):
            found.setdefault(session, []).append({**job, "tells": session == own})
    return found


def holder(address: dict | None, by_pid: dict[int, Held]) -> str | None:
    """The session at an address: the one its process holds now, while it holds one, else the one it held then.
    A later process may have its pid."""
    if not address:
        return None
    held = by_pid.get(address.get("pid"))
    return held.session if held and held.began in (None, address.get("started")) else address["session"]
