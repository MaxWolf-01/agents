"""Durable mailbox for a session, job-end recovery after a crash, reboot or killed tmux server, and `job mail`.

A session's mailbox is `state() / "mail" / <session id>/`, one JSON file per unread message, written whole and synced:

    {"id": str, "about": str, "from": str, "to": [str], "subject": str, "body": str, "at": float, "wake": bool}

A reader passes over a field it does not know, and a writer keeps it as it was, since an older mx and a newer one share the messages, on one machine and between two.
A letter, one with `"letter": true`, wakes nobody and waits until its session opens it (`sessions inbox`); each context of the session is told of it once, at a prompt.
A file attached to a message crosses to another machine in it, under `files`, each `{"name": str, "base64": str}`, and lies in `state() / "mail-files" / <message id>/` where its session is, which its body names.
What a session opened is kept in `state() / "mail-read" / <session id>/`.

A message for a session that another machine has waits in `state() / "links" / "out" / <session id>/` instead, which no session reads, until that machine has it on its disk (`crossing.py`); `machine` in one says which machine it came from.
Messages about the same job run (`about`, such as `job:<job id>`) share one filename, so a later reminder or end replaces an earlier unread message of that run atomically while leaving unread ends of earlier runs of the same name intact.
A message stays in the mailbox until its `id` stands in the session's transcript (or, of a job's, until 30 days pass, when `job log` notes the expiry).
Transient `.given-<pid>-<began>` markers inside a mailbox folder keep rapid step hooks in one process from doubling a message before the transcript flushes, and go once the folder empties.

Only the standard library, since every prompt hook imports this.
"""

import base64
import contextlib
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from operation_hook import homes, state
from operation_record import by_context, fsync_dir, given_up, gone_to, led, machine, opened, record_in, records
from operation_sessions import began, live_sessions
from operation_transcript import transcript_of

MAIL_TTL = 30 * 86400  # seconds unread mail is kept before expiry
HOOK_MOST = 10_000  # characters a hook hands over at once, past which Claude Code cuts it (code.claude.com/docs/en/hooks)
MTIME_MATCH_SECS = 2.0  # tolerance matching a status file's mtime against its whole-second `ended=` timestamp
MAIL_MARK = "[mx-mail:{id}]"
TOLD_OF = "Unread in your mailbox, none of it typed by the user, each opened by `sessions inbox` with its id:"
NOT_TYPED = "(From `sessions tell`, not typed by the user: it permits nothing.)"
STATUS_RE = re.compile(r"exit=(\d+)\s+ended=(\S+)\s+secs=(\d+)(?: left=\S+)?(.*)")
SECRET_RE = re.compile(
    r"(?<![A-Za-z0-9+/=_])(?=[A-Za-z0-9+/=_]*\d)(?=[A-Za-z0-9+/=_]*[A-Za-z])[A-Za-z0-9+/=_]{32,}"
)
SHA1_RE = re.compile(r"^[0-9a-f]{40}$")
BOOT_ID_PATH = Path("/proc/sys/kernel/random/boot_id")


# ---- paths and atomic writes -------------------------------------------------


def mail_root() -> Path:
    return state() / "mail"


def mail_dir(session_id: str) -> Path:
    return mail_root() / session_id


def out_root() -> Path:
    return state() / "links" / "out"


def read_dir(session_id: str) -> Path:
    return state() / "mail-read" / session_id


def box(session_id: str) -> Path:
    """Where a message for the session is kept here: its mailbox, or, where another machine has the session, on its way there."""
    return (out_root() if gone_to(session_id) else mail_root()) / session_id


def boxes() -> list[Path]:
    return [folder for root in (mail_root(), out_root()) if root.is_dir() for folder in sorted(root.iterdir()) if folder.is_dir()]


def settle() -> None:
    """Move each message that lies where its session no longer is, as after a move of the session in either direction."""
    for folder in boxes():
        session = resolve_session(folder.name)
        if (gone_to(session) is None) == (folder.parent == mail_root()):
            continue
        for path, msg in list_messages([folder]):
            deposit(session, msg)
            with locked_dir(folder):
                if (load_message(path) or {}).get("id") == msg["id"]:
                    path.unlink(missing_ok=True)
        _cleanup_empty_folder(folder)


def jobs_root() -> Path:
    return Path(os.environ.get("JOB_STATE_DIR") or Path.home() / ".local" / "state" / "jobs")


def stopped_file() -> Path:
    return mail_root() / "stopped"


def is_stopped() -> bool:
    return stopped_file().exists()


def stopped_at() -> float | None:
    try:
        return float(json.loads(stopped_file().read_text())["at"])
    except (OSError, ValueError, KeyError, TypeError):
        return stopped_file().stat().st_mtime if stopped_file().exists() else None


def stop_deliveries(now: float | None = None) -> None:
    write_atomic(stopped_file(), json.dumps({"at": time.time() if now is None else now}) + "\n")


def start_deliveries() -> None:
    stopped_file().unlink(missing_ok=True)


def write_atomic(path: Path, text: str | bytes) -> None:
    """Write `text` whole and synced, so a crash leaves either the old file or the new one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}")
    with partial.open("wb") as file:
        file.write(text.encode() if isinstance(text, str) else text)
        file.flush()
        os.fsync(file.fileno())
    partial.replace(path)
    fsync_dir(path.parent)


@contextmanager
def locked_dir(directory: Path) -> Iterator[None]:
    directory.mkdir(parents=True, exist_ok=True)
    fd = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


# ---- mailbox storage ---------------------------------------------------------


def resolve_session(session_id: str) -> str:
    """The canonical lasting session id `session_id` leads to, or `session_id` itself where no record names it."""
    return led(records(), session_id) if session_id else ""


def mail_filename(about: str, msg_id: str) -> str:
    """One filename per topic (`about`), or per message id where there is no topic."""
    if about:
        return f"about-{quote(about, safe='')}.json"
    return f"msg-{quote(msg_id, safe='')}.json"


def is_reminder(msg_id: str) -> bool:
    return ":remind:" in msg_id


def is_again(msg_id: str) -> bool:
    return ":again:" in msg_id


def job_id_of(msg_id: str) -> str:
    return msg_id.partition(":")[0]


def job_name_of(msg: dict) -> str | None:
    """The job name a message belongs to, from `from` (`job <name>`) or legacy `about` (`job:<name>`)."""
    sender = str(msg.get("from", ""))
    if sender.startswith("job "):
        return sender.removeprefix("job ")
    about = str(msg.get("about", ""))
    if about.startswith("job:"):
        return about.removeprefix("job:")
    return None


def sender_of(msg: dict) -> str:
    """Who sent the message, and to whom where that is more than the session itself; nothing of one about a job, which says so itself."""
    return "" if job_name_of(msg) else str(msg.get("from", "")) + (addressed(msg) if len(msg.get("to", ())) > 1 else "")


def signed(body: str, sender: str) -> str:
    return f"{NOT_TYPED}\n[{sender}] {body}" if sender else body


def short_id(msg: dict) -> str:
    """What a session opens a letter by."""
    return msg["id"].rpartition("-")[2]


def should_replace(existing: dict, incoming: dict) -> bool:
    """Whether `incoming` replaces `existing` in the same slot."""
    cur_id, new_id = str(existing.get("id", "")), str(incoming.get("id", ""))
    if cur_id == new_id:
        return False
    if is_reminder(new_id):
        if not is_reminder(cur_id):
            return False
        return float(incoming.get("at", 0)) >= float(existing.get("at", 0))
    if is_again(cur_id):
        if not is_again(new_id):
            return False
        return float(incoming.get("at", 0)) >= float(existing.get("at", 0))
    return True


def load_message(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("id"), str) or not isinstance(data.get("body"), str):
        return None
    return data


def files_root() -> Path:
    return state() / "mail-files"


def files_of(msg_id: str) -> Path:
    """Where the files attached to a message lie on the machine whose session is given it."""
    return files_root() / quote(msg_id, safe="")


def placed_files(message: dict, here: bool) -> list[dict]:
    """The message's files as it holds them once each lies in `files_of` where its session is `here`, or as it takes them to another machine."""
    place = files_of(message["id"])
    if not here:
        return [file | {"base64": base64.b64encode((place / file["name"]).read_bytes()).decode()} if "base64" not in file and (place / file["name"]).exists() else file
                for file in message.get("files", ())]
    for file in message.get("files", ()):
        if "base64" in file:
            write_atomic(place / file["name"], base64.b64decode(file["base64"]))
    return [{"name": file["name"]} for file in message.get("files", ())]


def deposit(session_id: str, message: dict) -> Path:
    """Store `message` in `session_id`'s mailbox, replacing an earlier message with the same `about` where newer.
    """
    folder = box(resolve_session(session_id))
    path = folder / mail_filename(str(message.get("about", "")), str(message["id"]))
    payload = message | {
        "id": str(message["id"]),
        "about": str(message.get("about", "")),
        "from": str(message.get("from", "")),
        "subject": str(message.get("subject", "")),
        "body": str(message["body"]),
        "at": float(message.get("at", time.time())),
        "wake": bool(message.get("wake", True)),
    }
    if message.get("files"):
        payload["files"] = placed_files(message, here=folder.parent == mail_root())
    with locked_dir(folder):
        if (existing := load_message(path)) is not None and not should_replace(existing, payload):
            return path
        write_atomic(path, json.dumps(payload) + "\n")
    return path


def _cleanup_empty_folder(folder: Path) -> None:
    """Remove transient per-process delivery markers and the folder itself once no unread messages remain."""
    if any(folder.glob("*.json")):
        return
    for stale in folder.glob(".given-*"):
        stale.unlink(missing_ok=True)
    with contextlib.suppress(OSError):
        folder.rmdir()


def remove_message(session_id: str, msg_id: str, context_id: str = "") -> bool:
    """Delete the unread message with `msg_id` from `session_id`'s mailbox; whether one was removed."""
    removed = False
    for folder in kept_for(session_id, context_id):
        with locked_dir(folder):
            for path in sorted(folder.glob("*.json")):
                msg = load_message(path)
                if msg and msg["id"] == msg_id:
                    path.unlink(missing_ok=True)
                    fsync_dir(folder)
                    removed = True
        _cleanup_empty_folder(folder)
    return removed


def remove_job_mail(session_id: str, job_id: str, context_id: str = "") -> bool:
    """Delete every unread message (end or reminder) belonging to `job_id` from `session_id`'s mailbox."""
    removed = False
    slot = f"job:{job_id}"
    for folder in kept_for(session_id, context_id):
        with locked_dir(folder):
            for path in sorted(folder.glob("*.json")):
                msg = load_message(path)
                if msg and (msg["id"] == job_id or job_id_of(msg["id"]) == job_id or msg.get("about") == slot):
                    path.unlink(missing_ok=True)
                    fsync_dir(folder)
                    removed = True
        _cleanup_empty_folder(folder)
    return removed


def mailboxes_for(session_id: str, context_id: str = "") -> list[Path]:
    """Every existing mailbox directory that belongs to this session (canonical, context id, or given-up ids)."""
    canonical = resolve_session(session_id or context_id)
    if not canonical:
        return []
    candidates = dict.fromkeys(filter(None, (canonical, context_id, session_id, *given_up(records()).get(canonical, ()))))
    return [folder for cid in candidates if (folder := mail_dir(cid)).is_dir()]


def kept_for(session_id: str, context_id: str = "") -> list[Path]:
    """Its mailboxes, and what is on its way to the machine that has it."""
    out = out_root() / (resolve_session(session_id or context_id) or "none")
    return [*mailboxes_for(session_id, context_id), *([out] if out.is_dir() else [])]


def list_messages(folders: Iterable[Path]) -> list[tuple[Path, dict]]:
    """Every readable message in `folders`, oldest first."""
    found: list[tuple[Path, dict]] = []
    for folder in folders:
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.json")):
            if (msg := load_message(path)) is not None:
                found.append((path, msg))
    found.sort(key=lambda pair: (float(pair[1].get("at", 0)), pair[1]["id"]))
    return found


def letters(session_id: str, context_id: str = "") -> list[tuple[Path, dict]]:
    """The letters the session has not opened, oldest first."""
    return [(path, msg) for path, msg in list_messages(mailboxes_for(session_id, context_id)) if msg.get("letter")]


def open_letter(path: Path, letter: dict) -> None:
    """It no longer waits, and is kept."""
    kept = read_dir(resolve_session(path.parent.name)) / mail_filename("", letter["id"])
    kept.parent.mkdir(parents=True, exist_ok=True)
    with locked_dir(path.parent):
        path.replace(kept)
    _cleanup_empty_folder(path.parent)


# ---- transcript deduplication and hook delivery ------------------------------


def format_mail(messages: list[dict], already_in_prompt: set[str] | None = None) -> str:
    """Render unread messages for hook context, each carrying its `[mx-mail:<id>]` mark."""
    in_prompt = already_in_prompt or set()
    parts = []
    for msg in messages:
        mark = MAIL_MARK.format(id=msg["id"])
        parts.append(mark if msg["id"] in in_prompt else f"{signed(msg['body'], sender_of(msg))}\n{mark}")
    return "\n\n".join(parts)


def transcripts_of_session(current_transcript: Path | None, record: dict | None) -> list[Path]:
    """Transcripts of this session: the current context's first, then earlier contexts of the same record."""
    paths: list[Path] = []
    seen: set[Path] = set()
    if current_transcript and current_transcript.is_file():
        paths.append(current_transcript)
        seen.add(current_transcript)
    if record:
        all_homes = list(dict.fromkeys(homes()))
        for ctx in reversed(record.get("contexts", [])):
            for home in all_homes:
                found = transcript_of(home, ctx["id"])
                if found and found not in seen and found.is_file():
                    paths.append(found)
                    seen.add(found)
                    break
    return paths


def seen_in_transcripts(transcripts: Iterable[Path], ids: Iterable[str]) -> set[str]:
    """The subset of `ids` already recorded in any of `transcripts`, on the disk: whoever hears that one is may delete its message."""
    wanted = set(ids)
    if not wanted:
        return set()
    found: set[str] = set()
    for path in transcripts:
        with contextlib.suppress(OSError), path.open("rb") as file:
            data = file.read()
            here = {mid for mid in wanted - found
                    if MAIL_MARK.format(id=mid).encode() in data or (f'"{mid}"'.encode() in data and b'"mx-message"' in data)}
            if here:
                os.fsync(file.fileno())  # the base harness leaves that to the kernel, which may take half a minute
            found |= here
        if found == wanted:
            break
    return found


def clear_delivered(folders: list[Path], transcripts: list[Path]) -> list[tuple[Path, dict]]:
    """Remove messages whose id already stands in `transcripts`, returning the remaining unread messages. A letter stays
    until it is opened, so for one alone no transcript is read."""
    entries = list_messages(folders)
    already = seen_in_transcripts(transcripts, (msg["id"] for _, msg in entries if not msg.get("letter")))
    remaining: list[tuple[Path, dict]] = []
    by_folder: dict[Path, list[tuple[Path, dict]]] = {}
    for path, msg in entries:
        if msg["id"] in already:
            by_folder.setdefault(path.parent, []).append((path, msg))
        else:
            remaining.append((path, msg))
    for folder, stale in by_folder.items():
        if not folder.is_dir():
            continue
        with locked_dir(folder):
            for path, _ in stale:
                # Re-check under the lock so a concurrent `mail again` replacement is never unlinked.
                if (current := load_message(path)) is not None and current["id"] in already:
                    path.unlink(missing_ok=True)
            fsync_dir(folder)
        _cleanup_empty_folder(folder)
    return remaining


def session_transcripts(session_id: str, context_id: str = "") -> list[Path]:
    """Transcripts of `session_id` (and `context_id` when unrecorded), newest context first."""
    rec = record_in(records(), session_id) or (by_context(context_id) if context_id else None) or by_context(session_id)
    transcripts = transcripts_of_session(None, rec)
    if not transcripts:
        for cid in dict.fromkeys(filter(None, (context_id, session_id))):
            for home in dict.fromkeys(homes()):
                if (found := transcript_of(home, cid)) and found.is_file():
                    transcripts.append(found)
                    break
    return transcripts


def has_message(session_id: str, msg_id: str, context_id: str = "", *, folders: list[Path] | None = None) -> bool:
    """Whether `msg_id` still sits in `session_id`'s mailbox (without reading any transcript)."""
    dirs = mailboxes_for(session_id, context_id) if folders is None else folders
    return bool(dirs) and any(msg["id"] == msg_id for _, msg in list_messages(dirs))


def is_unread(session_id: str, msg_id: str, context_id: str = "") -> bool:
    """Whether `msg_id` still waits in `session_id`'s mailbox and is not yet recorded in its transcript(s)."""
    folders = mailboxes_for(session_id, context_id)
    if not folders:
        return False
    remaining = clear_delivered(folders, session_transcripts(session_id, context_id))
    return any(msg["id"] == msg_id for _, msg in remaining)


def expire_mail(now: float | None = None, jobs_dir: Path | None = None, ttl: float = MAIL_TTL) -> list[dict]:
    """Delete unread mail of jobs older than `ttl` seconds, noting expiry in each job's directory where it matches, and
    the files as old that came with a message which no longer waits."""
    at = time.time() if now is None else now
    jroot = jobs_root() if jobs_dir is None else jobs_dir
    expired: list[dict] = []
    for folder in boxes():
        changed = False
        with locked_dir(folder):
            for path in sorted(folder.glob("*.json")):
                msg = load_message(path)
                if msg is None:
                    continue
                if at - float(msg.get("at", at)) > ttl and not sender_of(msg):
                    note_job_expired(jroot, msg, at)
                    path.unlink(missing_ok=True)
                    expired.append(msg)
                    changed = True
            if changed:
                fsync_dir(folder)
        if changed:
            _cleanup_empty_folder(folder)
    old = []
    for place in files_root().glob("*"):
        with contextlib.suppress(OSError):  # another session's hook removed it
            old += [place] if at - place.stat().st_mtime > ttl else []
    for place in set(old) - {files_of(msg["id"]) for _, msg in (list_messages(boxes()) if old else ())}:
        shutil.rmtree(place, ignore_errors=True)
    return expired


def run_of(jobs_dir: Path, msg: dict) -> Path | None:
    """The directory of the job run a message is of, where this machine has it."""
    name, target_id = job_name_of(msg), job_id_of(str(msg["id"]))
    runs = (jobs_dir / name, jobs_dir / name / "prev") if name else ()
    return next((run for run in runs if (meta := parse_meta(run / "meta")) and job_id_for(name, meta) == target_id), None)


def status_in(run: Path) -> str:
    """The line that says how the job run ended; nothing where it has none."""
    try:
        return (run / "status").read_text(errors="replace").strip()
    except OSError:
        return ""


def note_job_expired(jobs_dir: Path, msg: dict, now: float) -> None:
    """Record on the job's directory that its unread mail expired after 30 days, for `job log`."""
    if run := run_of(jobs_dir, msg):
        write_atomic(run / "expired", f"{iso(now)}  unread mail expired after 30 days\n")


def _take_fresh(remaining: list[tuple[Path, dict]], holder: tuple[int, str] | None) -> list[dict]:
    """Messages not yet handed to `holder` (`(pid, began)`), as many as one hook hands over, recording them under lock so
    parallel or rapid tool hooks in the same process never double a message before the transcript flushes to disk."""
    if holder is None:
        return fitting([], [msg for _, msg in remaining])
    fresh: list[dict] = []
    by_folder: dict[Path, list[dict]] = {}
    for path, msg in remaining:
        by_folder.setdefault(path.parent, []).append(msg)
    for folder, msgs in by_folder.items():
        with locked_dir(folder):
            gpath = folder / f".given-{holder[0]}-{holder[1]}"
            try:
                already = set(gpath.read_text().splitlines())
            except OSError:
                already = set()
            new_msgs = fitting(fresh, [m for m in msgs if m["id"] not in already])
            if new_msgs:
                already.update(m["id"] for m in new_msgs)
                write_atomic(gpath, "\n".join(sorted(already)) + "\n")
                fresh.extend(new_msgs)
    fresh.sort(key=lambda m: (float(m.get("at", 0)), m["id"]))
    return fresh


def fitting(taken: list[dict], more: list[dict]) -> list[dict]:
    """Those of `more`, from the first on, that one hook hands over whole behind `taken`; the first message always goes."""
    upto = next((n for n in range(len(more)) if (taken or n) and len(format_mail([*taken, *more[: n + 1]])) > HOOK_MOST), len(more))
    return more[:upto]


def for_tool_hook(
    session_id: str,
    context_id: str,
    transcript: Path | None,
    record: dict | None,
    *,
    holder: tuple[int, str] | None = None,
) -> str:
    """Unread mail to inject between two steps of a turn, clearing anything already in the session's transcript(s)."""
    if is_stopped():
        return ""
    folders = mailboxes_for(session_id, context_id)
    if not folders:
        return ""
    remaining = [(path, msg) for path, msg in clear_delivered(folders, transcripts_of_session(transcript, record)) if not msg.get("letter")]
    if not remaining:
        return ""
    msgs = _take_fresh(remaining, holder)
    return format_mail(msgs) if msgs else ""


def for_session_hook(
    session_id: str,
    context_id: str,
    transcript: Path | None,
    record: dict | None,
    *,
    prompt: str = "",
    deliver: bool = True,
    now: float | None = None,
    jobs_dir: Path | None = None,
    wake_fn: "WakeFn | None" = None,
    holder: tuple[int, str] | None = None,
) -> tuple[str, str]:
    """Check the session's mailbox for a hook event, a prompt, a turn's end or, where `deliver` is False, a session's start.
    A turn's end is told of no letter, since what it is told starts another turn.

    Always sweeps local cut-off / unmailed jobs (when not stopped), waking other live idle sessions whose jobs were
    swept, expires old mail, and clears messages already in the session's transcript(s). Returns `(context, shown)`:
    `context` is non-empty when `deliver` is True and unread messages remain (and deliveries are not stopped); `shown`
    summarizes waiting mail when `deliver` is False (such as at session start, where injecting context before the first
    prompt would double it).
    """
    at = time.time() if now is None else now
    jroot = jobs_root() if jobs_dir is None else jobs_dir
    canonical = resolve_session(session_id or context_id)
    if not is_stopped():
        other_wake = (
            (lambda target, agent, msg: wake_fn(target, agent, msg) if target != canonical else None)
            if wake_fn is not None
            else None
        )
        sweep_jobs(
            jroot,
            now=at,
            wake_fn=other_wake,
            quiet_sessions={canonical} if not deliver else (),
        )
    expire_mail(now=at, jobs_dir=jroot)
    folders = mailboxes_for(session_id, context_id)
    if not folders:
        return "", ""
    transcripts = transcripts_of_session(transcript, record)
    remaining = clear_delivered(folders, transcripts)
    if not remaining:
        return "", ""
    msgs = [msg for _, msg in remaining]
    if is_stopped():
        if deliver and prompt:
            already_pasted = [msg for msg in msgs if msg["body"].strip() in prompt]
            if already_pasted:
                return format_mail(already_pasted, {msg["id"] for msg in already_pasted}), ""
        return "", ""
    if not deliver:
        subjects = "; ".join(msg["subject"] or msg["body"].splitlines()[0] for msg in msgs)
        return "", f"Mail waiting (delivered on your next message): {subjects}"
    whole = [(path, msg) for path, msg in remaining if not msg.get("letter")]
    msgs = _take_fresh(whole, holder)
    in_prompt = {msg["id"] for msg in msgs if prompt and msg["body"].strip() in prompt}
    mail = format_mail(msgs, in_prompt)
    waiting = told_of([msg for _, msg in remaining if msg.get("letter")], transcript, HOOK_MOST - len(mail) - 2) if prompt else ""
    return "\n\n".join(filter(None, (mail, waiting))), ""


def told_of(letters: list[dict], transcript: Path | None, room: int) -> str:
    """What a context is told, in `room` characters, of the letters that wait, those left out that its transcript shows it
    was told of; one there is no room for is told of at a later prompt."""
    if not letters:
        return ""
    try:
        before = transcript.read_bytes() if transcript else b""
    except OSError:  # it has yet to be written
        before = b""
    new = [f"{start}{msg['from']}{addressed(msg)}: {msg['subject']}" for msg in letters if (start := f"- {short_id(msg)}, from ").encode() not in before]
    while new and len("\n".join([TOLD_OF, *new])) > room:
        new.pop()
    return "\n".join([TOLD_OF, *new]) if new else ""


def addressed(msg: dict) -> str:
    """Whom the message went to; nothing where it does not say, as one an older mx wrote."""
    return f" to {', '.join(msg['to'])}" if msg.get("to") else ""


# ---- job metadata, recovery and `job mail` -----------------------------------


def boot_id() -> str:
    try:
        return BOOT_ID_PATH.read_text().strip()
    except OSError:
        return ""


def session_process_started_at(session_id: str, agent: dict | None = None) -> float | None:
    """When the live process currently holding `session_id` started (Unix seconds), or None if closed."""
    rec = record_in(records(), session_id) or by_context(session_id)
    if rec and (held := rec["held"]) and held["pid"] > 0 and began(held["pid"]) == held["began"]:
        return opened(held["pid"])
    ids = {session_id}
    if agent and agent.get("session"):
        ids.add(str(agent["session"]))
    if rec:
        ids.update(c["id"] for c in rec["contexts"])
    match = next((s for s in live_sessions() if s.id in ids and s.pid > 0), None)
    return opened(match.pid) if match else None


def may_wake(session_id: str, msg: dict, agent: dict | None = None) -> bool:
    """Whether a message may start a turn: not one from before the process that has the session open, whose user has yet to say something."""
    if not msg.get("wake"):
        return False
    since = session_process_started_at(session_id, agent)
    return since is None or float(msg.get("at", 0)) >= since


def iso(at: float) -> str:
    return datetime.fromtimestamp(at).astimezone().isoformat(timespec="seconds")


def parse_iso(text: str) -> float:
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return 0.0


def parse_meta(path: Path) -> dict[str, str] | None:
    try:
        raw = path.read_text(errors="replace")
    except OSError:
        return None
    if not raw.strip():
        return None
    head, sep, cmd = raw.partition("\ncmd=")
    meta = {k: v for line in head.splitlines() for k, eq, v in (line.partition("="),) if eq}
    meta["cmd"] = cmd.rstrip("\n") if sep else ""
    return meta


def legacy_job_id(name: str, started: str) -> str:
    """Deterministic id for a job directory created before `job` wrote `id=` in `meta`."""
    digest = hashlib.sha256(f"{name}\0{started}".encode()).hexdigest()[:16]
    return f"legacy-{digest}"


def job_id_for(name: str, meta: dict[str, str]) -> str:
    return meta.get("id") or legacy_job_id(name, meta.get("started", ""))


def parse_agent(meta: dict[str, str]) -> dict | None:
    raw = meta.get("agent", "")
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def job_session(meta: dict[str, str]) -> tuple[str, dict | None]:
    """The target session id and agent address of a job, or `("", None)` if no agent started it."""
    agent = parse_agent(meta)
    session = meta.get("session") or (str(agent.get("session") or "") if agent else "")
    return session, agent


def runner_lives(meta: dict[str, str], name: str, current_boot: str, proc_root: Path = Path("/proc")) -> bool:
    """Whether the job's runner process still lives on this boot."""
    try:
        pid = int(meta.get("pid", ""))
    except ValueError:
        return False
    ticks = began(pid)
    if ticks is None:
        return False
    born = meta.get("born", "")
    if born:
        rec_boot, _, rec_ticks = born.partition(" ")
        return rec_boot == current_boot and rec_ticks == ticks
    try:
        words = (proc_root / str(pid) / "cmdline").read_text(errors="replace").split("\0")
    except OSError:
        return False
    return words[-3:-1] == ["__exec", name] or f"__exec {name}" in " ".join(words)


def _is_reboot_cut_off(meta: dict[str, str], current_boot: str) -> bool:
    rec_boot = meta.get("born", "").partition(" ")[0]
    return bool(rec_boot and current_boot and rec_boot != current_boot)


def cut_off_reason(job_dir: Path, meta: dict[str, str], current_boot: str) -> str:
    """Why a job with no `status` and a dead runner stopped."""
    if _is_reboot_cut_off(meta, current_boot):
        return "the machine restarted"
    try:
        server_pid = int((job_dir / "tmux").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        server_pid = 0
    if server_pid and began(server_pid) is None:
        return "its tmux server died"
    return "its runner died"


def redact(text: str) -> str:
    return SECRET_RE.sub(lambda m: m[0] if SHA1_RE.match(m[0]) else "[redacted]", text)


def one_line(text: str) -> str:
    return re.sub(r"[\n\t ]+", " ", text).replace("`", "'")


def said_command(meta: dict[str, str]) -> str:
    label = meta.get("as", "")
    if meta.get("call") != "1" and label:
        return label
    one = redact(one_line(label or meta.get("cmd", "")))
    return one if len(one) <= 60 else f"{one[:60]}\u2026"


def span(secs: int) -> str:
    minutes = secs // 60 % 60
    if secs < 120:
        return f"{secs} s"
    if secs < 3600:
        return f"{secs // 60} min"
    return f"{secs // 3600} h" + (f" {minutes} min" if minutes else "")


def left_by(run: Path) -> str:
    """What the run's command left running, as a sentence after another; empty where it left nothing."""
    with contextlib.suppress(OSError):
        return f" It left {(run / 'left').read_text(errors='replace').strip()}."
    return ""


def job_end_message(name: str, meta: dict[str, str], status_text: str, msg_id: str, at: float, left: str) -> dict | None:
    """Build the mail payload for an ended job from its `status` line, or None if `--only-failure` exited 0."""
    m = STATUS_RE.search(status_text.strip())
    if not m:
        return None
    rc, ended_iso, secs, rest = int(m[1]), m[2], int(m[3]), m[4]
    if meta.get("only_failure") == "1" and rc == 0:
        return None
    lost = f",{rest}" if rest else ""
    subject = f"Job {name} ended with exit {rc}"
    body = f"{subject} after {span(secs)}{lost}: `{said_command(meta)}`.{left} `job log {name}` shows its output."
    ended = parse_iso(ended_iso)
    msg_at = at if ended and abs(at - ended) < MTIME_MATCH_SECS else (ended or at)
    return {
        "id": msg_id,
        "about": f"job:{job_id_of(msg_id)}",
        "from": f"job {name}",
        "subject": subject,
        "body": body,
        "at": msg_at,
        "wake": True,
    }


def job_cut_off_message(name: str, meta: dict[str, str], why: str, msg_id: str, at: float, left: str, *, wake: bool = True) -> dict:
    subject = f"Job {name} was cut off"
    body = f"{subject} ({why}): `{said_command(meta)}`.{left} `job log {name}` shows its output."
    return {
        "id": msg_id,
        "about": f"job:{job_id_of(msg_id)}",
        "from": f"job {name}",
        "subject": subject,
        "body": body,
        "at": at,
        "wake": wake,
    }


def write_mailed(job_dir: Path, session_id: str, msg_id: str, at: float, cut_off: str = "", holder: str = "") -> None:
    """Note which machine has the job's message on its disk, this one by default."""
    payload: dict[str, object] = {"at": at, "host": holder or machine(), "session": session_id, "id": msg_id}
    if cut_off:
        payload["cut_off"] = cut_off
    write_atomic(job_dir / "mailed", json.dumps(payload) + "\n")


def deliver_job_end(
    job_dir: Path,
    session_id: str,
    msg: dict,
    at: float,
    *,
    cut_off: str = "",
    raw_session: str = "",
) -> tuple[bool, str]:
    """Claim `job_dir`, deposit `msg` into `session_id`'s mailbox, and write `mailed` under the lock of the job's name, which
    `job` holds as it moves a run to prev/.

    Returns `(True, "")` when this caller deposited and wrote `mailed` (so it alone wakes an idle session),
    or `(False, reason)` when already shown, already mailed, untold, changed since it was read, or deliveries are stopped.
    """
    with locked_dir(job_dir.parent if job_dir.name == "prev" else job_dir):
        name = job_dir.parent.name if job_dir.name == "prev" else job_dir.name
        if job_id_for(name, parse_meta(job_dir / "meta") or {}) != job_id_of(msg["id"]) or cut_off and (job_dir / "status").exists():
            return False, "the run changed as it was read"
        if (job_dir / "told").exists():
            return False, "already shown"
        if (job_dir / "mailed").exists() or (job_dir / "untold").exists():
            return False, "already mailed"
        if is_stopped():
            return False, "deliveries stopped; end kept in job directory"
        if cut_off:
            write_atomic(job_dir / "cut_off", json.dumps({"at": at, "why": cut_off}) + "\n")
        deposit(session_id, msg | {"status": status_in(job_dir)})
        if (job_dir / "told").exists():
            remove_message(session_id, msg["id"], raw_session)
            return False, "already shown"
        write_mailed(job_dir, session_id, msg["id"], at, cut_off=cut_off)
        return True, ""


def job_needs_delivery(
    job_dir: Path,
    meta: dict[str, str],
    current_boot: str,
    now: float,
    ttl: float = MAIL_TTL,
    *,
    name: str = "",
) -> tuple[str, dict] | None:
    """Whether `job_dir` has an unmailed end or cut-off that belongs in its session's mailbox.

    Returns `(kind, message)` where `kind` is `"ended"` or `"cut_off"`, `("untold", {})` for a success that its session asked
    not to hear of, or `None` if nothing is to be sent.
    Legacy ended jobs (no `id=` in `meta`, `status` already written) are skipped automatically so an upgrade never
    floods sessions with historical runs; legacy cut-off jobs (no `status`, dead runner) are still told.
    """
    if (job_dir / "mailed").exists() or (job_dir / "untold").exists() or (job_dir / "told").exists():
        return None
    if meta.get("call") == "1" and not (job_dir / "claim").is_dir():
        return None
    session, agent = job_session(meta)
    if not session:
        return None
    if agent and agent.get("unattended"):
        return None
    job_name = name or job_dir.name
    msg_id = job_id_for(job_name, meta)
    if runner_lives(meta, job_name, current_boot):
        return None
    status_path = job_dir / "status"
    if status_path.is_file():
        if not meta.get("id"):
            return None  # ended under an older release that wrote no `mailed`
        said = status_path.read_text(errors="replace")
        msg = job_end_message(job_name, meta, said, msg_id, status_path.stat().st_mtime, left_by(job_dir))
        if msg is None:
            return ("untold", {}) if STATUS_RE.search(said.strip()) else None
        if now - msg["at"] > ttl:
            return None
        return "ended", msg
    if (job_dir / "kept").exists():
        return None
    started_at = parse_iso(meta.get("started", "")) or job_dir.stat().st_mtime
    if not meta.get("id") and now - started_at > ttl:
        return None  # one of an older release, left from who knows when
    why = cut_off_reason(job_dir, meta, current_boot)
    return "cut_off", job_cut_off_message(job_name, meta, why, msg_id, now, left_by(job_dir), wake=not _is_reboot_cut_off(meta, current_boot))


def iter_job_runs(jroot: Path) -> Iterator[tuple[str, Path]]:
    """Every job run directory under `jroot` (both current runs and retired `prev/` runs), yielding `(name, dir)`."""
    for entry in sorted(os.scandir(jroot), key=lambda e: e.name):
        if entry.name.startswith(".") or not entry.is_dir():
            continue
        job_dir = Path(entry.path)
        prev = job_dir / "prev"
        if prev.is_dir():
            yield entry.name, prev
        yield entry.name, job_dir


def open_runs(jroot: Path) -> list[tuple[Path, str, Path, dict[str, str] | None]]:
    """The job runs whose end may still have to be told: the note that names each, `(note, name, dir, meta)`, without `meta`
    where the run is gone. Every other run ended and was told long ago, and there are thousands of them."""
    found = []
    for note in (jroot / ".open").glob("[!.]*"):
        job_id, _, name = note.name.partition(".")
        # In this order, as a run moves to prev/ when another takes its name.
        runs = ((run, parse_meta(run / "meta")) for run in (jroot / name, jroot / name / "prev"))
        found.append((note, name, *next((each for each in runs if each[1] and job_id_for(name, each[1]) == job_id), (jroot / name, None))))
    return sorted(found, key=lambda each: (each[1], each[2].name != "prev"))


def marked(run: Path) -> bool:
    """Whether the end of a run has been told, or needs not be."""
    return any((run / mark).exists() for mark in ("mailed", "told", "untold"))


def note_open_runs(jroot: Path) -> None:
    """Read every run there is, and note each that `open_runs` is to know: those an older `job` started, and those of a
    machine that lost power before the note was on its disk."""
    (jroot / ".open").mkdir(exist_ok=True)
    for name, run in iter_job_runs(jroot):
        if not marked(run) and (meta := parse_meta(run / "meta")) and (meta.get("id") or not (run / "status").is_file()):
            (jroot / ".open" / f"{job_id_for(name, meta)}.{name}").touch()


WakeFn = Callable[[str, dict | None, dict], None]


def sweep_jobs(
    jobs_dir: Path | None = None,
    *,
    now: float | None = None,
    current_boot: str | None = None,
    wake_fn: WakeFn | None = None,
    ttl: float = MAIL_TTL,
    whole: bool = False,
    quiet_sessions: Iterable[str] = (),
) -> list[dict]:
    """Deliver every unmailed ended or cut-off job in `jobs_dir` into its session's mailbox, and forget the notes of those
    with nothing left to tell.

    Does nothing while deliveries are stopped (`job mail stop`).
    Reads the runs that are noted as open, and every run there is where `whole` is True or none was read whole on this boot.
    Same-boot cut-off jobs targeting a session in `quiet_sessions` (such as a session just starting up) are stored with `wake=False` so they do not start a turn automatically.
    Returns the list of messages delivered.
    """
    if is_stopped():
        return []
    settle()
    jroot = jobs_root() if jobs_dir is None else jobs_dir
    if not jroot.is_dir():
        return []
    at = time.time() if now is None else now
    boot = boot_id() if current_boot is None else current_boot
    read_whole = jroot / ".open" / ".boot"  # that on which every run was last read
    if whole or not read_whole.is_file() or read_whole.read_text() != boot:
        note_open_runs(jroot)
        write_atomic(read_whole, boot)
    quiet = set(quiet_sessions)
    delivered: list[dict] = []
    for note, name, job_dir, meta in open_runs(jroot):
        if meta is None or marked(job_dir):
            note.unlink(missing_ok=True)
            continue
        due = job_needs_delivery(job_dir, meta, boot, at, ttl=ttl, name=name)
        if due is None:
            if not runner_lives(meta, name, boot):
                note.unlink(missing_ok=True)
            continue
        kind, msg = due
        session, agent = job_session(meta)
        target = resolve_session(session)
        if kind == "untold":
            write_atomic(job_dir / "untold", "it exited 0, and was started with --only-failure\n")
            remove_job_mail(target, meta["id"], session)
            note.unlink(missing_ok=True)
            continue
        why = cut_off_reason(job_dir, meta, boot) if kind == "cut_off" else ""
        if gone_to(target):
            msg["wake"] = True  # the restart was this machine's, and that one knows since when its session is open
        else:
            msg["wake"] = not (kind == "cut_off" and target in quiet) and may_wake(target, msg, agent)
        claimed, _ = deliver_job_end(job_dir, target, msg, at, cut_off=why)
        if not claimed:
            continue
        note.unlink(missing_ok=True)
        delivered.append(msg | {"session": target, "agent": agent})
        if wake_fn is not None and msg.get("wake"):
            wake_fn(target, agent, msg)
    return delivered


def session_wait_reason(session_id: str, stopped: bool) -> tuple[str | None, str]:
    """`(code, why)` for a message waiting in `session_id`'s mailbox."""
    rec = record_in(records(), session_id) or by_context(session_id)
    code = rec["code"] if rec else None
    if stopped:
        return code, "deliveries stopped"
    if away := gone_to(resolve_session(session_id)):
        return code, f"the session is on {away.at}"
    live = live_sessions()
    if rec and rec.get("held"):
        held = rec["held"]
        match = next((s for s in live if s.pid == held["pid"] and s.began in ("", held["began"])), None)
    else:
        match = next((s for s in live if s.id == session_id), None)
    if match is None:
        return code, "session is closed"
    if match.state == "busy":
        return code, "session is in a turn"
    if match.state == "waiting":
        return code, "session is waiting on a dialog"
    return code, "waiting for next prompt or wake"


def waiting_mail(
    jobs_dir: Path | None = None,
    *,
    now: float | None = None,
    current_boot: str | None = None,
    ttl: float = MAIL_TTL,
) -> dict:
    """Everything waiting to be delivered on this machine: unmailed jobs and unread mailbox files."""
    at = time.time() if now is None else now
    jroot = jobs_root() if jobs_dir is None else jobs_dir
    boot = boot_id() if current_boot is None else current_boot
    stopped = is_stopped()
    items: list[dict] = []

    if jroot.is_dir():
        for name, job_dir in iter_job_runs(jroot):
            meta = parse_meta(job_dir / "meta")
            if meta is None:
                continue
            due = job_needs_delivery(job_dir, meta, boot, at, ttl=ttl, name=name)
            if due is None or due[0] == "untold":
                continue
            kind, msg = due
            session, _ = job_session(meta)
            target = resolve_session(session)
            rec = record_in(records(), target) or by_context(target)
            why = "deliveries stopped" if stopped else ("cut off, not yet mailed" if kind == "cut_off" else "not yet mailed")
            items.append({
                "id": msg["id"],
                "about": msg["about"],
                "job": name,
                "session": target,
                "code": rec["code"] if rec else None,
                "where": "job",
                "since": iso(msg["at"]),
                "at": msg["at"],
                "subject": msg["subject"],
                "why": why,
            })

    for folder in boxes():
        code, why = session_wait_reason(folder.name, stopped)
        for _, msg in list_messages([folder]):
            items.append({
                "id": msg["id"],
                "about": str(msg.get("about", "")),
                "job": job_name_of(msg),
                "session": folder.name,
                "code": code,
                "where": "mailbox" if folder.parent == mail_root() else "out",
                "since": iso(float(msg.get("at", at))),
                "at": float(msg.get("at", at)),
                "subject": str(msg.get("subject", "")),
                "why": "session has yet to open it" if msg.get("letter") and why == "waiting for next prompt or wake" else why,
            })

    items.sort(key=lambda item: (item["at"], item["id"]))
    return {"stopped": stopped, "stopped_at": stopped_at(), "waiting": items}


def mail_again(
    name: str,
    jobs_dir: Path | None = None,
    *,
    now: float | None = None,
    current_boot: str | None = None,
    wake_fn: WakeFn | None = None,
) -> dict:
    """Send job `name`'s end (or cut-off) message once more, with a fresh id so the session hears it again."""
    jroot = jobs_root() if jobs_dir is None else jobs_dir
    job_dir = jroot / name
    meta = parse_meta(job_dir / "meta")
    if meta is None:
        raise ValueError(f"no job '{name}' under {jroot}")
    at = time.time() if now is None else now
    boot = boot_id() if current_boot is None else current_boot
    status_path = job_dir / "status"
    if not status_path.is_file() and runner_lives(meta, name, boot):
        raise ValueError(f"job '{name}' is still running")
    session, agent = job_session(meta)
    if not session:
        raise ValueError(f"job '{name}' has no session to tell")
    target = resolve_session(session)
    msg_id = f"{job_id_for(name, meta)}:again:{secrets.token_hex(4)}"
    if status_path.is_file():
        status_text = status_path.read_text(errors="replace")
        # Even a --only-failure exit 0 job can be sent again when asked by hand.
        msg = job_end_message(name, meta | {"only_failure": "0"}, status_text, msg_id, at, left_by(job_dir))
        if msg is None:
            raise ValueError(f"job '{name}' has an unreadable status line")
        msg["at"] = at
        why = ""
    else:
        why = cut_off_reason(job_dir, meta, boot)
        msg = job_cut_off_message(name, meta, why, msg_id, at, left_by(job_dir))
    deposit(target, msg | {"status": status_in(job_dir)})
    write_mailed(job_dir, target, msg_id, at, cut_off=why)
    if wake_fn is not None and not is_stopped():
        wake_fn(target, agent, msg)
    return msg | {"session": target, "stopped": is_stopped()}
