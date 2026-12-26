"""Which running jobs each running session has, from what `job running --json` lists (`job --help`).

A job names the session that started it by the id it had then, which a clear replaces while its process and its jobs run on.
So a job is had by the session its starter's process holds now, where a message of its end goes too, and by the session of that id where the process has ended.
"""

from collections.abc import Collection
from typing import NamedTuple


class Held(NamedTuple):
    """A process that holds a session."""

    session: str
    pid: int
    began: str | None  # as `base_harness.began` gives it; None where its registry does not say


def session_jobs(jobs: list[dict], processes: Collection[Held]) -> dict[str, list[dict]]:
    """The jobs of each session the processes hold, in the order given, each with `tells`: whether the session is told of its end.
    One started by an agent spawned for a session is that session's, and tells the agent alone:
    after a clear, only while a job the session itself started before it still runs, since nothing else ties the two ids."""
    by_pid = {held.pid: held for held in processes}
    live = {held.session for held in processes}
    now = {job["session"]: held.session for job in jobs if job["session"] and (held := starter(job, by_pid))}
    found: dict[str, list[dict]] = {}
    for job in jobs:
        held = starter(job, by_pid)
        own = held.session if held else job["session"]
        for session in dict.fromkeys((own, now.get(job["origin"], job["origin"]))):
            if session in live:
                found.setdefault(session, []).append({**job, "tells": session == own})
    return found


def starter(job: dict, by_pid: dict[int, Held]) -> Held | None:
    """The process that started the job, where it still holds a session: a later process may have its pid."""
    agent = job["agent"] or {}
    held = by_pid.get(agent.get("pid"))
    return held if held and held.began in (None, agent.get("started")) else None
