"""How much of a Claude plan is used: the windows of its account's token, where the caller holds one, and what Anthropic's
OAuth usage endpoint says to the profile's own login."""

import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from base_harness import FIVE_HOURS, WEEK, Limit, Plan, Unread
from claude import homes
from claude_hook import account_of

API = os.environ.get("CLAWD_QUOTA_API") or "https://api.anthropic.com"
# The endpoint's buckets a person has another word for: the window, its length and the models. One that is not here
# keeps the endpoint's name.
BUCKETS = {"seven_day": ("week", WEEK, ""), "seven_day_opus": ("week", WEEK, "opus"), "seven_day_sonnet": ("week", WEEK, "sonnet"),
           "five_hour": ("5h", FIVE_HOURS, ""), "iguana_necktie": ("cloud credit", 0, "")}


def plans(week_of: Callable[[str], dict | None]) -> list[Plan]:
    return [one for home in dict.fromkeys(homes()) if (name := account_of(home)) and (one := plan(home, name, week_of))]


def plan_of(account: str, model: str) -> str:
    return account


def plan(home: Path, account: str, week_of: Callable[[str], dict | None]) -> Plan | None:
    """The plan of the profile `home`, None where nothing here can read it. A login is read with the access token it
    holds and never refreshed, since a refresh rotates the token Claude Code holds."""
    login = home / ".credentials.json"
    try:
        oauth = (json.loads(login.read_text()).get("claudeAiOauth") or {}) if login.is_file() else None
    except (OSError, ValueError):
        return Plan(account, error=f"{login.name} cannot be read")
    try:
        week = week_of(account)
    except Unread as e:
        return Plan(account, error=str(e))
    if week is None:
        return oauth and of_login(account, oauth)
    five_hour = week["five_hour"] or {}
    return replace(of_token(account, oauth, week, five_hour), error=five_hour.get("unread", ""))


def of_token(account: str, oauth: dict | None, week: dict, five_hour: dict) -> Plan:
    windows = {"seven_day": week, "five_hour": five_hour}
    limits = tuple(limit(key, one["used"], one["resets_at"]) for key, one in windows.items() if "used" in one)
    if oauth is None:
        return Plan(account, limits=limits, note="no login here to read its other buckets from")
    try:
        if ask("profile", oauth)["organization"]["uuid"] != week["org"]:
            return Plan(account, limits=limits, note="its login is another account's, so only its token's windows are shown")
        usage = ask("usage", oauth)
    except (OSError, ValueError, KeyError, TypeError):
        return Plan(account, limits=limits, note="the usage endpoint refused its login, so only its token's windows are shown")
    others = filled(usage | {limit.id: None for limit in limits})
    return Plan(account, tier(oauth), limits + of(others), credit(others))


def of_login(account: str, oauth: dict) -> Plan:
    if (oauth.get("expiresAt") or 0) < time.time() * 1000:
        return Plan(account, error="token expired; open claude in this profile to renew it")
    try:
        usage = filled(ask("usage", oauth))
    except (OSError, ValueError):
        return Plan(account, error="the usage endpoint refused the request")
    return Plan(account, tier(oauth), of(usage), credit(usage))


def tier(oauth: dict) -> str:
    return oauth.get("subscriptionType") or ""


def ask(what: str, oauth: dict) -> dict:
    import http.client  # here, since the live hook never needs them
    import urllib.request
    request = urllib.request.Request(f"{API}/api/oauth/{what}", headers={
        "Authorization": f"Bearer {oauth.get('accessToken')}", "anthropic-beta": "oauth-2025-04-20"})
    try:
        with urllib.request.urlopen(request, timeout=30) as reply:
            return json.load(reply)
    except http.client.HTTPException as why:  # a connection lost halfway through the reply, which is no OSError
        raise OSError(f"{what}: {why!r}") from why


def filled(usage: dict) -> dict[str, dict]:
    """The buckets the endpoint's reply fills in, so one Anthropic adds later shows up under its own name. A window on
    all of the plan's models needs no reset, since nothing may have been used of it yet."""
    return {key: b for key, b in usage.items() if isinstance(b, dict) and b.get("utilization") is not None
            and (b.get("resets_at") is not None or key in ("seven_day", "five_hour"))}


def of(usage: dict[str, dict]) -> tuple[Limit, ...]:
    return tuple(limit(key, b["utilization"], b["resets_at"]) for key, b in usage.items())


def credit(usage: dict[str, dict]) -> dict[str, tuple[float, float]]:
    return {key: (b["remaining_dollars"], b.get("limit_dollars") or 0) for key, b in usage.items() if b.get("remaining_dollars") is not None}


def limit(key: str, used: float, resets_at: str | None) -> Limit:
    """Its reset is rounded to the minute it jitters around (04:59:59.85, then 05:00:00.24)."""
    window, seconds, models = BUCKETS.get(key, (key, 0, ""))
    at = resets_at and (datetime.fromisoformat(re.sub(r"\.[0-9]+", "", resets_at)).timestamp() + 30) // 60 * 60
    return Limit(key, window, seconds, used, at, models)
