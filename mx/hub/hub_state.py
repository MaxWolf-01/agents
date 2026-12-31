"""The hub's own files under --state: a unit's members and the user's marks on it, what the user has under way in it, and the
token; and every listener, told of each change."""

import json
import os
import queue
import secrets
import sys
import threading
import time
import urllib.parse
import weakref
from pathlib import Path

from .disk_watch import Disk


LOOSE = "loose"
"""The unit of the pages no session opened."""

UNITS = ("units",)
"""The disk watch's reader of the names of the units' state files."""

REVIEW_SAYS = "a hub started for review: it types into no session, reloads none, and keeps what you mark in a copy of its state, gone once it stops"

PLACES = range(1, 6)
"""The places a unit can be pinned to, on top of the rail."""


class Kept:
    """The files the hub keeps under --state, a unit's own first, and who is told as they change."""

    def __init__(self, disk: Disk, *, clock, state: Path, review: bool):
        self.disk, self.clock = disk, clock
        self.state = state
        self.review = review
        """A hub started for review (--review): it acts on no session and writes only to a copy of its state."""
        self.state.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        """Held while a unit's state, or who listens, is read and written back."""
        self.listeners: list[queue.Queue] = []
        self.page_listeners: list[queue.Queue] = []
        """The streams of the pages' events alone (/events/pages), which every hub tab's stream carries too."""
        # The digests of the hub each listener may have seen: as it started listening or the last round of the disk watch told
        # it, and as each read since found it, which a request may have shown its tab. A listener hears of every change made
        # since it started, and of nothing else. What changed before is the listener's to read once its stream is open.
        self.seen_by: weakref.WeakKeyDictionary[queue.Queue, list[dict]] = weakref.WeakKeyDictionary()
        self.saved = lambda key: None
        """Called with the key of each unit whose state is written."""
        self.opened: set[Path] = set()
        """Every page an agent opened or a local tool asked to have served: what /f/ serves outside an agent directory."""
        self.token = self.load_token()
        """What the hub tab sends with every write that acts with the user's authority; kept in --state, so a tab left
        open across a restart of the hub still sends."""

    def state_file(self, key: str) -> Path:
        return self.state / "units" / (key_path(key) + ".json")

    def load(self, key: str) -> dict | None:
        data = read_json(self.state_file(key))
        return data if isinstance(data, dict) else None

    def save(self, data: dict) -> None:
        write_json(self.state_file(data["key"]), data)
        self.saved(data["key"])

    def new_unit(self, key: str) -> dict:
        return {"key": key, "session": None if key == LOOSE else key, "roots": {}, "members": [], "visited": 0,
                "dismissed": 0, "started": self.clock.time()}

    def marks_file(self) -> Path:
        """The user's marks on what waits on them, by item id (`user_queue.actions.Acts.marks`)."""
        return self.state / "queue.json"

    def goes_on(self, data: dict, key: str) -> None:
        """The unit `data` is kept under `key` from now on, with the marks on what it asks and the words in its box, before
        those the box there holds. What is staged on its session page stays under the key before, where the next page takes
        it from."""
        before = data["key"]
        self.save({**data, "key": key})
        words, there = self.under_way_file("draft", before), self.under_way_file("draft", key)
        if held := read_json(words):
            write_json(there, "\n\n".join(filter(None, [held, read_json(there)])))
            words.unlink()
        marks = read_json(self.marks_file()) or {}
        if of := [item for item in marks if item.rpartition("/")[0] == before]:
            write_json(self.marks_file(), {**{f"{key}/{item.rpartition('/')[2]}": marks[item] for item in of}, **{i: m for i, m in marks.items() if i not in of}})
        self.state_file(before).unlink(missing_ok=True)

    def join(self, q: queue.Queue) -> None:
        """The listener hears from now on: the disk watch wakes for a round, which tells it what a round under way while it
        read its digest told the others."""
        with self.lock:
            self.listeners.append(q)
        self.disk.watch.ask()

    def broadcast(self, event: dict, pages: bool = False) -> None:
        """Every hub tab is told, and with `pages` every page that listens for itself."""
        with self.lock:
            qs = self.listeners + (self.page_listeners if pages else [])
        for q in qs:
            q.put(event)

    def tell_queue_closed(self, body: dict) -> tuple[int, dict]:
        self.broadcast({"type": "queue-away", "back": body["back"]}, pages=True)
        return 200, {"ok": True}

    def mark(self, what: str, body: dict) -> tuple[int, dict]:
        with self.lock:
            key = body["unit"]
            data = self.load(key)
            if data is None:
                return 404, {"error": f"no unit {key}"}
            cleared: list[str] = []
            if what == "close":
                found = [m for m in data["members"] if m["id"] == body["id"]]
                if not found:
                    return 404, {"error": f"no member {body['id']} in {key}"}
                found[0].update(closed=True, closed_at=self.clock.time())
            elif what == "visit":
                data["visited"] = body["visited"] = self.clock.time()
            elif what == "dismiss":
                data["dismissed"] = self.clock.time()
                data["unlisted"] = False
                data.pop("pinned", None)
            elif what == "recall":
                data["dismissed"] = 0
            elif what in ("unlist", "relist"):
                data["unlisted"] = what == "unlist"
            elif what == "pin":
                place = body["place"]
                if place not in PLACES:
                    return 400, {"error": f"no place {place!r}: a unit is pinned to 1 to 5"}
                for other in self.unit_names():
                    held = self.load(urllib.parse.unquote(other.removesuffix(".json")))
                    if held and held["key"] != key and (held.get("pinned") or {}).get("place") == place:
                        held.pop("pinned")
                        self.save(held)
                        cleared.append(held["key"])
                data.update(pinned={"place": place, "at": self.clock.time()}, dismissed=0)
            elif what == "unpin":
                data.pop("pinned", None)
            self.save(data)
            at = self.clock.time()
        self.disk.watch.ask(key, *cleared)
        self.broadcast({"type": what, **body})
        return 200, {"ok": True, "at": at}

    def unit_names(self) -> list[str]:
        """The names of the units' state files."""
        self.disk.looked(self.state / "units", "*.json")
        try:
            return sorted(n for n in os.listdir(self.state / "units") if n.endswith(".json") and not n.startswith("."))
        except FileNotFoundError:
            return []

    def load_token(self) -> str:
        """The token kept in --state, made anew where there is none, or one too short to guard anything."""
        path = self.state / "token"
        try:
            if len(token := path.read_text().strip()) >= 24:
                return token
        except FileNotFoundError:
            pass
        token = secrets.token_urlsafe(24)
        tmp = path.with_name(".token.tmp")
        tmp.unlink(missing_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(token)
        os.replace(tmp, path)
        return token

    def under_way_file(self, kind: str, key: str) -> Path:
        return self.state / kind / (key_path(key) + ".json")

    def under_way(self, kind: str, keeps: type, body: dict, of: str | None = None) -> tuple[int, dict]:
        """What the user has under way in a unit and has not sent: the answers staged on its session page (`staged`, whose
        shape the page's script keeps) or the words in its box (`draft`). `of` is the unit where the key given is one of
        its earlier contexts. One file per context in --state, written before
        the answer, so a crash of the browser or the laptop loses none of it, and read by any tab of any browser. It goes
        once it is dropped: null or empty.

        Every tab is told of a change, and reads it under its token: the event carries no words, since any page the hub
        serves can read the stream."""
        key = str(body["unit"])
        path = self.under_way_file(kind, key)
        if key == LOOSE or self.load(of or key) is None and not path.exists():  # what was staged outlives its unit
            return 404, {"error": f"no unit {key}"}
        if kind not in body:
            return 200, {kind: read_json(path)}
        if body[kind] is None or body[kind] == "":
            path.unlink(missing_ok=True)
        elif isinstance(body[kind], keeps):
            write_json(path, body[kind])
        else:
            return 400, {"error": f"{kind} is a {keeps.__name__}, or null to drop it"}
        self.broadcast({"type": "under-way", "kind": kind, "unit": key, "by": body.get("by")})
        return 200, {"ok": True}


def key_path(key: str) -> str:
    """A unit's key as it is spelled in its address and its state file's name."""
    return urllib.parse.quote(key, safe="@.-_")


def read_json(path: Path):
    """A file the hub keeps, None when there is none. One that does not parse is moved aside rather than left for
    the next save to overwrite, since the marks in it are the one thing nothing else on disk can give back. One
    that cannot be read at all raises: what is in it is unknown, so nothing may write over it."""
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return None
    except ValueError as e:
        aside = path.with_name(f"{path.name}.unreadable-{time.time_ns()}")
        try:
            os.replace(path, aside)
        except OSError:
            aside = None
        print(f"{path} could not be read ({e}); " + (f"moved to {aside}, and started anew" if aside else "left where it is"),
              file=sys.stderr, flush=True)
        return None


def write_json(path: Path, data) -> None:
    """Atomically, and before the request is answered: a crash keeps everything already answered."""
    write_whole(path, (json.dumps(data, indent=1) + "\n").encode())


def write_whole(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{threading.get_ident()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)
