"""The log of how full each plan was, on the host that read it; `plan-use` reads it back."""

import fcntl
import json
import sys
from collections.abc import Iterable
from pathlib import Path

from operation_hook import state


def use_log() -> Path:
    """Its lines, oldest first, `at` and `resets_at` in seconds since the epoch and `used` in percent:

        {"plan": "<base harness>/<account>", "window": "week"|"5h", "used": float, "resets_at": int|null, "at": int}"""
    return state() / "plan-use.jsonl"


def keep_use(plan: str, limits: Iterable, at: float) -> None:
    """Append a line for each of the `Limit`s read of `plan` that says something else than the last line of its window.

    A log that cannot be written is said on stderr, and the reading goes on to whoever asked for it."""
    try:
        use_log().parent.mkdir(parents=True, exist_ok=True)
        with use_log().open("a+") as log:
            fcntl.flock(log, fcntl.LOCK_EX)
            log.seek(0)
            kept = log.read()
            new = "" if not kept or kept.endswith("\n") else "\n"  # a power loss cut the last line off
            for limit in limits:
                if not limit.seconds:  # a credit, or a window of unknown length
                    continue
                of_window = json.dumps({"plan": plan, "window": limit.window})[:-1] + ", "
                # Two ways of reading one plan put its reset some seconds apart.
                resets_at = limit.resets_at and round(limit.resets_at / 60) * 60
                said = of_window + json.dumps({"used": round(limit.used, 1), "resets_at": resets_at})[1:-1] + ", "
                last = kept.rfind(of_window)
                if last < 0 or not kept.startswith(said, last):
                    new += f'{said}"at": {int(at)}}}\n'
            log.write(new)
    except OSError as e:
        print(f"the use of {plan} was not kept: {e}", file=sys.stderr)
