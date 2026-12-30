"""Give a session a message from outside it: store it in the session's mailbox and wake the session if idle."""

import contextlib
import ctypes
import json
import os
import secrets
import select
import subprocess
import time
from collections.abc import Iterable, Iterator
from pathlib import Path

import mailbox
from base_harness import holding, implementing
from operation_hook import current, session_id
from operation_record import anywhere, by_context, called, copy_with, gone_to, host, is_open, let_go_to, machine_of, record_in, records
from operation_sessions import LiveSession, began, live_sessions, registries

ADAPTER_DEFINES = ("address", "wake", "LETTERS")
# LETTERS says whether its sessions are told of the letters in their mailbox, and open them themselves; any other session is given each message whole.

# Outcomes of `deliver`: in the session's mailbox, or no way to reach it.
SENT, NO_WAY = 0, 3

# Turn-end hooks (`stop_hook.py` timeout 30 s) run while the session still shows `busy`; a message deposited after
# `record_hook.py` looked would otherwise leave the session idle once those hooks finish.
TURN_END_WAIT = 35.0
# IN_MODIFY | IN_ATTRIB | IN_CLOSE_WRITE | IN_MOVED_FROM | IN_MOVED_TO | IN_CREATE | IN_DELETE | IN_DELETE_SELF | IN_MOVE_SELF | IN_ONLYDIR
_IN_WATCH = 0x2 | 0x4 | 0x8 | 0x40 | 0x80 | 0x100 | 0x200 | 0x400 | 0x800 | 0x1000000


class Unreachable(Exception):
    """Why a session was given no message."""


class NotTaken(str):
    """Why words typed into a session's terminal wait in its input box: they were typed, but not sent."""


def tell(record: dict | None, session: LiveSession | None, text: str, sender: str, wake: bool) -> str:
    """Leave a session a message from `sender` in its mailbox, on whichever machine has it, and say how it goes on from
    there. `session` is the process that has it open here, `record` what mx keeps of it, and one of the two may be missing.
    Without `wake`, a session that is told of its letters opens it when it chooses. Any other has it at once, or as soon as
    it can. A `wake` also starts a session that has ended and has a command for it. Raises Unreachable where nobody would read it."""
    adapter = holding("sessions", session.home) if session else next(a for a in implementing("send") if a.name == record["contexts"][-1]["harness"])
    name = called(record) if record else session.name or session.id
    if session and adapter.name == "pi" and not session.interactive:
        raise Unreachable(f"pi process {session.pid} runs without a terminal, where mx gives a session no message")
    if record and record["machine"]["host"] != host() and (copy := copy_with(anywhere(record["contexts"][-1]["id"]))):
        let_go_to(record["id"], machine_of(copy), record["machine"]["moves"])
    target = record["id"] if record else mailbox.resolve_session(session.id)
    letter = adapter.LETTERS and not wake
    message = {"id": f"{time.time_ns()}-{secrets.token_hex(4)}", "from": sender, "subject": text.strip().partition("\n")[0][:80], "body": text, "at": time.time(),
               "wake": not letter, "letter": letter}
    mailbox.deposit(target, message)
    if away := gone_to(target):
        import crossing  # which imports what this one is part of

        crossing.start_links({away.at})
        return f"on its way to {name}, which is on {away.at}"
    if mailbox.is_stopped():
        return f"kept for {name} until `job mail start`, since deliveries are stopped"
    if not session:
        if wake and record["start"]:
            if failed := start_again(record):
                raise Unreachable(f"it has ended, and finds the message when it is resumed: {failed}")
            return f"{name} was started on it"
        return f"{name} has ended, and finds it when it is resumed"
    if letter:
        return f"waits for {name}, which is told of it at its next turn; --wake starts one"
    at = {"base": adapter.name, "pid": session.pid, "started": began(session.pid), "session": session.id}
    given, why = wake_session(target, at, text, message["id"], wait=0, sender=sender)
    if given:
        return f"{name} has it"
    import crossing

    crossing.started("wake", target, message["id"], json.dumps(at))  # which waits for a turn that is ending
    return f"{name} has it at its next step or prompt: {why}"


def wake_for(session: str, msg: dict, address: dict | None = None, wait: float = TURN_END_WAIT) -> tuple[bool, str]:
    """Wake a session on this machine for a message in its mailbox, as `wake_session`. One that has ended and has a command
    that starts it is started, but for no job's end."""
    sender, record = mailbox.sender_of(msg), by_context(session)
    if sender and record and record["start"] and not is_open(record):
        failed = start_again(record)
        return not failed, failed
    return wake_session(session, address, msg["body"], msg["id"], wait=wait, sender=sender)


def start_again(record: dict) -> str:
    """Start a session that has ended by the command its record holds; why it did not start, else nothing."""
    code = subprocess.run(record["start"], stdin=subprocess.DEVNULL, check=False).returncode
    return f"{' '.join(record['start'])} exited {code}" if code else ""


def letters() -> list[tuple[Path, dict]]:
    """The letters that the session this process runs in has not opened, oldest first."""
    return mailbox.letters(mailbox.resolve_session(session_id()), session_id()) if address() else []


def address() -> str:
    """Where a message reaches the session this process runs in, from now until the session ends: one line, for
    `deliver`. Empty outside a session."""
    adapter = current()
    if not adapter.present():
        return ""
    unattended = bool(os.environ.get("MX_SPAWNED")) or adapter.print_mode()
    return json.dumps({"base": adapter.name, "unattended": unattended, **adapter.address()})


def is_at(to: str) -> bool:
    """Whether the session this process runs in is the one at the address `to`: a resume gives it another process, a
    `/clear` or a handoff another context id. Of a process that had several sessions open, the id alone tells."""
    mine, theirs = json.loads(address() or "{}"), json.loads(to)
    if not mine:
        return False
    my_rec = by_context(mine["session"]) if mine.get("session") else None
    their_rec = by_context(theirs["session"]) if theirs.get("session") else None
    if my_rec and their_rec and my_rec["id"] == their_rec["id"]:
        return True
    if mine["base"] != theirs["base"]:
        return False
    same_process = mine["pid"] and all(mine[key] == theirs[key] for key in ("pid", "started"))
    return mine["session"] == theirs["session"] or bool(same_process and mine.get("alone", True) and theirs.get("alone", True))


def reads(fd: int) -> bool:
    """Whether the session this process runs in is given what is written to `fd`, as a command's output: its base harness
    has the same file or pipe open, or the other end of the terminal."""
    own, ours = Path(f"/proc/{json.loads(address())['pid']}"), os.fstat(fd)
    if os.path.samestat(ours, os.stat(os.devnull)):
        return False
    terminal = f"tty-index:\t{os.path.basename(os.ttyname(fd))}\n" if os.isatty(fd) else None
    for entry in (own / "fd").glob("*"):
        with contextlib.suppress(OSError):  # closed since the glob
            if terminal in (own / "fdinfo" / entry.name).read_text() if terminal else os.path.samestat(entry.stat(), ours):
                return True
    return False


def _resolve_target(session_id: str, fallback_address: dict | None) -> tuple[object | None, dict | None]:
    rec = record_in(records(), session_id)
    if rec and is_open(rec):
        held = rec["held"]
        harness_name = next((c["harness"] for c in reversed(rec["contexts"]) if c["id"] == held["context"]), "")
        adapter = next((a for a in implementing("send") if a.name == harness_name), None)
        if adapter is not None:
            current_addr: dict = {
                "pid": held["pid"], "started": held["began"], "session": held["context"], "pane": held["pane"], "alone": True,
            }
            if fallback_address and fallback_address.get("base") == harness_name and fallback_address.get("pid") == held["pid"]:
                current_addr = fallback_address | current_addr
            return adapter, current_addr
    if fallback_address:
        base = fallback_address.get("base")
        adapter = next((a for a in implementing("send") if a.name == base), None)
        if adapter is not None:
            return adapter, fallback_address
    return None, None


def _live_entry(addr: dict) -> LiveSession | None:
    pid, started, ctx = int(addr.get("pid") or 0), addr.get("started"), str(addr.get("session") or "")
    live = live_sessions()
    if pid and (now_began := began(pid)) is not None and (not started or now_began == started):
        if entry := next((s for s in live if s.pid == pid), None):
            return entry
    return next((s for s in live if ctx and s.id == ctx), None)


def _watch_dirs(mail_folders: list[Path]) -> list[Path]:
    dirs: list[Path] = [records(), mailbox.mail_root()]
    for reg in registries():
        dirs.append(reg if reg.is_dir() else reg.parent)
    dirs.extend(mail_folders)
    return [d for d in dict.fromkeys(dirs) if d.is_dir()]


def _inotify_init(libc: ctypes.CDLL) -> int:
    return int(libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC))


@contextlib.contextmanager
def event_watch(dirs: Iterable[Path], pid: int) -> Iterator[tuple[int, list[int]]]:
    """Watch `dirs` with inotify and `pid` with pidfd; yields `(inotify_fd, selectable_fds)`."""
    libc = ctypes.CDLL(None, use_errno=True)
    ifd = _inotify_init(libc)
    fds: list[int] = []
    try:
        if ifd >= 0:
            fds.append(ifd)
            for directory in dict.fromkeys(dirs):
                libc.inotify_add_watch(ifd, os.fsencode(directory), _IN_WATCH)
        if pid > 0:
            with contextlib.suppress(OSError):
                fds.append(os.pidfd_open(pid))
        yield ifd, fds
    finally:
        for fd in fds:
            os.close(fd)


def drain_inotify(fd: int) -> None:
    with contextlib.suppress(OSError):  # it is empty, or there is none
        while True:
            os.read(fd, 65536)


def _woken(adapter: object, text: str, addr: dict, msg_id: str, by: float, sender: str) -> tuple[bool, str]:
    """The adapter's `wake`, asked again until the monotonic clock reads `by` where tmux gives no answer in time, as on a
    loaded machine. Whether anything was typed by then is the adapter's to say, with a NotTaken."""
    while True:
        try:
            return adapter.wake(text, addr, msg_id, sender=sender)
        except subprocess.TimeoutExpired as slow:
            if time.monotonic() >= by:
                return False, f"tmux gave no answer: {slow}"


def _wait_and_wake(
    session_id: str,
    fallback_address: dict | None,
    fallback_ctx: str,
    text: str,
    msg_id: str,
    pid: int,
    last_why: str,
    deadline: float,
    sender: str = "",
) -> tuple[bool, str]:
    """Wait on kernel events for a busy or starting session to go idle or remove `msg_id`, until the monotonic clock
    reads `deadline`."""
    mail_folders = mailbox.mailboxes_for(session_id, fallback_ctx)
    with event_watch(_watch_dirs(mail_folders), pid) as (ifd, fds):
        if not fds:
            return False, last_why
        while True:
            if mailbox.is_stopped():
                return False, "deliveries stopped"
            if msg_id and not mailbox.has_message(session_id, msg_id, fallback_ctx, folders=mail_folders):
                return False, "already delivered"
            adapter, addr = _resolve_target(session_id, fallback_address)
            if adapter is None or addr is None:
                return False, "session is closed"
            entry = _live_entry(addr)
            if entry is None:
                return False, last_why
            if entry.state in ("idle", "background"):
                if msg_id and not mailbox.is_unread(session_id, msg_id, fallback_ctx):
                    return False, "already delivered"
                return _woken(adapter, text, addr, msg_id, deadline, sender)
            if entry.state not in ("busy", "starting"):
                return False, f"session is {entry.state}"
            left = deadline - time.monotonic()
            if left <= 0:
                return False, last_why
            if not select.select(fds, [], [], left)[0]:
                return False, last_why
            drain_inotify(ifd)


def wake_session(
    session_id: str,
    fallback_address: dict | None,
    text: str,
    msg_id: str = "",
    *,
    wait: float = TURN_END_WAIT,
    sender: str = "",
) -> tuple[bool, str]:
    """Wake an idle session on this machine once, or wait for a busy/starting session through its turn-end hook gap.

    Where a session record says which base harness and process currently holds the session (including after a `/clear`,
    resume or handoff), that adapter wakes it; otherwise falls back to `fallback_address`. Skips waking when `msg_id`
    is no longer unread in the session's mailbox or already stands in its transcript. When the session is `busy` or
    `starting`, waits on kernel events (inotify + pidfd) until it becomes idle, reads the message, exits, or `wait`
    seconds pass. A `sender` is named to the session, which the message itself does not.
    """
    if away := gone_to(mailbox.resolve_session(session_id)):
        return False, f"the session is on {away.at}"
    fallback_ctx = str(fallback_address.get("session") or "") if fallback_address else ""
    if msg_id and not mailbox.is_unread(session_id, msg_id, fallback_ctx):
        return False, "already delivered"
    adapter, addr = _resolve_target(session_id, fallback_address)
    if adapter is None or addr is None:
        return False, "session is closed"
    deadline = time.monotonic() + wait
    ok, why = _woken(adapter, text, addr, msg_id, deadline, sender)
    if ok or wait <= 0 or isinstance(why, NotTaken):  # a second try could type it twice
        return ok, why
    entry = _live_entry(addr)
    if entry is None or entry.state not in ("busy", "starting", "idle", "background"):
        return False, why
    return _wait_and_wake(session_id, fallback_address, fallback_ctx, text, msg_id, entry.pid, why, deadline, sender)


def deliver(
    text: str,
    address: str,
    sender: str = "",
    subject: str = "",
    *,
    msg_id: str = "",
    about: str = "",
    job_dir: Path | None = None,
    wake: bool = True,
) -> tuple[int, str]:
    """Store a message in the mailbox of the session at `address`, and wake the session (`wake_session`, which can wait)."""
    to = json.loads(address)
    base, unattended = to.get("base", ""), to.get("unattended", False)
    if unattended and (not (live_began := began(int(to.get("pid") or 0))) or live_began != to.get("started")):
        return NO_WAY, f"process {to.get('pid')} has ended, and nobody resumes an unattended session"
    if base == "pi" and not to.get("terminal", True):
        return NO_WAY, f"pi process {to.get('pid')} runs without a terminal, where mx gives a session no message"
    raw_session = str(to.get("session") or "")
    target = mailbox.resolve_session(raw_session)
    if not target:
        return NO_WAY, "no session id in address"
    if not msg_id:
        if sender.startswith("job "):
            job_name = sender.removeprefix("job ")
            meta = mailbox.parse_meta((job_dir or mailbox.jobs_root() / job_name) / "meta")
            jid = mailbox.job_id_for(job_name, meta) if meta else f"legacy-{job_name}"
            msg_id = f"{jid}:remind:{time.time_ns()}" if "is still running" in text or "is still running" in subject else jid
        else:
            msg_id = f"{time.time_ns()}-{secrets.token_hex(4)}"
    if not about and sender.startswith("job "):
        about = f"job:{mailbox.job_id_of(msg_id)}"
    at = time.time()
    message = {"id": msg_id, "about": about, "from": sender, "subject": subject, "body": text, "at": at, "wake": wake}
    if job_dir is not None and not mailbox.is_reminder(msg_id):
        claimed, reason = mailbox.deliver_job_end(job_dir, target, message, at, raw_session=raw_session)
        if not claimed:
            return SENT, reason
    else:
        mailbox.deposit(target, message)
    if away := gone_to(target):
        import crossing  # which imports what this one is part of

        crossing.start_links({away.at})
        return SENT, f"kept here until {away.at}, which has session {target}, has it"
    if wake and not mailbox.is_stopped():
        wake_session(target, to, text, msg_id, sender=mailbox.sender_of(message))
    return SENT, f"the mailbox of session {target}"
