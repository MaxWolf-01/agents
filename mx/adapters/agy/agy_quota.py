"""How much of the plan agy is signed in to is used."""

import json
import shutil
import subprocess
from collections.abc import Callable

from agy import agy_directory
from agy_status import limits
from base_harness import Plan

USAGE_WITHIN = 60  # seconds; on 1.5.27 it took 4 to 10 (google-antigravity/antigravity-cli#2425)


def plans(week_of: Callable[[str], dict | None]) -> list[Plan]:
    """The plan of the one account agy is signed in to; none on a host agy was never used on."""
    if not (agy_directory() / "brain").is_dir():  # agy's first conversation makes it; the directory itself holds settings an install writes
        return []
    if not shutil.which("agy"):
        return [Plan("agy", error="agy is not on PATH")]
    try:
        done = subprocess.run(["agy", "usage", "--json"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=USAGE_WITHIN, check=False)
        if done.returncode:
            return [Plan("agy", error=(done.stderr.strip().splitlines() or [f"`agy usage` failed (exit {done.returncode})"])[-1])]
        buckets = [bucket for group in json.loads(done.stdout)["command"]["data"]["groups"] for bucket in group.get("buckets") or []]
        unsaid = [b["id"] for b in buckets if b.get("remaining_fraction") is None]
        return [Plan("agy", limits=limits(buckets), note=f"agy says no share used of {', '.join(unsaid)}" if unsaid else "")]
    except subprocess.TimeoutExpired:
        return [Plan("agy", error=f"`agy usage` did not answer within {USAGE_WITHIN} s")]
    except (ValueError, KeyError, TypeError, AttributeError):
        return [Plan("agy", error="`agy usage --json` answered in a shape mx does not know")]
