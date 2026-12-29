#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.12"
# dependencies = ["tyro", "pyyaml", "markdown", "markdown-it-py[linkify]", "numpy", "networkx"]
# ///
"""Draw the landscape of the work: every unfinished ticket and open session, each placed by what it is about.

The container hub runs this as its landscape page is opened (`container-hub --help`, /landscape).
It reads {"units", "judged"} on stdin, as the hub answers GET /api/hub, a unit's "page" the directory of its session page beside them.
It prints the drawing as one JSON object: {"at", "things", "edges", "threads", "unnamed", "unread"}.
The trackers are those whose board a unit shows, one that cannot be read told in "unread" with why. They are read from disk, as are the sessions' plans and answers and the model run log.
Left out: what is an employer's (~/.config/container-hub/profiles.json, as `container-hub --help` describes it), and a session dismissed or never named.

Things that use the same words lie near each other, a rare word counting most, and so do those tied to each other on record.
A thing stays about where the last drawing had it.

The names of the threads are an agent's to give, in --names: {name: [the ids of its members]}.
A thread carries the name whose members it shares the most of, as that file or the last drawing has them, while it shares enough.
One that no name fits carries its commonest words, and is listed in "unnamed".

Example:

    draw_landscape.py --last landscape.json --names landscape-names.json < asked.json > drawn.json
"""

import json
import os
import subprocess
import sys
import time
import urllib.parse
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from multiprocessing import get_context
from pathlib import Path

import tyro

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), *(str(HERE.parent / "skills" / skill) for skill in ("tracker", "session-page", "handoff")), str(HERE.parent / "adapters")]
# OpenBLAS reads it as numpy loads, and its thread per core takes five times the CPU here to end no sooner.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import board  # noqa: E402
import employers  # noqa: E402
import landscape_things as kinds  # noqa: E402
from landscape_places import Was, place  # noqa: E402

WEIGHS = {"waits": 1, "part": 1, "holds": 0.6, "names": 0.25}
"""How strongly each kind of tie draws two things together."""
KEEPS = 0.3
"""The share of members, of all that either has, at which a thread still has the name."""


@dataclass
class Args:
    last: Path
    """The last drawing; a file that is not there is none."""
    names: Path
    """The names of the threads; a file that is not there holds none."""


def main(args: Args, each: Callable) -> None:
    print(json.dumps(drawing(json.load(sys.stdin), held(args.last), held(args.names), time.time(), each), ensure_ascii=False))


def held(path: Path) -> dict:
    return json.loads(path.read_text()) if path.is_file() else {}


def drawing(asked: dict, last: dict, names: dict[str, list[str]], now: float, each: Callable = map) -> dict:
    """The drawing of what the hub `asked` for; `each` is what maps read_tracker over the trackers."""
    them = employers.employers()
    trackers = [agent for agent in trackers_of(asked["units"]) if not employers.owns(them, agent)]
    theirs = {kinds.repo_of(agent) for agent in trackers_of(asked["units"])} - {kinds.repo_of(agent) for agent in trackers}
    sessions = [u for u in kinds.sessions_of(asked["units"])
                if u["repo"] not in theirs and not employers.ran_at(them, Path(u["account"] or ""), u["cwd"]) and not employers.named(them, [], [f"{u['title']} {u['project']}"])]
    read = list(each(read_tracker, trackers, [now] * len(trackers)))
    tickets = [t for found, _ in read for t in found]
    things, edges = kinds.landscape(tickets, sessions, asked["judged"], read_runs(), now)
    was = was_drawn(last)
    words = placed(things, edges, was)
    members = defaultdict(set)
    for x in things:
        if "thread" in x:
            members[x["thread"]].add(x["id"])
    before = defaultdict(set)
    for id, (_, thread) in was.items():
        before[last["threads"][thread]].add(id)
    given = named(members, {name: [set(ids), before[name]] for name, ids in names.items()})
    return {"at": now, "things": things, "edges": edges, "threads": [given.get(k, ", ".join(said)) for k, said in enumerate(words)],
            "unnamed": [k for k in range(len(words)) if k not in given], "unread": {kinds.repo_of(agent): why for agent, (_, why) in zip(trackers, read) if why}}


def was_drawn(last: dict) -> dict[str, Was]:
    """Where each thing of the last drawing lay and in which of its threads; nothing where another version of this program drew it otherwise."""
    try:
        was = {x["id"]: Was([float(x["at"][0]), float(x["at"][1])], x["thread"]) for x in last["things"] if "at" in x}
        return was if all(isinstance(last["threads"][thread], str) for _, thread in was.values()) else {}
    except (KeyError, IndexError, TypeError, ValueError):
        return {}


def trackers_of(units: list[dict]) -> list[Path]:
    """The agent directories whose board a unit shows."""
    return sorted({Path(urllib.parse.unquote(u["board"].removeprefix("/f"))).parent for u in units if u["board"]})


def read_tracker(agent: Path, now: float) -> tuple[list[dict], str]:
    """The tracker's unfinished tickets, or why it cannot be read: a ticket no reader takes leaves out its own tracker alone."""
    try:
        return kinds.tickets_of(agent, *asked_of_git(agent), now), ""
    except board.tracker.Refused as refused:
        return [], str(refused)


def asked_of_git(agent: Path) -> tuple[board.tracker.Tracker, str]:  # pragma: no cover: test_the_landscape_page draws a tracker git holds
    """The tracker with the repos beside it, and its log as HISTORY asks for it."""
    tickets = agent / "tickets"
    log = subprocess.run(["git", "-C", agent, *kinds.HISTORY], capture_output=True, text=True, check=False).stdout
    return board.tracker.tracker_of(tickets, start=board.project(tickets)), log


def read_runs() -> dict[tuple[str, str], list[dict]]:
    log = Path(os.environ.get("MODEL_RUNS_LOG") or Path.home() / "logs/agent/runs.jsonl")
    return kinds.runs_of(log.read_text(errors="replace").splitlines()) if log.is_file() else {}


def placed(things: list[dict], edges: list[dict], was: dict[str, Was]) -> list[list[str]]:
    """Give each ticket and session its place, "at", and its thread; answers each thread's own words. A question and a step stand for
    their session."""
    solid = [x for x in things if x["kind"] in ("ticket", "session")]
    n = {x["id"]: i for i, x in enumerate(solid)}
    stands = {x["id"]: n[x.get("in", x["id"])] for x in things}
    ties = [(stands[e["a"]], stands[e["b"]], WEIGHS[e["k"]]) for e in edges if e["k"] in WEIGHS and stands[e["a"]] != stands[e["b"]]]
    says = defaultdict(str)
    for x in things:
        says[x.get("in", x["id"])] += f" {x['t']} {x['d']} {x.pop('text', '')}"
    slugs = {x["id"].partition(":")[2] for x in solid}  # one in a text is a tie, and counted as one
    found = place([kinds.plain(says[x["id"]]) for x in solid], ties, [was.get(x["id"], Was()) for x in solid], slugs)
    for x, at, thread in zip(solid, found.at, found.thread):
        x.update(at=at, thread=thread)
    return found.words


def named(members: dict[int, set[str]], names: dict[str, list[set[str]]]) -> dict[int, str]:
    """The name of each thread that has one: a name goes to the one thread that shares the most members with it, by any of the sets it
    had, and no thread takes two."""
    fits = sorted(((max(len(ids & had) / len(ids | had) for had in sets), k, name) for k, ids in members.items() for name, sets in names.items()), reverse=True)
    given: dict[int, str] = {}
    for share, k, name in fits:
        if share > KEEPS and k not in given and name not in given.values():
            given[k] = name
    return given


if __name__ == "__main__":  # pragma: no cover: test_the_landscape_page runs the command
    with ProcessPoolExecutor(4, get_context("fork")) as pool:
        main(tyro.cli(Args, description=__doc__), pool.map)
