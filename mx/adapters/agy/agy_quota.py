"""How much is used of what agy is signed in to: a plan of its own for each group of models, since each has limits of its
own."""

import json
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import replace

from agy import agy_directory
from agy_status import MODEL_GROUPS, limits
from base_harness import Plan, Unread

HOLDS = ("agy usage",)
USAGE_WITHIN = 60  # seconds; on 1.5.27 it took 4 to 10 (google-antigravity/antigravity-cli#2425)


def plans(week_of: Callable[[str], dict | None]) -> list[Plan]:
    """One for each group of models, named by what its limits' ids open with; an empty list on a host agy was never used
    on."""
    if not (agy_directory() / "brain").is_dir():  # agy's first conversation makes it; the directory itself holds settings an install writes
        return []
    return plans_said(reported)


def plans_said(says: Callable[[], str]) -> list[Plan]:
    """The plans in what agy says of its use, each carrying why where it says none."""
    try:
        groups = groups_of(says())
        return [plan(name, groups.get(name, [])) for name in dict.fromkeys([*MODEL_GROUPS, *groups])]
    except Unread as e:
        why = str(e)
    except (ValueError, KeyError, TypeError, AttributeError):
        why = "`agy usage --json` answered in a shape mx does not know"
    return [Plan(name, error=why) for name in MODEL_GROUPS]


def plan_of(account: str, model: str) -> str:
    """The plan of the group `model` is in, whatever the account: agy has one sign-in."""
    return next((group for group, opens in MODEL_GROUPS.items() if model.startswith(opens)), "3p")


def reported(env: dict[str, str] | None = None) -> str:
    """What agy says of its use, asked in `env` where that is not this process's own."""
    if not shutil.which("agy"):
        raise Unread("agy is not on PATH")
    try:
        done = subprocess.run(["agy", "usage", "--json"], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=USAGE_WITHIN, check=False)
    except subprocess.TimeoutExpired:
        raise Unread(f"`agy usage` did not answer within {USAGE_WITHIN} s") from None
    if done.returncode:
        raise Unread((done.stderr.strip().splitlines() or [f"`agy usage` failed (exit {done.returncode})"])[-1])
    return done.stdout


def groups_of(said: str) -> dict[str, list[dict]]:
    """The limits agy says it has, by the group of models they hold for."""
    answer = json.loads(said)
    if answer["status"] != "SUCCESS":
        raise Unread(f"`agy usage` answered {answer['status']}")
    groups: dict[str, list[dict]] = {}
    for group in answer["command"]["data"]["groups"]:
        for bucket in group["buckets"]:
            groups.setdefault(bucket["id"].rpartition("-")[0], []).append(bucket)
    return groups


def plan(name: str, buckets: list[dict]) -> Plan:
    if not buckets:
        return Plan(name, error="agy says nothing of these models' limits")
    unsaid = [b["id"] for b in buckets if b.get("remaining_fraction") is None and not b.get("disabled")]
    return Plan(name, limits=tuple(replace(limit, models="") for limit in limits(buckets)),
                error=f"agy says no share used of {', '.join(unsaid)}" if unsaid else "")
