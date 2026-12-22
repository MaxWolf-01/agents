"""Read the payload its status line is handed as a Status, and keep each session's last."""

import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from base_harness import claimed
from operation_hook import state

ADAPTER_DEFINES = ("owns_status", "status", "account_of", "named_account")
KEPT_FOR = 7 * 86400  # seconds a session's status is kept after its status line last ran
WEEK, FIVE_HOURS = 7 * 86400, 5 * 3600  # in seconds


@dataclass(frozen=True)
class Limit:
    """One of a plan's limits on use, and how much of it is used."""

    id: str  # as the base harness names it
    window: str  # its window as a person says it: `week`, `5h`
    seconds: int  # how long the window is; 0 where nothing says
    used: float  # in percent
    resets_at: float | None  # seconds since the epoch; None where nothing says
    models: str = ""  # the models it holds for; empty for all of the plan's


@dataclass(frozen=True)
class Status:
    """What a base harness hands its status line about a session."""

    session: str  # empty until it has an id
    home: Path
    cwd: Path
    model: str  # empty until one is chosen
    effort: str  # empty where the model has none, or its name says it
    mode: str  # how it runs, where the base harness leaves showing that to its status line
    lasted: int | None  # seconds from its first entry to its last
    context_used: float  # in percent
    context_tokens: int
    limits: tuple[Limit, ...]  # as they are drawn, those of the same models together


def statuses() -> Path:
    """The directory that holds each session's last status, `<session>.json`: the one place a session's context use
    and its plan's limits are kept, since a base harness hands them to its status line alone."""
    return state() / "status"


def read_status(payload: dict) -> tuple[object, Status]:
    """What a status line was handed, and the adapter whose base harness handed it."""
    adapter = claimed("status", lambda adapter: adapter.owns_status(payload))
    return adapter, adapter.status(payload)


def keep_status(adapter, status: Status) -> None:
    """Keep `status` as the session's last:

        {"harness": str, "session": str, "home": str, "account": str, "at": float, "model": str, "effort": str,
         "context": {"used": float, "tokens": int},
         "limits": [{"id": str, "window": str, "seconds": int, "used": float, "resets_at": float|null, "models": str}]}

    `account` is the one whose token the session runs on, empty where the base harness has no accounts, `at` when it was kept, and the rest is as `Status` and
    `Limit` have it."""
    path = statuses() / f"{status.session}.json"
    if not path.exists():
        for old in statuses().glob("*"):
            if old.stat().st_mtime < time.time() - KEPT_FOR:
                old.unlink(missing_ok=True)
    write_whole(path, {
        "harness": adapter.name, "session": status.session, "home": str(status.home),
        "account": adapter.named_account() or adapter.account_of(status.home), "at": time.time(), "model": status.model, "effort": status.effort,
        "context": {"used": status.context_used, "tokens": status.context_tokens},
        "limits": [asdict(limit) for limit in status.limits]})


def write_whole(path: Path, entry: dict) -> None:
    """Whole or not at all, since a reader may come at any moment."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(f".{os.getpid()}")
    partial.write_text(json.dumps(entry))
    partial.replace(path)
