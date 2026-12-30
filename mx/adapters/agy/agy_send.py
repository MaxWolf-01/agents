"""A message for a live agy session.

agy's own way in, `agentapi`, reaches it by an address and a token that agy gives the commands it runs and writes
nowhere. agy keeps the message until the session's next step, whatever its input box holds. As agy 1.6.2 has it, a
message is accepted as well where nobody would see it: for a conversation that does not exist, for one left by
`/clear`, and for one another process has open, which the process sent to then runs a second time.

That agy accepted a message says only that it is in agy's own queue, an empty file per message in the conversation's
`messages/undelivered`. A step of the conversation takes it out and writes it to the transcript, after the database the
conversation is resumed from. What is still queued as the process ends comes with the first turn after a resume, beside
whatever is typed there, and not at all once its file is gone.

A process that resumes the session has another address and another token, so what reaches the session there is typed.
"""

import contextlib
import os
import select
import subprocess
import time
from itertools import takewhile
from pathlib import Path

from agy import LOG, agy_directory, home
from agy_hook import process, session_id
from agy_sessions import registered
from agy_type import Terminal
from base_harness import NO_WAY, NOT_TAKEN, SENT, LiveSession, Tmux, Unreachable, began, holds, loaded_json, own_tmux, placed, proc, runs
from transcripts import from_the_end
from typed_message import Place, ends, turn_ends, typed, watching

HOLDS = ("agentapi", "ANTIGRAVITY_AGENTAPI_EXE", "messages/undelivered")
INBOX = ""


def send(session: LiveSession, text: str, sender: str, wake: bool) -> None:
    raise Unreachable("agy tells the way in to the session's own commands alone")


def address() -> dict:
    pid, _ = process()
    session = session_id()
    return {"pid": pid, "started": began(pid) if pid else None, "session": session,
            "alone": bool(pid) and open_in(pid) == [session]}


def deliver(text: str, address: dict, deadline: float, tmux: Tmux = own_tmux, *, sender: str = "", subject: str = "",
            returns: bool = True, hold: float = 0) -> tuple[int, str]:
    pid, by, terminal = address["pid"], time.monotonic() + deadline, Terminal(tmux)
    if not pid:
        return NO_WAY, f"no agy process was found that runs session {address['session']}"
    turn_ends(address, min(hold, deadline))
    if began(pid) == address["started"]:
        to, why = reached(address, open_in(pid))
        code, step = NO_WAY, last_step(to)
        if to and not (why := refused(text, to, deadline)):
            code, why = NOT_TAKEN, f"agy process {pid} has it queued for the next step of conversation {to}"
            try:
                ended = ends_unread(text, to, step, pid, by)
            except SystemExit:  # a stop, which leaves it queued
                ended = False
        else:
            ended = returns and ends(pid, by)
        if to and has_read(text, to, step):
            return SENT, to
        if not ended:
            return code, why
        if to:
            address, terminal = address | {"session": to}, Resumed(tmux, queued(text, to))
    return typed(terminal.quoted(text), lambda: place(address, tmux, returns), terminal, deadline, by)


def refused(text: str, to: str, deadline: float) -> str:
    """Give conversation `to` the text through agentapi; why it was not taken, else nothing."""
    try:
        run = subprocess.run([os.environ.get("ANTIGRAVITY_AGENTAPI_EXE") or "agy", "agentapi", "send-message", to, text],
                             capture_output=True, text=True, timeout=max(deadline, 1))
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"agentapi: {e}"
    return f"agentapi: {' '.join((run.stderr or run.stdout).split())}" if run.returncode else ""


def ends_unread(text: str, to: str, step: int, pid: int, by: float) -> bool:
    """Wait until conversation `to` holds the text past `step`, its process ends, or the monotonic clock reads `by`;
    whether the process has ended."""
    try:
        process = os.pidfd_open(pid)
    except ProcessLookupError:
        return True
    logs, changes = transcript(to).parent, watching([])
    try:
        while True:
            watching([logs.parent, logs], changes)  # agy makes `logs` at a conversation's first step
            if has_read(text, to, step):
                return False
            ready, _, _ = select.select([changes, process], [], [], max(by - time.monotonic(), 0))
            if process in ready or time.monotonic() >= by:
                return process in ready
            os.read(changes, 65536)
    finally:
        os.close(changes)
        os.close(process)


def has_read(text: str, to: str, step: int) -> bool:
    """Whether a step of conversation `to` after `step` gave the model the text."""
    since = takewhile(lambda line: line["step_index"] > step, from_the_end(transcript(to)))
    return any(line["type"] == "SYSTEM_MESSAGE" and f" content={text}" in line.get("content", "") for line in since)


def last_step(to: str) -> int:
    return next((line["step_index"] for line in from_the_end(transcript(to))), -1)


def queued(text: str, to: str) -> Path | None:
    """The file by which agy has the text queued for conversation `to`."""
    messages = transcript(to).parents[1] / "messages"
    return next((entry for entry in (messages / "undelivered").glob("*")
                 if loaded_json(messages / f"{entry.name}.json").get("content") == text), None)


class Resumed(Terminal):
    """The terminal of a resumed session, for a message agy may still have queued."""

    def __init__(self, tmux: Tmux, entry: Path | None) -> None:
        super().__init__(tmux)
        self.entry = entry

    def paste(self, pane: str, text: str) -> str:
        """Whoever takes the message out of the queue gives it to the session: agy, at a turn that came first, or this."""
        try:
            if self.entry:
                self.entry.unlink()
                self.entry = None  # it is this one's now, at a second try too
        except FileNotFoundError:
            return ""
        return super().paste(pane, text)


def transcript(conversation: str) -> Path:
    return agy_directory() / "brain" / conversation / LOG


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
    for fd in (proc(pid) / "fd").glob("*"):
        with contextlib.suppress(OSError):  # closed since the glob
            if (file := fd.readlink()).parent == agy_directory() / "presence":
                held.append(file.stem)
    return held
