"""The log of how full each plan was, on the host that read it; `plan-use` reads it back."""

import fcntl
import json
import sys
from collections.abc import Iterable, Iterator
from pathlib import Path

from operation_hook import state

SAME_RESET = 300  # seconds two readings of one reset may lie apart


def use_log() -> Path:
    """Its lines, oldest first, `at` and `resets_at` in seconds since the epoch and `used` in percent:

        {"plan": "<base harness>/<account>", "window": "week"|"5h", "used": float, "resets_at": int|null, "at": int}"""
    return state() / "plan-use.jsonl"


def newest_first(log: str) -> Iterator[dict]:
    """The readings of the log, less a line a power loss cut off."""
    return (json.loads(line) for line in reversed(log.splitlines()) if line.endswith("}"))


def same_reset(one: float | None, other: float | None) -> bool:
    return one == other if one is None or other is None else abs(one - other) <= SAME_RESET


def keep_use(plan: str, limits: Iterable, at: float) -> None:
    """Append a line for each of the `Limit`s read of `plan` that says something else than the last line of its window.

    A log that cannot be written is said on stderr, and the reading goes on to whoever asked for it."""
    try:
        use_log().parent.mkdir(parents=True, exist_ok=True)
        with use_log().open("a+") as log:
            fcntl.flock(log, fcntl.LOCK_EX)
            log.seek(0)
            kept = log.read()
            new = "" if not kept or kept.endswith("\n") else "\n"
            for limit in limits:
                if not limit.seconds:  # a credit, or a window of unknown length
                    continue
                last = next((r for r in newest_first(kept) if (r["plan"], r["window"]) == (plan, limit.window)), None)
                used, resets_at = round(limit.used, 1), limit.resets_at and round(limit.resets_at)
                if not last or last["used"] != used or not same_reset(last["resets_at"], resets_at):
                    new += json.dumps({"plan": plan, "window": limit.window, "used": used, "resets_at": resets_at, "at": int(at)}) + "\n"
            log.write(new)
    except OSError as e:
        print(f"the use of {plan} was not kept: {e}", file=sys.stderr)
