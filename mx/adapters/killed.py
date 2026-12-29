"""The sessions on this host that were killed and have not gone on since, as `mx/services/killed-sessions` writes them down.

Each is a `<id>.json` under `killed()`:

    {"id": str, "harness": str, "home": str, "cwd": str, "name": str, "at": float, "cause": str}

`id` is its context's, as its base harness has it, `name` what the user knew it by, `at` when it died and `cause` what killed it,
empty where nothing tells.
"""

from pathlib import Path

from base_harness import loaded_json, state, write_whole
from looks import globbed


def killed() -> Path:
    return state() / "killed"


def killed_sessions() -> list[dict]:
    """The one killed last first."""
    records = map(loaded_json, globbed(killed(), "*.json"))
    return sorted(filter(None, records), key=lambda record: record["at"], reverse=True)


def keep_killed(record: dict) -> None:
    write_whole(killed() / f"{record['id']}.json", record)


def drop_killed(session: str) -> None:
    (killed() / f"{session}.json").unlink(missing_ok=True)
