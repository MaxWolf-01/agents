"""Keep a record of mx's own of each session, on the machine it runs on, and read every machine's.

A session outlasts its contexts: a handoff, a `/clear`, a compaction and a resume go on with it, and a fork starts one
of its own. Every session a base harness runs mx's hooks in has a record, `<id>.json` under `records()`:

    {"id": str, "names": [str],
     "contexts": [{"id": str, "harness": str, "since": float, "why": "new|clear|handoff|compact|resume|fork"}],
     "origin": {"session": str, "context": str}|null,
     "held": {"pid": int, "began": str, "pane": str, "context": str, "last": float}|null,
     "machine": {"host": str, "moves": int},
     "cwd": str, "runs_on": {"model": str, "effort": str},
     "context": {"used": float, "tokens": int}|null}

`names` has the newest first, `contexts` the newest last, each by its base harness's own id, which a compaction keeps.
`origin` is the session a fork came from, whose id is empty where that one has no record.
`held` is the process that last went on with the session, in which context, and when it was last heard of.
`moves` counts the moves from machine to machine, so the higher of two machines' records of one session is the newer.

Beside the records, `ids/<an id>` holds the id that one leads to: a context's its session's, and that of a session a
pickup joined to another the other's.
It is written before the record it leads to, so what a process that dies in between leaves is finished at the next prompt.
A reader fills in the fields a record lacks, and a writer keeps those it does not know, since sessions that run an older
mx and a newer one share the directory. So a field keeps its shape for good, and what needs another is a new field.

decisions/0005 has why, and what happens where something fails.
"""

import fcntl
import json
import os
import re
import secrets
import signal
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from base_harness import implementing
from looks import looked, stamp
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
    "id": str, "names": [str], "contexts": [{"id": str, "harness": str, "since": NUMBER, "why": str}], "origin": (None, {"session": str, "context": str}),
    "held": (None, {"pid": int, "began": str, "pane": str, "context": str, "last": NUMBER}), "machine": {"host": str, "moves": int},
    "cwd": str, "runs_on": {"model": str, "effort": str}, "context": (None, {"used": NUMBER, "tokens": int})}
DEFAULTS = {"names": [], "origin": None, "held": None, "machine": {"host": "", "moves": 0},
            "cwd": "", "runs_on": {"model": "", "effort": ""}, "context": None}


# ---- what names a session ----------------------------------------------------

LETTERS, DIGITS = "fkmrtwxy", "24679"  # no two of them look alike, or sound alike read out in English or German
ID = re.compile(f"[{LETTERS}][{LETTERS}{DIGITS}]{{15}}")
DRAWS = 100  # more never fail but where nearly every short form is taken, which ends the drawing


def short(id: str) -> str:
    """What a session is called by. A longer start of the id names it as well."""
    return id[:5]


def new_id() -> str:
    """A letter first, so that none reads as a number."""
    for _ in range(DRAWS):
        drawn = secrets.choice(LETTERS) + "".join(secrets.choice(LETTERS + DIGITS) for _ in range(15))
        if not any(next(directory.glob(f"{short(drawn)}*"), None) for root in roots() for directory in (root, root / "ids")):
            break
    return drawn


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


@contextmanager
def within(seconds: float) -> Iterator[None]:
    """Give up on what runs longer."""
    def late(*_: object) -> None:
        raise TimeoutError(f"it took longer than {seconds} s")
    before = signal.signal(signal.SIGALRM, late)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def led(root: Path, id: str) -> str:
    """The id of the session that `id`, a context's or a session's, leads to; `id` itself where it leads nowhere."""
    seen = {id}
    while (on := leads_to(root, id)) and on not in seen:
        seen.add(id := on)
    return id


def leads_to(root: Path, id: str) -> str:
    looked(path := root / "ids" / id)
    try:
        return on if ID.fullmatch(on := path.read_text(errors="replace")) else ""
    except OSError:
        return ""


def lead(id: str, to: str) -> None:
    if led(records(), id) != to:
        written(records() / "ids" / id, to)


read_before: dict[Path, tuple[tuple, dict | None]] = {}
"""What a program that goes on running, as the hub does, last read of each record, by the file's stamp then."""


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
    path = root / f"{id}.json"
    if not (at := stamp(path)):
        return None
    if (before := read_before.get(path)) and before[0] == at:
        return before[1]
    try:
        record = DEFAULTS | json.loads(path.read_text())
        found = record if fits(record, SHAPE) and record["id"] == id and record["contexts"] else None
    except (OSError, ValueError, TypeError):
        found = None
    read_before[path] = at, found
    return found


def recorded_under(root: Path, since: float = 0) -> list[dict]:
    """Every record written since then, but one its session has given up."""
    paths = [path for path in sorted(root.glob("*.json")) if not since or path.stat().st_mtime >= since]
    return [record for path in paths if not leads_to(root, path.stem) and (record := record_in(root, path.stem))]


def by_context(context: str, root: Path | None = None) -> dict | None:
    """The record of the session a context is of, by its base harness's id."""
    root = root or records()
    if found := record_in(root, led(root, context)):
        return found
    if (root / "ids" / context).is_file():  # and names no record, as one a disk damaged does not
        return next((r for r in recorded_under(root) if any(c["id"] == context for c in r["contexts"])), None)
    return None


def save(record: dict) -> dict:
    if not fits(record, SHAPE):  # which would read as a damaged one from here on
        raise ValueError(f"no record has this content: {record}")
    for context in {c["id"] for c in record["contexts"]}:
        lead(context, record["id"])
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
                    f"of its own, {short(record['id'])}.")
        elif before:
            record = before
        elif (known := led(records(), context)) != context:
            record = fresh(known, adapter, context, now, "new")
            told = f"The record of session {short(known)} could not be read and is begun anew."
        else:
            record = new_session(adapter, event, pid, now)
        if holds_another(record, pid, context):
            return Prompted(record if before else save(record), refused=NOT_ANSWERED + refusal(adapter, record))
        missed, record = missing(record, context, pid), taken(record, adapter, context, pid, now)
        save(record | {"cwd": str(event.cwd), **said_of(adapter, event)})
    if missed:
        return Prompted(record, refused=f"{NOT_ANSWERED}session {called(record)} went on in another process since this one opened it, and what "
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


def refusal(adapter, record: dict) -> str:
    held = record["held"]
    pane = f" in tmux pane {held['pane']}" if held["pane"] else ""
    kept = "" if adapter.print_mode() else f"{adapter.KEPT} "
    return (f"session {called(record)} is open in process {held['pid']}{pane}, and one process at a time goes on with it. Go on there; or "
            f"close it there and resume it here, `{adapter.resume(held['context'])}`. {kept}Where this is wrong, "
            f"`{COMMAND} free {short(record['id'])}` lets go of it.")


COMMAND = Path(__file__).resolve().parents[1] / "bin" / "sessions"


def called(record: dict) -> str:
    return short(record["id"]) + (f" ({record['names'][0]})" if record["names"] else "")


def anywhere(context: str) -> dict | None:
    """The newest record of the session a context is of, on whichever machine."""
    return max((found for root in roots() if (found := by_context(context, root))), key=lambda r: r["machine"]["moves"], default=None)


def moved_away(record: dict | None, context: str) -> dict | None:
    """Another machine's record of the session, where that is the newer or the only one. A session forked from it here
    shares the context and no more."""
    copies = [found for root in roots()[1:] if (found := by_context(context, root)) and (not record or led(root, record["id"]) == found["id"])]
    newest = max(copies, key=lambda r: r["machine"]["moves"], default=None)
    return newest if newest and (not record or newest["machine"]["moves"] > record["machine"]["moves"]) else None


def new_session(adapter, event, pid: int, now: float) -> dict:
    """The record of a context no record has: of a session of its own, or of the one it was cleared from."""
    context = event.session
    why, before = adapter.came_from(event, lambda: left_by(pid))
    if why == "clear" and not by_context(before):  # cleared again before a first prompt, so that one has no record
        before = left_by(pid)
    session = by_context(before) if before else None
    if why == "clear" and session and session["contexts"][-1]["id"] == before and not holds_another(session, pid, before):
        return session | {"contexts": [*session["contexts"], context_of(adapter, context, now, "clear")]}
    record = fresh(new_id(), adapter, context, now, "fork" if why == "fork" else "new")
    return record | {"origin": origin(anywhere(before), before)} if why else record | {"held": held_before(context, pid, now)}


def fresh(id: str, adapter, context: str, now: float, why: str) -> dict:
    return DEFAULTS | {"id": id, "contexts": [context_of(adapter, context, now, why)], "machine": {"host": host(), "moves": 0}}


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
    """What the session runs on and how full its context is, as far as its base harness has said."""
    return {field: said for field, said in adapter.runs_on(event).items() if said}


def resumed(adapter, event, pid: int, now: float) -> None:
    """A process opened the session again: it goes on with it, where no other has it open."""
    with locked():
        record = by_context(event.session)
        if record and not holds_another(record, pid, event.session) and not moved_away(record, event.session):
            save(taken(record, adapter, event.session, pid, now))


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


def kept_status(event) -> dict:
    """What the status line last said of the context, for `runs_on` of a base harness that has one."""
    kept = loaded_json(statuses() / f"{event.session}.json")
    return {"runs_on": {k: kept[k] for k in ("model", "effort")} if kept else None, "context": kept.get("context")}


def printing_on(adapter, model: str = "", effort: str = "") -> dict:
    """The same of a run in print mode, which draws no status line: what the hook was told, and beside that what the
    command that started it asked for."""
    argv = next((argv for pid, argv in above() if adapter.is_it(pid, argv)), [])
    asked = {flag: after for flag, after in pairwise(argv) if flag in ("--model", "--effort")}
    on = {"model": model or asked.get("--model", ""), "effort": effort or asked.get("--effort", "")}
    return {"runs_on": on if on["model"] else None}



# ---- a handoff, a move, and a hand on it ----------------------------------------------


def picked_up(context: str, before: str, fork: bool, now: float) -> dict | None:
    """The record of the session that goes on in `context`, which picked up a handoff written in the context `before`: a
    continuation joins the session that wrote it, whose id its own then leads to. One handoff is all a context goes on
    from, and only the first to pick one up goes on as its session; any other, and a fork, names it as where it came from.
    None outside a base harness, and where the records are off."""
    adapter, pid = harness_process()
    if not (context and pid) or off():
        return None
    with locked():
        wrote = by_context(before)
        away = moved_away(wrote, before)
        own = by_context(context) or save(taken(fresh(new_id(), adapter, context, now, "new"), adapter, context, pid, now))
        mine = [c for c in own["contexts"] if c["id"] == context]
        rest = [c for c in own["contexts"] if c["id"] != context]
        same = bool(wrote) and wrote["id"] == own["id"] and not fork
        if before == context or mine and same or any(c["why"] in ("handoff", "fork") for c in mine):
            return own
        went_on = {"contexts": [context_of(adapter, context, now, "fork" if fork else "handoff"), *mine[1:]], "held": holder(pid, context, now)}
        joins = not fork and not away and wrote and wrote["contexts"][-1]["id"] == before
        if mine and rest:  # cleared from a session that has nothing to do with the handoff, which goes on without this context
            save(own | {"contexts": rest, "held": None})
        if not joins:
            id = new_id() if rest else own["id"]
            lead(context, id)
            return save(own | went_on | {"id": id, "names": own["names"][:0 if rest else None], "origin": origin(away or wrote, before)})
        lead(context if rest else own["id"], wrote["id"])
        record = save(wrote | {"cwd": own["cwd"]} | went_on | {"contexts": [*wrote["contexts"], *went_on["contexts"]]})
        if not rest:
            (records() / f"{own['id']}.json").unlink(missing_ok=True)
        return record


def arrived(context: str, copied: Path) -> dict | None:
    """The record of the session a context is of, moved here from the machine whose records are copied in `copied`; None
    where that one has none, and where the records here are off."""
    if off() or not (record := by_context(context, copied)):
        return None
    with locked():
        here = record_in(records(), record["id"]) or record
        moves = max(record["machine"]["moves"], here["machine"]["moves"]) + 1
        for id in given_up(copied).get(record["id"], []):
            lead(id, record["id"])
        return save(record | {"held": None, "machine": {"host": host(), "moves": moves}})


def let_go(id: str) -> dict | None:
    """Forget the process that holds a session of this machine, so the next to prompt in it goes on."""
    with locked():
        return save(record | {"held": None}) if (record := record_in(records(), id)) else None


# ---- every machine's -------------------------------------------------------------------


def copied_homes() -> list[Path]:
    """The copy of each user's home on each other machine, `<host>/<user>`."""
    return [path.with_name(path.name.removesuffix(".pulled.json")) for path in sorted((Path.home() / COPIES).glob("*/*.pulled.json"))]


def pulled_at(copied: Path) -> float:
    return loaded_json(copied.with_name(f"{copied.name}.pulled.json")).get("at", 0)


def given_up(root: Path) -> dict[str, list[str]]:
    """By the id of each session that others were joined to, theirs."""
    found: dict[str, list[str]] = {}
    for path in (root / "ids").glob("*"):
        if ID.fullmatch(path.name):
            found.setdefault(led(root, path.name), []).append(path.name)
    return found


def ids_of(record: dict, root: Path | None = None) -> list[str]:
    """Every id that names a session: its own, those it was given up from and its contexts'."""
    return list(dict.fromkeys([record["id"], *given_up(root or records()).get(record["id"], []), *(c["id"] for c in record["contexts"])]))


def every_session(now: float) -> tuple[list[dict], list[dict]]:
    """Every place whose sessions can be read here, this machine first, each {"host", "user", "at", "answered"}, `at` being
    when it was read; and the record of every session, the newest where two places hold one, with its `state` and
    `was`, the ids it was given up from."""
    places = [{"host": host(), "user": Path.home().name, "at": now, "answered": True}]
    places += [{"host": home.parent.name, "user": home.name, "at": pulled_at(home), "answered": now - pulled_at(home) < ANSWERS_WITHIN}
               for home in copied_homes()]
    sessions: dict[str, dict] = {}
    for root, running in ((records(), live_sessions()), *((home / IN_A_HOME, running_in(home)) for home in copied_homes())):
        processes = {session.pid: session for session in running}
        was = given_up(root)
        for record in recorded_under(root):
            known = sessions.get(record["id"])
            if not known or record["machine"]["moves"] > known["machine"]["moves"]:
                sessions[record["id"]] = record | {"state": state_of(record, processes), "was": was.get(record["id"], [])}
    return places, list(sessions.values())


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
    """The sessions `which` names: by an id, theirs, one given up or a context's; by the name; by a name one had before; or
    by the start of an id."""
    wanted = which.strip().casefold()

    def ids(r: dict) -> list[str]:
        return [r["id"], *r["was"], *(c["id"].casefold() for c in r["contexts"])]

    ways = (lambda r: wanted in ids(r), lambda r: wanted in map(str.casefold, r["names"][:1]), lambda r: wanted in map(str.casefold, r["names"]),
            lambda r: any(id.startswith(wanted) for id in ids(r)))
    return next((found for way in ways if wanted and (found := [r for r in sessions if way(r)])), [])
