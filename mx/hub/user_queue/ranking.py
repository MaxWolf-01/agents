"""The queue of what waits on the user: its judgments, the ranking that writes them, the life items lifelog lists, the work `unfinished` has set aside, what waits in
the trackers, and how an item is signed."""

import json
import re
import subprocess
import threading
import urllib.parse
from pathlib import Path

from ..disk_watch import Disk, refusal, still_runs
from ..hub_state import Kept
from ..session.facts import Tracker
from ..session.ownership import USER, Owner


GRADES = range(4)
"""An item's urgency and importance, each a grade: 0 not at all, 1 a little, 2 much, 3 most."""

LIFE_EVERY = 300.0
"""Seconds the life items are kept before a read of the hub asks lifelog again: its collectors write every few hours,
and tell no one."""
LIFE_WAIT = 60.0
"""Seconds one query of lifelog's may take."""
LEFT_OUT_FEEDS = ("jarvis-availability",)
"""Calendar feeds that hold nothing to attend: Jarvis's margins around the user's own events, each titled `margin: <event>`."""
DEADLINE_FEEDS = ("moodle",)
"""Calendar feeds that mix deadlines into their sessions: an event whose title ends in "closes" or says "due" is a
deadline, one that ends in "opens" is nothing to do, and any other is a session to attend."""
APPOINTMENTS_AHEAD = 2 * 86400.0
"""Seconds ahead an appointment is listed; a deadline is listed up to two weeks ahead, the calendar query's reach."""
LIFE_SOURCES = {
    "calendar": ("calendar", "SELECT calendar, title, epoch(start_at) AS start FROM calendar WHERE NOT dropped AND NOT all_day AND "
                "start_at BETWEEN now() AND now() + INTERVAL 14 DAY ORDER BY start_at"),
    # Jarvis's follow-ups that surface within a week
    "followup": ("followups", "SELECT title, epoch(CAST(next_surface AS TIMESTAMP)) AS due FROM followups "
                "WHERE status = 'pending' AND next_surface <= current_date + INTERVAL 7 DAY ORDER BY next_surface"),
}
"""Each source of life items: the view of lifelog's that holds it, and the query that lists them (`lifelog <view> --help` has
a view's columns). An item's id begins with its source."""

DETAIL = 600
"""How many characters of a ticket's brief or a finding are listed: its file, which the item links, has the rest."""
TRACKED_KINDS = ("ticket", "finding")
"""The kinds of item a tracker holds; an item's id begins with its kind."""
UNTAKEN = ("live", "back")
"""The states of a retro's finding that nothing has taken up."""


class Queue:
    """The judgments of what waits on the user, the ranking that writes them, the life items, and the work that was set aside."""

    def __init__(self, disk: Disk, kept: Kept, owner: Owner, *, unfinished, clock, judgments: Path | None, rank: str, lifelog: tuple[str, ...],
                 employers, report_page):
        self.disk, self.kept, self.owner, self.unfinished, self.clock = disk, kept, owner, unfinished, clock
        self.judgments_file = judgments
        """The file the judgments of the queue's items are read from (--judgments); None where this hub reads none."""
        self.rank_command = rank
        """The command that has what waits ranked now (--rank)."""
        self.lifelog = lifelog
        """The command that runs lifelog, which `sql --json <query>` follows; none where this hub lists no life items (--lifelog)."""
        self.employers, self.report_page = employers, report_page
        self.life = {"items": [], "failed": [], "at": None}
        """The life items, each source's as lifelog last listed them; the sources that failed when last asked, why, and when each
        was last read ("read", None for never); and when lifelog was last asked, None before the first time."""
        self.life_asking = threading.Lock()
        self.life_asked = lambda: None
        """Called once lifelog was asked."""
        self.waits: dict | None = None
        """What `tracked` last answered, here or in a hub before this one; None where neither did."""
        self.waits_at: float | None = None
        """When a hub before this one read `waits`; None once this one did."""
        self.stood: dict[str, float | None] = {}
        """When what `waits` answers for was last read, by what the ids of its items begin with (`ids_of`), None for never.
        What did not fail then was still read as it stood until the next answer."""

    def judgments(self) -> dict:
        """The judgments --judgments holds, by item id: {"urgent", "important", "why", "step", "left"}, the two grades of GRADES,
        a line on why the item sits there, the first small step to start it with, and whether the queue leaves it out. "failed" says why the
        file, or an entry of it, was not read; an item with no judgment is unjudged."""
        if self.judgments_file is None or self.disk.stamp(self.judgments_file) is None:
            return {"items": {}, "failed": None}
        try:
            held = json.loads(self.judgments_file.read_text())
        except (OSError, ValueError) as e:
            return {"items": {}, "failed": f"{self.judgments_file}: {e}"}
        if not isinstance(held, dict):
            return {"items": {}, "failed": f"{self.judgments_file}: no object of judgments by item id"}
        items = {k: {"urgent": j["urgent"], "important": j["important"], "why": j.get("why") or "", "step": j.get("step") or "",
                     "left": j.get("left") is True}
                 for k, j in held.items() if judged(j)}
        unread = sorted(held.keys() - items.keys())
        return {"items": items, "failed": f"{self.judgments_file}: no grades of 0 to 3 in {', '.join(unread)}" if unread else None}

    def ranking(self) -> dict | None:
        """How the ranking stands, as `ranking.json` beside --judgments has it, and whether what ranks still runs ("on");
        None where this hub can ask for none."""
        if not self.rank_command or self.judgments_file is None:
            return None
        path = self.judgments_file.with_name("ranking.json")
        try:
            kept = json.loads(path.read_text()) if self.disk.stamp(path) else {}
        except (OSError, ValueError):
            kept = {}
        on = bool(kept) and still_runs(kept)
        return {"on": on, "running": on and kept["running"], **{k: kept.get(k) for k in ("pid", "last", "next", "every")}}

    def rank(self, run=subprocess.run) -> tuple[int, dict]:
        """Have what waits ranked now, which starts what ranks where it is off."""
        if (ranking := self.ranking()) is None:
            return 409, {"error": "this hub asks for no ranking: it has no --rank, or no --judgments"}
        if ranking["running"]:
            return 409, {"error": "a ranking is under way"}
        why = refusal(self.rank_command, run)
        return (200, {"ok": True}) if why is None else (502, {"error": why})

    def tracked(self, trackers: dict[Path, Tracker | None], unanswered: dict[Path, str], unlisted: str) -> dict | None:
        """What waits on the user in these trackers, by their agent directories, as GET /api/hub documents it.
        `unanswered` names the repo of each that has given no answer yet, and `unlisted` says why units that may show others cannot be listed.
        Until each has answered or failed, the answer before stands, a hub's before this one too.
        That is None where there was none, since the hypervisor takes an item missing from a list for one that is gone."""
        failing = {start for f in (self.waits or {"failed": []})["failed"] for start in f.get("ids", [])}
        stood = {start: read if start in failing else self.waits_at or self.clock.time() for start, read in self.stood.items()}
        self.disk.looked(self.employers.PROFILES)
        try:
            them = self.employers.employers()
        except ValueError as e:
            return self.answered([], [], [("the trackers", str(e), sorted(stood) or [f"{kind}/" for kind in TRACKED_KINDS])], stood)
        ours = {agent: tracker for agent, tracker in trackers.items() if not self.employers.owns(them, agent)}
        items, repos, failed = [], [], []
        for agent, tracker in ours.items():
            if tracker is None:
                continue
            repos.append(tracker.repo)
            if why := self.disk.behind.failure(("tracker", agent)):
                failed.append((f"the tracker of {tracker.repo}", why, [f"ticket/{tracker.repo}:"]))
            elif tracker.unread:
                failed.append(unread_tickets(tracker))
                listed_before = {i["id"] for i in (self.waits or {"items": []})["items"]}
                for key in failed[-1][2]:  # one that was listed was last read with its tracker, before it broke
                    stood.setdefault(key, stood.get(f"ticket/{tracker.repo}:") if key in listed_before else None)
            items += [self.ticket_item(tracker, t) for t in tracker.waits]
            report = tracker.agent / "retro" / "report.md"
            if self.disk.is_file(report):
                try:
                    items += self.finding_items(tracker, report)
                except (OSError, ValueError) as e:
                    failed.append((f"the retro's report of {tracker.repo}", str(e), [f"finding/{tracker.repo}:"]))
        whys = {agent: self.disk.behind.failure(("tracker", agent)) for agent in unanswered.keys() & ours.keys() if unanswered[agent] not in repos}
        if None in whys.values():
            return self.waits
        for agent, why in sorted(whys.items()):
            repos.append(repo := unanswered[agent])
            failed.append((f"the tracker of {repo}", why, ids_of(repo)))
        if unlisted and (lost := sorted(key for key in stood if not any(covers(start, key) for repo in repos for start in ids_of(repo)))):
            failed.append(("what a session that cannot be listed shows", unlisted, lost))
        return self.answered(items, repos, failed, stood)

    def answered(self, items: list[dict], repos: list[str], failed: list[tuple[str, str, list[str]]], stood: dict[str, float | None]) -> dict:
        """The answer of `tracked`: the `items` read of these `repos`, and of what `failed`, each its name, why and what the ids of its items begin with, the items of the answer before."""
        missing, listed = {start for _, _, ids in failed for start in ids}, {i["id"] for i in items}
        held = [i for i in (self.waits or {"items": []})["items"] if any(covers(start, i["id"]) for start in missing) and i["id"] not in listed]
        self.waits = {"items": items + held, "read": sorted({repo for repo in repos if missing.isdisjoint(ids_of(repo))}),
                      "failed": [{"source": source, "why": why, "ids": ids, "read": min((stood[i] for i in ids if stood.get(i)), default=None)}
                                 for source, why, ids in failed]}
        self.stood = {start: stood.get(start) if start in missing else self.clock.time() for start in {*missing, *(i for repo in repos for i in ids_of(repo))}}
        self.waits_at = None
        return self.waits

    def take_up(self, waits: dict | None, stood: dict[str, float | None] | None, at: float) -> None:
        """Go on from what a hub before this one answered of the trackers at `at`; one from before `stood` says by its items alone what it read."""
        self.waits, self.waits_at = waits, at
        self.stood = stood if stood is not None else {start: at for i in (waits or {"items": []})["items"] for start in ids_of(i["of"])}

    def ticket_item(self, tracker: Tracker, t: dict) -> dict:
        plain = self.report_page.plain
        return tracked_item("ticket", tracker, t["slug"], title=plain(t["title"] or t["slug"]), detail=cut(plain(t["brief"])),
                            says=f"{t['status']}, priority {t['priority']}, size {t['size']}" + (f", hangs on {', '.join(t['hangs_on'])}, which cannot be read" if t["hangs_on"] else ""),
                            options=[f"({q['tag']}) {plain(q['headline'])} {plain(q['detail'])}".strip() for q in t["questions"]],
                            asks=[f"{t['slug']} {q['tag']}" for q in t["questions"]],
                            unblocks=f"{', '.join(t['holds'])} wait{'s' if len(t['holds']) == 1 else ''} for it" if t["holds"] else "",
                            links=[link("the ticket", tracker.root / f"{t['slug']}.md")])

    def finding_items(self, tracker: Tracker, report: Path) -> list[dict]:
        """The entries of a retro's report that nothing has taken up, in the order of its weighing."""
        page = self.report_page
        entries = [e for e in page.parse(report.read_text())[4] if e.kind != "dismissed"]
        return [tracked_item("finding", tracker, e.id, title=page.plain(e.title), detail=cut(said_of(page.plain(e.body))),
                             says=f"retro finding {e.id}, {e.rank} of {len(entries)} in the retro's order", options=[], asks=[], unblocks="",
                             links=[link("the finding", report.with_name("report.html"), e.anchor)])
                for e in entries if page.classify_state(e.state)[0] in UNTAKEN]

    def life_answer(self) -> dict | None:
        """The life items as last listed, asking lifelog again in the background once they are LIFE_EVERY old: a read of the
        hub never waits on it. Empty where this hub lists none, and None until lifelog was first asked: the hypervisor takes an
        empty list for one whose items are gone."""
        if self.lifelog and (self.life["at"] is None or self.clock.time() - self.life["at"] > LIFE_EVERY) and self.life_asking.acquire(blocking=False):
            threading.Thread(target=self.refresh_life, daemon=True).start()
        return None if self.lifelog and self.life["at"] is None else dict(self.life)

    def set_aside(self) -> tuple[list[dict], list[dict]]:
        """What `unfinished` has set aside, which goes on once the user says so, as items like a life item, and where it could not be read. This
        machine's own is read as it stands, a worker's in the copy of its home; another machine's of the user's, its own hub lists."""
        in_a_home, host = self.unfinished.IN_A_HOME, self.owner.sources.host
        places = [(host, USER, Path.home() / in_a_home), *((*of, home / in_a_home / self.unfinished.COPY) for *of, home in self.owner.workers_homes())]
        items, failed = [], []
        for host, user, at in places:
            for file in self.unfinished.stands_in(at):
                self.disk.looked(file)
            try:
                items += [set_aside_item(host, user, work, self.unfinished.ways_on(work)) for work in self.unfinished.set_aside(at)]
            except (OSError, ValueError, KeyError, TypeError, *self.unfinished.FAILS_BY) as why:  # a worker's home holds what the worker put there
                failed.append({"source": "unfinished", "of": f"{user}@{host}", "why": str(why)})
        return items, failed

    def refresh_life(self, run=subprocess.run) -> None:
        """Every source asked once, and the hub tabs told where what lifelog lists changed. A source that fails keeps its items."""
        try:
            items, failed = [], []
            read_before = {f["source"]: f.get("read") for f in self.life["failed"]}
            for source in LIFE_SOURCES:
                held = [i for i in self.life["items"] if i["id"].startswith(f"{source}:")]
                try:
                    items += self.life_read(source, len(held), run)
                except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as e:
                    items += held
                    failed.append({"source": source, "why": str(e)[-300:], "read": read_before.get(source, self.life["at"])})
            changed = self.life["at"] is None or (items, failed) != (self.life["items"], self.life["failed"])  # until the first answer the index has no life items, set-aside work among them
            self.life.update(items=items, failed=failed, at=self.clock.time())
            self.life_asked()
            if changed:
                self.kept.broadcast({"type": "life"})
        finally:
            self.life_asking.release()

    def life_read(self, source: str, held: int, run) -> list[dict]:
        """A source's items now. Several gone at once from a view without a single row, past or done ones included, are lost
        data and no empty list: ValueError."""
        view, query = LIFE_SOURCES[source]
        rows = self.lifelog_rows(query, run)
        if not rows and held > 1 and not self.lifelog_rows(f"SELECT 1 AS held FROM {view} LIMIT 1", run):
            raise ValueError(f"lifelog's {view} view is empty, past and done entries included, where {held} were listed before")
        return self.life_items(source, rows)

    def lifelog_rows(self, query: str, run) -> list[dict]:
        """A query's rows, as `lifelog sql --json` prints them: a JSON array, or an object a line."""
        done = run([*self.lifelog, "sql", "--json", query], capture_output=True, text=True, timeout=LIFE_WAIT)
        if done.returncode:
            raise ValueError(f"lifelog exited {done.returncode}: {done.stderr.strip() or done.stdout.strip()}")
        text = done.stdout.strip()
        return json.loads(text) if text.startswith("[") else [json.loads(line) for line in text.splitlines() if line.strip()]

    def life_items(self, source: str, rows: list[dict]) -> list[dict]:
        """A source's rows as the queue's items: {"id", "source", "title", "detail", "at"} for an appointment, where the
        user has to be at a time, and "due" in its stead for what has to be done by one,
        with the item's "sig" (signed)."""
        if source == "calendar":
            return [item for r in rows if (item := self.calendar_item(r))]
        return [{"id": f"{source}:{r['title']}", "source": source, "title": r["title"], "detail": "", "due": r.get("due"),
                 "sig": signed(r["title"], r.get("due"))} for r in rows]

    def calendar_item(self, r: dict) -> dict | None:
        """A calendar event as an appointment or a deadline, None where it is nothing the user is to act on: a left-out
        feed's, a deadline feed's opening, a deadline passed, or an appointment further off than APPOINTMENTS_AHEAD."""
        feed, title, start = r["calendar"], r["title"], r["start"]
        if feed in LEFT_OUT_FEEDS or start < self.clock.time():
            return None
        item = {"id": f"calendar:{feed}:{title}:{start:.0f}", "source": feed, "title": title, "detail": f"{feed} calendar"}
        if feed in DEADLINE_FEEDS and re.search(r"\bcloses\s*$|\bdue\b", title, re.I):
            return {**item, "due": start, "sig": signed(title, start)}
        if feed in DEADLINE_FEEDS and re.search(r"\bopens\s*$", title, re.I) or start > self.clock.time() + APPOINTMENTS_AHEAD:
            return None
        return {**item, "at": start}


def unread_tickets(tracker: Tracker) -> tuple[str, str, list[str]]:
    """The tickets of a tracker that do not read, as one thing that failed."""
    slugs = list(tracker.unread)
    return f"the ticket{'s' if len(slugs) > 1 else ''} {', '.join(slugs)} of {tracker.repo}", "\n".join(tracker.unread.values()), [f"ticket/{tracker.repo}:{slug}" for slug in slugs]


def covers(start: str, key: str) -> bool:
    """Whether what failed under `start` holds the item `key`: a whole tracker's ends on a colon or a slash, and a ticket's is its item's whole id."""
    return key.startswith(start) if start[-1] in ":/" else key == start


def ids_of(repo: str) -> list[str]:
    """What the ids of the items in a repo's tracker begin with."""
    return [f"{kind}/{repo}:" for kind in TRACKED_KINDS]


def signed(*parts) -> str:
    """An item as it stands, which a mark on it is kept with: the parts as JSON, a whole number without its point."""
    return json.dumps([int(p) if isinstance(p, float) and p.is_integer() else p for p in parts], ensure_ascii=False, separators=(",", ":"))


def with_set_aside(life: dict | None, view: dict) -> dict | None:
    """The life items, and among them the work that was set aside, as a read of the hub has it; None until lifelog was first asked (life_answer)."""
    if life is None:
        return None
    items, failed = view["set_aside"]
    return {**life, "items": [*life["items"], *items], "failed": [*life["failed"], *failed]}


def set_aside_item(host: str, user: str, work: dict, ways_on: str) -> dict:
    name, where = work["name"], f"on {host}" if user == USER else f"as {user} on {host}"
    return {"id": f"unfinished:{user}@{host}/{name}", "source": "unfinished", "title": name, "due": None, "sig": signed(name, work["aside"]),
            "detail": f"{work['why']}. This unfinished work was set aside {where}, where {ways_on}"}


def tracked_item(kind: str, tracker: Tracker, name: str, *, title: str, detail: str, says: str, options: list[str], asks: list[str], unblocks: str,
                 links: list[dict]) -> dict:
    """An item of a tracker's, signed by what the user is shown of it to rule on: `says` moves with a priority set anew or another finding's rank."""
    return {"id": f"{kind}/{tracker.repo}:{name}", "kind": kind, "of": tracker.repo, "title": title, "detail": detail, "says": says,
            "options": options, "asks": asks, "unblocks": unblocks, "links": links, "sig": signed(title, detail, options)}


def link(text: str, path: Path, anchor: str = "") -> dict:
    return {"text": text, "href": f"file://{urllib.parse.quote(str(path))}{'#' + anchor if anchor else ''}"}


def said_of(body: str) -> str:
    """A finding without its non-goals and all that follows them, given on one line."""
    return re.split(r" ?(?:Non-goals:|#### )", body, maxsplit=1)[0]


def cut(text: str) -> str:
    return text if len(text) <= DETAIL else f"{text[:DETAIL].rstrip()}…"


def judged(j) -> bool:
    return (isinstance(j, dict) and all(type(j.get(k)) is int and j[k] in GRADES for k in ("urgent", "important"))
            and all(isinstance(j.get(k, ""), str) for k in ("why", "step")))
