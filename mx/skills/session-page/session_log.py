"""The session page's log: one JSON line per decision its hooks and its narrator make."""

import contextlib
import json
from datetime import UTC, datetime
from pathlib import Path

LOG = Path.home() / "logs" / "session-page" / "log.jsonl"


def entries() -> list[dict]:
    """The log's lines, oldest first; none where there is no log to read."""
    try:
        return [json.loads(line) for line in LOG.read_text().splitlines()]
    except OSError:
        return []


def log(session_id: str | None, **entry: object) -> None:
    """Fails open: a log that cannot be written never holds up the turn it describes."""
    with contextlib.suppress(OSError):
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a") as f:
            f.write(json.dumps({"ts": datetime.now(UTC).isoformat(timespec="seconds"), "session_id": session_id, **entry}) + "\n")
