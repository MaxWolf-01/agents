"""Read the payload its status line is handed as a Status, and keep each session's last."""

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

from base_harness import claimed
from operation_hook import state
from use_kept import keep_use

ADAPTER_DEFINES = ("owns_status", "status", "account_of", "named_account", "plan_of_limit")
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
    context_window: int  # the most tokens its context can hold; 0 where nothing says
    limits: tuple[Limit, ...]  # as they are drawn, those of the same models together
    # A number that differs after each answer and stays at a redraw, where the base harness hands `limits` on from the
    # session's last answer; None where it reads them apart from the answers, and only a change of theirs says they are new.
    answer_mark: float | None


def statuses() -> Path:
    """The directory that holds each session's last status, `<session>.json`: the one place a session's context use
    and the limits it was last handed are kept, since a base harness hands them to its status line alone."""
    return state() / "status"


def read_status(payload: dict) -> tuple[object, Status]:
    """What a status line was handed, and the adapter whose base harness handed it."""
    adapter = claimed("status", lambda adapter: adapter.owns_status(payload))
    return adapter, adapter.status(payload)


def keep_status(adapter, status: Status, now: float) -> None:
    """Keep limits that are new in the log of each plan's use, and `status` as the session's last:

        {"harness": str, "session": str, "home": str, "account": str, "at": float, "model": str, "effort": str,
         "context": {"used": float, "tokens": int}, "context_window": int,
         "limits": [{"id": str, "window": str, "seconds": int, "used": float, "resets_at": float|null, "models": str}],
         "limits_at": float|null, "answer_mark": float|null}

    `account` is the one whose token the session runs on, empty where the base harness has no accounts, `at` when it was
    kept, `limits_at` when its limits came, null where nothing tells, and the rest is as `Status` and `Limit` have it."""
    path = statuses() / f"{status.session}.json"
    if not path.exists():
        for old in statuses().glob("*"):
            if old.stat().st_mtime < now - KEPT_FOR:
                old.unlink(missing_ok=True)
    last = loaded_json(path)
    plan = {"harness": adapter.name, "home": str(status.home), "account": adapter.named_account() or adapter.account_of(status.home)}
    limits, limits_at = dated_limits(status, last, plan.items() <= last.items(), now)
    if limits_at == now:
        for limit in status.limits:
            if account := adapter.plan_of_limit(limit, plan["account"]):
                keep_use(f"{adapter.name}/{account}", [limit], now)
    write_whole(path, plan | {
        "session": status.session, "at": now, "model": status.model, "effort": status.effort,
        "context": {"used": status.context_used, "tokens": status.context_tokens}, "context_window": status.context_window,
        "limits": limits, "limits_at": limits_at, "answer_mark": status.answer_mark})


def dated_limits(status: Status, last: dict, same_plan: bool, now: float) -> tuple[list[dict], float | None]:
    """The limits to keep of the session and when they came, None where nothing tells. `last` is what was kept of it
    before, empty where nothing was, and `same_plan` whether it ran on the same plan then."""
    limits, mark = [asdict(limit) for limit in status.limits], status.answer_mark
    if not limits:  # resumed and not yet answered
        return (last["limits"], last["limits_at"]) if same_plan else ([], None)
    if not last:  # they may be from the session before it in the same process
        return limits, None
    if (limits, mark) == (last["limits"], last["answer_mark"]):  # drawn again
        return limits, last["limits_at"]
    return limits, now


def loaded_json(path: Path) -> dict:
    """Empty where there is no such file, or one a power loss left cut off."""
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def write_whole(path: Path, entry: dict) -> None:
    """Whole or not at all, since a reader may come at any moment."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(f".{os.getpid()}")
    partial.write_text(json.dumps(entry))
    partial.replace(path)
