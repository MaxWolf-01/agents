"""The threads a context left without a home, as the thread reader (`../handoff/thread_reader.py`) found them, and what became
of each since: in that context's directory, for the page of whoever picked its handoff up.

The file is there, empty, from the pickup that starts the reader on, so a context is read once.
What became of a filed ticket is asked of its tracker as the page is read, so nobody records it twice.
"""

import json
import re
import subprocess
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path

THREADS = "threads.json"  # in the directory of the session whose threads they are


@dataclass(frozen=True)
class Thread:
    title: str
    words: str  # the user's own, or an older handoff's, which `note` then says
    ticket: str = ""  # the path of the ticket filed for it; empty where none was
    note: str = ""  # its priority and the reason for it, or why no ticket was filed
    left: str = ""  # what the commit says that took the ticket out of its tracker; empty while it is there

    @property
    def dropped(self) -> bool:
        """Whether it has no ticket, or one that left unfinished: `tracker retire` words the commit that takes out a finished one."""
        return not self.ticket or bool(self.left) and not self.left.startswith("retire ")


@dataclass(frozen=True)
class Threads:
    at: datetime  # when they were read, or the reading began where it has not ended
    ended: bool = False
    failed: str = ""  # why they could not be read
    found: tuple[Thread, ...] = ()


def write(directory: Path, found: list[Thread], failed: str = "") -> None:
    part = (directory / THREADS).with_suffix(".part")
    part.write_text(json.dumps({"failed": failed, "found": [asdict(t) for t in found]}, ensure_ascii=False, indent=1) + "\n")
    part.replace(directory / THREADS)


def read(directory: Path) -> Threads | None:
    """None where the session's threads were never looked for."""
    try:
        text, at = (directory / THREADS).read_text(), datetime.fromtimestamp((directory / THREADS).stat().st_mtime).astimezone()
    except FileNotFoundError:
        return None
    if not text:
        return Threads(at)
    held = json.loads(text)
    found = (Thread(**one) for one in held["found"])
    return Threads(at, True, held["failed"], tuple(
        replace(t, left=removed(Path(t.ticket))) if t.ticket and not Path(t.ticket).exists() else t for t in found))


def removed(ticket: Path) -> str:
    """What the commit that took the ticket's file out says, short of the `drop <slug>:` it opens with and of what follows its first
    paragraph, where a hook puts trailers."""
    said = subprocess.run(["git", "-C", str(ticket.parent.parent), "log", "-1", "--diff-filter=D", "--format=%B", "--", f"{ticket.parent.name}/{ticket.name}"],
                          capture_output=True, text=True).stdout
    return re.sub(rf"^drop {re.escape(ticket.stem)}:?\s*", "", " ".join(said.strip().partition("\n\n")[0].split())) or "no reason given"
