"""The sessions on this host that ended unexpectedly and have not gone on since, as `mx/services/killed-sessions` writes them down.

Each is a `<id>.json` under `killed_directory()`:

    {"id": str, "harness": str, "home": str, "cwd": str, "name": str, "at": float, "cause": str, "seen"?: true}

`id` is its context's, as its base harness has it, `name` what the user knew it by, `at` when it ended and `cause` what ended it,
empty where nothing tells. `seen` is there once the user has looked at it.
"""

import os
from pathlib import Path

from base_harness import began, loaded_json, state, write_whole
from looks import globbed, stamp

UNIT = "killed-sessions.service"
"""The user unit that runs the service."""


def killed_directory() -> Path:
    return state() / "killed"


def killed_sessions() -> list[dict]:
    """The one killed last first."""
    records = map(loaded_json, globbed(killed_directory(), "*.json"))
    return sorted(filter(None, records), key=lambda record: record["at"], reverse=True)


def keep_killed(record: dict) -> None:
    write_whole(killed_directory() / f"{record['id']}.json", record)


def drop_killed(session: str) -> None:
    (killed_directory() / f"{session}.json").unlink(missing_ok=True)


def see_killed(until: float) -> None:
    """The user has looked at those that ended by then."""
    for record in killed_sessions():
        if record["at"] <= until and not record.get("seen"):
            keep_killed(record | {"seen": True})


def watched_file() -> Path:
    """What the service knows, its process among it: "pid" and "started"."""
    return state() / "watched-sessions.json"


def watched_by() -> int | None:
    """The process of the service; None where it does not run, without which nothing is written down."""
    kept = loaded_json(watched_file()) if stamp(watched_file()) else {}
    return kept["pid"] if kept and began(kept["pid"]) == (kept["started"] or "") else None


def installed() -> bool:
    """Whether the user has the unit."""
    return stamp(Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd/user" / UNIT) is not None
