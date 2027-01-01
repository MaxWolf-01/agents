"""Wake an idle Antigravity session, either through `agentapi` (for its original process) or its tmux pane."""

import contextlib
import os
import subprocess

from agy import agy_directory, home
from agy_hook import process, session_id
from agy_sessions import registered
from agy_type import Terminal
from base_harness import Tmux, began, holds, own_tmux, placed, proc, runs
from transcripts import MAIL_CAME

HOLDS = ("agentapi", "ANTIGRAVITY_AGENTAPI_EXE")
WAKE_TIMEOUT = 3.0


def address() -> dict:
    pid, _ = process()
    session = session_id()
    return {"pid": pid, "started": began(pid) if pid else None, "session": session,
            "alone": bool(pid) and open_in(pid) == [session]}


def wake(text: str, address: dict, msg_id: str = "", tmux: Tmux = own_tmux, sender: str = "") -> tuple[bool, str]:
    """Wake an idle agy session once, without waiting.

    Where this runs in the original process, which still holds the session and is idle, `agentapi` wakes it, with MAIL_CAME when `msg_id`
    names a mailbox message, since agy runs PreInvocation, which hands that over, before it writes what `agentapi` sent
    into transcript_full.jsonl. Otherwise, if an idle resumed process sits in a tmux pane with an empty input box, types
    `text` there once, or MAIL_CAME for another's message, which has a `sender`.
    """
    pid, session = int(address.get("pid") or 0), str(address.get("session") or "")
    live_list = list(registered(home()))
    if pid and began(pid) == address.get("started"):
        entry = next((s for s in live_list if s.pid == pid), None)
        if entry and entry.state not in ("idle", "background"):
            return False, f"agy process {pid} is {entry.state}"
        held = open_in(pid)
        to, why = reached(address, held)
        if to and serves(pid, os.environ.get("ANTIGRAVITY_LS_ADDRESS", "")):
            payload = MAIL_CAME if msg_id else text
            if not (err := refused(payload, to, WAKE_TIMEOUT)):
                return True, to
            why = err
        # Fall through to tmux pane wake when agentapi failed or reaches another process, or no presence lock exists (e.g. `--no-server`);
        # only stop early when presence locks exist for other conversations in this process.
        if not to and held:
            return False, why
    for live in live_list:
        if live.id == session and live.interactive and runs(live) and live.state in ("idle", "background"):
            pane = placed(live).pane
            if pane and holds(pane, live.pid, tmux):
                return Terminal(tmux).wake(pane, MAIL_CAME if sender else text)
    return False, f"no idle agy pane holds session {session}"


def serves(pid: int, server: str) -> bool:
    """Whether `agentapi` run here reaches process `pid`. It asks the server that ANTIGRAVITY_LS_ADDRESS names, which a
    command has from the agy it runs in, and that one takes a message for a conversation of any other process, loading
    the conversation itself. True where no `server` is named: `agentapi` then says so."""
    port, held = server.rstrip("/").rpartition(":")[2], set()
    if not port.isdigit():
        return True
    for fd in (proc(pid) / "fd").glob("*"):
        with contextlib.suppress(OSError):  # closed since the glob
            held.add(str(fd.readlink()))
    sockets = [line.split() for table in ("tcp", "tcp6") for line in (proc(pid) / "net" / table).read_text().splitlines()[1:]]
    return any(int(local.rpartition(":")[2], 16) == int(port) and state == "0A" and f"socket:[{inode}]" in held  # 0A: it listens
               for _, local, _, state, _, _, _, _, _, inode, *_ in sockets)


def refused(text: str, to: str, deadline: float) -> str:
    """Give conversation `to` the text through agentapi; why it was not taken, else nothing."""
    try:
        run = subprocess.run([os.environ.get("ANTIGRAVITY_AGENTAPI_EXE") or "agy", "agentapi", "send-message", to, text],
                             capture_output=True, text=True, timeout=max(deadline, 1))
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"agentapi: {e}"
    return f"agentapi: {' '.join((run.stderr or run.stdout).split())}" if run.returncode else ""


def reached(address: dict, held: list[str]) -> tuple[str, str]:
    """The conversation a message to `address` goes to, or none and why, where the process there has the conversations
    `held` open: the session's own, or the one a `/clear` put in its place, where the process had the session's alone
    open. One that serves several sessions may be left with another's."""
    pid, session = address["pid"], address["session"]
    if session in held:
        return session, ""
    if address.get("alone") and len(held) == 1:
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
