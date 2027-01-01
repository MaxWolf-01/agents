"""Give a session a message from outside it: store it in the session's mailbox and wake the session if idle."""

import base64
import contextlib
import ctypes
import json
import os
import secrets
import select
import shutil
import sqlite3
import subprocess
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

import mailbox
from base_harness import holding, implementing
from operation_hook import current, session_id
from operation_record import anywhere, by_context, called, copy_with, gone_to, host, is_open, let_go_to, machine_of, record_in, records
from operation_sessions import LiveSession, began, live_sessions, registries

ADAPTER_DEFINES = ("address", "wake")

BODY_MOST = 8000  # characters of a message, which goes with its frame into `mailbox.HOOK_MOST`
FILES_MOST = 1_000_000  # bytes attached to a message, which cross to another machine as one line
BEGINS_WITHIN = 10  # seconds an idle session has to begin a turn on what woke it
# Outcomes of `deliver`: in the session's mailbox, or no way to reach it.
SENT, NO_WAY = 0, 3

# Turn-end hooks (`stop_hook.py` timeout 30 s) run while the session still shows `busy`; a message deposited after
# `record_hook.py` looked would otherwise leave the session idle once those hooks finish.
TURN_END_WAIT = 35.0
# IN_MODIFY | IN_ATTRIB | IN_CLOSE_WRITE | IN_MOVED_FROM | IN_MOVED_TO | IN_CREATE | IN_DELETE | IN_DELETE_SELF | IN_MOVE_SELF | IN_ONLYDIR
_IN_WATCH = 0x2 | 0x4 | 0x8 | 0x40 | 0x80 | 0x100 | 0x200 | 0x400 | 0x800 | 0x1000000


# Why a base harness's own message to the session `to` is refused.
BY_TELL = ("Sessions message each other by mx: `sessions tell --to {to}`, with the message on stdin. It reaches a session on any base harness "
           "and machine, and starts a turn there only with `--wake`. `sessions list --plain` shows who runs here.")


class Unreachable(Exception):
    """Why a session was given no message."""


class NotTaken(str):
    """Why words typed into a session's terminal wait in its input box: they were typed, but not sent."""


@dataclass(frozen=True)
class Recipient:
    """A session to be given a message: what mx keeps of it, the process that has it open here, or both."""

    record: dict | None
    session: LiveSession | None

    @property
    def name(self) -> str:
        return called(self.record) if self.record else self.session.name or self.session.id

    @property
    def id(self) -> str:
        return self.record["id"] if self.record else mailbox.resolve_session(self.session.id)


def tell(recipients: list[Recipient], text: str, sender: str, wake: bool = False, files: tuple[Path, ...] = (), answer: str = "") -> list[str]:
    """Leave each session a message from `sender` in its mailbox, on whichever machine has it, and say of each how it goes on
    from there. A session is told of it at its next turn and opens it when it chooses; with `wake` it has it whole, and at
    once where it is idle or has ended and has a command that starts it.
    `answer` is how to answer it, which ends the message.
    Raises Unreachable before any of them has it, and once all have it where one that ended was to be woken and did not start."""
    if len(text) > BODY_MOST:
        raise Unreachable(f"the message has {len(text)} characters, and at most {BODY_MOST} go in one: put it in a file, and send a short one with `--attach FILE`")
    attached = attachments(files)
    for each in recipients:
        if each.session and not each.session.interactive and holding("sessions", each.session.home).name == "pi":
            raise Unreachable(f"{each.name} cannot be messaged: pi process {each.session.pid} runs without a terminal, where mx gives a session no message")
    sent: list[tuple[Recipient, dict]] = []
    try:
        for each in recipients:
            record = each.record
            if record and record["machine"]["host"] != host() and (at := login_of(record)):
                let_go_to(record["id"], at, record["machine"]["moves"])
            id = f"{time.time_ns()}-{secrets.token_hex(4)}"  # its own for each, since a link to another machine knows a message by it
            subject = text.strip().partition("\n")[0][:80]
            places = "".join(f"\n\nAttached: `{in_home(mailbox.files_of(id) / file['name'])}`" for file in attached)
            message = {"id": id, "from": sender, "to": [one.name for one in recipients], "subject": subject, "body": "".join((text, places, answer and f"\n\n{answer}")),
                       "at": time.time(), "wake": wake, "letter": not wake, "files": attached}
            sent.append((each, message))
            mailbox.deposit(each.id, message)
    except (OSError, sqlite3.Error) as why:
        for each, message in sent:
            mailbox.remove_message(each.id, message["id"])
            shutil.rmtree(mailbox.files_of(message["id"]), ignore_errors=True)
        raise Unreachable(f"nobody was given the message: {why}") from why
    went = [goes_on(each, message) for each, message in sent]
    if not all(ok for ok, _ in went):
        raise Unreachable("\n".join(said for _, said in went))
    return [said for _, said in went]


def login_of(record: dict) -> str:
    """The login on another machine that has the session: the one that said so when asked, else the one whose copy holds it."""
    if login := record.get("login"):
        return login
    return machine_of(copy) if (copy := copy_with(anywhere(record["contexts"][-1]["id"]))) else ""


def attachments(files: tuple[Path, ...]) -> list[dict]:
    """The files as a message carries them."""
    if twice := {file.name for file in files if [other.name for other in files].count(file.name) > 1}:
        raise Unreachable(f"two attached files are called {min(twice)}: give one another name")
    try:
        if (size := sum(file.stat().st_size for file in files)) > FILES_MOST:
            raise Unreachable(f"the attached files have {size} bytes, and at most {FILES_MOST} go with a message: leave them where the session can fetch them, and say where")
        return [{"name": file.name, "base64": base64.b64encode(file.read_bytes()).decode()} for file in files]
    except OSError as why:
        raise Unreachable(f"cannot attach {why.filename}: {why.strerror}") from why


def in_home(path: Path) -> str:
    """The path as it reads on every machine of the user's."""
    return f"~/{path.relative_to(Path.home())}" if path.is_relative_to(Path.home()) else str(path)


def goes_on(to: Recipient, message: dict) -> tuple[bool, str]:
    """Wake the session where the message is to, and say how it is with it now; False where it had to be started and was not."""
    name, record, session, wake = to.name, to.record, to.session, message["wake"]
    if away := gone_to(to.id):
        import crossing  # which imports what this one is part of

        crossing.start_links({away.at})
        return True, f"on its way to {name}, which is on {away.at}" + ("; whether it wakes there is not known here" if wake else "")
    if mailbox.is_stopped():
        return True, f"kept for {name} until `job mail start`, since deliveries are stopped"
    if not session:
        if wake and record["start"]:
            failed = start_again(record)
            return not failed, f"{name} has ended, did not wake, and finds the message when it is resumed: {failed}" if failed else f"{name} was started on it"
        return True, f"{name} has ended, and finds it when it is resumed"
    if not wake:
        return True, f"waits for {name}, which is told of it at its next turn; --wake starts one"
    at = {"base": holding("sessions", session.home).name, "pid": session.pid, "started": began(session.pid), "session": session.id}
    given, why = wake_session(to.id, at, message["body"], message["id"], wait=0, sender=mailbox.sender_of(message))
    if given and session.state not in ("idle", "background"):
        return True, f"{name} was awake, and has it at its next step"
    if given and not (why := kept_from(session)):
        return True, f"woke {name}"
    if not given and not isinstance(why, NotTaken):
        import crossing

        crossing.started("wake", to.id, message["id"], json.dumps(at))  # which waits for a turn that is ending
    return True, f"did not wake {name}, which has it at its next step or prompt: {why}"


def kept_from(session: LiveSession) -> str:
    """Why the session, which was idle until it was woken, began no turn; nothing where it did."""
    deadline = time.monotonic() + BEGINS_WITHIN
    process = {"pid": session.pid, "started": session.began or began(session.pid)}
    with event_watch(_watch_dirs([]), session.pid) as (ifd, fds):
        while True:
            now = _live_entry(process)
            if not now and began(session.pid) is None:
                return "it ended"
            if now and now.state == "waiting":
                return "it waits for its user, who may have to let the message through"
            # A command it left running may have ended, which makes an idle session of one in the background without a turn.
            if now and (now.state == "busy" or (now.changed or 0) > (session.changed or 0) and (session.state, now.state) != ("background", "idle")):
                return ""
            if (left := deadline - time.monotonic()) <= 0 or not select.select(fds, [], [], left)[0]:
                return f"it began no turn within {BEGINS_WITHIN} s"
            drain_inotify(ifd)


def first_prompted(pid: int, seconds: float) -> dict | None:
    """The record of the session in process `pid`, once its first prompt has begun it and its base harness lists the process, so that
    `tell` finds it running. None where the process ends first, or `seconds` pass."""
    deadline = time.monotonic() + seconds
    while True:
        with event_watch(_watch_dirs([]), pid) as (_, fds):  # anew each time, since a base harness makes its registry's directory with its first entry
            entry = next((s for s in live_sessions() if s.pid == pid), None)
            if entry and (record := by_context(entry.id)):
                return record
            if began(pid) is None or (left := deadline - time.monotonic()) <= 0:
                return None
            select.select(fds, [], [], left)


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
    if not address():
        return []
    mailbox.settle()
    return mailbox.letters(mailbox.resolve_session(session_id()), session_id())


def reader() -> dict | None:
    """The process of the session this runs in, whose memory a crash takes; None where nobody goes on with that session."""
    here = json.loads(address() or "{}")
    return {"pid": here["pid"], "began": here["started"]} if here.get("pid") and not here["unattended"] else None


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
