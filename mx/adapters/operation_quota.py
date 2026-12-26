"""Say how much of each plan on this host is used."""

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from base_harness import implementing, running
from operation_status import Limit
from use_kept import keep_use

ADAPTER_DEFINES = ("plans", "plan_of")


@dataclass(frozen=True)
class Plan:
    """What an account is subscribed to, and how much of it is used. A limit it does not list, with no `error`, is one
    it does not have."""

    account: str  # as the user names it; where the base harness has no accounts, its name for the models the plan is for
    tier: str = ""  # which plan it is; empty where nothing says
    limits: tuple[Limit, ...] = ()
    credit: dict[str, tuple[float, float]] = field(default_factory=dict)  # dollars left and granted, by the limit's id
    note: str = ""  # why limits beside its windows' own are missing
    error: str = ""  # why a window of it could not be read, or none could
    read: float = field(default_factory=time.time)  # when it was, in seconds since the epoch


class Unread(Exception):
    """A plan's use could not be read; the message says why."""


def plans(week_of: Callable[[str], dict | None]) -> list[tuple[str, Plan]]:
    """Every plan of every base harness on this host, each with its base harness's name.

    `week_of` reads the week of an account the caller holds a token of: its percent `used`, when it `resets_at` (ISO),
    `five_hour`, the same two of its 5-hour window, or why it is `unread`, None where the account has none, and the
    `org` the token belongs to; or None where the caller holds none. It raises Unread where it cannot."""
    return [(adapter.name, plan) for adapter in implementing("quota") for plan in read_plans(adapter, week_of)]


def read_plans(adapter, week_of: Callable[[str], dict | None]) -> list[Plan]:
    """The plans of one base harness, as `plans` has them, each reading kept."""
    read = adapter.plans(week_of)
    for plan in read:
        keep_plan(adapter.name, plan)
    return read


def keep_plan(harness: str, plan: Plan) -> None:
    keep_use(f"{harness}/{plan.account}", [limit for limit in plan.limits if not limit.models], plan.read)


def subscription(model: str, account: str) -> str:
    """The plan a run of `model` on `account` draws on, as `<base harness>/<Plan.account>`."""
    adapter = running(model)
    return f"{adapter.name}/{adapter.plan_of(account)}"
