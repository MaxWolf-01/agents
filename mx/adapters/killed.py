"""The sessions on this host that were killed and have not gone on since, as `mx/services/killed-sessions` writes them down.

Each is a `<id>.json` under `killed()`:

    {"id": str, "harness": str, "home": str, "cwd": str, "name": str, "at": float, "cause": str}

`id` is its context's, as its base harness has it, `name` what the user knew it by, `at` when it died and `cause` what killed it,
empty where nothing tells.
"""

import fcntl
from pathlib import Path

from base_harness import loaded_json, state, write_whole
from looks import globbed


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


def lock_file() -> Path:
    """Locked by the service for as long as it runs."""
    return state() / "killed-sessions.lock"


def watched() -> bool:
    """Whether the service runs, without which no killed session is written down."""
    try:
        with lock_file().open() as lock:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except FileNotFoundError:
        return False
    except BlockingIOError:
        return True
    return False
