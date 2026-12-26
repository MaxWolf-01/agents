"""A change to mx tried on the user: a coin puts each thing on one of two sides, the log's line on the thing names the
side, and what became of the things is held side against side.

Only the standard library, since scripts with dependencies of their own import it."""

import hashlib
import math
from collections.abc import Sequence
from statistics import mean, pvariance


def heads(thing: str) -> bool:
    """The coin: the same for the same thing whenever and wherever it is tossed."""
    return hashlib.sha256(thing.encode()).digest()[0] % 2 == 0


def on(trial: str, side: str) -> dict:
    """What a log's line on a thing says of its side; `model-runs run --tried` writes the same into the run log."""
    return {"tried": {trial: side}}


def side_of(line: dict, trial: str) -> str:
    """The side a log's line names; empty for one the coin did not decide."""
    return (line.get("tried") or {}).get(trial, "")


def apart(a: Sequence[float], b: Sequence[float]) -> tuple[float | None, tuple[float, float] | None]:
    """How far the mean of `a` lies above that of `b`, with the 95% interval of the difference, which a side of one thing
    cannot give. Of shares, each thing is 0 or 1."""
    if not a or not b:
        return None, None
    difference = mean(a) - mean(b)
    if min(len(a), len(b)) < 2:
        return difference, None
    margin = 1.96 * math.sqrt(sum(pvariance(side) / len(side) for side in (a, b)))
    return difference, (difference - margin, difference + margin)


def told(a: Sequence[float], b: Sequence[float], points: bool = False) -> str:
    """The same for a person, a share's difference in points; empty where a side has nothing."""
    difference, interval = apart(a, b)
    if difference is None:
        return ""
    said = [f"{value * 100:+.0f}" if points else f"{value:+.2f}" for value in (difference, *(interval or ()))]
    return f"{said[0]}{' points' if points else ''}, " + (f"95% interval {said[1]} to {said[2]}" if interval else "too few for an interval")
