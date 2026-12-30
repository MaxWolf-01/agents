#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""The trials: changes to mx that a coin tries on the user's own work, each with what it asks, how its sides stand and
what it can still show. With no command, `trials` is `trials view`.

A trial is a file, `mx/trials/<name>.toml`:

    question = "…"            # what it answers, in a sentence
    on = "page"               # what the coin falls on: question, page or build
    outcome = "sent-back"     # what decides, the less the better: none-taken of a question; sent-back or remarks of a page;
                              # sent-back or rounds of a build
    rule = "…"                # what follows from which numbers
    starts = 2027-03-01
    ends = 2027-06-01         # the day it is read by its rule
    expects = 20              # the difference it is made to find: points of 100, or for remarks and rounds how many
    changes = "effort"        # of a build alone: model, effort, or skills/<skill>/<file>, the text a worker reads there
    [default]
    name = "medium"
    value = "medium"          # of a build's model or effort: only a build spawned with this, to the letter, is tossed for
    [options.low]
    share = 0.3               # of the things; the default gets the rest
    value = "low"             # the name where not given; for a skill's text a path from mx/trials/
    [now]                     # before the trial: how many a month, and their share, or their mean and spread (standard deviation)
    a_month = 120
    share = 0.46

A trial goes on past `ends` until somebody ends it. One runs at a time on each kind of thing. An employer's work is never
tossed for, nor a page or question whose session runs on an account other than the user's own.

The numbers are of what this machine has on record. A thing is settled once the user's word, or a landing, says what became
of it. While a trial runs, nothing here says which side a single thing is on.

A model reads the user's words on a page and an answer that names no option, once, where --read asks for it; until then the
thing has no outcome and counts as not read yet. What is read of transcripts, logs and trackers is kept in
~/.cache/mx/kept.sqlite. A first run reads everything, which takes minutes on a machine with many sessions, and says so on
stderr.

JSON schema (view --json):

    {"trials": [{"name": str, "state": "running"|"waiting"|"ended"|"planned", "question": str, "on": str, "outcome": str, "rule": str,
                 "starts": str, "ends": str, "ended": {"at": str, "reason": str, "by": str, "untold": [str]}|null, "warnings": [str],
                 "sides": [{"name": str, "default": bool, "share": float, "things": int, "settled": int, "outcome": float|null,
                            "sent_back": float|null, "difference": float|null, "interval": [float, float]|null, "failed": int,
                            "ended_as": {"accepted"|"amended"|"redone"|"dropped": {"user"|"agent": int}}}],
                 "split_by_luck": float, "without_outcome": {<why>: int}, "can_show": float|null,
                 "things": [{"thing": str, "outcome": float|null, "why": str, "side": str|null}]}],
     "unreadable": [str]}

`outcome` is the side's share or mean, `difference` that less the default's, `can_show` the smallest difference that will
show by `ends` at the rate so far. `split_by_luck` is how often a fair coin splits as unevenly. `sent_back` of a question is
that none of its options was taken. `side` of a thing is null until its trial is ended.

Examples:

    trials
    trials view critic
    trials --read
    trials --json | jq '.trials[] | select(.warnings != []) | {name, warnings}'
    trials end critic --reason "8 points lower: it reads every design question"
"""

import json
import os
import pwd
import shlex
import subprocess
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime, time
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from statistics import mean, pstdev
from textwrap import fill
from typing import Annotated, Literal

import tyro
from tyro.conf import FlagCreatePairsOff, Positional, arg, subcommand

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "session-page")]

import answers  # noqa: E402
import shown  # noqa: E402
import trial  # noqa: E402
from session_dir import page_name  # noqa: E402
from trial import Ending, Trial, apart, by_luck, min_shown  # noqa: E402

WORSE, FROM = 0.15, 10  # an option sent back this much more often than the default, over this many settled things, is said first
BROKEN = 0.001  # a split a fair coin gives less often than this is no fair coin's
FEW = 10  # settled things under which the numbers from before the trial say more of the spread than its own
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "-o", "StrictHostKeyChecking=accept-new", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=2"]


@dataclass(frozen=True)
class Case:
    """A thing the coin put on a side, and what became of it."""

    thing: str
    side: str
    outcome: float | None = None
    sent_back: bool = False
    why: str = ""  # why it has no outcome
    failed: bool = False  # it did not get what its side gives
    ended_as: tuple[tuple[str, str], ...] = ()  # each round of a build: how it ended, and by whom


# ---- the commands -------------------------------------------------------------


@dataclass(frozen=True)
class View:
    """Every trial, running and ended, or the one named."""

    name: Positional[str] = ""
    json: FlagCreatePairsOff[bool] = False
    """As one JSON object."""
    plain: FlagCreatePairsOff[bool] = False
    """Without colour, as where the output is no terminal."""
    read: FlagCreatePairsOff[bool] = False
    """Have a model read the user's words on each thing it has not read them on yet: up to 90 s each, 8 at a time."""

    def run(self) -> int:
        trials, unreadable = [t for t in trial.readable() if self.name in ("", t.name)], trial.checked()
        if self.name and not trials:
            return refused(f"no trial {self.name} that can be read; {named()}")
        found = {"trials": [reported(t, cases) for t, cases in zip(trials, cases_of(trials, self.read), strict=True)], "unreadable": unreadable}
        if self.json:
            print(json.dumps(found, ensure_ascii=False, indent=1))
        else:
            print(told(found, colour=sys.stdout.isatty() and not self.plain and "NO_COLOR" not in os.environ))
            if unread := sum(t["without_outcome"][answers.NOT_READ] for t in found["trials"]):
                print(f"\n{unread} not read yet: `trials view{self.name and ' '}{self.name} --read` has a model read the user's words on them")
        return 0


@dataclass(frozen=True)
class End:
    """End a trial, on every machine: from then on each thing gets the default. Its numbers and the reason stay in `trials`.

    A build that began under it keeps its side through its resumes. A machine that does not answer now hears of it by its next
    pull of the session copies, or from this command given again. A trial ended before keeps its first reason.

    Exit 1: no such trial, or no reason.
    """

    name: Positional[str]
    reason: str = ""
    """Why; may be left out for a trial that is ended, to tell the machines that have not heard."""

    def run(self) -> int:
        return ended(self.name, self.reason, logins(), told_over_ssh)


@dataclass(frozen=True)
class Check:
    """Whether every trial's file can be tried by: a line for each that cannot, with why, and exit 1 where there is one.

    A trial from 2026-12-30 on is refused where its own numbers cannot show by `ends` the difference it `expects`.
    """

    def run(self) -> int:
        found = trial.checked()
        print(*found, sep="\n", end="\n" if found else "")
        return 1 if found else 0


Command = Annotated[View, subcommand("view")] | Annotated[End, subcommand("end")] | Annotated[Check, subcommand("check")]


def main(args: Sequence[str]) -> int:
    bare = not args or args[0].startswith("-") and args[0] not in ("-h", "--help")
    return tyro.cli(Command, args=["view", *args] if bare else list(args), description=__doc__).run()


def refused(why: str) -> int:
    print(f"trials: {why}", file=sys.stderr)
    return 1


def named() -> str:
    return f"there are {', '.join(path.stem for path in trial.files())}" if trial.files() else "there is none"


# ---- what became of the things --------------------------------------------------


def cases_of(trials: list[Trial], read: bool) -> list[list[Case]]:
    """Each trial's things. What was shown is read once for all of them."""
    seen = [t for t in trials if t.on in ("page", "build") and t.starts <= date.today()]
    things = shown.on_record(datetime.combine(min(t.starts for t in seen), time(), UTC), read)["things"] if seen else []
    runs = shown.run_log() if seen else []
    return [asked(t, read) if t.on == "question" else judged(t, things, runs) for t in trials]


def asked(t: Trial, read: bool) -> list[Case]:
    return [Case(f"{a.session} {a.question}", a.side, None if a.why else float(a.picked == "other"), a.picked == "other", a.why, a.failed)
            for a in answers.answers(t.name, read)]


def judged(t: Trial, things: list[shown.Thing], runs: list[dict]) -> list[Case]:
    """The pages or builds of a trial: those on record, then those a run was made for and nothing else is known of."""
    began = shown.stamp(datetime.combine(t.starts, time(), UTC))
    tried = [thing for thing in things if (thing.kind == "build") == (t.on == "build") and t.name in thing.tried and thing.rounds[0].at >= began]
    cases = [case_of(t, thing) for thing in tried]
    known = {case.thing for case in cases}
    for run in runs:
        side = (run.get("tried") or {}).get(t.name)
        name = f"{run['repo']} {run['ticket']}" if t.on == "build" else page_name(Path(run.get("about") or ""))
        if side and name not in known:
            known.add(name)
            cases.append(Case(name, side, why="not at a review yet" if t.on == "build" else "not on record here as first shown to the user since it began"))
    return cases


def case_of(t: Trial, thing: shown.Thing) -> Case:
    name = f"{thing.where} {thing.name}" if t.on == "build" else thing.name
    came_to = tuple((r.came_to, r.by) for r in thing.rounds if r.came_to)
    back = shown.back(thing)
    if not shown.settled(thing):
        return Case(name, thing.tried[t.name], sent_back=back, why={"waiting": "waiting for the user", "lay": "the user said nothing of it",
                                                   "": answers.NOT_READ if shown.NOT_READ in thing.missing else "no reading of the user's words"}.get(thing.became, "sent back by an agent and not done yet"), ended_as=came_to)
    if t.outcome == "rounds" and thing.became in ("sent back", "waiting"):
        return Case(name, thing.tried[t.name], sent_back=back, why="sent back and not done yet", ended_as=came_to)
    outcome = {"sent-back": float(back), "rounds": float(len(thing.rounds)), "remarks": next(iter(map(float, shown.remarks([thing]))), None)}[t.outcome]
    return Case(name, thing.tried[t.name], outcome, back, "" if outcome is not None else "no count of the user's remarks", ended_as=came_to)


# ---- what they add up to ---------------------------------------------------------


def reported(t: Trial, cases: list[Case], today: date | None = None) -> dict:
    """The trial as the JSON schema has it."""
    today, end = today or date.today(), trial.ending(t.name)
    of = {side.name: [case for case in cases if case.side == side.name] for side in t.sides}
    settled = {name: [case for case in held if case.outcome is not None] for name, held in of.items()}
    base = [case.outcome for case in settled[t.default.name]]
    sides = []
    for side in t.sides:
        values = [case.outcome for case in settled[side.name]]
        difference, interval = (None, None) if side == t.default else apart(values, base)
        ended_as: dict[str, Counter] = defaultdict(Counter)
        for how, by in (one for case in of[side.name] for one in case.ended_as):
            ended_as[how][by] += 1
        sides.append({"name": side.name, "default": side == t.default, "share": round(side.share, 4), "things": len(of[side.name]), "settled": len(values),
                      "outcome": mean(values) if values else None, "sent_back": mean(case.sent_back for case in settled[side.name]) if values else None,
                      "difference": difference, "interval": interval, "failed": sum(case.failed for case in of[side.name]), "ended_as": ended_as})
    state = "ended" if end else "planned" if t.starts > today else "running" if t.name in [one.name for one in trial.running(today)] else "waiting"
    found = {"name": t.name, "state": state, "question": t.question, "on": t.on, "outcome": t.outcome, "rule": t.rule,
             "starts": str(t.starts), "ends": str(t.ends), "ended": asdict(end) if end else None, "sides": sides,
             "split_by_luck": by_luck({name: len(held) for name, held in of.items()}, {side.name: side.share for side in t.sides}),
             "without_outcome": Counter(case.why for case in cases if case.outcome is None),
             "can_show": None if end else can_show(t, {name: [case.outcome for case in held] for name, held in settled.items()}, today),
             "things": [{"thing": case.thing, "outcome": case.outcome, "why": case.why, "side": case.side if end else None} for case in cases]}
    return found | {"warnings": warnings(t, found, today)}


def can_show(t: Trial, values: dict[str, list[float]], today: date) -> float | None:
    """The smallest difference between the default and its smallest option that shows by the trial's end, at the rate so far."""
    every = [value for held in values.values() for value in held]
    grows = max(1.0, (t.ends - t.starts).days / max(1, (today - t.starts).days))
    if len(every) >= FEW and all(values.values()):
        return min_shown([len(values[t.default.name]) * grows, min(len(values[o.name]) for o in t.options) * grows], pstdev(every))
    things = t.now.get("a_month", 0) * (t.ends - t.starts).days / 30
    return min_shown([things * t.default.share, things * min(o.share for o in t.options)], trial.spread_of(t.now))


def warnings(t: Trial, found: dict, today: date) -> list[str]:
    default, *options = found["sides"]
    said = [f"{o['name']} is sent back in {o['sent_back']:.0%} of cases, {default['name']} in {default['sent_back']:.0%}"
            for o in options if o["settled"] >= FROM and default["settled"] and o["sent_back"] - default["sent_back"] >= WORSE - 1e-9]
    if found["split_by_luck"] < BROKEN:
        said.append("the split is not what the shares say, so the toss or its record is broken: trust none of these numbers")
    if found["state"] == "running" and today >= t.ends:
        said.append(f"its day has come: read it by its rule, then `trials end {t.name} --reason \"…\"`")
    if found["state"] == "waiting":
        said.append(f"it waits: another trial on every {t.on} is not ended yet")
    if found["ended"] and (untold := found["ended"]["untold"]):
        said.append(f"{', '.join(untold)} had not heard that it is ended; `trials end {t.name}` tells them again")
    return said


# ---- for a person -----------------------------------------------------------------


def told(found: dict, colour: bool) -> str:
    def paint(code: str, text: str) -> str:
        return f"\x1b[{code}m{text}\x1b[0m" if colour and text else text

    loud = [paint("31", f"! {t['name']}: {warning}") for t in found["trials"] for warning in t["warnings"]] + [paint("31", f"! {line}") for line in found["unreadable"]]
    order = ("running", "waiting", "planned", "ended")
    blocks = [block(t, paint) for t in sorted(found["trials"], key=lambda t: order.index(t["state"]))]
    counts = Counter(t["state"] for t in found["trials"])
    return "\n\n".join(filter(None, ["\n".join(loud), *blocks, ", ".join(f"{counts[state]} {state}" for state in order if counts[state]) or "no trial"]))


def block(t: dict, paint: Callable[[str, str], str]) -> str:
    measured = trial.OUTCOMES[t["on"]][t["outcome"]]

    def size(value: float | None) -> str:
        return "-" if value is None else f"{value:.0%}" if measured == "share" else f"{value:.2f}"

    def signed(side: dict) -> str:
        values = (side["difference"], *(side["interval"] or ()))
        if values[0] is None:
            return ""
        first, *reach = [f"{value * 100:+.0f}" if measured == "share" else f"{value:+.2f}" for value in values]
        return f"{first}{' points' if measured == 'share' else ''}" + (f" (95%: {reach[0]} to {reach[1]})" if reach else " (too few for an interval)")

    end = t["ended"]
    when = f"ended {end['at'][:10]} by {end['by']}" if end else f"read on {t['ends']}"
    lines = [f"{paint('1;36', t['name'])}  {paint('32' if t['state'] == 'running' else '2', t['state'])}  {paint('2', 'every ' + t['on'] + ' since ' + t['starts'] + ', ' + when)}",
             fill(t["question"], 100, initial_indent="  ", subsequent_indent="  ")]
    lines += [f"  Ended because: {end['reason']}"] if end else []
    also_sent_back = t["outcome"] != "sent-back" and t["on"] != "question"
    rows = [("", "share", "things", "settled", t["outcome"].replace("-", " "), *(["sent back"] if also_sent_back else []), "less the default")]
    for side in t["sides"]:
        sent = [] if not also_sent_back else ["-" if side["sent_back"] is None else f"{side['sent_back']:.0%}"]
        rows.append((side["name"] + (" (default)" if side["default"] else ""), f"{side['share']:.0%}", str(side["things"]), str(side["settled"]), size(side["outcome"]), *sent, signed(side)))
    widths = [max(map(len, column)) for column in zip(*rows, strict=True)]
    for n, (first, *cells, last) in enumerate(rows):
        line = "  ".join(["  " + first.ljust(widths[0]), *(cell.rjust(width) for cell, width in zip(cells, widths[1:], strict=False)), last]).rstrip()
        lines.append(line if n else paint("2", line))
    for side in t["sides"]:
        ways = [f"{how} by {'the user' if by == 'user' else 'an agent'} {n}" for how, whom in side["ended_as"].items() for by, n in whom.items()]
        lines += [paint("2", f"  {side['name']}: {', '.join(ways)}")] if ways else []
        lines += [paint("2", f"  {side['name']}: the critic failed on {side['failed']}")] if side["failed"] else []
    lines += [paint("2", f"  no outcome: {', '.join(f'{n} {why}' for why, n in t['without_outcome'].items())}")] if t["without_outcome"] else []
    if not end:
        lines.append(paint("2", "  What difference it can show is known once more of its things are settled" if t["can_show"] is None else
                           f"  By {t['ends']} it can show a difference of {trial.amount(t['can_show'], measured)} or more"))
        lines += [fill(line, 100, initial_indent="  ", subsequent_indent="  ") for line in t["rule"].split("\n")]
    return "\n".join(lines)


# ---- ending one ---------------------------------------------------------------------


def ended(name: str, reason: str, others: list[str], tell: Callable[[str, str, str], bool]) -> int:
    """End the trial here, then have each other login told: `tell` takes a login, the ending's path in a home and its text, and
    says whether that login has it."""
    if name not in [path.stem for path in trial.files()]:
        return refused(f"no trial {name}; {named()}")
    if not reason and trial.ending(name) is None:
        return refused(f"{name} runs: say why it ends, trials end {name} --reason \"…\"")
    end = trial.end(name, reason, me())
    text = trial.as_kept(replace(end, untold=()))
    with ThreadPoolExecutor(8) as pool:
        heard = list(pool.map(lambda login: tell(login, str(trial.ENDED / f"{name}.json"), text), others))
    end = replace(end, untold=tuple(login for login, has in zip(others, heard, strict=True) if not has))
    trial.keep(name, end)
    print(f"{name} is ended: {end.reason}")
    if end.untold:
        print(f"Not told: {', '.join(end.untold)}. `trials end {name}` tells them again.")
    return 0


def me() -> str:
    return f"{pwd.getpwuid(os.getuid()).pw_name}@{os.uname().nodename}"


def logins() -> list[str]:
    """Every login of the machines list (`hosts --help`) but this one."""
    loader = SourceFileLoader("hosts", str(trial.MX / "bin" / "hosts"))
    sys.dont_write_bytecode = True  # the directory is on PATH
    sys.modules["hosts"] = hosts = module_from_spec(spec_from_loader("hosts", loader))
    loader.exec_module(hosts)
    return logins_of(hosts.machines(), me())


def logins_of(machines: list[dict], me: str) -> list[str]:
    """`ssh` reaches a machine as its owner, whom an isolated worker of that machine is not."""
    here = me.partition("@")[2]
    workers = {f"{w['user']}@{m['name']}": w.get("isolated", False) for m in machines for w in m.get("workers", [])}
    owners = [m["ssh"] for m in machines if m.get("ssh") and (m["name"] != here or workers.get(me))]
    return list(dict.fromkeys([*owners, *(login for login in workers if login != me)]))


def told_over_ssh(login: str, path: str, text: str) -> bool:  # pragma: no cover: starts ssh, which test_an_ending_reaches_another_home_whole holds
    into = shlex.quote(path)
    line = f"mkdir -p {shlex.quote(str(Path(path).parent))} && cat > {into}.told && mv {into}.told {into}"
    try:
        return subprocess.run([*SSH, login, line], input=text, capture_output=True, text=True, timeout=30, check=False).returncode == 0
    except subprocess.TimeoutExpired:
        return False


if __name__ == "__main__":  # pragma: no cover: run by its path, which the same check holds
    sys.exit(main(sys.argv[1:]))
