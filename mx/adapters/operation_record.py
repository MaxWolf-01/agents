"""Keep a record of mx's own of each session, on the machine it runs on, and read every machine's.

A session outlasts its contexts: a handoff, a `/clear`, a compaction and a resume go on with it, and a fork starts one
of its own. Every session a base harness runs mx's hooks in has a record, `<id>.json` under `records()`:

    {"id": str, "code": str, "names": [str],
     "contexts": [{"id": str, "harness": str, "since": float, "why": "new|clear|handoff|compact|resume|fork"}],
     "origin": {"session": str, "context": str}|null,
     "held": {"pid": int, "began": str, "pane": str, "context": str, "last": float}|null,
     "machine": {"host": str, "moves": int},
     "cwd": str, "runs_on": {"model": str, "effort": str},
     "context": {"used": float, "tokens": int}|null,
     "start": [str], "started_by": str, "given": str}

`code` is the start of the id that the session is called by, settled as it is made (`code_of`).
`names` has the newest first, `contexts` the newest last, each by its base harness's own id, which a compaction keeps.
`origin` is the session a fork came from, whose id is empty where that one has no record.
`held` is the process that last went on with the session, in which context, and when it was last heard of.
`start` is the command that starts the session again without a terminal of its own, for one that has such a command.
`started_by` is the id of the session that started this one with `sessions start`, empty for any other, and `given` the name it was
started with, which a pickup takes along to the session it joins.
`moves` counts the moves from machine to machine, so the higher of two machines' records of one session is the newer.

Beside the records, `ids/<an id>` holds the id that one leads to: a context's its session's, and that of a session a
pickup joined to another the other's. `ids/<a code>` holds the id of the session it was given to, given up since or not,
and a line for each where two machines gave it to two.
It is written before the record it leads to, so what a process that dies in between leaves is finished at the next prompt.
`away/<a session's id>.json` says which other machine has a session, and `claims/<a session's id>:<a machine>.json` that
this machine is still to hear that this one has it (`gone_to`, `Claim`).
A reader fills in the fields a record lacks, and a writer keeps those it does not know, since sessions that run an older
mx and a newer one share the directory. So a field keeps its shape for good, and what needs another is a new field.

decisions/0005 has why, and what happens where something fails.
"""

import fcntl
import json
import os
import pwd
import re
import secrets
import signal
import time
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from itertools import chain, pairwise
from pathlib import Path

from base_harness import implementing
from looks import looked
from operation_hook import above, homes, state
from operation_sessions import LiveSession, began, live_sessions
from operation_status import loaded_json, statuses

ADAPTER_DEFINES = ("came_from", "open_in", "is_it", "titled", "runs_on", "registered", "REGISTRY", "KEPT")

IN_A_HOME = Path(".local", "state", "mx", "sessions")  # where another machine's copy of a home holds the records
COPIES = Path(".local", "share", "session-copies")  # mx/services/session-copies pulls them there every two minutes
NOT_ANSWERED = "Not answered: "  # how each refusal opens, which is all that tells one in what agy prints of a run
ANSWERS_WITHIN = 300  # seconds since a machine's last pull, past which it is said not to answer
NUMBER = (int, float)
SHAPE = {  # a tuple holds what a value may be, a list what each of its values is
    "id": str, "code": str, "names": [str], "contexts": [{"id": str, "harness": str, "since": NUMBER, "why": str}], "origin": (None, {"session": str, "context": str}),
    "held": (None, {"pid": int, "began": str, "pane": str, "context": str, "last": NUMBER}), "machine": {"host": str, "moves": int},
    "cwd": str, "runs_on": {"model": str, "effort": str}, "context": (None, {"used": NUMBER, "tokens": int}), "start": [str], "started_by": str, "given": str}
DEFAULTS = {"names": [], "origin": None, "held": None, "machine": {"host": "", "moves": 0},
            "cwd": "", "runs_on": {"model": "", "effort": ""}, "context": None, "start": [], "started_by": "", "given": ""}


# ---- what names a session ----------------------------------------------------

LETTERS, DIGITS = "fkmrtwxy", "24679"  # no two of them look alike, or sound alike read out in English or German
ID = re.compile(f"[{LETTERS}][{LETTERS}{DIGITS}]{{15}}")
CODE = 4  # signs a code has at least


def new_id() -> str:
    """A letter first, so that none reads as a number."""
    return secrets.choice(LETTERS) + "".join(secrets.choice(LETTERS + DIGITS) for _ in range(15))


def code_of(id: str) -> str:
    """What a session is called by whose record is begun: the code it had here, where that record is damaged, else the
    shortest start of its id that has been no session's code here, nor in the copies of other machines."""
    starts = [id[:length] for length in range(CODE, len(id))]
    had = (start for start in starts if id in given_to(records(), start))
    free = (start for start in starts if not any((root / "ids" / start).exists() for root in roots()))
    return next(chain(had, free), id)


# ---- the files -----------------------------------------------------------------


def host() -> str:
    return os.uname().nodename


def records() -> Path:
    return state() / "sessions"


def off() -> bool:
    """Whether the user has stopped the records of this machine."""
    return (records() / "off").exists()


def roots() -> list[Path]:
    """This machine's records, then the copies of every other's."""
    return [records(), *(home / IN_A_HOME for home in copied_homes())]


@contextmanager
def locked() -> Iterator[None]:
    """Hold the one lock of this machine's records."""
    records().mkdir(parents=True, exist_ok=True)
    lock = os.open(records(), os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield
    finally:
        os.close(lock)


class TookTooLong(Exception):
    """The time `within` gives is over. No OSError, as a TimeoutError is: a read in there takes one for a missing file and goes on."""


@contextmanager
def within(seconds: float) -> Iterator[None]:
    """Give up on what runs longer."""
    def late(*_: object) -> None:
        signal.setitimer(signal.ITIMER_REAL, 0)
        raise TookTooLong(f"it took longer than {seconds} s")
    before = signal.signal(signal.SIGALRM, late)
    # Again and again until one is heard: Python runs the handler between two bytecodes, so an alarm that comes just before a
    # system call blocks does not end that call (https://docs.python.org/3/library/signal.html#execution-of-python-signal-handlers).
    signal.setitimer(signal.ITIMER_REAL, seconds, min(seconds, 0.1))
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def led(root: Path, id: str) -> str:
    """The id of the session that `id`, a context's or a session's, leads to; `id` itself where it leads nowhere."""
    while on := leads_to(root, id):
        id = on
    return id


def leads_to(root: Path, id: str) -> str:
    looked(path := root / "ids" / id)
    try:
        return on if ID.fullmatch(on := path.read_text(errors="replace")) else ""
    except OSError:
        return ""


def given_to(root: Path, code: str) -> list[str]:
    looked(path := root / "ids" / code)
    try:
        return ID.findall(path.read_text(errors="replace"))
    except OSError:
        return []


def give(code: str, id: str) -> None:
    if id not in (others := given_to(records(), code)):
        written(records() / "ids" / code, "\n".join([*others, id]))


def lead(id: str, to: str) -> None:
    if led(records(), id) != to:
        written(records() / "ids" / id, to)


def fits(value: object, shape: object) -> bool:
    if isinstance(shape, tuple):
        return any(fits(value, one) for one in shape)
    if isinstance(shape, dict):
        return isinstance(value, dict) and all(name in value and fits(value[name], inner) for name, inner in shape.items())
    if isinstance(shape, list):
        return isinstance(value, list) and all(fits(one, shape[0]) for one in value)
    return value is None if shape is None else isinstance(value, shape)


def record_in(root: Path, id: str) -> dict | None:
    """None where there is none, or a damaged one, as one is whose content no record has."""
    looked(path := root / f"{id}.json")
    try:
        record = DEFAULTS | {"code": id[:CODE]} | json.loads(path.read_text())
    except (OSError, ValueError, TypeError):
        return None
    sound = (fits(record, SHAPE) and record["id"] == id and len(record["code"]) >= CODE and id.startswith(record["code"])
             and record["contexts"] and all(c["id"] for c in record["contexts"]))
    return record if sound else None


def recorded_under(root: Path, since: float = 0, given_up_too: bool = False) -> list[dict]:
    """Every record written since then."""
    paths = [path for path in sorted(root.glob("*.json")) if not since or path.stat().st_mtime >= since]
    return [record for path in paths if (given_up_too or not leads_to(root, path.stem)) and (record := record_in(root, path.stem))]


def by_context(context: str, root: Path | None = None) -> dict | None:
    """The record of the session a context is of, by its base harness's id."""
    root = root or records()
    if found := record_in(root, led(root, context)):
        return found
    if (root / "ids" / context).is_file():  # and names no record, as one a disk damaged does not
        return next((r for r in recorded_under(root) if any(c["id"] == context for c in r["contexts"])), None)
    return None


def save(record: dict) -> dict:
    for context in {c["id"] for c in record["contexts"]}:
        lead(context, record["id"])
    give(record["code"], record["id"])
    written(records() / f"{record['id']}.json", json.dumps(record))
    return record


def written(path: Path, text: str) -> None:
    """Whole or not at all, whenever a reader comes and whenever the power goes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.{os.getpid()}")
    with partial.open("w") as file:
        file.write(text)
        file.flush()
        os.fsync(file.fileno())
    partial.replace(path)
    fsync_dir(path.parent)


def fsync_dir(directory: Path) -> None:
    with suppress(OSError):
        fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


# ---- who holds it ----------------------------------------------------------------


def harness_process() -> tuple[object, int]:
    """The base harness this process runs under, and its pid; (None, 0) outside one."""
    return next(((adapter, pid) for pid, argv in above() for adapter in implementing("record") if adapter.is_it(pid, argv)), (None, 0))


def holder(pid: int, context: str, now: float) -> dict:
    return {"pid": pid, "began": began(pid), "pane": os.environ.get("TMUX_PANE", ""), "context": context, "last": now}


def holds_it(held: dict | None, pid: int) -> bool:
    return bool(held) and (held["pid"], held["began"]) == (pid, began(pid))


def is_open(record: dict) -> bool:
    """Whether the process that holds a session of this machine runs, and has that context of it open. One whose open
    contexts cannot be told has it."""
    held = record["held"]
    if not held or began(held["pid"]) != held["began"]:
        return False
    adapter = next((a for c in record["contexts"] for a in implementing("record") if a.name == c["harness"] and c["id"] == held["context"]), None)
    return not adapter or not (shown := adapter.open_in(held["pid"])) or held["context"] in shown


def held_before(context: str, pid: int, now: float) -> dict | None:
    """The process that has a context open since before `pid` began, where no record says so, as with an mx that kept none."""
    others = [s for s in live_sessions() if s.id == context and s.pid != pid and int(began(s.pid) or 0) < int(began(pid) or 0)]
    return holder(others[0].pid, context, now) | {"pane": others[0].pane or ""} if others else None


def opened(pid: int) -> float:
    """When the process started, in seconds since the epoch."""
    up = time.clock_gettime(time.CLOCK_BOOTTIME) - int(began(pid) or 0) / os.sysconf("SC_CLK_TCK")
    return time.time() - up


# ---- what the hooks say of it ------------------------------------------------------


@dataclass(frozen=True)
class Prompted:
    """What becomes of a prompt."""

    record: dict
    refused: str = ""  # why this process does not go on with the session
    told: str = ""  # what the user is told as it goes on
    new: bool = False  # whether the context has not been told its session's id


def prompted(adapter, event, pid: int, now: float) -> Prompted:
    """A prompt in process `pid`: it goes on with the session, or is refused, or goes on as a fork of one another machine
    has the newest of."""
    context = event.session
    with locked():
        before, told = by_context(context), ""
        if away := moved_away(before, context):
            record = fresh(new_id(), adapter, context, now, "fork") | {"origin": origin(away, context)}
            told = (f"The newest of session {called(away)} is on {away['machine']['host']}, so this goes on from the copy here as a session "
                    f"of its own, {record['code']}.")
        elif before:
            record = before
        elif (known := led(records(), context)) != context:
            record = fresh(known, adapter, context, now, "new")
            told = f"The record of session {record['code']} could not be read and is begun anew."
        else:
            record = new_session(adapter, event, pid, now)
        if holds_another(record, pid, context):
            return Prompted(record if before else save(record), refused=NOT_ANSWERED + refusal(adapter, record))
        missed, record = missing(record, context, pid), taken(record, adapter, context, pid, now)
        save(record | {"cwd": str(event.cwd), **said_of(adapter, event)})
    if missed:
        return Prompted(record, refused=f"{NOT_ANSWERED}session {called(record)} went on in another window since this one opened it, and what "
                                        f"was said there is missing here. Resume it to have all of it: `{adapter.resume(context)}`. "
                                        "Send the message again to go on here without.")
    return Prompted(record, told=told, new=bool(away) or not before or before["contexts"] != record["contexts"])


def holds_another(record: dict, pid: int, context: str) -> bool:
    """Whether another process has the session open. A context that leads to a session whose record does not have it yet is
    of a pickup that was cut off, which had taken the session."""
    return any(c["id"] == context for c in record["contexts"]) and not holds_it(record["held"], pid) and is_open(record)


def missing(record: dict, context: str, pid: int) -> bool:
    """Whether another process went on in the context after `pid` had read it."""
    held = record["held"]
    return bool(held) and not holds_it(held, pid) and held["context"] == context and opened(pid) < held["last"]


def elsewhere(record: dict) -> str:
    """Where the session is open that another process has, with the way there from this one."""
    if not (pane := record["held"]["pane"]):
        return "open in another window, outside tmux"
    return f"open in another window: `tmux {'switch-client' if os.environ.get('TMUX_PANE') else 'attach'} -t {pane}` goes there"


def refusal(adapter, record: dict) -> str:
    kept = "" if adapter.print_mode() else f"{adapter.KEPT} "
    return (f"session {called(record)} is {elsewhere(record)}. One window at a time goes on with it: to go on here, close the other and resume "
            f"it, `{adapter.resume(record['held']['context'])}`. {kept}Where this is wrong, `{COMMAND} free {record['code']}` lets go of it.")


COMMAND = Path(__file__).resolve().parents[1] / "bin" / "sessions"


def called(record: dict) -> str:
    return record["code"] + (f" ({record['names'][0]})" if record["names"] else "")


def started_by(record: dict, root: Path | None = None) -> str:
    """What the session that started this one is called, "" where none did."""
    by = record["started_by"]
    return by and (called(found) if (found := by_context(by, root)) else by)


def anywhere(context: str) -> dict | None:
    """The newest record of the session a context is of, on whichever machine."""
    return max((found for root in roots() if (found := by_context(context, root))), key=newness, default=None)


def newness(record: dict) -> tuple[int, str]:
    """By which of two machines' records of one session is the newer. Two that took it over at once have moved it as often,
    and every machine then has to call the same one newer."""
    return record["machine"]["moves"], record["machine"]["host"]


def moved_away(record: dict | None, context: str) -> dict | None:
    """Another machine's record of the session, where that is the newer or the only one, or this machine's own as the machine
    has it that it was given to, until a copy tells more. One known here is looked for by
    its own id, since a session forked from it shares its context, and since it may have gone on here in contexts the
    other never heard of."""
    copies = [found for root in roots()[1:] if (found := by_context(record["id"] if record else context, root))]
    newest = max(copies, key=newness, default=None)
    if newest and (not record or newness(newest) > newness(record)):
        return newest
    note = gone_to(record["id"]) if record else None
    return record | {"machine": {"host": note.at.rpartition("@")[2], "moves": note.moves + 1}} if note else None


def new_session(adapter, event, pid: int, now: float) -> dict:
    """The record of a context no record has: of a session of its own, or of the one it was cleared from."""
    context = event.session
    why, before = adapter.came_from(event, lambda: left_by(pid))
    if why == "clear" and not by_context(before):  # cleared again before a first prompt, so that one has no record
        before = left_by(pid)
    session = by_context(before) if before else None
    if why == "clear" and session and session["contexts"][-1]["id"] == before and not holds_another(session, pid, before):
        return session | {"contexts": [*session["contexts"], context_of(adapter, context, now, "clear")]}
    record = fresh(new_id(), adapter, context, now, "fork" if why == "fork" else "new") | started_as(pid)
    return record | {"origin": origin(anywhere(before), before)} if why else record | {"held": held_before(context, pid, now)}


def starts(pid: int, name: str, by: str) -> None:
    """Note what the session that process `pid` was started for is called, and the session `by` that started it, empty where none did,
    for the record that the process's first prompt begins."""
    written(records() / "started" / str(pid), json.dumps({"began": began(pid), "name": name, "by": by}))


def started_as(pid: int) -> dict:
    """What `starts` noted of the process, as its record has it, told once: a later session of the process's is its user's."""
    noted = loaded_json(note := records() / "started" / str(pid))
    note.unlink(missing_ok=True)
    if noted.get("began") != began(pid):
        return {}
    given = noted.get("name", "")  # which an older mx does not note
    return {"names": [given] if given else [], "given": given, "started_by": noted["by"]}


def fresh(id: str, adapter, context: str, now: float, why: str) -> dict:
    return DEFAULTS | {"id": id, "code": code_of(id), "contexts": [context_of(adapter, context, now, why)], "machine": {"host": host(), "moves": 0}}


def left_by(pid: int) -> str:
    """The context the process was last heard of in; a base harness may run no hook as it leaves one."""
    held = [record["held"] for record in recorded_under(records(), opened(pid) - 1) if holds_it(record["held"], pid)]
    return max(held, key=lambda h: h["last"], default={"context": ""})["context"]


def context_of(adapter, context: str, now: float, why: str) -> dict:
    return {"id": context, "harness": adapter.name, "since": now, "why": why}


def origin(session: dict | None, context: str) -> dict:
    return {"session": session["id"] if session else "", "context": context}


def taken(record: dict, adapter, context: str, pid: int, now: float) -> dict:
    """The record as process `pid` goes on with the session in a context."""
    contexts = record["contexts"]
    if contexts[-1]["id"] != context:
        contexts = [*contexts, context_of(adapter, context, now, "resume")]
    return record | {"contexts": contexts, "held": holder(pid, context, now)}


def said_of(adapter, event) -> dict:
    """What the session runs on and how full its context is, as far as its base harness has said; None for a fullness that
    is no longer known."""
    return {field: said for field, said in adapter.runs_on(event).items() if said or field == "context"}


def resumed(adapter, event, pid: int, now: float) -> tuple[dict | None, str]:
    """The record of the session a process opened again, and what its user is told of it. The process goes on with it,
    where no other has it open."""
    with locked():
        record = by_context(event.session)
        if record and holds_another(record, pid, event.session):
            return record, f"Session {called(record)} is {elsewhere(record)}. A message typed here is not answered as long as it is."
        if record and not moved_away(record, event.session):
            save(taken(record, adapter, event.session, pid, now))
        return record, ""


def went_over(adapter, event, pid: int, now: float) -> dict | None:
    """The record of the session that goes on in the context a process went over to, or of the fork it began there. None
    where the process held no session."""
    with locked():
        if by_context(event.session) or not left_by(pid):
            return None
        return save(taken(new_session(adapter, event, pid, now), adapter, event.session, pid, now))


def compacted(adapter, event, pid: int, now: float) -> dict | None:
    """The record of the session whose context was compacted; None where this process does not hold it."""
    with locked():
        if not (record := by_context(event.session)) or not holds_it(record["held"], pid):
            return None
        return save(record | {"contexts": [*record["contexts"], context_of(adapter, event.session, now, "compact")]})


def turn_ended(adapter, event, pid: int, now: float) -> None:
    """Its name follows the work: the title of its page, and until it has one, the title its first context goes by."""
    with locked():
        record = by_context(event.session)
        if not record or not holds_it(record["held"], pid):
            return
        first = len({c["id"] for c in record["contexts"]}) == 1
        name = page_title(event.session) or (adapter.titled(event) if first else "")
        names = [name, *(n for n in record["names"] if n != name)] if name else record["names"]
        save(record | {"names": names, "held": holder(pid, event.session, now), "cwd": str(event.cwd), **said_of(adapter, event)})


def page_title(session: str) -> str:
    """The H1 of the page a context has, empty where it has none."""
    for home in homes():
        try:
            return m[1].strip() if (m := re.search(r"^# (.+)$", (home / "session-pages" / session / "session.md").read_text(), re.M)) else ""
        except OSError:
            continue
    return ""


def newest_headline(session: str) -> str:
    """The H1 of the newest turn record on the page a context has, empty where it has none."""
    turns = [turn for home in homes() for turn in (home / "session-pages" / session / "turns").glob("*.md") if turn.stem.isdigit()]
    newest = max(turns, key=lambda turn: int(turn.stem), default=None)
    return m[1].strip() if newest and (m := re.search(r"^# (.+)$", newest.read_text(), re.M)) else ""


def kept_status(event) -> dict:
    """What the status line last said of the context, for `runs_on` of a base harness that has one."""
    kept = loaded_json(statuses() / f"{event.session}.json")
    return {"runs_on": {k: kept[k] for k in ("model", "effort")}, "context": kept["context"]} if kept else {}


def printing_on(adapter, model: str = "", effort: str = "") -> dict:
    """The same of a run in print mode, which draws no status line: what the hook was told, and beside that what the
    command that started it asked for. Nothing says how full its context is."""
    argv = next((argv for pid, argv in above() if adapter.is_it(pid, argv)), [])
    asked = {flag: after for flag, after in pairwise(word for given in argv for word in given.split("=", 1)) if flag in ("--model", "--effort")}
    on = {"model": model or asked.get("--model", ""), "effort": effort or asked.get("--effort", "")}
    return {"runs_on": on if on["model"] else None, "context": None}



# ---- a handoff, a move, and a hand on it ----------------------------------------------


def picked_up(context: str, before: str, now: float) -> dict | None:
    """The record of the session that goes on in `context`, which picked up a handoff written in the context `before`: it
    joins the session that wrote it, whose id its own then leads to. One handoff is all a context goes on from, and only
    the first to pick one up goes on as its session; any other names it as where it came from.
    A session of another machine is taken over from there where that machine answers. None outside a base harness, and
    where the records are off."""
    adapter, pid = harness_process()
    if not (context and pid) or off():
        return None
    with locked():
        wrote = by_context(before)
        away = moved_away(wrote, before)
        own = by_context(context) or save(taken(fresh(new_id(), adapter, context, now, "new"), adapter, context, pid, now))
        mine = [c for c in own["contexts"] if c["id"] == context]
        rest = [c for c in own["contexts"] if c["id"] != context]
        same = bool(wrote) and wrote["id"] == own["id"]
        if before == context or mine and same or any(c["why"] in ("handoff", "fork") for c in mine):
            return own
        if away and away["contexts"][-1]["id"] == before and (copied := answering(away, now)):
            wrote, away = brought(away, copied), None
        went_on = {"contexts": [context_of(adapter, context, now, "handoff"), *mine[1:]], "held": holder(pid, context, now)}
        joins = not away and wrote and wrote["contexts"][-1]["id"] == before
        if mine and rest:  # cleared from a session that has nothing to do with the handoff, which goes on without this context
            save(own | {"contexts": rest, "held": None})
        if not joins:
            itself = {"id": (id := new_id()), "code": code_of(id), "names": []} if rest else {}
            lead(context, (own | itself)["id"])
            return save(own | went_on | itself | {"origin": origin(away or wrote, before)})
        lead(context if rest else own["id"], wrote["id"])
        # as often moved as the one it gives up, so that a machine that one came from finds this newer
        machine = {"host": host(), "moves": max(r["machine"]["moves"] for r in (wrote, own))}
        return save(wrote | {"cwd": own["cwd"], "machine": machine, "names": [*dict.fromkeys([*filter(None, [own["given"]]), *wrote["names"]])]} | went_on | {"contexts": [*wrote["contexts"], *went_on["contexts"]]})


def arrived(context: str, copied: Path) -> dict | None:
    """The record of the session a context is of, moved here from the machine whose records are copied in `copied`; None
    where that one has none, and where the records here are off."""
    if off() or not (record := by_context(context, copied)):
        return None
    with locked():
        here = record_in(records(), record["id"])
        return here if here and newness(here) > newness(record) else brought(record, copied)  # it went on here since


def brought(record: dict, copied: Path) -> dict:
    here = record_in(records(), record["id"]) or record
    moves = max(record["machine"]["moves"], here["machine"]["moves"]) + 1
    claim(record["id"], machine_of(copied.parents[len(IN_A_HOME.parts) - 1]), moves)
    (records() / "ids" / record["id"]).unlink(missing_ok=True)  # it may have been joined to another here, and that one to it there
    for id, code in given_up(copied)[record["id"]].items():
        lead(id, record["id"])
        give(code, id)
    return save(record | {"held": None, "machine": {"host": host(), "moves": moves}})


def answering(record: dict, now: float) -> Path | None:
    """The copy of the records of the machine that has a session, where it answers."""
    home = copy_with(record)
    return home / IN_A_HOME if home and now - pulled_at(home) < ANSWERS_WITHIN else None


def copy_with(record: dict) -> Path | None:
    """The newest copy of a home that holds this very record."""
    return max((home for home in copied_homes() if record_in(home / IN_A_HOME, record["id"]) == record), key=pulled_at, default=None)


def let_go(id: str) -> dict | None:
    """Forget the process that holds a session of this machine, so the next to prompt in it goes on."""
    with locked():
        return save(record | {"held": None}) if (record := record_in(records(), id)) else None


# ---- which machine has it --------------------------------------------------------------


@dataclass(frozen=True)
class Away:
    """Which other machine has a session, and as of how many of its moves."""

    at: str
    moves: int


@dataclass(frozen=True)
class Claim:
    """That this machine has a session, which the machine `to` is still to hear."""

    session: str
    to: str
    moves: int
    unanswered: dict | None = field(default=None, compare=False)  # a message (`mailbox.py`) for the session, should `to` not answer


def machine() -> str:
    """This one, `user@host`, as `hosts targets` lists it. MX_MACHINE says it in a check, which has several on one host."""
    return os.environ.get("MX_MACHINE") or f"{pwd.getpwuid(os.getuid()).pw_name}@{host()}"


def gone_to(id: str) -> Away | None:
    """The other machine that has a session, by its id; None where this one has it, and where nothing says who does.
    A record here that has moved oftener is of a session that came back, so its one write is what brings it back."""
    try:
        note = json.loads((records() / "away" / f"{id}.json").read_text())
        away = Away(str(note["at"]), int(note["moves"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    record = record_in(records(), id)
    return None if record and record["machine"]["moves"] > away.moves else away


def is_here(id: str) -> bool:
    """Whether this machine has the session, and with it its mailbox."""
    return record_in(records(), id) is not None and gone_to(id) is None


def let_go_to(id: str, at: str, moves: int | None = None) -> bool:
    """Write that the machine `at` has the session since its `moves`th move, by default since now; False where that
    is known here already, or something newer. From then on this machine keeps no mailbox of it, whether or not `at` has taken it yet."""
    if at == machine():
        return False
    with locked():
        record, known = record_in(records(), id), gone_to(id)
        here = record["machine"]["moves"] if record else 0
        moves = here if moves is None else moves
        if known == Away(at, moves) or moves < (known.moves if known else here):
            return False
        written(records() / "away" / f"{id}.json", json.dumps({"at": at, "moves": moves}))
        return True


def stays(context: str) -> None:
    """Take back a session let go of here that no other machine has taken, as where a move broke off before its release was
    written. One that took it has moved it once more."""
    with locked():
        if (record := by_context(context)) and (note := gone_to(record["id"])) and note.moves == record["machine"]["moves"]:
            save(record | {"machine": {"host": host(), "moves": note.moves + 1}})


def claim(id: str, to: str, moves: int) -> None:
    path = records() / "claims" / f"{id}:{to}.json"
    written(path, json.dumps(loaded_json(path) | {"session": id, "to": to, "moves": moves}))


def unless_answered(id: str, to: str, message: dict | None) -> None:
    """Have the session told this if `to` does not answer; nothing where it has heard of the session already."""
    path = records() / "claims" / f"{id}:{to}.json"
    if said := loaded_json(path):
        written(path, json.dumps(said | {"unanswered": message}))


def claims() -> list[Claim]:
    found = []
    for path in sorted((records() / "claims").glob("*.json")):
        try:
            said = json.loads(path.read_text())
            found.append(Claim(str(said["session"]), str(said["to"]), int(said["moves"]), said.get("unanswered")))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return found


def claim_heard(id: str, by: str, moves: int) -> None:
    if any((held.session, held.to) == (id, by) and held.moves <= moves for held in claims()):
        (records() / "claims" / f"{id}:{by}.json").unlink(missing_ok=True)


# ---- every machine's -------------------------------------------------------------------


def copied_homes() -> list[Path]:
    """The copy of each user's home on each other machine, `<host>/<user>`."""
    return [path.with_name(path.name.removesuffix(".pulled.json")) for path in sorted((Path.home() / COPIES).glob("*/*.pulled.json"))]


def machine_of(copied: Path) -> str:
    """The machine a copied home is of, as `machine` names it."""
    return f"{copied.name}@{copied.parent.name}"


def pulled_at(copied: Path) -> float:
    return loaded_json(copied.with_name(f"{copied.name}.pulled.json")).get("at", 0)


def given_up(root: Path) -> defaultdict[str, dict[str, str]]:
    """By the id of each session, the codes of those that were joined to it, by their ids."""
    names = [path.name for path in (root / "ids").glob("*")]
    codes = {id: name for name in names if CODE <= len(name) < 16 for id in given_to(root, name) if id.startswith(name)}
    found = defaultdict(dict)
    for id in filter(ID.fullmatch, names):
        found[led(root, id)][id] = codes.get(id, id[:CODE])
    return found


def ids_of(record: dict, was: dict[str, str]) -> list[str]:
    """Everything but a name that names a session: its id and code, those of the sessions it `was`, and its contexts' ids."""
    return list(dict.fromkeys([record["id"], record["code"], *was, *was.values(), *(c["id"] for c in record["contexts"])]))


def every_session(now: float) -> tuple[list[dict], list[dict]]:
    """Every place whose sessions can be read here, this machine first, each {"host", "user", "at", "answered"}, `at` being
    when it was read; and the record of every session, the newest where two places hold one, with its `state` and
    `was`, the codes of the sessions joined to it by their ids. One given up is none, where that is the newest known of it."""
    places = [{"host": host(), "user": Path.home().name, "at": now, "answered": True}]
    places += [{"host": home.parent.name, "user": home.name, "at": pulled_at(home), "answered": now - pulled_at(home) < ANSWERS_WITHIN}
               for home in copied_homes()]
    sessions, gone = {}, set()
    for root, running in ((records(), live_sessions()), *((home / IN_A_HOME, running_in(home)) for home in copied_homes())):
        processes = {session.pid: session for session in running}
        was = given_up(root)
        for record in recorded_under(root, given_up_too=True):
            known = sessions.get(id := record["id"])
            if not known or newness(record) > newness(known):
                sessions[id] = record | {"state": state_of(record, processes), "was": was[id]}
                (gone.add if leads_to(root, id) else gone.discard)(id)
    return places, [record for id, record in sessions.items() if id not in gone]


def state_of(record: dict, processes: dict[int, LiveSession]) -> str:
    """`ended`, or what the registry of the base harness that runs it says it does."""
    held = record["held"]
    entry = processes.get(held["pid"]) if held else None
    return entry.state if entry and entry.began in ("", held["began"]) and entry.id == held["context"] else "ended"


def running_in(copied: Path) -> list[LiveSession]:
    """What the registries in the copy of a home list."""
    return [session for adapter in implementing("record") for home in dict.fromkeys(path.parents[1] for path in sorted(copied.glob(adapter.REGISTRY)))
            for session in adapter.registered(home)]


def drop_ended(copied: Path, runs: Callable[[int, str], bool]) -> None:
    """Rid the registries in the copy of a home of each entry but those of a process that `runs`, told its pid and when it
    began, says does. A base harness leaves the entry of a process that was killed behind."""
    for adapter in implementing("record"):
        for path in copied.glob(adapter.REGISTRY):
            if not any(str(s.pid) == path.stem and runs(s.pid, s.began) for s in adapter.registered(path.parents[1])):
                path.unlink(missing_ok=True)


def meant(which: str, sessions: list[dict]) -> list[dict]:
    """The sessions `which` names: by a code or an id, theirs, one given up or a context's; by the name; by a name one had
    before; or by the start of an id."""
    wanted = which.strip().casefold()
    ids = lambda r: map(str.casefold, ids_of(r, r["was"]))
    ways = (lambda r: wanted in ids(r), lambda r: wanted in map(str.casefold, r["names"][:1]), lambda r: wanted in map(str.casefold, r["names"]),
            lambda r: any(id.startswith(wanted) for id in ids(r)))
    return next((found for way in ways if wanted and (found := [r for r in sessions if way(r)])), [])
