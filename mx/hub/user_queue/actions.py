"""The acts on what waits on the user: a thing on the list is skipped, put off, done, let go, placed or taken back, by a
press in the hub tab, a key, or an agent's call alike."""

import http.client
import json
import math
import threading
from datetime import datetime, timedelta
from pathlib import Path

from ..hub_state import Kept, REVIEW_SAYS, read_json, write_json
from ..session.ownership import Owner
from ..other_hubs import LONG_WAIT, Peers, RELAY
from ..session.panes import Panes
from .ranking import Queue, with_set_aside
from ..units import Units


ACTS = ("skip", "later", "done", "let-go", "place", "take-back")

MARK_KEPT = 60 * 86400
"""Seconds a mark is kept, from the act or from the time it put the item off to: one on an item that has gone since is let
go after it."""

SKIP_HOLDS = 12 * 3600.0
"""Seconds a skipped item stays at the foot of the list: a skip is for this sitting, and no ranking of the item."""

DAY_STARTS, MORNING, EVENING = 4, 9, 20
"""Hours of the day: when "tomorrow" stops being the day after the one before, and what a morning and tonight are."""

LAPSE_LOOK = 600.0
"""Seconds at most from one look at the marks' times to the next while one is to come: a backstop for a host that slept
meanwhile, whose timers stood still."""


class Refused(Exception):
    """An act the hub does not take: the answer's status, and its body."""

    def __init__(self, status: int, error: str, **more):
        super().__init__(error)
        self.status, self.said = status, {"error": error, **more}


class Acts:
    """Every act on what waits on the user, here or on a peer, and the marks they leave."""

    def __init__(self, kept: Kept, owner: Owner, peers: Peers, panes: Panes, queue: Queue, units: Units, *, clock):
        self.kept, self.owner, self.peers, self.panes, self.queue, self.units, self.clock = kept, owner, peers, panes, queue, units, clock
        self.under_way: set[str] = set()
        """The items an act is under way on: one that types into a session takes seconds, and a second would type it twice."""
        self.lapsing: threading.Timer | None = None

    def act(self, body: dict) -> tuple[int, dict]:
        """An act on an item of this host's, or, asked by an id that waits only on a peer, on that peer's."""
        items, key = waiting({**(view := self.units.hub_view()), "life": with_set_aside(self.queue.life, view)}), str(body.get("id"))
        if key in items:
            return self.act_on(body, items)
        for anew in (False, True):  # it may have come since a tab last read that peer
            everywhere = dict(items)
            for host in sorted(self.peers.sockets):
                if anew:
                    self.peers.read_anew(host, "/api/hub")
                theirs = self.peers_items(host)
                if key in theirs:
                    return self.on_peer(host, body)
                everywhere |= theirs
        return self.act_on(body, everywhere)  # which refuses it, naming all that waits

    def on_peer(self, host: str, body: dict) -> tuple[int, dict]:
        """An act on a peer's item, as the peer answers it. A review hub keeps it as its own."""
        if self.kept.review:
            return self.act_on(body, self.peers_items(host), f"{RELAY}{host}/")
        key = str(body.get("id"))
        # only done types, and what takes it back
        if "done" in (body.get("act"), (self.last_index(host).get("queue") or {}).get(key, {}).get("act")) and (why := self.owner.forked_here(host, key.rpartition("/")[0])):
            return 409, {"error": why}
        try:
            for again in (False, True):
                headers = {"Content-Type": "application/json", "X-Hub-Token": self.peers.peer_token(host, again)}
                status, _, answer = self.peers.peer_request(host, "POST", "/api/queue", headers, json.dumps(body).encode(), LONG_WAIT)
                if status != 403:  # a token the peer made anew since it was asked
                    break
            return status, json.loads(answer)
        except (OSError, http.client.HTTPException, ValueError, KeyError) as e:
            return 502, {"error": f"{host} does not answer: {e}"}

    def act_on(self, body: dict, items: dict[str, dict], prefix: str = "") -> tuple[int, dict]:
        """One of ACTS on one of `items`, its mark kept under its id after `prefix`. What the session that asked has to hear is
        typed there first, so an act it did not hear of is refused and leaves the item where it was."""
        key = body.get("id")
        if not isinstance(key, str) or key not in items:
            return 404, {"error": f"nothing with the id {key!r} waits", "waits": {k: i.get("headline") or i.get("title") for k, i in items.items()}}
        item, kept_as = items[key], prefix + key
        if "sig" in body and body["sig"] != item.get("sig"):
            return 409, {"error": "it has changed since; look at it again"}
        with self.kept.lock:
            if kept_as in self.under_way:
                return 409, {"error": "another act on it is under way"}
            self.under_way.add(kept_as)
        try:
            before = self.standing({key: self.marks().get(kept_as, {})}, items).get(key, {})
            after = acted({k: v for k, v in before.items() if k not in ("sig", "at")}, item, body, self.clock.time())
            if says := told(key, before, after):
                if self.kept.review:
                    return 403, {"error": REVIEW_SAYS}
                status, said = self.panes.type_into(says)
                if status != 200:
                    return status, {**said, "error": f"its session was not told: {said['error']}"}
            with self.kept.lock:
                now = self.clock.time()
                marks = {k: m for k, m in self.marks().items() if max(m.get("at", 0), m.get("until", 0)) > now - MARK_KEPT and k != kept_as}
                if after:
                    marks[kept_as] = {"sig": item.get("sig"), "at": now, **after}
                write_json(self.marks_file(), marks)
        except Refused as e:
            return e.status, e.said
        finally:
            with self.kept.lock:
                self.under_way.discard(kept_as)
        self.watch_lapses()
        self.kept.broadcast({"type": "queue"})
        held = self.standing({k.removeprefix(prefix): m for k, m in marks.items() if k.startswith(prefix)}, items)
        return 200, {"ok": True, "queue": held, "mark": held.get(key)}

    def marks_file(self) -> Path:
        return self.kept.state / "queue.json"

    def marks(self) -> dict[str, dict]:
        """What the acts left of the items, by item id: {"sig", "at", "act"?, "until"?, "word"?, "place"?}. "sig" is the item
        as it stood at the act; `standing` tells which still hold."""
        marks = read_json(self.marks_file())
        if not isinstance(marks, dict):
            return {}
        # a mark from before the acts had names
        return {k: {**{f: v for f, v in m.items() if f != "dismissed"}, **({"act": "let-go"} if m.get("dismissed") else {})} for k, m in marks.items()}

    def standing(self, marks: dict[str, dict], items: dict[str, dict]) -> dict[str, dict]:
        """Each item's mark as it holds now: none once the item changed, and no act whose time is up."""
        held = {}
        for key, mark in marks.items():
            if key in items and mark.get("sig") == items[key].get("sig"):
                if mark.get("until", math.inf) <= self.clock.time():
                    mark = {k: v for k, v in mark.items() if k not in ("act", "until")}
                if mark.get("act") or mark.get("place"):
                    held[key] = mark
        return held

    def marks_of(self, index: dict) -> dict[str, dict]:
        """The marks that hold on what waits in this hub's index."""
        return self.standing(self.marks(), waiting(index))

    def review_marks(self, host: str, index: dict) -> dict[str, dict]:
        """The marks a review hub keeps of a peer's items, by the ids the peer gives them."""
        start = f"{RELAY}{host}/"
        return self.standing({k.removeprefix(start): m for k, m in self.marks().items() if k.startswith(start)}, waiting(index))

    def last_index(self, host: str) -> dict:
        return self.peers.last_reads(host).get("/api/hub", {}).get("body") or {}

    def peers_items(self, host: str) -> dict[str, dict]:
        return waiting(self.last_index(host))

    def watch_lapses(self, since: float | None = None) -> None:
        """Tell the hub tabs once an item put off or skipped is back: a timer to the next such time, set anew at each act.
        `since` is the last look, by a timer that ran out."""
        with self.kept.lock:
            if self.lapsing:
                self.lapsing.cancel()
            now = self.clock.time()
            times = [m["until"] for m in self.marks().values() if m.get("until")]
            self.lapsing = None
            if ahead := [t for t in times if t > now]:
                self.lapsing = threading.Timer(min(min(ahead) - now, LAPSE_LOOK), self.watch_lapses, [now])
                self.lapsing.daemon = True
                self.lapsing.start()
        if since is not None and any(since < t <= now for t in times):
            self.kept.broadcast({"type": "queue"})


def waiting(index: dict) -> dict[str, dict]:
    """What waits on the user in a hub's index (GET /api/hub), by item id. An appointment is no item."""
    asked = {f"{u['unit']}/{a['handle']}": a for u in index.get("units", []) if u.get("session") for a in u.get("asks") or []}
    life = {f"life/{i['id']}": i for i in (index.get("life") or {}).get("items", []) if "due" in i}
    return asked | life | {i["id"]: i for i in (index.get("tracked") or {}).get("items", [])}


def acted(mark: dict, item: dict, body: dict, now: float) -> dict:
    """What an act leaves of an item's mark: the act it is under, one at most, and the quadrant it was placed in."""
    act, place = body.get("act"), {k: v for k, v in mark.items() if k == "place"}
    if act == "place":
        to = body.get("place")
        if to is not None and not (isinstance(to, list) and len(to) == 2 and set(to) <= {0, 1}):
            raise Refused(400, f"no place {to!r}: a quadrant is [urgent, important], each 0 or 1")
        return {k: v for k, v in {**mark, "place": to}.items() if v is not None}
    if act == "take-back":
        if not mark.get("act"):
            raise Refused(409, "nothing was done with it that could be taken back")
        return place
    if act == "skip":
        return {**place, "act": act, "until": now + SKIP_HOLDS}
    if act == "let-go":
        return {**place, "act": act}
    if act == "later":
        until, due = put_off_to(body.get("until"), now), item.get("due")
        if due and now < due < until and body.get("past_deadline") is not True:
            raise Refused(409, f"{datetime.fromtimestamp(until):%a %d %b %H:%M} is after its deadline, {datetime.fromtimestamp(due):%a %d %b %H:%M}",
                          past_deadline=due, until=until)
        return {**place, "act": act, "until": until}
    if act == "done":
        if mark.get("act") == "done":
            raise Refused(409, "it is done already; take it back first to say something else")
        word = body.get("word") or ""
        if not isinstance(word, str):
            raise Refused(400, "a word on what is done is a string")
        return {**place, "act": act, **({"word": word.strip()} if word.strip() else {})}
    raise Refused(400, f"no act {act!r}: one of {', '.join(ACTS)}")


def later_times(now: float) -> dict[str, float | None]:
    """The times an item is put off to by name, in this host's time zone; None for a tonight that has begun."""
    day = (datetime.fromtimestamp(now) - timedelta(hours=DAY_STARTS)).date()
    at = lambda days, hour: (datetime(day.year, day.month, day.day, hour) + timedelta(days=days)).timestamp()
    tonight = at(0, EVENING)
    return {"an hour": now + 3600, "tonight": tonight if tonight > now else None,
            "tomorrow": at(1, MORNING), "three days": at(3, MORNING), "a week": at(7, MORNING)}


def put_off_to(until, now: float) -> float:
    """The time `until` gives: a name of later_times, epoch seconds, or an ISO 8601 time, in this host's zone where it
    names none."""
    named = later_times(now)
    if isinstance(until, str) and until in named:
        if named[until] is None:
            raise Refused(400, f"{until} has begun; give a time")
        return named[until]
    try:
        at = datetime.fromisoformat(until).timestamp() if isinstance(until, str) else float(until)
        datetime.fromtimestamp(at)
    except (TypeError, ValueError, OverflowError, OSError):
        raise Refused(400, f"no time {until!r}: give one of {', '.join(named)}, an ISO 8601 time, or epoch seconds") from None
    if at <= now:
        raise Refused(400, f"{datetime.fromtimestamp(at):%Y-%m-%d %H:%M} has passed")
    return at


def told(key: str, before: dict, after: dict) -> dict | None:
    """What is typed into the session that asked, as /api/type takes it, where the act is one it hears of: done, and done
    taken back."""
    unit, _, handle = key.rpartition("/")
    if key.startswith(("life/", "ticket/", "finding/")) or (before.get("act") == "done") == (after.get("act") == "done"):
        return None
    if after.get("act") == "done":
        return {"unit": unit, "text": f"{handle}: done" + (f", {after['word']}" if after.get("word") else "")}
    return {"unit": unit, "text": f"{handle}: not done after all, I take that back"}
