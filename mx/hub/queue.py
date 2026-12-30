"""The queue of what waits on the user: its judgments, the ranking that writes them, the life items lifelog lists, the work `keep`
set aside, and how an item is signed."""

import json
import re
import subprocess
import threading
from pathlib import Path

from .disk import Disk, refusal, still_runs
from .kept import Kept
from .owner import USER, Owner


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
    "calendar": "SELECT calendar, title, epoch(start_at) AS start FROM calendar WHERE NOT dropped AND NOT all_day AND "
                "start_at BETWEEN now() AND now() + INTERVAL 14 DAY ORDER BY start_at",
    # Jarvis's follow-ups that surface within a week
    "followup": "SELECT title, epoch(CAST(next_surface AS TIMESTAMP)) AS due FROM followups "
                "WHERE status = 'pending' AND next_surface <= current_date + INTERVAL 7 DAY ORDER BY next_surface",
}
"""Each source of life items, by the query of lifelog's views that lists them (`lifelog <view> --help` has a view's
columns)."""


class Queue:
    """The judgments of what waits on the user, the ranking that writes them, the life items, and the work that was set aside."""

    def __init__(self, disk: Disk, kept: Kept, owner: Owner, *, keep, clock, judgments: Path | None, rank: str, lifelog: tuple[str, ...]):
        self.disk, self.kept, self.owner, self.keep, self.clock = disk, kept, owner, keep, clock
        self.judgments_file = judgments
        """The file the judgments of the queue's items are read from (--judgments); None where this hub reads none."""
        self.rank_command = rank
        """The command that has what waits ranked now (--rank)."""
        self.lifelog = lifelog
        """The command that runs lifelog, which `sql --json <query>` follows; none where this hub lists no life items (--lifelog)."""
        self.life = {"items": [], "failed": [], "at": None}
        """The life items as lifelog last listed them, the sources that failed then and why, and when that was."""
        self.life_asking = threading.Lock()
        self.life_changed = lambda: None
        """Called once lifelog lists something else."""

    def judgments(self) -> dict:
        """The judgments --judgments holds, by item id: {"urgent", "important", "why", "step"}, the two grades of GRADES,
        a line on why the item sits there, and the first small step to start it with. "failed" says why the file, or an
        entry of it, was not read; an item with no judgment is unjudged."""
        if self.judgments_file is None or self.disk.stamp(self.judgments_file) is None:
            return {"items": {}, "failed": None}
        try:
            held = json.loads(self.judgments_file.read_text())
        except (OSError, ValueError) as e:
            return {"items": {}, "failed": f"{self.judgments_file}: {e}"}
        if not isinstance(held, dict):
            return {"items": {}, "failed": f"{self.judgments_file}: no object of judgments by item id"}
        items = {k: {"urgent": j["urgent"], "important": j["important"], "why": j.get("why") or "", "step": j.get("step") or ""}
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

    def life_answer(self) -> dict:
        """The life items as last listed, asking lifelog again in the background once they are LIFE_EVERY old: a read of the
        hub never waits on it. With them, the work that was set aside, as it is now."""
        if self.lifelog and (self.life["at"] is None or self.clock.time() - self.life["at"] > LIFE_EVERY) and self.life_asking.acquire(blocking=False):
            threading.Thread(target=self.refresh_life, daemon=True).start()
        return self.listed()

    def listed(self) -> dict:
        items, failed = self.set_aside()
        return {**self.life, "items": [*self.life["items"], *items], "failed": [*self.life["failed"], *failed]}

    def set_aside(self) -> tuple[list[dict], list[dict]]:
        """What `keep` set aside, which goes on once the user says so, as items like a life item, and where it could not be read. This
        machine's own is read as it stands, a worker's in the copy of its home; another machine's of the user's, its own hub lists."""
        in_a_home, host = self.keep.IN_A_HOME, self.owner.sources.host
        places = [(host, USER, Path.home() / in_a_home), *((*of, home / in_a_home / self.keep.COPY) for *of, home in self.owner.workers_homes())]
        items, failed = [], []
        for host, user, at in places:
            for file in self.keep.stands_in(at):
                self.disk.looked(file)
            try:
                items += [set_aside_item(host, user, work, self.keep.ways_on(work)) for work in self.keep.set_aside(at)]
            except (OSError, ValueError, KeyError, TypeError, *self.keep.FAILS_BY) as why:  # a worker's home holds what the worker put there
                failed.append({"source": "keep", "why": f"{user}@{host}: {why}"})
        return items, failed

    def refresh_life(self) -> None:
        """Every source asked once, and the hub tabs told where what lifelog lists changed."""
        try:
            items, failed = [], []
            for source, query in LIFE_SOURCES.items():
                try:
                    items += self.life_items(source, self.lifelog_rows(query))
                except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as e:
                    failed.append({"source": source, "why": str(e)[-300:]})
            changed = (items, failed) != (self.life["items"], self.life["failed"])
            self.life.update(items=items, failed=failed, at=self.clock.time())
            if changed:
                self.life_changed()
                self.kept.broadcast({"type": "life"})
        finally:
            self.life_asking.release()

    def lifelog_rows(self, query: str) -> list[dict]:
        """A query's rows, as `lifelog sql --json` prints them: a JSON array, or an object a line."""
        done = subprocess.run([*self.lifelog, "sql", "--json", query], capture_output=True, text=True, timeout=LIFE_WAIT)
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


def signed(*parts) -> str:
    """An item as it stands, which a mark on it is kept with: the parts as JSON, a whole number without its point."""
    return json.dumps([int(p) if isinstance(p, float) and p.is_integer() else p for p in parts], ensure_ascii=False, separators=(",", ":"))


def set_aside_item(host: str, user: str, work: dict, ways_on: str) -> dict:
    name, where = work["name"], f"on {host}" if user == USER else f"as {user} on {host}"
    return {"id": f"keep:{user}@{host}/{name}", "source": "keep", "title": name, "due": None, "sig": signed(name, work["aside"]),
            "detail": f"{work['why']}. Set aside {where}, where {ways_on}"}


def judged(j) -> bool:
    return (isinstance(j, dict) and all(type(j.get(k)) is int and j[k] in GRADES for k in ("urgent", "important"))
            and all(isinstance(j.get(k, ""), str) for k in ("why", "step")))
