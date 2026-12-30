"""What lies on the landscape: the unfinished tickets of some trackers, the sessions open on this host with what they ask the user,
and how they hang together.

A ticket is `<repo>:<slug>`, a session its unit's key, a question or to-do `<session>/<handle>`, a step of a plan that waits on one
`<session>#<n>`.
"""

import re
import urllib.parse
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

import board
import session_plan
from model_runs import BLANK, objects, own_costs

SLOT = 600
"""Seconds of one stretch in which a thing was worked on or not."""
SLOTS = 14 * 86400 // SLOT
"""How many stretches back what was worked on is told."""
SWEEP = 10
"""A commit on this many tickets sweeps the tracker, and is no work on any one of them."""
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+){2,}")
"""A ticket's slug as other text names it: shorter ones are everyday words too often."""

def repo_of(agent: Path) -> str:
    """As the hub names a tracker's repo."""
    return agent.parent.name.lstrip(".") or agent.parent.name


def slots(now: float, at: Iterable[float]) -> list[int]:
    """How many stretches ago each moment was, none twice, as far back as SLOTS."""
    return sorted({k for t in at if 0 <= (k := int((now - t) // SLOT)) < SLOTS})


# --- the tickets


def tickets_of(agent: Path, read: board.tracker.Tracker, log: str, now: float) -> list[dict]:
    """Every unfinished ticket of the tracker in `agent`; `log` is its history, as HISTORY has git print it."""
    board.ticket_files.refuse([refusal for said in board.ticket_files.unread_in(read.tickets.values(), read).values() for refusal in said])
    repo = repo_of(agent)
    born, worked = history(log)
    out = []
    for t in board.tickets_of(read, (), board.Beside({}, set(), {}), agent, opened=False):
        if t.status == "done":
            continue
        beside = (("what it made", agent / "show" / t.slug / "index.html"), ("the code", agent / "diffviews" / f"{t.slug}.html"), ("the ticket", t.path))
        text = t.path.read_text().split("---\n", 2)[-1]
        first = born.get(t.slug, now)
        out.append({"id": f"{repo}:{t.slug}", "kind": "ticket", "slug": t.slug, "of": repo, "t": board.inline_md(t.title), "d": t.brief,
                    "state": t.status, "p": t.priority, "size": t.size, "yours": board.group_of(t) == "needs", "born": first,
                    "touched": max(worked[t.slug], default=first), "worked": worked[t.slug],
                    "waits": [b for b, state in t.blocked_by if state != "done" and b not in t.freed], "parent": t.parent,
                    "q": [board.inline_md(q.headline) for q in board.shown_questions(t.status, t.questions)],
                    "text": text, "names": sorted(set(SLUG.findall(text)) - {t.slug}),
                    "links": [[what, served(path)] for what, path in beside if path.is_file()]})
    return out


HISTORY = ("-c", "log.showSignature=false", "log", "--reverse", "--format=\x1e%ct", "--name-only", "--", "tickets")
"""What git is asked of an agent repo for when its tickets were worked on."""


def history(log: str) -> tuple[dict[str, float], defaultdict[str, list[float]]]:
    """When each ticket was first committed, and when it was worked on."""
    born, worked = {}, defaultdict(list)
    for commit in log.split("\x1e")[1:]:
        at, *names = commit.split()
        slugs = {Path(name).stem for name in names}
        for slug in slugs:
            born.setdefault(slug, int(at))
            if len(slugs) < SWEEP:
                worked[slug].append(int(at))
    return born, worked


def runs_of(log: Iterable[str]) -> defaultdict[tuple[str, str], list[dict]]:
    """The model runs of each ticket, by its repo and slug, as model-runs logs them: when each ended, its hours and its dollars."""
    found = defaultdict(list)
    for run in own_costs([BLANK | line for line in objects(log)]):
        if run["ticket"] and run["at"]:
            took = run["duration_s"] or 0
            found[run["repo"].lstrip("."), run["ticket"]].append(
                {"end": datetime.fromisoformat(run["at"]).timestamp() + took, "hours": took / 3600, "usd": run["cost_usd"] or 0})
    return found


def served(path: Path) -> str:
    """Where the hub serves a file, from its root."""
    return "/f" + urllib.parse.quote(str(path))


def plain(html: str) -> str:
    """Text without its tags and the addresses in it."""
    return re.sub(r"<[^>]+>|https?://\S+", " ", html)


def there(url: str) -> bool:
    return Path(urllib.parse.unquote(url.removeprefix("/f").partition("#")[0])).exists()


# --- the sessions


def sessions_of(units: list[dict]) -> list[dict]:
    """The units whose session is open and in the numbers, and has a name of its own."""
    return [u for u in units if u["session"] and u["state"] != "ended" and not u["dismissed"] and not nameless(u)]


def nameless(u: dict) -> bool:
    """Nobody and nothing has named the session yet: its title is the hub's for it, or Claude Code's, its directory's name and two digits."""
    return u["title"] == f"session {u['session'][:8]}" or bool(re.fullmatch(rf"{re.escape(u['project'])}(-[\w-]+)?-[0-9a-f]{{2}}", u["title"]))


def answered(page: Path) -> list[float]:
    """When a session answered: each of its answers is a file beside its page."""
    return [turn.stat().st_mtime for turn in (page / "turns").glob("*.md")]


# --- the two together


def landscape(tickets: list[dict], sessions: list[dict], judged: dict[str, dict], runs: dict[tuple[str, str], list[dict]], now: float) -> tuple[list[dict], list[dict]]:
    """Every thing and every tie between two: {"a", "b", "k"}, "k" how they hang together. `a` "waits" for b to wait on it, has b as a
    "part", "holds" the ticket it worked on, "asks" its question, or "names" b in its text."""
    by_slug = defaultdict(dict)
    for t in tickets:
        by_slug[t["slug"]][t["of"]] = t["id"]

    def named(slug: str, repo: str) -> str | None:
        """The ticket of that slug, the repo's own before another's."""
        found = by_slug.get(slug, {})
        return found.get(repo) or next(iter(found.values()), None)

    things, ties = [], []

    def tie(a: str | None, kind: str, b: str | None) -> None:
        if a and b and a != b:
            ties.append((a, b, kind))

    for t in tickets:
        for b in t["waits"]:
            tie(by_slug[b].get(t["of"]), "waits", t["id"])
        tie(by_slug[t["parent"]].get(t["of"]), "part", t["id"])
        for slug in t["names"]:
            tie(named(slug, t["of"]), "names", t["id"])
    for u in sessions:
        page, asks = Path(u["page"]) if u["page"] else None, {a["handle"]: a for a in u["asks"]}
        grades = {h: judged.get(f"{u['unit']}/{h}", {}) for h in asks}
        at = {"of": u["project"], "in": u["unit"]}
        things.append({"id": u["unit"], "kind": "session", "of": u["project"], "t": board.inline_md(u["title"]), "d": board.inline_md(u["status_line"] or ""), "text": "",
                       "state": u["state"], "yours": bool(asks) or u["state"] == "waiting", "u": max((g["urgent"] for g in grades.values() if g), default=None),
                       "born": u["started"], "touched": u["last"] or u["started"], "acts": slots(now, answered(page) if page else ()), "links": []})
        for slug in u["worked_on"]:
            tie(u["unit"], "holds", named(slug, u["repo"]))
        for h, a in asks.items():
            things.append({"id": f"{u['unit']}/{h}", "kind": "ask", "t": a["headline"], "d": a["detail"], "state": "asked", "yours": True, **at,
                           "u": grades[h].get("urgent"), "i": grades[h].get("important"), "why": grades[h].get("why", ""),
                           "links": [[l["text"], url] for l in a["links"] if l["href"].startswith("file://") and there(url := "/f" + l["href"].removeprefix("file://"))]})
            tie(u["unit"], "asks", f"{u['unit']}/{h}")
            tie(f"{u['unit']}/{h}", "waits", named(h.partition(" ")[0], u["repo"]))
        for n, step in enumerate(session_plan.walk(session_plan.read_plan(page)) if page else ()):
            on = [h for h in step.waits if h in asks]
            if step.state == "done" or not on:
                continue
            # a step that names a ticket stands for it
            to = [id for slug in SLUG.findall(step.text) if (id := named(slug, u["repo"]))]
            if not to:
                to = [f"{u['unit']}#{n}"]
                things.append({"id": to[0], "kind": "step", "t": board.inline_md(step.text), "d": "", "state": step.state, "yours": False, "links": [], **at})
            for h in on:
                for b in to:
                    tie(f"{u['unit']}/{h}", "waits", b)

    urgent = {x["id"]: x["u"] for x in things if x["kind"] == "ask"}
    for t in tickets:
        ran = runs.get((t["of"], t["slug"]), [])
        holding = [urgent[a] for a, b, kind in ties if kind == "waits" and b == t["id"] and urgent.get(a) is not None]
        own = judged.get(f"ticket/{t['id']}", {})
        at_work = [r["end"] - k * SLOT for r in ran for k in range(int(r["hours"] * 3600 / SLOT) + 1)]
        things.append({**{k: v for k, v in t.items() if k not in ("slug", "waits", "parent", "names", "worked")},
                       # as urgent as its own grade or the most urgent question that holds it up
                       "u": max([*holding, *([own["urgent"]] if own else [])], default=None), "i": own.get("important"), "why": own.get("why", ""),
                       "touched": max(t["touched"], *(r["end"] for r in ran), 0), "acts": slots(now, t["worked"] + at_work),
                       "hours": round(sum(r["hours"] for r in ran), 2) or None, "usd": round(sum(r["usd"] for r in ran), 1) or None,
                       "ran": [[k[0], round(r["hours"], 2)] for r in ran if (k := slots(now, [r["end"]]))]})
    return things, [{"a": a, "b": b, "k": kind} for a, b, kind in dict.fromkeys(ties)]
