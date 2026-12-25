"""A message for a live agy session.

agy's own way in, `agentapi`, reaches it by an address and a token that agy gives the commands it runs and writes
nowhere. agy keeps the message until the session's next step, whatever its input box holds. As agy 1.6.2 has it, a
message is accepted as well where nobody would see it: for a conversation that does not exist, for one left by
`/clear`, and for one another process has open, which the process sent to then runs a second time.

A process that resumes the session has another address and another token, so what reaches the session there is typed.
"""

import contextlib
import os
import subprocess
import time
from pathlib import Path

from agy import agy_directory, home
from agy_hook import process, session_id
from agy_sessions import registered
from agy_type import Terminal
from base_harness import NO_WAY, SENT, LiveSession, Tmux, Unreachable, began, holds, own_tmux, placed, runs
from typed_message import Place, ends, typed

HOLDS = ("agentapi", "ANTIGRAVITY_AGENTAPI_EXE")


def send(session: LiveSession, text: str, sender: str) -> None:
    raise Unreachable("agy tells the way in to the session's own commands alone")


def address() -> dict:
    pid, _ = process()
    session = session_id()
    return {"pid": pid, "started": began(pid) if pid else None, "session": session,
            "alone": bool(pid) and open_in(pid) == [session]}


def deliver(text: str, address: dict, deadline: float, tmux: Tmux = own_tmux, *, returns: bool = True) -> tuple[int, str]:
    pid, why, by = address["pid"], "", time.monotonic() + deadline
    if pid and began(pid) == address["started"]:
        to, why = reached(address, open_in(pid))
        if to and not (why := refused(text, to, deadline)):
            return SENT, to
    if not pid or why and not (returns and ends(pid, by)):
        return NO_WAY, why or f"no agy process was found that runs session {address['session']}"
    terminal = Terminal(tmux)
    return typed(terminal.quoted(text), lambda: place(address, tmux, returns), terminal, max(by - time.monotonic(), 0))


def refused(text: str, to: str, deadline: float) -> str:
    """Give conversation `to` the text through agentapi; why it was not taken, else nothing."""
    try:
        run = subprocess.run([os.environ.get("ANTIGRAVITY_AGENTAPI_EXE") or "agy", "agentapi", "send-message", to, text],
                             capture_output=True, text=True, timeout=min(max(deadline, 1), 60))
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"agentapi: {e}"
    return f"agentapi: {' '.join((run.stderr or run.stdout).split())}" if run.returncode else ""


def place(address: dict, tmux: Tmux, returns: bool = True) -> Place:
    """Where the session of `address`, whose process has ended, is now."""
    pid, session = address["pid"], address["session"]
    for live in registered(home()):
        if live.id == session and live.interactive and runs(live) and (pane := placed(live).pane) and holds(pane, live.pid, tmux):
            return Place(pane, takes=live.state != "waiting")
    return Place("", f"agy process {pid} has ended, and no tmux pane holds session {session}", closed=returns)


def reached(address: dict, held: list[str]) -> tuple[str, str]:
    """The conversation a message to `address` goes to, or none and why, where the process there has the conversations
    `held` open: the session's own, or the one a `/clear` put in its place, where the process had the session's alone
    open. One that serves several sessions may be left with another's."""
    pid, session = address["pid"], address["session"]
    if session in held:
        return session, ""
    if address["alone"] and len(held) == 1:
        return held[0], ""
    return "", f"agy process {pid} no longer has session {session} open, and has {len(held)} others"


def open_in(pid: int) -> list[str]:
    """The conversations a process has open, each by the lock file agy holds for it. A subagent's has none."""
    held = []
    for fd in Path(f"/proc/{pid}/fd").glob("*"):
        with contextlib.suppress(OSError):  # closed since the glob
            if (file := fd.readlink()).parent == agy_directory() / "presence":
                held.append(file.stem)
    return held
