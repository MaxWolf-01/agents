#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro"]
# ///
"""Say which model, effort and subscription a piece of work goes to by default, and why; without a kind of work, what each
subscription has left. Starts nothing. The default may be left for a reason: another model with --model, another effort
where you start the run.

What each subscription has left is read from `clawd quota --json`, which can take a minute.

JSON schema (--json), where a null model with a null wait is a refusal:

    {"kind": "str", "why": "what decided it, or why nothing can run it",
     "model": "str|null", "effort": "str|null", "note": "when another effort fits|null",
     "harness": "str|null", "subscription": "str|null",
     "account": "the account to start it on, null where its base harness has none to choose from",
     "held": "what stops the run from an action nobody wants|null",
     "wait": {"hours": "float", "until": "ISO time"}|null,
     "readings": {"<subscription>": {"standing": "open|full|unread", "why": "why it is unread, or that the line holds it|null",
                                     "windows": {"5h|week": {"used": "percent", "left": "hours to its reset"}}}}}

Without a kind, `readings` of every subscription, and `unread`: why none could be read, else null.

A subscription that `to_the_line` lists takes no run but a `window` while more of its week is used than has passed, which
is the line, and none while its week is unread: for such a run it reads as full until the line is there.

Exit status: 0 with a model or without a kind, 3 where the work waits for a reset, 1 where it is refused, 2 for a wrong argument.

Examples:

    pick-model code --runs worker
    pick-model review --runs gated --wrote claude --json | jq -r .model
    pick-model light --runs worker --model opus
    pick-model ml --runs worker --drain agy/gemini
    pick-model code --runs worker --drain agy/3p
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
KINDS, LIMITS, LAST = DATA["kinds"], DATA["limits"], DATA["last"]
HOURS = {"5h": 5, "week": 168}
ABOVE = "more of its week is used than has passed, and no unattended run starts on it above that line"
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
    line: float | None = 0  # hours until the line it is held to is at what was used of it; None where that is unread

    @property
    def full(self) -> list[Window]:
        return [window for name, window in self.windows.items() if window.used >= LIMITS["full"][name]]

    @property
    def standing(self) -> Literal["open", "full", "unread"]:
        """One full window is enough to be full, and being open takes every window read."""
        if self.read is None or self.read > LIMITS["stale"]:
            return "unread"
        return "full" if self.full or self.line else "unread" if self.error else "open"

    @property
    def why(self) -> str | None:
        """Why it is unread, or that the line holds it."""
        if self.standing != "unread":
            return ABOVE if self.line else None
        return self.error or f"it was read {self.read:.0f} minutes ago"

    @property
    def resets(self) -> float:
        """Hours until no window of it is full and the line lets it go."""
        return max([*(window.left for window in self.full), self.line or 0])


@dataclass(frozen=True)
class Work:
    kind: str
    runs: Runs = "window"
    wrote: str = ""  # the family that wrote what a review judges; empty where unknown
    named: str = ""  # the model asked for in the default's place
    account: str = PERSONAL
    drain: str = ""  # the subscription a usage drain is of


@dataclass(frozen=True)
class Candidate:
    model: str
    effort: str
    note: str | None  # when another effort fits
    harness: str
    subscription: str
    account: str | None  # None where its base harness has none to choose from
    held: str | None
    bar: str | None = None  # why it may not do the work here


@dataclass(frozen=True)
class Answer:
    """A run, hours to `wait`, or a refusal where it has neither."""

    why: str
    run: Candidate | None = None
    wait: float | None = None
    considered: tuple[str, ...] = ()  # the subscriptions it was decided on


def held_to_the_line(runs: Runs, subscriptions: dict[str, Subscription], missing: Subscription) -> dict[str, Subscription]:
    """What was read, as it stands for a run of this kind."""
    if runs == "window":
        return subscriptions
    return subscriptions | {name: replace(one, line=until_the_line(one)) for name in LIMITS["to_the_line"] for one in [subscriptions.get(name, missing)]}


def until_the_line(one: Subscription) -> float | None:
    if one.standing == "unread" or not (week := one.windows.get("week")):
        return None
    return max(week.left - HOURS["week"] * (1 - week.used / 100), 0)


def candidate(work: Work, family: str, model: str = "") -> Candidate:
    listed = KINDS[work.kind].get(family, {"effort": LIMITS["unlisted"]})
    model = model or listed["model"]
    harness = base_harness.for_model(model)
    drained, _, plan = work.drain.partition("/")
    held = {"worker": "isolated host", "gated": "gate"}.get(work.runs) or base_harness.running(model).held_by(alone=work.runs == "task")
    bar = None
    if work.runs != "worker" and not base_harness.installed(model):
        bar = f"{harness}, which runs {model}, is not installed here"
    elif held == "instructions" and work.runs == "task":
        bar = f"nothing but its instructions would hold {model} here"
    elif held == "instructions":
        held += ", and the user can be asked"
    account = plan if drained == harness else work.account
    return Candidate(model, listed["effort"], listed.get("note"), harness, base_harness.subscription(model, account),
                     account if base_harness.running(model).accounts() else None, None if bar else held, bar)


def choose(work: Work, subscriptions: dict[str, Subscription]) -> Answer:
    def standing(one: Candidate) -> str:
        return subscriptions.get(one.subscription, Subscription()).standing

    def in_scope(one: Candidate) -> bool:
        """Whether the drain, or else the project's account, lets the work draw on its subscription; a model asked for is held to neither."""
        if work.named:
            return True
        return one.subscription == work.drain if work.drain else work.account in (PERSONAL, one.subscription.partition("/")[2])

    if work.named:
        listed = [candidate(work, family_of(work.named), work.named)]
    else:
        listed = [*(candidate(work, family) for family in families(work)), candidate(work, family_of(LAST["model"]), LAST["model"])]
    allowed = [one for one in listed if in_scope(one)]
    allowed = [replace(one, bar=one.bar or f"how much of {one.subscription}'s week is used is not known, and no unattended run may take it above the line")
               if subscriptions.get(one.subscription, Subscription()).line is None else one for one in allowed]
    free = [one for one in allowed if not one.bar]
    considered = tuple(one.subscription for one in allowed)
    if not free:
        return Answer("; ".join(one.bar for one in allowed if one.bar) or f"no model listed for {work.kind} draws on {work.drain or work.account}", considered=considered)
    first, *others = free
    run = first if standing(first) != "full" else next((one for one in others if standing(one) == "open"), None)
    if not run:
        full = [one.subscription for one in free if standing(one) == "full"]
        return Answer(" and ".join(f"{name} {'above the line' if subscriptions[name].line else 'full'}" for name in full), wait=min(subscriptions[name].resets for name in full), considered=considered)
    default = listed[0]
    if run == default:
        why = "asked for by name" if work.named else f"the default for {work.kind}"
    else:
        kept = f"the work stays on {run.subscription}" if not in_scope(default) else default.bar or f"{default.subscription} is full"
        why = f"stands in for {default.model}: {kept}"
    return Answer(f"{why}; {LAST['says']}" if run.model == LAST["model"] else why, run, considered=considered)


def families(work: Work) -> list[str]:
    """The families that may do the work, the default first."""
    listed = [family for family in KINDS[work.kind] if family in FAMILIES]
    return sorted(listed, key=lambda family: family == work.wrote) if work.kind == "review" else listed


def family_of(model: str) -> str:
    """The family `model` is of, by its name, else by the base harness it runs on, as for `opus`."""
    return named_family(model) or usual_family(base_harness.for_model(model))


def named_family(model: str) -> str:
    return next((family for family in FAMILIES if family in model.lower()), "")


def usual_family(harness: str) -> str:
    """The family whose models run on `harness` where nothing says more; empty where that is no one family."""
    return next((family for family in FAMILIES if base_harness.for_model(KINDS["review"][family]["model"]) == harness), "")


def session_family() -> str:
    """The family this session runs on: by its record, since Antigravity runs both, else its base harness's usual one."""
    record = base_harness.by_context(session) if (session := base_harness.session_id()) else None
    return named_family(record["runs_on"]["model"] if record else "") or usual_family(base_harness.current().name)


# --- what is left


def read_subscriptions() -> tuple[dict[str, Subscription], str]:
    """Every subscription `clawd quota` lists, or none and why."""
    try:
        done = subprocess.run(["clawd", "quota", "--json"], env={**os.environ, "CC_QUOTA_ORG_KEY": ""}, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=QUOTA_WITHIN, check=False)
    except FileNotFoundError:
        return {}, "no clawd on PATH here, which reads what a subscription has left"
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
    here = "" if runs == "worker" else base_harness.session_account()
    return os.environ.get("DISPATCH_ACCOUNT") or here or PERSONAL


@dataclass
class Args:
    kind: Annotated[Literal[tuple(KINDS)] | None, tyro.conf.Positional] = None
    """The kind of the list above that describes the work best. Without one, what each subscription has left."""
    runs: Runs = "window"
    """How it runs: `window`, a session on this machine whose user can be asked; `worker`, on an isolated host; `task`, a one-shot on this machine; `gated`, a one-shot held to listed commands."""
    model: str = ""
    """A model to use in the default's place: one the user named, or one you have a reason for."""
    wrote: Literal["claude", "gemini"] | None = None
    """The family that wrote what a review judges; the one this session runs on if not given, where that is known."""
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
    args = tyro.cli(Args, prog="pick-model", description=f"{__doc__}\nKinds of work:\n\n{kinds}")
    subscriptions, unread = read_subscriptions()
    colour = sys.stdout.isatty() and not args.plain and not os.environ.get("NO_COLOR")
    if args.kind is None:
        left = as_readings(subscriptions)
        print(json.dumps({"readings": left, "unread": unread or None}) if args.json else "\n".join(reading_lines(left)) or f"unread: {unread}")
        return 0
    missing = Subscription(error=unread or "`clawd quota` does not list it")
    subscriptions = held_to_the_line(args.runs, subscriptions, missing)
    wrote = args.wrote or session_family()
    work = Work(args.kind, args.runs, wrote, args.model, args.account or default_account(args.runs), args.drain)
    answer = choose(work, subscriptions)
    readings = {name: subscriptions.get(name, missing) for name in answer.considered}
    said = as_json(work, answer, readings, time.time())
    if args.json:
        print(json.dumps(said))
    else:
        print(as_text(said, colour))
    return 0 if answer.run else 3 if answer.wait is not None else 1


def as_json(work: Work, answer: Answer, readings: dict[str, Subscription], now: float) -> dict:
    run = asdict(answer.run) if answer.run else {}
    return {
        "kind": work.kind, "why": answer.why,
        **{name: run.get(name) for name in ("model", "effort", "note", "harness", "subscription", "account", "held")},
        "wait": None if answer.wait is None else {
            "hours": round(answer.wait, 1),
            "until": datetime.fromtimestamp(now + answer.wait * 3600, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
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
        head = paint("refused", "1;31")
    note = [f"effort: {said['note']}"] if said["note"] else []
    return "\n".join([head, paint(said["why"], "2"), *note, *reading_lines(said["readings"])])


def reading_lines(readings: dict) -> list[str]:
    def windows(one: dict) -> list[str]:
        return [f"{window} {w['used']:g}% used, resets in {w['left']:g} h" for window, w in one["windows"].items()]

    said: dict[str, list[str]] = {}  # what is said of a subscription, and of which: one reason none could be read stands once
    for name, one in readings.items():
        said.setdefault(f"{one['standing']}: {'; '.join(filter(None, [one['why'], *windows(one)]))}", []).append(name)
    return [f"{', '.join(names)} {what}" for what, names in said.items()]


if __name__ == "__main__":
    sys.exit(main())
