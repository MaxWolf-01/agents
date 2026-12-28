"""The queue of what waits on the user: what the hub tab marked of its items, their judgments and the ranking that writes them,
and the life items lifelog lists."""

import json
import re
import shlex
import subprocess
import threading
from pathlib import Path

from .disk import ASK_WAIT, Disk, still_runs
from .kept import Kept, read_json, write_json
from .peers import RELAY


QUEUE_KEPT = 60 * 86400
"""Seconds a mark on an item of the queue is kept: one on an item that has gone since is let go after it."""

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
    """The user's marks on what waits on them, its judgments, and the life items."""

    def __init__(self, disk: Disk, kept: Kept, *, clock, judgments: Path | None, rank: str, lifelog: tuple[str, ...]):
        self.disk, self.kept, self.clock = disk, kept, clock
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

    def queue_file(self) -> Path:
        return self.kept.state / "queue.json"

    def queue_marks(self) -> dict[str, dict]:
        """What the user marked of the queue's items, by the item's id as the hub tab names it: {"sig", "at", "dismissed"?,
        "place"?}. "sig" is the item as it stood when marked, by which the tab lets the mark lapse once the item changes."""
        marks = read_json(self.queue_file())
        return marks if isinstance(marks, dict) else {}

    def queue_mark(self, body: dict) -> tuple[int, dict]:
        """The user dismissed an item of the queue, or took it back, or placed it in a quadrant of the matrix ([urgent,
        important]), or put it back where its judgment places it: what a body leaves out stays as it was."""
        item, sig = body.get("id"), body.get("sig")
        if not isinstance(item, str) or not item or not isinstance(sig, str):
            return 400, {"error": "a mark names its item's id and sig"}
        place = body.get("place")
        if "place" in body and place is not None and not (isinstance(place, list) and len(place) == 2 and set(place) <= {0, 1}):
            return 400, {"error": f"no place {place!r}: a quadrant is [urgent, important], each 0 or 1"}
        with self.kept.lock:
            marks = {k: m for k, m in self.queue_marks().items() if m.get("at", 0) > self.clock.time() - QUEUE_KEPT}
            mark = {k: v for k, v in marks.get(item, {}).items() if k in ("dismissed", "place")} if marks.get(item, {}).get("sig") == sig else {}
            if "dismissed" in body:
                mark["dismissed"] = bool(body["dismissed"])
            if "place" in body:
                mark["place"] = place
            mark = {k: v for k, v in mark.items() if v}
            if mark:
                marks[item] = {"sig": sig, "at": self.clock.time(), **mark}
            else:
                marks.pop(item, None)
            write_json(self.queue_file(), marks)
        self.kept.broadcast({"type": "queue"})
        return 200, {"ok": True, "queue": marks}

    def review_marks(self, host: str) -> dict[str, dict]:
        """The marks a review hub keeps of a peer's items, by the ids the peer gives them."""
        return {k.removeprefix(f"{RELAY}{host}/"): m for k, m in self.queue_marks().items() if k.startswith(f"{RELAY}{host}/")}

    def review_mark(self, host: str, body: dict) -> tuple[int, dict]:
        """A mark on a peer's item, kept by a review hub as its own, answered as the peer would answer it."""
        code, said = self.queue_mark({**body, "id": f"{RELAY}{host}/{body.get('id')}"} if isinstance(body.get("id"), str) and body["id"] else body)
        return (code, {**said, "queue": self.review_marks(host)}) if code == 200 else (code, said)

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
        try:
            ran = run(shlex.split(self.rank_command), capture_output=True, text=True, timeout=ASK_WAIT, check=False)
        except (OSError, subprocess.TimeoutExpired) as e:
            return 502, {"error": str(e)}
        return (502, {"error": ran.stderr.strip()[-300:]}) if ran.returncode else (200, {"ok": True})

    def life_answer(self) -> dict:
        """The life items as last listed, asking lifelog again in the background once they are LIFE_EVERY old: a read of the
        hub never waits on it. Empty where this hub lists none."""
        if self.lifelog and (self.life["at"] is None or self.clock.time() - self.life["at"] > LIFE_EVERY) and self.life_asking.acquire(blocking=False):
            threading.Thread(target=self.refresh_life, daemon=True).start()
        return dict(self.life)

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
        user has to be at a time, and "due" in its stead for what has to be done by one."""
        if source == "calendar":
            return [item for r in rows if (item := self.calendar_item(r))]
        return [{"id": f"{source}:{r['title']}", "source": source, "title": r["title"], "detail": "", "due": r.get("due")} for r in rows]

    def calendar_item(self, r: dict) -> dict | None:
        """A calendar event as an appointment or a deadline, None where it is nothing the user is to act on: a left-out
        feed's, a deadline feed's opening, a deadline passed, or an appointment further off than APPOINTMENTS_AHEAD."""
        feed, title, start = r["calendar"], r["title"], r["start"]
        if feed in LEFT_OUT_FEEDS or start < self.clock.time():
            return None
        item = {"id": f"calendar:{feed}:{title}:{start:.0f}", "source": feed, "title": title, "detail": f"{feed} calendar"}
        if feed in DEADLINE_FEEDS and re.search(r"\bcloses\s*$|\bdue\b", title, re.I):
            return {**item, "due": start}
        if feed in DEADLINE_FEEDS and re.search(r"\bopens\s*$", title, re.I) or start > self.clock.time() + APPOINTMENTS_AHEAD:
            return None
        return {**item, "at": start}


def judged(j) -> bool:
    return (isinstance(j, dict) and all(type(j.get(k)) is int and j[k] in GRADES for k in ("urgent", "important"))
            and all(isinstance(j.get(k, ""), str) for k in ("why", "step")))
