"""A trial: a change to mx tried on the user's own work. A coin puts each thing on the default or on an option, the log's
line on the thing names its side, and `trials` holds what became of the things side against side.

Each trial is a file, `mx/trials/<name>.toml`; `trials --help` says what it holds. Code asks `toss` for what a thing gets
and names what it gets without a trial, so a trial's file can go and no code changes.

Only the standard library, since scripts with dependencies of their own import it.
"""

import hashlib
import json
import math
import os
import sys
import tomllib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from statistics import mean, pvariance

MX = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(MX / "adapters"), str(MX / "skills" / "handoff")]

import employers  # noqa: E402
from base_harness import copied_homes, home  # noqa: E402

TRIALS = MX / "trials"
ENDED = Path(".local", "state", "mx", "trials")  # in a home: a file per trial somebody ended, which session-copies pulls
PERSONAL = "personal"  # the one account whose work is tried on
# What a coin may fall on, each with the outcomes it can be judged by and whether each is a share of the things or a mean over
# them; the less of it the better. Each is the user's alone to see: nothing here reaches other people or a running system.
OUTCOMES = {"question": {"none-taken": "share"}, "page": {"sent-back": "share", "remarks": "mean"}, "build": {"sent-back": "share", "rounds": "mean"}}
EFFORTS = ("low", "medium", "high", "xhigh", "max")
SEEN = 1.96 + 0.84  # standard errors a difference has to be, to show at 5% in four trials of five
CHECKED_SINCE = date(2026, 12, 30)  # two trials ran before their numbers were asked for


@dataclass(frozen=True)
class Side:
    name: str
    value: object
    share: float


@dataclass(frozen=True)
class Trial:
    name: str
    question: str
    on: str
    outcome: str
    rule: str
    starts: date
    ends: date
    default: Side
    options: tuple[Side, ...]
    changes: str = ""  # of a build: `model`, `effort` or the path of a skill's text
    expects: float | None = None
    now: dict = field(default_factory=dict)
    salt: str = ""

    @property
    def sides(self) -> tuple[Side, ...]:
        return (self.default, *self.options)

    @property
    def measured(self) -> str:
        return OUTCOMES[self.on][self.outcome]

    def side_for(self, thing: str) -> Side:
        """The coin: the same for the same thing whenever and wherever it is tossed."""
        digest, reached = hashlib.sha256(f"{self.salt}{thing}".encode()).digest(), 0.0
        fell = ((digest[0] & 1) << 63 | int.from_bytes(digest[1:9]) >> 1) / 2**64
        for option in self.options:
            reached += option.share
            if fell < reached:
                return option
        return self.default


@dataclass(frozen=True)
class Toss:
    """What a thing gets, and what the log's line on it says of its side: nothing where no trial decided."""

    value: object
    tried: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Worked:
    """What a trial gives one ticket's worker, the same through all its rounds: the side, and what it changes to which value,
    None on the default's."""

    trial: str
    side: str
    changes: str
    value: str | None


@dataclass(frozen=True)
class Ending:
    at: str
    reason: str
    by: str
    untold: tuple[str, ...] = ()  # the logins that had not heard of it


def toss(name: str, thing: str, default: object, where: Path) -> Toss:
    """What `thing`, of the work at `where`, gets under the trial `name`; `default` where that is not running, or the work is an
    employer's."""
    trial = next((t for t in running() if t.name == name), None)
    if trial is None or employed(where):
        return Toss(default)
    side = trial.side_for(thing)
    return Toss(default if side == trial.default else side.value, {name: side.name})


def for_worker(ticket: str, picked: dict[str, str], account: str, checkout: Path) -> Worked | None:
    """What the trial on builds, if one runs, gives the worker of `ticket`, `<project> <slug>`, started on `account` from
    `checkout`. `picked` is the model and effort it was to get: where the trial's default is another, the ticket is none of
    the trial's."""
    trial = next((t for t in running() if t.on == "build"), None)
    if trial is None or account != PERSONAL or employed(checkout) or trial.changes in picked and picked[trial.changes] != trial.default.value:
        return None
    side = trial.side_for(ticket)
    return Worked(trial.name, side.name, trial.changes, None if side == trial.default else str(side.value))


def employed(where: Path) -> bool:
    """Whether work there, by the session that asks, is an employer's: by its account, its directory, or the worker user's."""
    try:
        return host_account() != PERSONAL or bool(employers.ran_at(employers.employers(), home(), str(where)))
    except ValueError:
        return True


def host_account() -> str:
    """The account a worker user's work is on, as its HOST.md names it."""
    try:
        lines = (Path.home() / "HOST.md").read_text().split("---\n")[1].splitlines()
    except (OSError, IndexError):
        return PERSONAL
    return next((line.partition(":")[2].strip() for line in lines if line.startswith("account:")), PERSONAL)


# ---- the files --------------------------------------------------------------


def running(today: date | None = None) -> list[Trial]:
    """The trials that toss now. A second one on the same kind of thing waits until the first is ended."""
    today, found = today or date.today(), {}
    for trial in sorted(readable(), key=lambda t: (t.starts, t.name)):
        if trial.starts <= today and ending(trial.name) is None:
            found.setdefault(trial.on, trial)
    return list(found.values())


def readable() -> list[Trial]:
    """Every trial whose file can be read: one that cannot holds up no work, and `trials` names it."""
    found = []
    for path in files():
        try:
            found.append(read(path))
        except ValueError:
            continue
    return found


def files() -> list[Path]:
    return sorted(TRIALS.glob("*.toml"))


FIELDS = {"question": str, "on": str, "outcome": str, "rule": str, "starts": date, "ends": date, "default": dict, "options": dict}
MAY = {"changes": str, "expects": (int, float), "now": dict, "salt": str}


def read(path: Path) -> Trial:
    """Raises ValueError, saying all that is wrong with the file."""
    try:
        given = tomllib.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise ValueError(str(e)) from None
    wrong = [f"no `{name}`" for name in FIELDS if not given.get(name)]
    wrong += [f"`{name}` is nothing a trial holds" for name in given if name not in FIELDS | MAY]
    wrong += [f"`{name}` is not a {getattr(kind, '__name__', 'number')}" for name, kind in (FIELDS | MAY).items() if given.get(name) and not isinstance(given[name], kind)]
    if wrong:
        raise ValueError("; ".join(wrong))
    if given["on"] not in OUTCOMES:
        raise ValueError(f"`on` is {given['on']}, and a coin falls on a {', a '.join(OUTCOMES)}: nothing else is the user's alone to see")
    options = given["options"]
    if any(not isinstance(option, dict) or not isinstance(option.get("share"), float) or not 0 < option["share"] < 1 for option in options.values()):
        raise ValueError("each of `options` takes a `share` between 0 and 1")
    if (rest := 1 - sum(option["share"] for option in options.values())) <= 0:
        raise ValueError("the options' shares leave the default nothing")
    default = given["default"]
    if not isinstance(default.get("name"), str) or default["name"] in options:
        raise ValueError("`default` takes a `name` that no option has")
    trial = Trial(
        path.stem, given["question"], given["on"], given["outcome"], given["rule"].strip(), given["starts"], given["ends"],
        Side(default["name"], default.get("value"), rest), tuple(Side(name, option.get("value", name), option["share"]) for name, option in options.items()),
        given.get("changes", ""), given.get("expects"), given.get("now", {}), given.get("salt", f"{path.stem} "))
    if wrong := list(wrong_in(trial)):
        raise ValueError("; ".join(wrong))
    return trial


def wrong_in(trial: Trial) -> Iterable[str]:
    if trial.outcome not in OUTCOMES[trial.on]:
        yield f"`outcome` is {trial.outcome}, and a {trial.on} is judged by {' or '.join(OUTCOMES[trial.on])}"
        return
    if trial.ends <= trial.starts:
        yield "`ends` is not after `starts`"
        return
    if trial.on == "build":
        yield from wrong_in_build(trial)
    elif trial.changes:
        yield "`changes` is a build's; code asks for this trial by its name"
    if trial.starts >= CHECKED_SINCE:
        yield from too_small(trial)


def wrong_in_build(trial: Trial) -> Iterable[str]:
    values = [option.value for option in trial.options]
    if trial.changes in ("model", "effort"):
        allowed = models() if trial.changes == "model" else EFFORTS
        yield from (f"{value!r} is no {trial.changes} a worker is given: {', '.join(allowed)}" for value in (trial.default.value, *values) if value not in allowed)
        return
    parts = Path(trial.changes).parts
    if len(parts) != 3 or parts[0] != "skills" or not (MX / trial.changes).is_file():
        yield "`changes` of a build is `model`, `effort` or the path of a skill's text, `skills/<skill>/<file>`"
    elif parts[2] == "SKILL.md" and parts[1] not in (MX / "skills" / "dispatch" / "worker-skills").read_text().splitlines():
        yield f"no worker loads the skill {parts[1]}"
    yield from (f"no text at {TRIALS / str(value)}" for value in values if not (TRIALS / str(value)).is_file())


def models() -> list[str]:
    """The models `pick-model` gives work to, which are those the user has a subscription for."""
    kinds = tomllib.loads((MX / "skills" / "pick-model" / "kinds.toml").read_text())["kinds"]
    return sorted({one["model"] for kind in kinds.values() for one in kind.values() if isinstance(one, dict)})


def too_small(trial: Trial) -> Iterable[str]:
    """Whether the trial's own numbers let the difference it is made for show by its end."""
    asked = ("a_month", "share") if trial.measured == "share" else ("a_month", "mean", "spread")
    if not trial.expects or any(not isinstance(trial.now.get(name), (int, float)) for name in asked):
        yield f"no `expects`, or no {', '.join(asked)} under `now`, so nothing says whether it could ever show anything"
        return
    things = trial.now["a_month"] * (trial.ends - trial.starts).days / 30
    can = min_shown([things * trial.default.share, things * min(option.share for option in trial.options)], spread_of(trial.now))
    expects = trial.expects / 100 if trial.measured == "share" else trial.expects
    if can is None:
        yield "`now` leaves nothing to compare"
    elif expects < can:
        yield (f"by {trial.ends} it can show a difference of {amount(can, trial.measured)} or more, and it expects {amount(expects, trial.measured)}: "
               "try a smaller one on recorded cases, or run it longer")


def spread_of(now: dict) -> float | None:
    return math.sqrt(now["share"] * (1 - now["share"])) if "share" in now else now.get("spread")


def min_shown(counts: Sequence[float], spread: float | None) -> float | None:
    """The smallest difference in means that two groups of these sizes show."""
    return None if spread is None or min(counts) <= 0 else SEEN * spread * math.sqrt(sum(1 / n for n in counts))


def amount(value: float, measured: str) -> str:
    return f"{value * 100:.0f} points" if measured == "share" else f"{value:.2f}"


def checked() -> list[str]:
    """What is wrong with the files, a line each."""
    found, held = [], []
    for path in files():
        try:
            held.append(read(path))
        except ValueError as e:
            found.append(f"{path.name}: {e}")
    held.sort(key=lambda t: t.starts)
    return found + [f"{b.name}.toml: {a.name} is tried on every {a.on} until {a.ends}, and one trial at a time is: let this one start then, "
                    f"or where {a.name} was ended before, write that day as its `ends`"
                    for n, a in enumerate(held) for b in held[n + 1:] if a.on == b.on and b.starts < a.ends]


# ---- the end of one -----------------------------------------------------------


def ending(name: str) -> Ending | None:
    """Who ended the trial first, on this machine or on one whose copy is here."""
    found = [end for root in (Path.home(), *copied_homes()) if (end := ended_in(root / ENDED / f"{name}.json"))]
    return min(found, key=lambda end: end.at, default=None)


def ended_in(path: Path) -> Ending | None:
    try:
        said = json.loads(path.read_text())
        return Ending(said["at"], said["reason"], said["by"], tuple(said.get("untold", ())))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):  # somebody ended it, whatever else is lost
        return Ending("", "its record cannot be read", "")


def end(name: str, reason: str, by: str) -> Ending:
    """End the trial on this machine. The first ending stands."""
    if (stands := ending(name)) is None:
        stands = Ending(datetime.now(UTC).isoformat(timespec="seconds"), reason, by)
    keep(name, stands)
    return stands


def keep(name: str, stands: Ending) -> None:
    path = Path.home() / ENDED / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f".{path.name}.{os.getpid()}")
    part.write_text(as_kept(stands))
    part.replace(path)


def as_kept(stands: Ending) -> str:
    return json.dumps({"at": stands.at, "reason": stands.reason, "by": stands.by, "untold": stands.untold}) + "\n"


# ---- two sides held against each other ------------------------------------------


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


def by_luck(counts: dict[str, int], shares: dict[str, float]) -> float:
    """How often a fair coin splits as many things at least as unevenly on the side that is furthest off its share. A very
    small one means that the toss, or what is on record of it, is broken: a sample ratio mismatch."""
    n = sum(counts.values())
    if not n:
        return 1.0
    off = max(abs(counts[side] - n * share) / math.sqrt(n * share * (1 - share)) for side, share in shares.items())
    return math.erfc(off / math.sqrt(2))
