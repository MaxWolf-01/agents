"""Say how much of each plan on this host is used."""

from collections.abc import Callable
from dataclasses import dataclass, field

from base_harness import implementing
from operation_status import Limit

ADAPTER_DEFINES = ("plans",)


@dataclass(frozen=True)
class Plan:
    """What an account is subscribed to, and how much of it is used."""

    account: str  # as the user names it; the base harness's name where it has no accounts
    tier: str = ""  # which plan it is; empty where nothing says
    limits: tuple[Limit, ...] = ()
    credit: dict[str, tuple[float, float]] = field(default_factory=dict)  # dollars left and granted, by the limit's id
    note: str = ""  # why some of its limits are missing
    error: str = ""  # why nothing of it could be read


class Unread(Exception):
    """A plan's use could not be read; the message says why."""


def plans(week_of: Callable[[str], dict | None]) -> list[tuple[str, Plan]]:
    """Every plan of every base harness on this host, each with its base harness's name.

    `week_of` reads the week of an account the caller holds a token of: its percent `used`, when it `resets_at` (ISO)
    and the `org` the token belongs to, or None where the caller holds none. It raises Unread where it cannot."""
    return [(adapter.name, plan) for adapter in implementing("quota") for plan in adapter.plans(week_of)]
