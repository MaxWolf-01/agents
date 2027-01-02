"""Work that has to survive a crash, an outage and a reboot, in one place for every program of mx's.

A piece of work has a name, `<program>:<id>`, and says what goes on with it (--go). It is on the disk when `put` returns, and it is
unfinished until its program exits 0 or somebody says `end`. `unfinished watch`, one a machine, starts the program again for whatever
nobody holds: after a crash, after a boot, and when it is due.

    unfinished put <name> [--about JSON] [--due SECS|@EPOCH] [--go "PROGRAM ARGS"]
                              new work. A name is taken once, so a put can be repeated: it prints `new`, or `known` where it changed
                              nothing, also after the work has ended. Without --go it is a message, which waits until its receiver says
                              `end`. A finished name is known for 30 days.
    unfinished go [<name>]    runs `PROGRAM ARGS <name>`, with what the work is about in $UNFINISHED_ABOUT, and holds the work meanwhile;
                              without a name, all that can go on now. The program's exit says how it went: 0, the work is done; 75, not
                              now, try later, as often as it takes; any other, it failed. Five failures with no step finished between them
                              set the work aside.
    unfinished step <name> <step> [--again | --seen CMD] [--file PATH] -- COMMAND
                              for the program that `go` runs. Runs COMMAND once and prints what it printed; a finished step prints that
                              again and runs nothing. A step that was cut off in its middle may have happened: with --again it is run
                              again, with --seen CMD answers (exit 0 and the step's output, or not 0 where it has not happened), and with
                              neither `step` exits 97 and runs nothing. It exits 97 as well where COMMAND is killed.
                              --file, once for each, names a file that COMMAND writes: it is forced to the disk before the step counts as
                              finished. Without it a power cut can keep the step and take the file.
                              For a step that is no command: --begin before it, then --gave TEXT, or --failed where it can be done again.
    unfinished end <name>     ends it: the receiver has the message, or nobody wants the work any more. Exits 1 if it had ended.
    unfinished resume <name> [--cut]
                              takes up what was set aside; --cut lets its cut-off step run again.
    unfinished list [PREFIX] [--json] [--plain]
                              all unfinished work on this machine, whose ever it is. A step that has begun and not ended has a `…`.
    unfinished show <name> [--json] [--plain]
                              one piece of work, finished or not, by its name or any part of it. Where several match it lists them and
                              exits 1.
    unfinished copy [FILE]    a whole copy, made while others write, over FILE or over the machine's own, `copy.db`.
                              `unfinished watch` makes that one ten minutes after the last where anything changed. A backup takes a copy
                              and never the live file.
    unfinished watch          the service.

What a program has to know from one run to the next, and is no work, is a state: `mx-state --help`. Both are in one database.

JSON schemas. list: [WORK]. show: WORK, or [WORK] where several match.

    WORK = {"name", "stands": "running"|"ready"|"cut off"|"due"|"put off"|"set aside"|"message"|"ended", "about": JSON, "go": [str],
            "asked", "due": epoch|null, "steps": {step: {"began", "again", "ended", "gave"}}, "fails", "off", "aside": epoch|null,
            "path": the PATH it was asked for with, "why": str|null, "ended": epoch|null, "by": {"pid", "born"}|null}

A database that is damaged is noticed by whatever reads it next. What can be read of it is saved, the rest comes from the last copy, the
damaged file stays beside the new one, and a piece of work named `unfinished-work:damaged-…` that is set aside says so.

$UNFINISHED_DIR is where all this is (default ~/.local/state/mx/unfinished).

Examples:

    unfinished put job:build --go "job-end go" --about '{"tell": "rkft"}'
    unfinished show build
    unfinished copy /mnt/backup/unfinished.db
"""

STATE_DOC = """The states of mx's programs: what one has to know from one run to the next, and may not lose in a crash, an outage or a reboot.

    mx-state show [<state>]   prints it as JSON, null where there is none; without a name, every state here by its name.
    mx-state change <state> -- FILTER
                              gives FILTER the state as JSON (null at first), stores what it prints, whole, and prints that. Where FILTER
                              fails nothing is stored, and the exit is FILTER's. Nothing waits for FILTER: where another changed the state
                              meanwhile, FILTER is run again on what that one left.

They are in the database of unfinished work; `unfinished --help` says where that is and what happens when it is damaged.

JSON schema. show without a name: {name: JSON}.

Examples:

    mx-state change starts -- jq '.highest += 1'
    mx-state show starts | jq .highest
    mx-state show | jq keys
"""

import contextlib
import fcntl
import hashlib
import json
import os
import re
import select
import shlex
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import NamedTuple, TypeVar
from urllib.parse import quote

# $UNFINISHED_WAITS and $UNFINISHED_NOW, a clock that stands still, are the checks'.
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9@._:+-]{0,180}")
WAITS = tuple(map(float, os.environ.get("UNFINISHED_WAITS", "60 300 1800 7200").split()))  # seconds until the next try, the last of them from then on
FAILS = 5  # with no step finished between them, before work is set aside
AT_ONCE = 8  # programs a watch runs side by side
RECHECK = 30  # seconds: nothing tells that the last child of a holder that died has let go
REMEMBERED = 30 * 86400  # seconds a finished name is remembered, so that a second put of it is known
COPY_EVERY = 600  # seconds between two copies, and so what a damaged database can cost at most
GAP = 10_000  # rows in turn that cannot be read before the end of a damaged table is taken to be reached
NOT_NOW = 75  # sysexits.h, EX_TEMPFAIL
CUT = 97  # none that a command of mx's exits with
COPY = "copy.db"
IN_A_HOME = Path(".local/state/mx/unfinished")
F_OFD_GETLK, F_OFD_SETLK, TFD_TIMER_CANCEL_ON_SET = 36, 37, 2  # Linux's, which the Pythons uv installs do not name
UNCHANGED = "mode=ro&immutable=1"  # how a copy is opened, which nobody writes to
T = TypeVar("T")


class CutOff(Exception):
    """The step began, and nobody knows whether it happened."""


class Damaged(Exception):
    """The database holds what nobody wrote."""


FAILS_BY = (sqlite3.Error, Damaged, UnicodeDecodeError)  # the last where SQLite's message quotes what it cannot read


def now() -> float:
    return float(os.environ.get("UNFINISHED_NOW") or time.time())


def on_disk(at: Path) -> None:
    fd = os.open(at, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


# --- the store: `change` changes one record, which is on the disk when it returns

# No index, which damage could make hide a record (ADR 0009).
SCHEMA = "CREATE TABLE records(id INTEGER PRIMARY KEY, kind TEXT, name TEXT, ended REAL, sum INTEGER, record TEXT)"
ROW = "kind, name, ended, sum, record"


def connected(at: Path, how: str = "mode=rw") -> sqlite3.Connection:
    """With no write-ahead log, for https://www.sqlite.org/wal.html#walresetbug (ADR 0009). The journal is emptied and not deleted, since at
    FULL its deletion is not forced to the disk (https://www.sqlite.org/pragma.html#pragma_synchronous)."""
    db = sqlite3.connect(f"file:{quote(str(at.absolute()))}?{how}", uri=True, isolation_level=None, timeout=30)
    try:
        for pragma in ("journal_mode = TRUNCATE", "synchronous = FULL", "cell_size_check = ON"):
            db.execute(f"PRAGMA {pragma}")
    except FAILS_BY:
        db.close()
        raise
    return db


def summed(kind: str, name: str, ended: float | None, record: str) -> int:
    """SQLite notices a damaged page by its structure alone, and never a changed letter in a record."""
    return zlib.crc32(repr((kind, name, ended, record)).encode())


def write(db: sqlite3.Connection, kind: str, name: str, record: dict, new: bool = True) -> None:
    text = json.dumps(record, ensure_ascii=False)
    row = (kind, name, record.get("ended"), summed(kind, name, record.get("ended"), text), text)
    if new:
        db.execute(f"INSERT INTO records({ROW}) VALUES (?, ?, ?, ?, ?)", row)
    elif db.execute(f"UPDATE records SET ({ROW}) = (?, ?, ?, ?, ?) WHERE kind = ? AND name = ?", (*row, kind, name)).rowcount != 1:
        raise Damaged(f"{name} is not there once")


def parsed(*row: object) -> dict:
    return json.loads(as_written(*row))


def as_written(kind: str, name: str, ended: float | None, its_sum: int, record: str) -> str:
    if summed(kind, name, ended, record) != its_sum:
        raise Damaged(f"the record of {name} is not as it was written")
    return record


def is_damage(why: Exception) -> bool:
    """Whether the database is damaged, and not busy, full, or out of reach."""
    if isinstance(why, (Damaged, UnicodeDecodeError)):
        return True
    code = getattr(why, "sqlite_errorcode", None) or 0
    return (code & 0xFF in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_FORMAT)
            or code in (sqlite3.SQLITE_IOERR_READ, sqlite3.SQLITE_IOERR_SHORT_READ, sqlite3.SQLITE_IOERR_DATA, sqlite3.SQLITE_IOERR_CORRUPTFS)
            or str(why).startswith(("no such", "Could not decode", "unsupported file format")))


def says_it_is_read_only(why: Exception, at: Path) -> bool:
    """Whether the database's header alone forbids to write it, and not the disk or the file's permissions."""
    return getattr(why, "sqlite_errorcode", None) == sqlite3.SQLITE_READONLY and os.access(at, os.W_OK)


def readable(db: sqlite3.Connection) -> Iterator[tuple[str, str, dict]]:
    """Every record of the table that is as it was written, whatever is damaged between them."""
    at = missed = 0
    while missed < GAP:
        try:
            row = db.execute(f"SELECT id, {ROW} FROM records WHERE id >= ? ORDER BY id LIMIT 1", (at,)).fetchone()
            if row is None:
                return
            yield row[1], row[2], parsed(*row[1:])
            at, missed = row[0] + 1, 0
        except FAILS_BY:
            at, missed = at + 1, missed + 1


def looked_through(db: sqlite3.Connection) -> None:
    """Raises where any of it is damaged. What nobody finds, or what stands in no list, is what a damaged record may hide."""
    if (said := db.execute("PRAGMA integrity_check(1)").fetchone()[0]) != "ok":
        raise Damaged(said)
    for row in db.execute(f"SELECT {ROW} FROM records"):
        as_written(*row)


class Store:
    """One database, `<number>/unfinished.db`, of which the highest number counts: one is made whole beside the last and then given its number.
    Everybody holds `lock` for as long as a transaction takes, together to read and alone to write, so nobody writes to one that is
    being replaced."""

    def __init__(self, at: Path):
        self.at = at
        at.mkdir(mode=0o700, parents=True, exist_ok=True)

    # --- what is asked of it

    def read(self, kind: str, name: str) -> dict | None:
        return self.using(lambda db: read(db, kind, name))

    def change(self, kind: str, name: str, how: Callable[[dict | None], dict | None]) -> dict | None:
        """What `how` makes of the record, or None where it leaves it."""
        if not NAME.fullmatch(name):
            raise ValueError(f"bad name {name!r}")

        def changed(db: sqlite3.Connection) -> dict | None:
            db.execute("BEGIN IMMEDIATE")
            old = read(db, kind, name)
            # What it leaves as it was is written too: the one that wrote it may have been killed before it was on the disk.
            if (new := how(old)) is not None or old:
                write(db, kind, name, new or old, new=not old)
            db.execute("COMMIT")
            return new
        new = self.using(changed, alone=True)
        self.poke()
        return new

    def poke(self) -> None:
        """Tells the watch that something has changed. Without one there is nobody to tell: it looks at everything as it starts."""
        with contextlib.suppress(OSError):
            fd = os.open(self.at / "poke", os.O_WRONLY | os.O_NONBLOCK)
            try:
                os.write(fd, b".")
            finally:
                os.close(fd)

    def unfinished(self, prefix: str = "") -> list[dict]:
        return self.using(lambda db: unfinished(db, prefix))

    def states(self) -> dict[str, object]:
        def those(db: sqlite3.Connection) -> dict[str, object]:
            looked_through(db)
            return {row[1]: parsed(*row)["state"] for row in db.execute(f"SELECT {ROW} FROM records WHERE kind = 'state' ORDER BY name")}
        return self.using(those)

    def named(self, part: str) -> list[str]:
        """The names of work that have this in them, the unfinished first."""
        def those(db: sqlite3.Connection) -> list[str]:
            looked_through(db)
            return [name for name, in db.execute("SELECT name FROM records WHERE kind = 'work' AND instr(name, ?) ORDER BY ended, name", (part,))]
        return self.using(those)

    def forget(self, before: float) -> None:
        self.using(lambda db: db.execute("DELETE FROM records WHERE ended < ?", (before,)), alone=True)

    def copy(self, to: Path | None = None) -> Path:
        """A copy by SQLite's own backup, looked through before it takes the place of the one before."""
        to = to or self.at / COPY

        def copied(db: sqlite3.Connection) -> None:
            seen = self.number_file().stat()
            begun = f".{to.name}-"
            for one in to.parent.glob(f"{begun}*"):  # left by a copy that was killed
                if not Path("/proc", one.name.removeprefix(begun).partition("-")[0]).exists():
                    one.unlink(missing_ok=True)
            fd, part = tempfile.mkstemp(dir=to.parent, prefix=f"{begun}{os.getpid()}-")
            os.close(fd)
            try:
                with contextlib.closing(connected(Path(part))) as copy:
                    db.backup(copy)
                    looked_through(copy)
                os.utime(part, ns=(seen.st_atime_ns, seen.st_mtime_ns))  # by which copy_due knows that nothing has changed since
                on_disk(Path(part))
                os.replace(part, to)
                on_disk(to.parent)
            finally:
                for left in (part, f"{part}-journal"):
                    Path(left).unlink(missing_ok=True)
        self.using(copied)
        return to

    def copy_due(self) -> float | None:
        """When the next copy is to be made, None where nothing has changed since the last."""
        try:
            last = (self.at / COPY).stat()
        except FileNotFoundError:
            return 0
        return None if last.st_mtime_ns == self.number_file().stat().st_mtime_ns else last.st_ctime + COPY_EVERY

    # --- how it is stored

    @contextlib.contextmanager
    def locked(self, alone: bool) -> Iterator[None]:
        fd = os.open(self.at / "lock", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX if alone else fcntl.LOCK_SH)
            yield
        finally:
            os.close(fd)

    def number(self) -> int:
        return max((int(one.name) for one in self.at.iterdir() if one.name.isdigit()), default=0)

    def number_file(self) -> Path:
        return self.at / str(self.number()) / "unfinished.db"

    def using(self, how: Callable[[sqlite3.Connection], T], alone: bool = False) -> T:
        """What `how` gives, which is called again on a new database where this one turns out to be damaged."""
        renewed, tries = False, 0
        while True:
            tries += 1
            with self.locked(alone):
                if number := self.number():
                    self.placed(self.at / str(number))
                    try:
                        with contextlib.closing(connected(self.number_file())) as db:
                            gave = how(db)
                        break
                    except FAILS_BY as failed:
                        if tries == 3 or not (is_damage(failed) or not self.number_file().exists() or says_it_is_read_only(failed, self.number_file())):
                            raise
                        why = str(failed)
                else:
                    why = "there is none"
            with self.locked(alone=True):
                if self.number() == number:  # nobody else has replaced it since
                    self.renew(number, why)
                    renewed = number > 0
        if renewed:
            self.copy()
        return gave

    def placed(self, database: Path) -> None:
        """Makes sure that the directory's name is on the disk, which whoever gave it that name may have been killed before."""
        if not (database / "placed").exists():
            for one in (self.at, *self.at.absolute().parents[:3]):
                on_disk(one)
            (database / "placed").touch()

    def renew(self, was: int, why: str) -> None:
        """A database made of what can be read of the one before and, for the rest, of the last copy."""
        part = self.at / "part"
        shutil.rmtree(part, ignore_errors=True)
        part.mkdir()
        with contextlib.closing(connected(part / "unfinished.db", "mode=rwc")) as db:
            db.execute(SCHEMA)
            db.execute("BEGIN")
            saved = {(kind, name): record for kind, name, record in self.rows_of(self.at / str(was) / "unfinished.db")} if was else {}
            copied = {(kind, name): record for kind, name, record in self.rows_of(self.at / COPY, UNCHANGED) if (kind, name) not in saved}
            for (kind, name), record in {**{key: from_a_copy(key[0], one) for key, one in copied.items()}, **saved}.items():
                write(db, kind, name, record)
            if was:
                said = (f"the database of unfinished work was damaged ({why}): {len(saved)} records were read from it and {len(copied)} are as the last copy had them, "
                        f"{self.copied_at()}. What was written after that and is not among those read is lost. The damaged one is in {self.at / str(was)}")
                name = f"unfinished-work:damaged-{was}"
                write(db, "work", name, {**fresh(name, None, [], None), "aside": now(), "why": said})
                print(f"mx: {said}", file=sys.stderr)
            db.execute("COMMIT")
        on_disk(part)
        part.rename(self.at / str(was + 1))
        for old in self.at.iterdir():
            if old.name.isdigit() and int(old.name) < was:
                shutil.rmtree(old)

    def rows_of(self, at: Path, how: str = "mode=rw") -> Iterator[tuple[str, str, dict]]:
        if at.exists():
            with contextlib.suppress(*FAILS_BY), contextlib.closing(connected(at, how)) as db:
                yield from readable(db)

    def copied_at(self) -> str:
        with contextlib.suppress(FileNotFoundError):
            return f"made at {time.strftime('%Y-%m-%d %H:%M', time.localtime((self.at / COPY).stat().st_ctime))}"
        return "of which there was none"


def read(db: sqlite3.Connection, kind: str, name: str) -> dict | None:
    if row := db.execute(f"SELECT {ROW} FROM records WHERE kind = ? AND name = ?", (kind, name)).fetchone():
        return parsed(*row)
    looked_through(db)
    return None


def unfinished(db: sqlite3.Connection, prefix: str = "") -> list[dict]:
    looked_through(db)
    rows = db.execute(f"SELECT {ROW} FROM records WHERE kind = 'work' AND ended IS NULL AND substr(name, 1, ?) = ? ORDER BY name", (len(prefix), prefix))
    return [parsed(*row) for row in rows]


def stands_in(at: Path) -> list[Path]:
    """The files of which one changes, or comes to be, with what `set_aside` reads there."""
    if not at.is_dir():
        return [at]
    store = Store(at)
    return [store.number_file(), at / str(store.number() + 1)]


def set_aside(at: Path) -> list[dict]:
    """The work that is set aside in the directory of `unfinished`, or in a copy brought from another machine."""
    if at.is_dir():
        works = Store(at).unfinished()
    elif at.exists():
        with contextlib.closing(connected(at, UNCHANGED)) as db:
            works = unfinished(db)
    else:
        works = []
    return [work for work in works if work["aside"]]


# --- a piece of work, as values


def fresh(name: str, about: object, go: list[str], due: float | None) -> dict:
    """The service has a PATH of its own, and starts what somebody asked for with theirs."""
    return {"name": name, "about": about, "go": go, "path": os.environ.get("PATH", ""), "asked": now(), "due": due, "steps": {}, "by": None, "fails": 0,
            "off": 0, "why": None, "aside": None, "ended": None}


def from_a_copy(kind: str, record: dict) -> dict:
    """Work may have gone on since, or ended, and nobody knows how far."""
    if kind == "state" or record["ended"] or not record["go"]:
        return record
    return {**record, "aside": now(), "why": "the database of unfinished work was damaged, and this is how the last copy had it: it may have gone on since"}


def unknown(work: dict) -> str | None:
    """The step that began and has no end, and that may not be repeated."""
    return next((step for step, one in work["steps"].items() if "ended" not in one and not one["again"]), None)


def taken(work: dict, by: dict) -> dict:
    """Somebody goes on with it. A holder still named in it never came to its end."""
    if work["by"]:
        work = failed(work, "it was cut off")
    return {**work, "by": by, "due": None}


def failed(work: dict, why: str) -> dict:
    fails = work["fails"] + 1
    return {**work, "by": None, "fails": fails, "why": why, "due": now() + WAITS[min(fails, len(WAITS)) - 1], "aside": now() if fails >= FAILS else None}


def left(work: dict, code: int, said: str) -> dict:
    """Its program has exited."""
    if code == 0:
        return {**work, "by": None, "ended": now()}
    if code == NOT_NOW:
        return {**work, "by": None, "off": work["off"] + 1, "why": said, "due": now() + WAITS[min(work["off"], len(WAITS) - 1)]}
    if code > 0 and (step := unknown(work)):  # killed by a signal, it had no say in that yet, and has when it runs again
        return {**work, "by": None, "aside": now(), "why": f"`{step}` was cut off, and whether it happened is not known"}
    return failed(work, said or f"exit {code}")


def ways_on(work: dict) -> str:
    """How work that is set aside goes on, for the one who has to say so. The word of a damaged database has nothing to go on with."""
    name = work["name"]
    if not work["go"]:
        return f"`unfinished end {name}` ends it."
    again = f"`unfinished resume {name} --cut` runs `{step}` once more" if (step := unknown(work)) else f"`unfinished resume {name}` takes it up"
    return f"{again}, `unfinished end {name}` ends it."


def stands(work: dict, held: bool) -> str:
    if work["ended"]:
        return "ended"
    if held:
        return "running"
    if work["aside"]:
        return "set aside"
    if not work["go"]:
        return "message"
    if work["by"]:
        return "cut off"
    if work["due"] and work["due"] > now():
        return "put off" if work["off"] or work["fails"] else "due"
    return "ready"


# --- who holds it: a lock on one byte of one file, which the kernel lets go when the holder and all it started have ended


def lock_at(name: str, how: int) -> bytes:
    return struct.pack("hhqqi4x", how, os.SEEK_SET, int.from_bytes(hashlib.sha256(name.encode()).digest()[:7], "big"), 1, 0)


def process(pid: int) -> dict:
    """Who that is, told from every later process with its pid."""
    born = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[19]
    return {"pid": pid, "born": f"{Path('/proc/sys/kernel/random/boot_id').read_text().strip()}/{born}"}


def lives(by: dict) -> bool:
    """Whether the process that `process` gave is there."""
    with contextlib.suppress(OSError):
        return process(by["pid"]) == by
    return False


# --- what a watch does next


class Next(NamedTuple):
    start: list[str]
    wake: list[float]
    """Times at which there is something to do."""
    ends: list[int]
    """Processes whose end leaves something to do."""


def next_of(works: list[dict], running: dict[str, int], rests: dict[str, float], lives: Callable[[dict], bool]) -> Next:
    """`running` has the pid of each `unfinished go` this watch started, `rests` until when what could not even note its failure is left alone,
    and `lives` says whether the process a work names as its holder is there."""
    can = [work["name"] for work in works if work["go"] and work["stands"] in ("ready", "cut off") and work["name"] not in running and work["name"] not in rests]
    held = [work for work in works if work["stands"] == "running" and work["name"] not in running]
    # Nobody is named where only what a program left behind holds its work.
    named = [work for work in held if work["by"] and lives(work["by"])]
    return Next(can[:AT_ONCE - len(running)],
                [work["due"] for work in works if work["stands"] in ("due", "put off")] + list(rests.values()) + [now() + RECHECK] * (len(named) < len(held)),
                [*running.values(), *(work["by"]["pid"] for work in named)])


# --- the module


def place() -> Path:
    """Not by $XDG_STATE_HOME, which a login over ssh and a service of the same user need not both have."""
    return Path(os.environ.get("UNFINISHED_DIR") or Path.home() / IN_A_HOME)


class States:
    def __init__(self, at: Path | None = None):
        self.store = Store(at or place())

    def show(self, name: str) -> object:
        return (self.store.read("state", name) or {"state": None})["state"]

    def all(self) -> dict[str, object]:
        return self.store.states()

    def change(self, name: str, how: Callable[[object], object]) -> object:
        """What `how` makes of the state. Nobody waits for it: it is called again where another changed the state meanwhile."""
        while True:
            old = self.store.read("state", name)
            new = {"state": how(old and old["state"])}
            if self.store.change("state", name, lambda there: new if there == old else None):
                return new["state"]


class Unfinished:
    def __init__(self, at: Path | None = None):
        self.at = at or place()
        self.store = Store(self.at)

    def put(self, name: str, about: object = None, go: list[str] | tuple = (), due: float | None = None) -> bool:
        """New work or a message, whether it is new. Harmless to repeat."""
        return bool(self.store.change("work", name, lambda old: None if old else fresh(name, about, list(go), due)))

    def end(self, name: str) -> bool:
        return bool(self.store.change("work", name, lambda old: {**old, "ended": now()} if old and not old["ended"] else None))

    def resume(self, name: str, cut: bool = False) -> bool:
        return bool(self.store.change("work", name, lambda old: None if not old or old["ended"] or not old["aside"] or not old["go"] else {
            **old, "aside": None, "fails": 0, "due": None, "steps": {step: one for step, one in old["steps"].items() if not cut or "ended" in one}}))

    def show(self, name: str) -> dict | None:
        return self.store.read("work", name)

    def all(self, prefix: str = "") -> list[dict]:
        return [self.standing(work) for work in self.store.unfinished(prefix)]

    def standing(self, work: dict) -> dict:
        return {**work, "stands": stands(work, self.is_held(work["name"]))}

    def find(self, part: str) -> list[dict]:
        """The one of this name, or all that have this in their names."""
        found = self.store.named(part)
        return [self.standing(self.show(name)) for name in ([part] if part in found else found)]

    # --- holding

    def is_held(self, name: str) -> bool:
        with (self.at / "held").open("ab") as file:
            return struct.unpack("hhqqi4x", fcntl.fcntl(file, F_OFD_GETLK, lock_at(name, fcntl.F_WRLCK)))[0] != fcntl.F_UNLCK

    def lock(self, name: str) -> int | None:
        fd = os.open(self.at / "held", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.fcntl(fd, F_OFD_SETLK, lock_at(name, fcntl.F_WRLCK))
        except (BlockingIOError, PermissionError):
            os.close(fd)
            return None
        return fd

    @contextlib.contextmanager
    def work(self, name: str) -> Iterator["Work | None"]:
        """The work to do steps of, or None where another has it or it has ended. A program that `go` runs has it already."""
        if os.environ.get("UNFINISHED_WORK") == name:
            yield Work(self, name)
        elif (fd := self.lock(name)) is None:
            yield None
        else:
            try:
                yield Work(self, name) if (old := self.show(name)) and not old["ended"] else None
            finally:
                os.close(fd)

    def go(self, name: str, run: "Callable[[dict, int], tuple[int, str]] | None" = None) -> str:
        """Runs its program, and says how it stands afterwards. `run` gives the exit of the program and the last it said."""
        if (fd := self.lock(name)) is None:
            return "running"
        try:
            work = self.store.change("work", name, lambda old: old and old["go"] and not old["ended"] and not old["aside"] and taken(old, process(os.getpid())) or None)
            if work is None:
                return "ended" if (old := self.show(name)) is None or old["ended"] else stands(old, False)
            if not work["aside"]:
                code, said = (run or ran)(work, fd)
                work = self.store.change("work", name, lambda old: None if old["ended"] else left(old, code, said)) or self.show(name)
            return stands(work, False)
        finally:
            os.close(fd)

    # --- what starts the rest again

    def copy_in_time(self) -> list[float]:
        """Makes the copy that is due, and says when the next is."""
        due = self.store.copy_due()
        if due is not None and due <= time.time():
            self.store.forget(now() - REMEMBERED)
            self.store.copy()
            due = self.store.copy_due()
        return [] if due is None else [due]

    def watch(self) -> None:  # pragma: no cover: starts processes and waits on them; test_the_watch_* hold it, and its decisions are next_of's
        if (_lock := self.lock("watch")) is None:
            raise SystemExit("unfinished work: another `unfinished watch` runs here")
        if sys.version_info < (3, 13):
            raise SystemExit(f"unfinished work: the watch needs Python 3.13, and the python3 on its PATH is {sys.version.split()[0]}")
        with contextlib.suppress(FileExistsError):
            os.mkfifo(self.at / "poke")
        poke = os.open(self.at / "poke", os.O_RDWR | os.O_NONBLOCK)
        # On the wall clock, which goes on while the machine sleeps, and told of a clock that is set.
        timer = os.timerfd_create(time.CLOCK_REALTIME, flags=os.TFD_NONBLOCK | os.TFD_CLOEXEC)
        running: dict[str, subprocess.Popen] = {}
        rests: dict[str, float] = {}
        ready()

        while True:
            for name, child in list(running.items()):
                if child.poll() is not None:
                    del running[name]
                    if child.returncode:
                        rests[name] = now() + WAITS[0]
            rests = {name: until for name, until in rests.items() if until > now()}
            works, wake = self.all(), self.copy_in_time()
            for name in next_of(works, {name: child.pid for name, child in running.items()}, rests, lives).start:
                running[name] = subprocess.Popen([command(), "go", name], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
            then = next_of(works, {name: child.pid for name, child in running.items()}, rests, lives)
            wake += then.wake
            os.timerfd_settime(timer, flags=os.TFD_TIMER_ABSTIME | TFD_TIMER_CANCEL_ON_SET, initial=max(min(wake), 1) if wake else 0)
            fds = []
            for pid in then.ends:
                try:
                    fds.append(os.pidfd_open(pid))
                except ProcessLookupError:
                    os.write(poke, b".")
            select.select([poke, timer, *fds], [], [])
            for fd in fds:
                os.close(fd)
            for fd in (poke, timer):
                with contextlib.suppress(BlockingIOError, OSError):
                    os.read(fd, 4096)


def ready() -> None:  # pragma: no cover: test_the_service_* hold it
    """Tells systemd that the watch is on, by sd_notify(3), so that a start of one that cannot run fails."""
    if at := os.environ.pop("NOTIFY_SOCKET", None):
        import socket
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as told:
            told.sendto(b"READY=1", at)


def command() -> Path:  # pragma: no cover: what a watch and a `go` start; test_the_watch_* hold it
    return Path(__file__).resolve().parents[1] / "bin/unfinished"


def ran(work: dict, fd: int) -> tuple[int, str]:  # pragma: no cover: runs the program; test_unfinished_full_path.py holds it
    env = {**os.environ, "UNFINISHED_WORK": work["name"], "UNFINISHED_FD": str(fd), "UNFINISHED_ABOUT": json.dumps(work["about"], ensure_ascii=False),
           "PATH": f"{command().parent}:{work['path']}"}
    with tempfile.TemporaryFile() as err:  # not a pipe, which a server it leaves behind would keep open
        try:
            code = subprocess.run([*work["go"], work["name"]], env=env, pass_fds=[fd], stdin=subprocess.DEVNULL, stderr=err).returncode
        except OSError as why:
            code = 127
            err.write(str(why).encode())
        err.seek(max(0, err.seek(0, os.SEEK_END) - 1000))
        return code, err.read().decode(errors="replace").strip().rpartition("\n")[2]


class Work:
    """A piece of work that this process, or the `go` above it, holds."""

    def __init__(self, unfinished: Unfinished, name: str):
        self.unfinished, self.name = unfinished, name

    @property
    def about(self) -> object:
        return self.unfinished.show(self.name)["about"]

    def begin(self, step: str, again: bool = False) -> tuple[bool, object]:
        """Whether the step is finished, and what it gave. Otherwise it has begun, unless it was cut off: CutOff."""
        one = self.unfinished.show(self.name)["steps"].get(step)
        if one and "ended" in one:
            return True, one["gave"]
        if one and not again:
            raise CutOff(step)
        self._step(step, {"began": now(), "again": again})
        return False, None

    def finish(self, step: str, gave: object = None, files: list[Path] | tuple = ()) -> object:
        for file in files:
            on_disk(file)
            on_disk(file.absolute().parent)
        one = self.unfinished.show(self.name)["steps"].get(step) or {"began": now(), "again": False}
        self._step(step, {**one, "ended": now(), "gave": gave}, fails=0, off=0, why=None)
        return gave

    def step(self, step: str, do: Callable[[], object], again: bool = False, seen: Callable[[], object] | None = None, files: list[Path] | tuple = ()) -> object:
        """What `do` gives, called once. After a cut, `seen` says what it gave, or None where it has not happened. `files` are those
        `do` writes, forced to the disk before the step counts as finished."""
        try:
            finished, gave = self.begin(step, again)
        except CutOff:
            if not seen:
                raise
            if (gave := seen()) is not None:
                return self.finish(step, gave, files)
            finished = False
        if finished:
            return gave
        try:
            gave = do()
        except CutOff:
            raise
        except Exception:
            self.failed(step)
            raise
        return self.finish(step, gave, files)

    def failed(self, step: str) -> None:
        """It began and has ended without what it was to give, so there is nothing unknown about it: it can be done again."""
        self._step(step, None)

    def end(self) -> None:
        self.unfinished.end(self.name)

    def _step(self, step: str, one: dict | None, **also: object) -> None:
        def how(work: dict) -> dict:
            steps = {name: was for name, was in work["steps"].items() if name != step}
            return {**work, **also, "steps": {**steps, step: one} if one else steps}
        self.unfinished.store.change("work", self.name, how)


# --- the command

ACCENT, DIM, GOOD, BAD = "36", "2", "32", "31"
COLOURS = {"running": GOOD, "ready": GOOD, "ended": DIM, "set aside": BAD, "cut off": BAD}


def painter(plain: bool) -> Callable[[str, str], str]:
    if plain or not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
        return lambda _, text: text
    return lambda colour, text: f"\033[{colour}m{text}\033[0m"


def when(at: float) -> str:
    return time.strftime("%H:%M" if abs(at - now()) < 43200 else "%Y-%m-%d %H:%M", time.localtime(at))


def said_of(work: dict) -> str:
    return f"{work['stands']} {when(work['due'])}" if work["stands"] in ("due", "put off") else work["stands"]


def listed(works: list[dict], paint: Callable[[str, str], str]) -> str:
    rows = [("NAME", "STANDS", "ASKED", "STEPS", "WHY")]
    for work in works:
        steps = [name if "ended" in one else f"{name}…" for name, one in work["steps"].items()]
        rows.append((work["name"], said_of(work), when(work["asked"]), " ".join(steps) or "-", work["why"] or ""))
    widths = [max(map(len, column)) for column in zip(*rows, strict=True)]
    lines = [[cell.ljust(width) for cell, width in zip(row, widths, strict=True)] for row in rows]
    drawn = [paint(DIM, "  ".join(lines[0]).rstrip())]
    drawn += ["  ".join((paint(ACCENT, name), paint(COLOURS.get(work["stands"], DIM), stand), *rest)).rstrip()
              for work, (name, stand, *rest) in zip(works, lines[1:], strict=True)]
    return "\n".join(drawn)


def shown(work: dict, paint: Callable[[str, str], str]) -> str:
    text = lambda value: value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=1).replace("\n", "\n" + " " * 11)
    rows = [("why", work["why"]), ("asked", when(work["asked"])), ("due", work["due"] and when(work["due"])), ("ended", work["ended"] and when(work["ended"])),
            ("goes on", work["go"] and shlex.join([*work["go"], work["name"]])), ("held by", work["by"] and f"process {work['by']['pid']}"),
            ("tries", (work["fails"] or work["off"]) and f"failed {work['fails']} times, put off {work['off']} times"),
            ("about", work["about"] is not None and text(work["about"])),
            *((f"step {name}", f"{when(one['began'])}, " + (f"finished, gave {text(one['gave'])}" if "ended" in one else "not finished")) for name, one in work["steps"].items())]
    ways = {"set aside": ways_on(work), "message": f"`unfinished end {work['name']}` ends it.",
            "ended": ""}.get(work["stands"], f"`unfinished go {work['name']}` goes on with it now, `unfinished end {work['name']}` ends it.")
    return "\n".join([f"{paint(ACCENT, work['name'])}  {paint(COLOURS.get(work['stands'], DIM), said_of(work))}",
                      *(f"  {paint(DIM, label.ljust(8))} {value}" for label, value in rows if value), *([ways] if ways else [])])


def arguments() -> "argparse.ArgumentParser":
    import argparse
    parser = argparse.ArgumentParser(prog="unfinished", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, usage="unfinished <command> ...")
    commands = parser.add_subparsers(dest="verb", required=True, metavar="command", help=argparse.SUPPRESS)

    def verb(name: str, *words: str, **flags: dict) -> None:
        one = commands.add_parser(name, description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
        for word in words:
            one.add_argument(word.strip("[]"), nargs="?" if word[0] == "[" else None)
        for flag, how in flags.items():
            one.add_argument(f"--{flag}", **how)
    on = {"action": "store_true"}
    verb("put", "name", about={"type": json.loads}, due={"type": moment}, go={"type": shlex.split, "default": []})
    verb("go", "[name]")
    verb("step", "name", "step", again=on, seen={}, file={"type": Path, "action": "append", "default": []}, begin=on, gave={}, failed=on)
    verb("end", "name")
    verb("resume", "name", cut=on)
    verb("list", "[prefix]", json=on, plain=on)
    verb("show", "name", json=on, plain=on)
    verb("copy", "[file]")
    verb("watch")
    return parser


def moment(text: str) -> float:
    return float(text[1:]) if text[0] == "@" else now() + float(text)


def parted(args: list[str]) -> tuple[list[str], list[str]]:
    """What stands before `--`, and the command after it."""
    return (args[:args.index("--")], args[args.index("--") + 1:]) if "--" in args else (args, [])


def main(args: list[str]) -> int:
    args, after = parted(args)
    given = arguments().parse_args(args)
    try:
        return did(Unfinished(), given, after)
    except ValueError as why:
        raise SystemExit(f"unfinished work: {why}") from None


def did(unfinished: Unfinished, given: "argparse.Namespace", after: list[str]) -> int:
    match given.verb:
        case "put":
            print("new" if unfinished.put(given.name, given.about, given.go, given.due) else "known")
        case "go" if given.name:
            print(f"{given.name}  {unfinished.go(given.name)}")
        case "go":  # pragma: no cover: starts a process for each; the cases of cut_checks.py go on by it
            ready = [work["name"] for work in unfinished.all() if work["stands"] in ("ready", "cut off")]
            children = [subprocess.Popen([command(), "go", name], start_new_session=True) for name in ready]
            return max([child.wait() for child in children], default=0)
        case "step":
            return step(unfinished, given, after)
        case "end":
            return 0 if unfinished.end(given.name) else 1
        case "resume":
            if not unfinished.resume(given.name, given.cut):
                raise SystemExit(f"unfinished work: nothing named {given.name} is set aside here; `unfinished list` shows what there is")
        case "list":
            works = unfinished.all(given.prefix or "")
            print(json.dumps(works, ensure_ascii=False) if given.json else listed(works, painter(given.plain)) if works else "no unfinished work")
            if any(work["go"] for work in works) and not unfinished.is_held("watch"):
                print("unfinished work: no `unfinished watch` runs here, so none of it goes on by itself", file=sys.stderr)
        case "show":
            return show(unfinished.find(given.name), given)
        case "copy":
            print(unfinished.store.copy(Path(given.file) if given.file else None))
        case "watch":  # pragma: no cover: runs until it is killed
            unfinished.watch()
    return 0


def show(found: list[dict], given: "argparse.Namespace") -> int:
    if len(found) == 1:
        print(json.dumps(found[0], ensure_ascii=False) if given.json else shown(found[0], painter(given.plain)))
        return 0
    if not found:
        print(f"unfinished work: nothing here has {given.name} in its name; `unfinished list` shows what there is", file=sys.stderr)
    else:
        print(f"unfinished work: {len(found)} have {given.name} in their names; `unfinished show` takes any of them", file=sys.stderr)
        print(json.dumps(found, ensure_ascii=False) if given.json else listed(found, painter(given.plain)))
    return 1


def state_main(args: list[str]) -> int:
    import argparse
    args, by = parted(args)
    parser = argparse.ArgumentParser(prog="mx-state", description=STATE_DOC, formatter_class=argparse.RawDescriptionHelpFormatter, usage="mx-state <command> ...")
    commands = parser.add_subparsers(dest="verb", required=True, metavar="command", help=argparse.SUPPRESS)
    for verb, many in (("show", "?"), ("change", None)):
        commands.add_parser(verb, description=STATE_DOC, formatter_class=argparse.RawDescriptionHelpFormatter).add_argument("state", nargs=many)
    given, states = parser.parse_args(args), States()
    if given.verb == "change" and not by:
        parser.error("change takes a FILTER after `--`")
    try:
        match given.verb:
            case "change":
                gave = states.change(given.state, lambda old: filtered(old, by))
            case "show" if given.state:
                gave = states.show(given.state)
            case _:
                gave = states.all()
    except (ValueError, OSError) as why:
        raise SystemExit(f"mx-state: {why}") from None
    print(json.dumps(gave, ensure_ascii=False))
    return 0


def filtered(old: object, by: list[str]) -> object:  # pragma: no cover: runs the filter; test_a_filter_* hold it
    out = subprocess.run(by, input=json.dumps(old), stdout=subprocess.PIPE, text=True)
    if out.returncode:
        raise SystemExit(out.returncode)
    return json.loads(out.stdout)


def step(unfinished: Unfinished, given: "argparse.Namespace", after: list[str]) -> int:
    if os.environ.get("UNFINISHED_WORK") != given.name:
        raise SystemExit(f"unfinished work: {given.name} is not held here; `unfinished go {given.name}` runs its program")
    work = Work(unfinished, given.name)

    def ran() -> str:  # pragma: no cover: runs the step's command; the cases of cut_checks.py do
        done = subprocess.run(after, stdout=subprocess.PIPE, text=True, pass_fds=[int(os.environ["UNFINISHED_FD"])])
        if done.returncode < 0:  # killed in its middle
            raise CutOff(given.step)
        done.check_returncode()
        return done.stdout.rstrip("\n")

    def seen() -> str | None:  # pragma: no cover: runs the caller's command; test_a_step_that_was_cut_off_* holds it
        done = subprocess.run(["sh", "-c", given.seen], stdout=subprocess.PIPE, text=True)
        return None if done.returncode else done.stdout.rstrip("\n")

    try:
        if given.failed:
            work.failed(given.step)
        elif given.gave is not None:
            work.finish(given.step, given.gave, given.file)
        elif given.begin:
            finished, gave = work.begin(given.step, given.again)
            print(json.dumps({"finished": finished, "gave": gave}))
        elif gave := work.step(given.step, ran, again=given.again, seen=seen if given.seen else None, files=given.file):
            print(gave)
    except CutOff:
        print(f"unfinished work: `{given.step}` of {given.name} was cut off, and whether it happened is not known", file=sys.stderr)
        return CUT
    except subprocess.CalledProcessError as failed:
        return failed.returncode
    return 0
