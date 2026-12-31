"""What a machine led that is not part of the lead: out of every place that is read as live, with a note, and deleted once its day has come.

Each is a directory of `~/.local/state/mx/superseded`, laid out as the home it was led from.
"""

import fcntl
import json
import shutil
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path

from leading import DRAIN, DRAIN_KEEPS, HYPERVISOR, INPUTS, NOT_LED, QUEUE, Move

AT = Path(".local/state/mx/superseded")
NOTE = "SUPERSEDED.json"
DAYS = 30
STAYS = DAYS * 24 * 3600
WHAT = {QUEUE: "queue", HYPERVISOR: "hypervisor", INPUTS: "hypervisor", DRAIN: "drain", **dict.fromkeys(DRAIN_KEEPS, "drain")}


@dataclass(frozen=True)
class Superseded:
    led_by: str
    by: str
    """The machine that leads instead; the same one where it had this before it took the lead over, or before its disk was put back."""
    lead: int | None
    """The number of the lead that superseded it; None where the machine's disk was put back or replaced."""
    since: float | None
    """Up to when the lead has it; None where it does not have all of it."""
    to: float
    """When it was last written."""
    goes: float
    """When it is deleted."""

    @property
    def new(self) -> bool:
        """Whether it holds anything the lead went on without."""
        return self.to > (self.since or 0)

    @property
    def said(self) -> str:
        whose = f"lead {self.lead}, which {self.by} took over" if self.lead else f"what the disk of {self.led_by} was put back to, or replaced by"
        lacks = ("Nothing in it is missing there." if not self.new else f"What was written from {clock(self.since)} to {clock(self.to)} is in no other place." if self.since
                 else f"The lead does not have all of it. It was last written {clock(self.to)}.")
        return f"Superseded by {whose}. This is what {self.led_by} held, and nothing reads it. {lacks} It is never joined to the lead, and deletes itself on {day(self.goes)}: there is nothing to decide."


def by_move(move: Move, led_by: str, to: float) -> Superseded:
    return Superseded(led_by, move.name, move.number, move.took.get(led_by) or None, to, 0)


def add(name: str, note: Superseded) -> Path:
    """The directory of that name, its note written before anything lies in it. It goes so many days after the last that came to it."""
    into = Path.home() / AT / name
    with held():
        had = read(into)
        write(into, replace(note, to=max(note.to, had.to) if had else note.to))
    return into


def write(into: Path, note: Superseded) -> None:
    note = replace(note, goes=time.time() + STAYS)
    fields = {"note": note.said, "led_by": note.led_by, "by": note.by, "lead": note.lead, "from": note.since, "to": note.to, "goes": note.goes}
    into.mkdir(parents=True, exist_ok=True)
    coming = into / f".{NOTE}.new"
    coming.write_text(f"{json.dumps(fields, indent=1)}\n")
    coming.replace(into / NOTE)


def read(at: Path) -> Superseded | None:
    try:
        said = json.loads((at / NOTE).read_text())
    except FileNotFoundError:
        return None
    return Superseded(said["led_by"], said["by"], said["lead"], said["from"], said["to"], said["goes"])


def free(at: Path) -> Path:
    """<at>, or the next name beside it that nothing has: a move that broke off may have put one there."""
    return next(one for one in (at, *(at.with_name(f"{at.name}.{number}") for number in range(2, 1000))) if not one.exists())


def move(part: Path, into: Path) -> None:
    """Moves what lies at <part> of the home there. A sign-in stays: it is the machine's own."""
    at, to = Path.home() / part, free(into / part)
    to.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(at, to)
    for own in NOT_LED:
        if Path(own).is_relative_to(part) and (had := to / Path(own).relative_to(part)).exists():
            (Path.home() / own).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(had, Path.home() / own)


def lying(home: Path | None = None) -> dict[Path, Superseded]:
    return {one: note for one in sorted(((home or Path.home()) / AT).glob("*/")) if (note := read(one))}


def holds(at: Path) -> list[str]:
    """What of the lead lies there."""
    return list(dict.fromkeys(what for part, what in WHAT.items() if (at / part).exists()))


def prune() -> list[Path]:
    """Deletes those whose day has come."""
    with held():
        going = Path.home() / AT / ".going"
        if going.exists():  # a deletion that broke off
            shutil.rmtree(going)
        gone = [one for one, note in lying().items() if note.goes <= time.time()]
        for one in gone:
            one.rename(going)
            shutil.rmtree(going)
    return gone


@contextmanager
def held() -> Iterator[None]:
    (Path.home() / AT).mkdir(parents=True, exist_ok=True)
    with (Path.home() / AT / ".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def last_written(at: Path) -> float:
    """When what is led of <at> was, 0 where there is nothing: of the hypervisor's directory its memory, and what else is there only where it has none."""
    files = [at] if at.is_file() else [one for one in at.rglob("*") if one.is_file() and not any(one.match(own) for own in NOT_LED)]
    files = [one for one in files if one.stat().st_size]
    return max((one.stat().st_mtime for one in [one for one in files if (at / "optchat") in one.parents] or files), default=0)


def clock(at: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(at))


def day(at: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(at))
