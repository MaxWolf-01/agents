"""The session page's log: one JSON line per decision its hooks and its narrator make."""

import contextlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

LOG = Path.home() / "logs" / "session-page" / "log.jsonl"


def entries() -> list[dict]:
    """The log's lines, oldest first; none where there is no log to read. A line cut short, by a disk that filled or a host
    that went down as it was written, is skipped."""
    try:
        lines = LOG.read_text(errors="replace").splitlines()
    except OSError:
        return []
    found = []
    for line in lines:
        with contextlib.suppress(ValueError):
            found.append(json.loads(line))
    return [entry for entry in found if isinstance(entry, dict)]


def log(session_id: str | None, **entry: object) -> None:
    """Fails open: a log that cannot be written never holds up the turn it describes."""
    with contextlib.suppress(OSError):
        LOG.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps({"ts": datetime.now(UTC).isoformat(timespec="seconds"), "session_id": session_id, **entry}) + "\n"
        with LOG.open("ab+") as f:
            if f.tell():
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b"\n":
                    line = "\n" + line  # after a line cut short, which would take this one with it
            f.write(line.encode())
