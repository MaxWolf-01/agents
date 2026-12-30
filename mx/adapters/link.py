#!/usr/bin/env python3
"""Hold the link to another machine for as long as either owes the other a job's end or a session's mail (`crossing.py`).

Usage:
    link.py keep MACHINE             dial MACHINE over ssh, and again after a lost line, until nothing is owed
    link.py serve MACHINE            the other end of it, which `keep` starts there: MACHINE is the one that dialled
    link.py asks MACHINE [--start [JOB]]   have MACHINE know which session asks it for a job, and print that session's address;
                                     with --start hold the link now, and JOB is one the session waits for from now
    link.py wake SESSION MESSAGE [ADDRESS]   wake the session for a message in its mailbox, at ADDRESS where mx has no record of it

One process a machine holds the link to another, whichever of the two dialled, by a lock on `links/peers/<machine>`.
That file says {"pid", "began", "state", "since", "why"}, whose states `job mail --help` lists.
`asks` prints nothing outside a session, and for one that no message reaches later.

What starts one: whatever writes down that something is owed, and mx's hooks, as after a restart.
"""

import contextlib
import fcntl
import json
import os
import select
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import base_harness  # noqa: E402
import crossing  # noqa: E402
import mailbox  # noqa: E402
from operation_send import drain_inotify, event_watch  # noqa: E402

THERE = Path(__file__).resolve().parents[1] / "job" / "there.sh"
SSH = ["ssh", "-T", "-a", "-oBatchMode=yes", "-oConnectTimeout=5", "-oStrictHostKeyChecking=accept-new"]
MARK = b"job answers"  # what there.sh prints before the other end's first line
USAGE = 64  # with which a `job` that knows no link ends

# Clocks, each for what no event tells: that a line is dead, and that a machine out of reach is back.
PING = 60  # seconds between two signs of life
DEAD = 150  # seconds without one after which the line is lost
HELLO = 30  # seconds the other end has to say its first line
RETRY = (1, 2, 4, 8, 15, 30, 60)  # seconds between two tries
SELDOM = 300  # seconds between two tries of one whose silence has been told, or whose mx knows no link
SLEPT = 5  # seconds the machine was suspended for that end a line


def slept() -> float:
    """Seconds this machine has been suspended for since it started: `time.monotonic` leaves them out."""
    return time.clock_gettime(time.CLOCK_BOOTTIME) - time.clock_gettime(time.CLOCK_MONOTONIC)


def wake(session: str, message: str) -> None:
    crossing.started("wake", session, message)


# ---- one process a peer ----------------------------------------------------------


class Hold:
    """The lock on the link to a peer, and what this process says of it."""

    def __init__(self, peer: str):
        self.peer = peer
        path = crossing.link_file(peer)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.file = path.open("a+")

    def taken(self, wait: bool = False) -> bool:
        try:
            fcntl.flock(self.file, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            return False
        return True

    def says(self, state: str, why: str = "") -> None:
        said = {"pid": os.getpid(), "began": base_harness.began(os.getpid()), "state": state, "since": time.time(), "why": why}
        self.file.seek(0)
        self.file.truncate()
        self.file.write(json.dumps(said))
        self.file.flush()

    def tell(self, sign: signal.Signals) -> None:
        if holder := crossing.link_state(self.peer):
            with contextlib.suppress(ProcessLookupError):
                os.kill(holder["pid"], sign)

    def free(self) -> None:
        fcntl.flock(self.file, fcntl.LOCK_UN)

    @contextlib.contextmanager
    def says_what_breaks(self) -> Iterator[None]:
        try:
            yield
        except Exception as why:  # nobody reads this process's stderr
            self.says("broken", f"{type(why).__name__}: {why}")
            raise


# ---- the talk, the same at both ends -----------------------------------------------


def talk(side: crossing.Side, read: int, say: Callable[[str], None], dialled: bool, opened: Callable[[], None] = lambda: None) -> str:
    """Say what is owed and hear what comes, until neither end owes anything ("done"), or the line is lost ("lost")."""
    heard_at = said_at = time.monotonic()
    asleep, begun, unread, others = slept(), not dialled, b"", set()
    runners: dict[int, int] = {}

    def tell(lines: list[dict]) -> None:
        nonlocal said_at
        for line in lines:
            say(json.dumps(line) + "\n")
            said_at = time.monotonic()

    with event_watch([], 0) as (notices, watched):  # `watched` is empty where the user has no more to spare
        try:
            tell([{"hello": {}}] if not dialled else [])
            while True:
                if begun:
                    watch(notices)
                    tell(side.look())
                    follow(runners, side.pids)
                    if fresh := set(crossing.owed()) - {side.peer} - others:  # a session heard of on a third machine
                        others |= fresh
                        crossing.start_links(fresh)
                    if dialled and mailbox.is_stopped():
                        return "done"
                    if dialled and side.owes is False and not side.peer_owes:
                        tell([{"bye": {}}])
                        side.peer_owes = True  # until the other end says so once more
                due = min(said_at + PING, heard_at + (DEAD if begun else HELLO)) - time.monotonic()
                ready = select.select([read, *watched, *runners.values()], [], [], max(0, due))[0]
                now = time.monotonic()
                if slept() - asleep > SLEPT or now - heard_at >= (DEAD if begun else HELLO):
                    return "lost"
                if notices in ready:
                    drain_inotify(notices)
                if now - said_at >= PING and begun:
                    tell([{"ping": {}}])
                if read not in ready:
                    continue
                if not (part := os.read(read, 65536)):
                    return "lost"
                *lines, unread = (unread + part).split(b"\n")
                heard_at = now
                if begun:
                    crossing.heard(side.peer)
                for raw in lines:
                    line = parsed(raw)
                    if not begun:
                        if begun := "hello" in line:
                            opened()
                    elif "bye" in line:
                        if dialled:
                            return "done"
                        if mailbox.is_stopped() or not crossing.owed().get(side.peer):
                            tell([{"bye": {}}])
                            return "done"
                        side.owes = None  # said once more at the next look
                    elif line:
                        tell(side.hear(line))
        except (BrokenPipeError, ConnectionResetError):
            return "lost"
        finally:
            follow(runners, set())


def parsed(raw: bytes) -> dict:
    """A line of the other end; nothing for what a login prints before it, and for one cut short."""
    with contextlib.suppress(ValueError):
        line = json.loads(raw)
        if isinstance(line, dict) and len(line) == 1:
            return line
    return {}


def watch(notices: int) -> None:
    """Be told of a change to anything `crossing.owed` reads but a runner's end."""
    import ctypes

    sessions, links = base_harness.records(), base_harness.state() / "links"
    places = [sessions, sessions / "away", sessions / "claims", links / "jobs", mailbox.mail_root(), mailbox.out_root()]
    for place in places:
        place.mkdir(parents=True, exist_ok=True)
    libc = ctypes.CDLL(None)
    for place in (*places, *(folder for folder in mailbox.boxes() if folder.parent == mailbox.out_root())):
        # IN_MOVED_TO | IN_CREATE | IN_DELETE
        libc.inotify_add_watch(notices, os.fsencode(place), 0x80 | 0x100 | 0x200)


def follow(runners: dict[int, int], pids: set[int]) -> None:
    """Have a descriptor of each of these processes, readable once it has ended."""
    for pid in runners.keys() - pids:
        os.close(runners.pop(pid))
    for pid in pids - runners.keys():
        with contextlib.suppress(OSError):  # it has ended, which the next look sees
            runners[pid] = os.pidfd_open(pid)


# ---- the end that dials -------------------------------------------------------------


def keep(peer: str) -> None:
    hold = Hold(peer)
    if not hold.taken():
        return hold.tell(signal.SIGUSR1)  # it may be waiting to try again
    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGUSR1})
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    with hold.says_what_breaks():
        while True:
            dials(hold, peer)
            hold.free()
            # What was written down before the lock was let go of found it taken.
            if mailbox.is_stopped() or peer not in crossing.owed() or not hold.taken():
                return


def owes_still(peer: str) -> bool:
    crossing.forget_old(time.time())
    return peer in crossing.owed()


def dials(hold: Hold, peer: str) -> None:
    silent, tries = 0.0, 0
    while not mailbox.is_stopped() and owes_still(peer):
        hold.says("dialing", "" if not tries else crossing.link_state(peer).get("why", ""))
        began, asleep = time.monotonic(), slept()
        end, why = dialled(hold, peer)
        if end == "done":
            return
        if end != "silent":
            silent = 0.0
            crossing.heard(peer)
        elif slept() - asleep <= SLEPT and silent + time.monotonic() - began >= crossing.UNANSWERED:
            crossing.tell_unanswered(peer, wake)
        if time.monotonic() - began >= PING:
            tries = 0
        pause = SELDOM if end == "old" or silent >= crossing.SILENT else RETRY[min(tries, len(RETRY) - 1)]
        tries += 1
        hold.says("old" if end == "old" else "waiting", why)
        signal.sigtimedwait({signal.SIGUSR1}, pause)
        if slept() - asleep > SLEPT:
            silent = 0.0  # its network may take a moment to be back
        elif end == "silent":
            silent += time.monotonic() - began
            if silent >= crossing.SILENT:
                crossing.tell_silent(peer, wake)


def dialled(hold: Hold, peer: str) -> tuple[str, str]:
    """One connection: how it ended, "done", "lost" once it had stood, "busy" or "old" where the machine answered and
    took none, "silent" where nothing answered; and why."""
    inner = ["bash", "-c", THERE.read_text() + 'exec "$job" __link serve "$1"', "job", base_harness.machine()]
    complaints = tempfile.TemporaryFile()  # no pipe: a proxy that ssh started can hold that open after ssh is gone
    child = subprocess.Popen([*SSH, peer, shlex.join(inner)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=complaints)
    stood = []

    def say(text: str) -> None:
        child.stdin.write(text.encode())
        child.stdin.flush()

    def opened() -> None:
        stood.append(True)
        hold.says("linked")

    try:
        end = talk(crossing.Side(peer, wake), child.stdout.fileno(), say, True, opened)
    finally:
        with contextlib.suppress(OSError):
            child.stdin.close()
        if not stood or sys.exc_info()[0]:
            with contextlib.suppress(subprocess.TimeoutExpired):
                child.wait(1)
        child.kill()
        child.wait()
        with complaints:
            complaints.seek(0)
            said = complaints.read()
    if end == "done" or stood:
        return end, ""
    reached, _, after = said.partition(MARK + b"\n")
    if len(said) == len(reached):
        return "silent", (said.decode(errors="replace").strip().splitlines() or ["no answer"])[-1]
    return ("old", "its mx knows no link yet") if child.returncode == USAGE else ("busy", after.decode(errors="replace").strip())


# ---- the end that is dialled ----------------------------------------------------------


def serve(peer: str) -> None:
    hold = Hold(peer)
    if not hold.taken():
        # Where each dials the other at once, the line of the machine first by name stands.
        if crossing.link_state(peer).get("state") == "dialing" and base_harness.machine() < peer:
            sys.exit("it is dialling this machine itself")
        hold.tell(signal.SIGTERM)
        with base_harness.within(10):
            hold.taken(wait=True)
    signal.signal(signal.SIGUSR1, signal.SIG_IGN)  # with which `keep` has a holder that waits try again
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    signal.signal(signal.SIGHUP, lambda *_: sys.exit(0))
    hold.says("linked")

    def say(text: str) -> None:
        sys.stdout.write(text)
        sys.stdout.flush()

    try:
        with hold.says_what_breaks():
            talk(crossing.Side(peer, wake), sys.stdin.fileno(), say, False)
    finally:
        hold.free()
        crossing.start_links({peer})


# ---- the session that asks ---------------------------------------------------------------


def asks(peer: str, start: bool, job: str = "") -> None:
    address = json.loads(base_harness.address() or "{}")
    if not address or address["unattended"] or not address.get("terminal", True) or base_harness.off():
        return
    if not (record := base_harness.by_context(address["session"])) or not base_harness.is_here(record["id"]):
        return
    moves = record["machine"]["moves"]
    base_harness.claim(record["id"], peer, moves)
    if job:
        crossing.asked_for(record["id"], peer, job)
    if start:
        crossing.start_links({peer})
    print(json.dumps(address | {"session": record["id"], "machine": base_harness.machine(), "moves": moves}))


def wakes(session: str, message: str, address: str = "null") -> None:
    folders = mailbox.mailboxes_for(session)
    if body := next((msg["body"] for _, msg in mailbox.list_messages(folders) if msg["id"] == message), ""):
        base_harness.wake_session(session, json.loads(address), body, message)


def main(args: list[str]) -> None:
    match args:
        case ["keep", peer]:
            keep(peer)
        case ["serve", peer]:
            serve(peer)
        case ["asks", peer]:
            asks(peer, False)
        case ["asks", peer, "--start", *job] if len(job) < 2:
            asks(peer, True, *job)
        case ["wake", session, message, *at]:
            wakes(session, message, *at)
        case _:
            print(__doc__.strip(), file=sys.stdout if args in (["--help"], ["-h"]) else sys.stderr)
            sys.exit(0 if args in (["--help"], ["-h"]) else USAGE)


if __name__ == "__main__":
    main(sys.argv[1:])
