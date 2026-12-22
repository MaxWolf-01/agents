#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro"]
# ///
"""Say which model, effort and subscription a piece of work goes to, and which rule decided; without a kind of work, what
each subscription has left. Starts nothing.

What each subscription has left is read from `clawd quota --json`, which can take a minute.

JSON schema (--json), where one of model, wait and refused is not null:

    {"kind": "str", "rule": "str", "says": "what the rule says",
     "model": "str|null", "effort": "str|null", "harness": "str|null", "subscription": "str|null",
     "account": "the account to start it on, null where its base harness has none to choose from",
     "held": "what stops the run from an action nobody wants|null",
     "instead": "the better model, where another stands in|null",
     "wait": {"hours": "float", "until": "ISO time"}|null, "refused": "why nothing can run it|null",
     "readings": {"<subscription>": {"standing": "open|full|unread", "why": "why it is unread|null",
                                     "windows": {"5h|week": {"used": "percent", "left": "hours to its reset"}}}}}

Without a kind, `readings` of every subscription, and `unread`: why none could be read, else null.

Exit status: 0 with a model or without a kind, 3 where the work waits for a reset, 1 where it is refused, 2 for a wrong argument.

Examples:

    pick-model code --runs worker
    pick-model review --runs gated --wrote claude --json | jq -r .model
    pick-model prose --runs worker --model opus
    pick-model ml --runs worker --drain agy/gemini
    pick-model
"""

import json
import os
import subprocess
import sys
import time
import tomllib
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal

import tyro

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "adapters"))
import base_harness  # noqa: E402

DATA = tomllib.loads((HERE / "kinds.toml").read_text())
KINDS, LIMITS, RULES = DATA["kinds"], DATA["limits"], DATA["rules"]
HOURS = {"5h": 5, "week": 168}
FAMILIES = ("claude", "gemini")
PERSONAL = "personal"
QUOTA_WITHIN = 180  # seconds

Runs = Literal["window", "worker", "task", "gated"]


@dataclass(frozen=True)
class Window:
    used: float  # in percent
    left: float  # hours to its reset; the window's whole length while nothing of it is used


@dataclass(frozen=True)
class Subscription:
    """What was read of one. A window it does not list, with no `error`, is a limit it does not have."""

    read: float | None = None  # minutes ago; None where it was not
    error: str | None = None  # why a window of it could not be read, or none could
    windows: dict[str, Window] = field(default_factory=dict)

    @property
    def full(self) -> list[Window]:
        return [window for name, window in self.windows.items() if window.used >= LIMITS["full"][name]]

    @property
    def standing(self) -> Literal["open", "full", "unread"]:
        """One full window is enough to be full, and being open takes every window read."""
        if self.read is None or self.read > LIMITS["stale"]:
            return "unread"
        return "full" if self.full else "unread" if self.error else "open"

    @property
    def why(self) -> str | None:
        """Why it is unread."""
        if self.standing != "unread":
            return None
        return self.error or f"it was read {self.read:.0f} minutes ago"

    @property
    def resets(self) -> float:
        """Hours until no window of it is full."""
        return max(window.left for window in self.full)

    @property
    def pace(self) -> float:
        """Points the week's use is ahead of the clock; below zero, behind it."""
        week = self.windows.get("week", Window(0, HOURS["week"]))
        return week.used - 100 * (1 - week.left / HOURS["week"])


@dataclass(frozen=True)
class Work:
    kind: str
    runs: Runs = "window"
    wrote: str = ""  # the family that wrote what a review judges
    named: str = ""  # the model the user named
    account: str = PERSONAL
    drain: str = ""  # the subscription a usage drain is of


@dataclass(frozen=True)
class Candidate:
    model: str
    effort: str
    harness: str
    subscription: str
    account: str | None  # None where its base harness has none to choose from
    held: str | None
    bar: tuple[str, str] | None = None  # the rule that keeps the work from it, and why


@dataclass(frozen=True)
class Answer:
    """A run, hours to `wait`, or why the work is `refused`."""

    rule: str
    run: Candidate | None = None
    instead: str | None = None
    wait: float | None = None
    refused: str | None = None
    considered: tuple[str, ...] = ()  # the subscriptions it was decided on


def candidate(work: Work, family: str, model: str = "") -> Candidate:
    choice = KINDS[work.kind][family]
    model = model or choice["model"]
    harness = base_harness.for_model(model)
    drained, _, plan = work.drain.partition("/")
    held = {"worker": "isolated host", "gated": "gate"}.get(work.runs) or base_harness.running(model).held_by()
    bar = None
    if work.runs != "worker" and not base_harness.installed(model):
        bar = "Here", f"{harness}, which runs {model}, is not installed here"
    elif held == "instructions" and work.runs == "task":
        bar = "Held", f"nothing but its instructions would hold {model} here"
    elif held == "instructions":
        held += ", and the user can be asked"
    account = plan if drained == harness else work.account
    return Candidate(model, choice["effort"], harness, base_harness.subscription(model, account),
                     account if base_harness.running(model).accounts() else None, None if bar else held, bar)


def choose(work: Work, subscriptions: dict[str, Subscription]) -> Answer:
    def of(one: Candidate) -> Subscription:
        return subscriptions.get(one.subscription, Subscription())

    if work.named:
        only = candidate(work, family_of(base_harness.for_model(work.named)), work.named)
        considered = (only.subscription,)
        if only.bar:
            return Answer(only.bar[0], refused=only.bar[1], considered=considered)
        if of(only).standing == "full":
            return Answer("Named", wait=of(only).resets, considered=considered)
        return Answer("Named", only, considered=considered)

    kind = KINDS[work.kind]
    fit = kind.get("fit")
    if fit == "other":
        fit = next(family for family in FAMILIES if family != work.wrote)
    families = sorted(FAMILIES, key=lambda family: family != fit) if kind["stand_in"] else [fit]
    in_scope = [candidate(work, family) for family in families]
    scope = ""
    if work.drain:
        scope, in_scope = "Drain", [c for c in in_scope if c.subscription == work.drain]
    elif work.account != PERSONAL:
        scope, in_scope = "Account", [c for c in in_scope if c.subscription.partition("/")[2] == work.account]
    if not in_scope:
        return Answer(scope, refused=f"no model that may do this draws on {work.drain or work.account}")
    considered = tuple(c.subscription for c in in_scope)

    def by_quota(candidates: list[Candidate]) -> Answer:
        """Which of the candidates takes it, the better one first."""
        opened = [c for c in candidates if of(c).standing == "open"]
        unread = [c for c in candidates if of(c).standing == "unread"]
        if not fit:
            opened.sort(key=lambda c: of(c).pace)
            if opened or unread:
                return Answer(scope or "Even", (opened or unread)[0])
        elif of(candidates[0]).standing != "full":
            return Answer(scope or "Fit", candidates[0])
        elif opened:
            return Answer("Full", opened[0])
        return Answer("Full", wait=min(of(c).resets for c in candidates if of(c).standing == "full"))

    free = [c for c in in_scope if not c.bar]
    if not free:
        return Answer(in_scope[0].bar[0], refused="; ".join(c.bar[1] for c in in_scope), considered=considered)
    unbarred, answer = by_quota(in_scope), by_quota(free)
    rule = unbarred.rule if unbarred.run == answer.run else next(c.bar[0] for c in in_scope if c.bar)
    better = kind[fit]["model"] if fit else None
    return replace(answer, rule=rule, considered=considered,
                   instead=better if answer.run and answer.run.model != better else None)


def family_of(harness: str) -> str:
    """The family whose models run on `harness`."""
    return next(family for family in FAMILIES if base_harness.for_model(KINDS["code"][family]["model"]) == harness)


# --- what is left


def read_subscriptions() -> tuple[dict[str, Subscription], str]:
    """Every subscription `clawd quota` lists, or none and why."""
    try:
        done = subprocess.run(["clawd", "quota", "--json"], env={**os.environ, "CC_QUOTA_ORG_KEY": ""}, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=QUOTA_WITHIN, check=False)
    except FileNotFoundError:
        return {}, "clawd is not on PATH here"
    except subprocess.TimeoutExpired:
        return {}, f"`clawd quota` did not answer within {QUOTA_WITHIN} s"
    if done.returncode:
        return {}, (done.stderr.strip().splitlines() or [f"`clawd quota` failed (exit {done.returncode})"])[-1]
    now = time.time()
    try:
        return {one["subscription"]: subscription(one, now) for one in json.loads(done.stdout)["subscriptions"]}, ""
    except (ValueError, KeyError, TypeError, AttributeError):
        return {}, "`clawd quota --json` answered in a shape pick-model does not know"


def subscription(said: dict, now: float) -> Subscription:
    windows = {name: window(name, one["used"], one["resets"], now) for name, one in said["windows"].items() if name in HOURS}
    return Subscription((now - at(said["read"])) / 60, said["error"], windows)


def window(name: str, used: float, resets: str | None, now: float) -> Window:
    """One whose reset has passed since it was read has nothing of it used."""
    left = (at(resets) - now) / 3600 if resets else HOURS[name]
    return Window(used, left) if left > 0 else Window(0, HOURS[name])


def at(iso: str) -> float:
    return datetime.fromisoformat(iso).timestamp()


# --- the command


def default_account(runs: Runs) -> str:
    """DISPATCH_ACCOUNT, else the one the run would be on: a worker's is `dispatch`'s own default, and what runs here is
    on this session's."""
    session = base_harness.current()
    here = "" if runs == "worker" else session.named_account() or session.account_of(session.home())
    return os.environ.get("DISPATCH_ACCOUNT") or here or PERSONAL


@dataclass
class Args:
    kind: Annotated[Literal[tuple(KINDS)] | None, tyro.conf.Positional] = None
    """The first kind of the list above that describes the work. Without one, what each subscription has left."""
    runs: Runs = "window"
    """How it runs: `window`, a session on this machine whose user can be asked; `worker`, on an isolated host; `task`, a one-shot on this machine; `gated`, a one-shot held to listed commands."""
    model: str = ""
    """The model the user named for this work."""
    wrote: Literal["claude", "gemini"] | None = None
    """The family that wrote what a review judges; the one this session runs on if not given."""
    account: str = ""
    """The account the project's work is on. If not given: DISPATCH_ACCOUNT, else `personal` for a worker and this session's for the rest."""
    drain: str = ""
    """The subscription whose usage drain the work is part of, as `clawd quota --json` names it."""
    json: bool = False
    """Print the answer as JSON."""
    plain: bool = False
    """Print it with no colour, as when stdout is no terminal or NO_COLOR is set."""


def main() -> int:
    kinds = "\n".join(f"- {name}: {kind['says']}" for name, kind in KINDS.items())
    args = tyro.cli(Args, prog="pick-model", description=f"{__doc__}\nKinds of work, in the order to try them:\n\n{kinds}")
    subscriptions, unread = read_subscriptions()
    colour = sys.stdout.isatty() and not args.plain and not os.environ.get("NO_COLOR")
    if args.kind is None:
        left = as_readings(subscriptions)
        print(json.dumps({"readings": left, "unread": unread or None}) if args.json else "\n".join(reading_lines(left)) or f"unread: {unread}")
        return 0
    wrote = args.wrote or family_of(base_harness.current().name)
    work = Work(args.kind, args.runs, wrote, args.model, args.account or default_account(args.runs), args.drain)
    answer = choose(work, subscriptions)
    readings = {name: subscriptions.get(name, Subscription(error=unread or "`clawd quota` does not list it")) for name in answer.considered}
    said = as_json(work, answer, readings, time.time())
    if args.json:
        print(json.dumps(said))
    else:
        print(as_text(said, colour))
    return 0 if answer.run else 3 if answer.wait is not None else 1


def as_json(work: Work, answer: Answer, readings: dict[str, Subscription], now: float) -> dict:
    run = asdict(answer.run) if answer.run else {}
    return {
        "kind": work.kind, "rule": answer.rule, "says": RULES[answer.rule],
        **{name: run.get(name) for name in ("model", "effort", "harness", "subscription", "account", "held")},
        "instead": answer.instead,
        "wait": None if answer.wait is None else {
            "hours": round(answer.wait, 1),
            "until": datetime.fromtimestamp(now + answer.wait * 3600, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
        "refused": answer.refused,
        "readings": as_readings(readings)}


def as_readings(subscriptions: dict[str, Subscription]) -> dict:
    return {name: {"standing": one.standing, "why": one.why,
                   "windows": {window: {"used": w.used, "left": round(w.left, 1)} for window, w in one.windows.items()}}
            for name, one in subscriptions.items()}


def as_text(said: dict, colour: bool) -> str:
    def paint(text: str, code: str) -> str:
        return f"\033[{code}m{text}\033[0m" if colour else text

    if said["model"]:
        head = paint(f"{said['model']} at {said['effort']}", "1;32") + f" on {said['subscription']}, held by: {said['held']}"
    elif said["wait"]:
        head = paint(f"wait {said['wait']['hours']:g} h", "1;33") + f", until {said['wait']['until']}"
    else:
        head = paint("refused", "1;31") + f": {said['refused']}"
    lines = [head, f"{said['rule']}: {paint(said['says'], '2')}"]
    if said["instead"]:
        lines.append(f"stands in for {said['instead']}, the better one at {said['kind']}")
    return "\n".join(lines + reading_lines(said["readings"]))


def reading_lines(readings: dict) -> list[str]:
    def windows(one: dict) -> list[str]:
        return [f"{window} {w['used']:g}% used, resets in {w['left']:g} h" for window, w in one["windows"].items()]

    return [f"{name} {one['standing']}: {'; '.join(filter(None, [one['why'], *windows(one)]))}" for name, one in readings.items()]


if __name__ == "__main__":
    sys.exit(main())
