"""A message for a live agy session.

agy's own way in, `agentapi`, reaches it by an address and a token that agy gives the commands it runs and writes
nowhere. agy keeps the message until the session's next step, whatever its input box holds. As agy 1.6.2 has it, a
message is accepted as well where nobody would see it: for a conversation that does not exist, for one left by
`/clear`, and for one another process has open, which the process sent to then runs a second time.
"""

import contextlib
import os
import subprocess
from pathlib import Path

from agy import agy_directory
from agy_hook import process, session_id
from base_harness import NO_WAY, SENT, LiveSession, Unreachable, began

HOLDS = ("agentapi", "ANTIGRAVITY_AGENTAPI_EXE")


def send(session: LiveSession, text: str, sender: str) -> None:
    raise Unreachable("agy tells the way in to the session's own commands alone")


def address() -> dict:
    pid, _ = process()
    session = session_id()
    return {"pid": pid, "started": began(pid) if pid else None, "session": session,
            "alone": bool(pid) and open_in(pid) == [session]}


def deliver(text: str, address: dict, deadline: float) -> tuple[int, str]:
    """To the conversation open in the process the session ran in: the session's own, or the one a `/clear` put in its
    place, where the process had the session's alone open: one that serves several sessions may be left with another's."""
    pid, session = address["pid"], address["session"]
    if not pid:
        return NO_WAY, f"no agy process was found that runs session {session}"
    if began(pid) != address["started"]:
        return NO_WAY, f"agy process {pid} has ended, and only a command it ran could reach session {session}"
    held = open_in(pid)
    if session not in held and not (address["alone"] and len(held) == 1):
        return NO_WAY, f"agy process {pid} no longer has session {session} open, and has {len(held)} others"
    to = session if session in held else held[0]
    try:
        run = subprocess.run([os.environ.get("ANTIGRAVITY_AGENTAPI_EXE") or "agy", "agentapi", "send-message", to, text],
                             capture_output=True, text=True, timeout=min(max(deadline, 1), 60))
    except (OSError, subprocess.TimeoutExpired) as e:
        return NO_WAY, f"agentapi: {e}"
    if run.returncode != 0:
        return NO_WAY, f"agentapi: {' '.join((run.stderr or run.stdout).split())}"
    return SENT, to


def open_in(pid: int) -> list[str]:
    """The conversations a process has open, each by the lock file agy holds for it. A subagent's has none."""
    held = []
    for fd in Path(f"/proc/{pid}/fd").glob("*"):
        with contextlib.suppress(OSError):  # closed since the glob
            if (file := fd.readlink()).parent == agy_directory() / "presence":
                held.append(file.stem)
    return held
