"""A unit as the hub tab draws it, and the rail's order of them, derived from what the modules above say; and what is kept of
them between reads."""

import contextvars
import gzip
import hashlib
import json
import os
import re
import sys
import threading
import time
import urllib.parse
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from .disk_watch import Disk, Memo
from .hub_state import Kept, LOOSE, UNITS, write_whole
from .session.facts import JOBS, REGISTRY, RUNNING, Sources, Tracker, account_of, context_use, epoch_of, said_command, usage
from .pages import (
    Page, Pages, STAND_IN, agent_of, may_be_diffview, member_id, page_context, page_records, session_member, session_title, stand_in,
    stand_in_url, title_of,
)
from .session.ownership import Owner, copy_mark, copy_page
from .session.panes import Panes, in_panes
from .session.handoff import Handoff
from .session.start import Starts
from .user_queue.ranking import Queue, signed


NOTHING_SAID = {"questions": 0, "todos": 0, "recorded": 0, "status_line": "", "asks": []}

BLOCK_MARKER = re.compile(r"^(?:#+|>|[-*+]|\d+\.)\s+")

LIVE_STATES = ("idle", "busy", "waiting")
"""The states of a session that can still take an answer: once ended, what its page asks waits on no one."""

UNHEARD, AHEAD, ASKED = "unheard", "ahead", "asked"

KEEP_EVERY = 60.0
"""Seconds from one write of the last read to --state to the next, at least."""
READ_VERSION = 4
"""The shape of the last read as --state keeps it; one kept in another is let go. A field of a unit's row that comes,
goes or changes its meaning makes another."""

DETAIL = ("members", "pages", "tickets", "session_page")
"""What /api/u/<key> holds of a unit beyond its row of the rail's index."""

ROW = ("context", "visited", "needs_you", "agent_opened_at")
"""What a unit's row of the rail's index holds that a numbers event carries whole, for the tab to lay over the index
it holds: what the statusline's numbers and a visit change, and nothing else of the index does."""

KEPT_UNIT = {
    "session": (str, type(None)), "account": (str, type(None)), "state": (str, type(None)), "dismissed": (bool,),
    "started": (int, float), "last": (int, float), "prompted": (int, float, type(None)), "visited": (int, float),
    "pinned": (dict, type(None)), "context": (dict, type(None)), "needs_you": (dict, type(None)),
    "tty_job": (dict, type(None)), "pages": (list,), "members": (list,),
}
"""Fields a kept unit's row must carry, and the types they take, for the rail and its digest to hold."""

KILLED, RECORDER, STATUSLINES = ("killed",), ("recorder",), ("statusline",)
HOURS, PURPOSES, JUDGED, SET_ASIDE, RANKING, PLANS, TRACKED = ("agent-hours",), ("purposes",), ("judged",), ("set-aside",), ("ranking",), ("plans",), ("tracked",)
"""The readers that are no unit, beside JOBS, REGISTRY and UNITS: the sessions that closed unexpectedly and what records them,
the statusline inputs, the agent hours, what they were for, the queue's judgments, the work that
was set aside, how the ranking that writes them stands, the declared plans and what waits in the trackers. Every other reader
of a read of the hub is a unit, by its key."""

READING = object()
"""Returned by serve_unit when a unit is not in the last snapshot and a read is under way."""


class Units:
    """Every unit as it was last read, each read again once something it was read from changed."""

    def __init__(self, disk: Disk, kept: Kept, sources: Sources, pages: Pages, owner: Owner, panes: Panes, handoff: Handoff,
                 starts: Starts, queue: Queue, *, front_end, page_reader, diffview, clock):
        self.disk, self.kept, self.sources, self.pages, self.owner = disk, kept, sources, pages, owner
        self.panes, self.handoff, self.starts, self.queue = panes, handoff, starts, queue
        self.front_end, self.page_reader, self.diffview, self.clock = front_end, page_reader, diffview, clock
        self.page_said: dict[Path, tuple[tuple, bool, dict]] = {}
        self.common: dict = {}
        """What the last read found of what the units share: the running sessions (`live`), the statusline inputs (`inputs`)
        and the context use they give (`contexts`), and the names of the units' state files (`names`)."""
        self.rows: dict[str, tuple[dict | None, str | None]] = {}
        """Each unit as the last read of it showed it, None once gone, with the digest of its details: what a read gives for a
        unit the disk watch heard nothing of since."""
        self.unlisted: dict[str, str] = {}
        """The units whose last read failed, which the rail goes without, each with why, said once."""
        self.last: tuple[dict, dict[str, str]] | None = None
        """What the last read of the hub gave, which a hub running again hands on (hand_on), and any other start finds in
        --state (keep_reads)."""
        self.last_from: tuple[float, dict] = 0.0, {}
        """When that read began, by the clock's time(), and the running sessions it read; while units are in stale, those of the read
        that hub gave."""
        self.stale: dict[str, str] = {}
        """The units whose row is still the one the hub before this one handed on or kept, in the order they are read anew (read_anew),
        each UNHEARD of since; or heard to have changed, and so read AHEAD of the others; or ASKED, heard to have changed and
        read, but for an answer of git's or the tracker's still to come."""
        self.news = threading.Event()
        """Set once a read, or a look at the life items, may have changed what keep_reads keeps."""
        self.views: dict[str, tuple[tuple, dict | None, str]] = {}
        """Each unit's view as a read last built it, with what it was built from (`unit_inputs`) and the digest of its
        details."""
        self.states: dict[str, tuple] = {}
        """Each unit's state file as unit_inputs last read it, by its stamp then, with the paths it names (`planned`)."""
        self.links: dict[str, tuple] = {}
        """What links_in reads off each session page, by its stamp then."""
        self.cwds: dict[Path, tuple] = {}
        """The directory each transcript records its session running in, with the transcript's stamp when it was read and its adapter."""
        self.watch_records: dict[str, tuple] = {}
        """The repos each watch record names, by the record's stamp when it was read."""
        self.off_rail: set[tuple[str, int]] = set()
        """The running sessions no unit is made for, by their id and process: a dispatched worker's, and one no person types into."""
        self.row_digests: dict[str, tuple[dict, str, dict]] = {}
        """Each unit as view_digest_of last digested it, unnumbered, with the digest of its row of the rail's index but for its
        numbers (ROW), and those: a round digests the units it read again alone."""
        self.snapshot_lock = threading.Lock()
        """Held only while swapping the in-memory snapshot; never held across disk scans or subprocesses."""
        self.reading_now = False
        """True while read_hub() is running."""
        self.last_at = 0.0
        """Clock time when `last`'s read began."""
        self.last_index: dict | None = None
        """Cached rail_index(last[0]), rebuilt only when the snapshot changes."""
        self.last_digest: dict | None = None
        """Cached view_digest_of(*last), so /events never waits on Disk.reading."""
        self.rows_snap: dict[str, dict] = {}
        """Snapshot of unit rows by key for lock-free HTTP reads."""
        self.stale_listeners: set = set()
        """Event listeners connected when an HTTP read answered with `stale`, cleared on the next fresh round."""
        self.kept.saved = self.read_ahead
        self.queue.life_asked = self.news.set

    def unit_pages(self, session_page: Path | None, members: list[dict]) -> list[dict]:
        """Every page of a unit as its session page lists it: the links of its right rail in the rail's order, opened or not,
        then the members no turn links, in the order they were opened. The session page itself is the list, and is
        not on it."""
        by_url = {m["url"]: m for m in members}
        tab = lambda m: {"tab": m["tab"]} if m and m.get("tab") else {}  # why it refuses to be framed, where it does
        pages = []
        for value, page in self.pages.session_links(session_page):
            if page.kind == "board":  # the rail's, never a unit's
                continue
            m = by_url.get(page.url)
            pages.append({"url": page.url, "id": member_id(page.url), "artefact": value, "linked": True,
                          "title": m["title"] if m else title_of(page), "kind": page.kind,
                          "lane": m["lane"] if m else self.pages.lane_of(page), "ticket": m["ticket"] if m else None,
                          **tab(m)})
        linked = {p["url"] for p in pages}
        pages += [{"url": m["url"], "id": m["id"], "artefact": m.get("path") or m["url"], "linked": False, "title": m["title"],
                   "kind": m["kind"], "lane": m["lane"], "ticket": m["ticket"], **tab(m)}
                  for m in sorted(members, key=lambda m: m["first"]) if m["url"] not in linked and m["kind"] != "session"]
        return pages

    def stays(self, member: dict) -> bool:
        """A member is one still: its file is there."""
        return not member.get("path") or self.present(Path(member["path"]))

    def present(self, path: Path) -> bool:
        """A member's file is still there, and when it is a watched diffview, so is every repo it watched: a live
        diff belongs in its unit while its worktree exists."""
        return path.exists() and not (self.diffview and may_be_diffview(path) and self.diffview.watched_repo_gone(path))

    def unit_view(self, key: str, live: dict[str, dict], memo: Memo, unkept: dict | None = None) -> dict | None:
        """Everything the hub tab draws of a unit, but what hub_read adds at every read: its number among the others, its
        context use and its handoff. None once the unit is gone: its tree retired, or every page of it deleted. A member
        whose file is gone leaves it here. `unkept` is a unit's state kept nowhere (found_view's), which nothing retires."""
        data = unkept or self.kept.load(key)
        if data is None:
            return None
        session = data.get("session")
        killed = self.sources.death(session, memo) if session and session not in live else None
        kept = [m for m in data["members"] if self.stays(m)]
        tracker, gone = self.unit_tracker(kept, session, memo)
        committed = [s for s in self.sources.session_tickets(tracker.agent, session, memo) if s in tracker.tickets] if tracker and session else []
        # a session with no commits there works on the tree of the ticket whose page changed last
        ticketed = [m["ticket"] for m in sorted(kept, key=lambda m: (-modified(m), m["url"]))
                    if tracker and m.get("tracker") == str(tracker.root) and m["ticket"] in tracker.tickets]
        tree = tracker.tree((committed or ticketed)[0]) if committed or ticketed else None
        if not unkept:  # what keeps a unit, and what retires it
            with self.kept.lock:
                data = self.kept.load(key)
                if data is None:
                    return None
                kept = [m for m in data["members"] if self.stays(m)]
                roots = data.setdefault("roots", {})
                # a tree once known and no longer in its tracker is retired; a tracker that refuses to read retires nothing.
                # The loose pages belong to no session's tree, and go only once every one of them is deleted. A running
                # session that has opened no page has its stand-in alone until it renders its page, and stays while it runs,
                # and once killed for as long as it is listed so.
                known = roots.get(str(tracker.root)) if tracker else None
                retired = session and (gone or (tracker and known and not tree and known not in tracker.tickets))
                if retired or not (session in live or killed or [m for m in kept if not stand_in(m)]):
                    self.kept.state_file(key).unlink(missing_ok=True)
                    self.kept.under_way_file("draft", key).unlink(missing_ok=True)
                    return None
                if "started" not in data:  # kept from before the hub noted when it first saw a unit: its first page's
                    data["started"] = min((m["first"] for m in data["members"]), default=self.clock.time())
                    self.kept.save(data)
                if len(kept) != len(data["members"]) or (tree and tree != known):
                    data["members"] = kept
                    if tree:
                        roots[str(tracker.root)] = tree
                    self.kept.save(data)
        home = str(tracker.root) if tracker else None
        slugs = list(dict.fromkeys([*committed, *(m["ticket"] for m in kept if m["ticket"] and m.get("tracker") == home)]))
        entry = live.get(session) if session else None
        kept_at = self.sources.transcript(session, memo) if session and not entry else None
        account = entry["account"] if entry else account_of(self.front_end.of(kept_at).home_of(kept_at)) if kept_at else None
        records = self.pages.session_dir(session, tracker, account)
        session_page = records / "index.html" if records else None
        contexts = [session, *reversed(self.sources.contexts_before(session))] if session else []
        if session and not (session_page and session_page.is_file()):
            # opened from a repo whose tracker is not the unit's, or of the context before, until the one it runs in has its own
            of = {page_context(m): Path(m["path"]) for m in reversed(kept) if page_context(m)}
            there = (of.get(c) or next((d / "index.html" for d in self.pages.page_dirs(c)), None) for c in contexts)
            session_page = next((p for p in there if p and p.is_file()), session_page)
        stands_for = lambda m: stand_in(m) or m["url"] != real.url and page_context(m) in contexts[1:]
        if session_page and session_page.is_file() and not unkept and (real := self.pages.page_of_path(session_page)) and any(map(stands_for, kept)):
            # what stood for the session page goes once that is there, which takes its place as it stood, open or minimized
            with self.kept.lock:
                if held := self.kept.load(key):
                    was = next((m for m in held["members"] if stands_for(m)), None)
                    held["members"] = [m for m in held["members"] if not stands_for(m)]
                    if was and all(m["url"] != real.url for m in held["members"]):
                        held["members"].append({**was, "id": member_id(real.url), "url": real.url, "path": str(real.path),
                                                "title": title_of(real), "tracker": str(tracker.root) if tracker else was.get("tracker")})
                    self.kept.save(held)
                    kept = [m for m in held["members"] if self.stays(m)]
        members = [{**m, "lane": self.pages.member_lane(m)} for m in kept]
        pages = self.unit_pages(session_page, members)
        tickets = [{"slug": s, **({k: tracker.tickets[s][k] for k in ("status", "title", "diff")} if tracker and s in tracker.tickets
                                   else {"status": "gone", "title": s, "diff": []})} for s in slugs]
        state = None if not session else self.sources.shown_state(entry, memo) if entry else "ended"
        last = self.last_turn(session_page, entry, memo)
        said = self.page_says(session_page.parent if session_page and session_page.is_file() else None, memo, with_asks=state in LIVE_STATES)
        title = ((records and session_title(records)) or (session_page and session_title(session_page.parent)) or (session and self.sources.transcript_read(session, memo).title) or (entry or {}).get("name")
                 or (f"session {session[:8]}" if session else "loose pages"))
        board = tracker.agent / "board.html" if tracker else None
        prompted = self.sources.transcript_read(session, memo).prompted if session else None
        dismissed = bool(data.get("dismissed")) and data["dismissed"] >= (prompted or 0)
        return {"unit": key, "session": session, "account": account, "title": title,
                "tree": tree, "repo": tracker.repo if tracker else "",
                "state": state, "killed": killed, **self.in_registry(session, entry, tracker.repo if tracker else ""),
                "last": last, "number": None,
                "dismissed": dismissed, "unlisted": dismissed and bool(data.get("unlisted")),
                "pinned": data.get("pinned"), "started": data.get("started") or 0, "prompted": prompted,
                "first": min((m["first"] for m in kept), default=0), "visited": data.get("visited") or 0,
                "status_line": said["status_line"], "needs_you": needs_you(state, said, data.get("visited") or 0),
                "asks": said["asks"] if state in LIVE_STATES else [],
                "refused": list(self.sources.transcript_read(session, memo).refused) if session else [],
                "runs": self.panes.still_runs(entry, memo) if entry else [],
                "resume": self.front_end.resume_line(session, self.sources.transcripts_of(session, memo)) if session else "", "tickets": tickets, "pages": pages, "members": members,
                "board": self.pages.page_of_path(board).url if board and board.is_file() else None,
                "worked_on": [s for s in committed if tracker.tickets[s]["status"] != "done"],  # what is done is worked on no more
                "session_page": self.pages.session_entry(session_page) or {"url": stand_in_url(key), "id": member_id(stand_in_url(key))}}

    def in_registry(self, session: str | None, entry: dict | None, repo: str) -> dict:
        """What a unit shows of its session's registry entry as it stands, None where no process of the session runs; its
        project is its tracker's repo, where it has one."""
        cwd = (entry or {}).get("cwd")
        return {"short": (entry or {}).get("name") or (session or "")[:8],
                "waiting_for": (entry or {}).get("waiting_for"), "pane": (entry or {}).get("tmux") or None,
                "untyped": self.panes.untyped(entry) if entry else None,
                "panes": list({p["pane"]: p["tmux"] for p in in_panes(entry)}.values()) if entry else [],
                "cwd": cwd or "", "project": repo or (Path(cwd).name.lstrip(".") if cwd else "")}

    def found_view(self, session: str, live: dict[str, dict], memo: Memo) -> dict | None:
        """The unit a session of this host's would be where it has none: one the search found, ended, whose unit went or
        never was. Its state is kept nowhere, so the rail stays as it was; a page opened in it, or its resume, makes it a
        unit. None for what the session index leaves out (every_session), and for a running session, which has a unit
        unless it is a worker's."""
        path = self.sources.transcript(session, memo) if session != LOOSE else None
        if not path or session in live or session in self.owner.fork_sources() or self.owner.release_beside(path):
            return None
        cwd, person = self.front_end.of(path).started_in(path)
        if not cwd or not person:
            return None
        agent, _ = agent_of(Path(cwd))
        records = page_records(session, self.sources.accounts(), cwd, {})
        page = records / "index.html" if records and (records / "index.html").is_file() else None
        member = session_member(self.pages.page_of_path(page) if page else Page(url=stand_in_url(session), kind="session", session=session),
                                str(agent / "tickets") if agent else None, path.stat().st_mtime)
        return self.unit_view(session, live, memo, {"session": session, "members": [member]})

    def unit_tracker(self, kept: list[dict], session: str | None, memo: Memo) -> tuple[Tracker | None, bool]:
        """The tracker a unit's tree is read from, and whether every tracker its pages sat in is gone. Of the trackers
        its pages sit in, the first in which its session committed, else the one holding the page that changed last,
        so that the same pages on the same disk give the same tracker whatever order they were opened in."""
        roots = sorted({m.get("tracker") for m in kept} - {None})
        there = [r for r in roots if Path(r).is_dir()]
        trackers = [t for r in there if (t := self.sources.tracker_of(Path(r).parent, memo))]
        if not trackers:
            return None, bool(roots) and not there
        committed = lambda t: bool(session) and any(s in t.tickets for s in self.sources.session_tickets(t.agent, session, memo))
        newest = lambda t: max((modified(m) for m in kept if m.get("tracker") == str(t.root)), default=0)
        return min(trackers, key=lambda t: (not committed(t), -newest(t), str(t.root))), False

    def last_turn(self, session_page: Path | None, entry: dict | None, memo: Memo) -> float:
        """When a session last finished a turn, 0 when nothing says.
        Its newest record of a turn says it, which is there by the turn's end, or its transcript's last turn end.
        A page is drawn between turns too, so its last render says it only of a session with no record.
        The registry's last change of state says it only where the transcript has no end after its last turn's start (no transcript, or a turn stopped with Esc): a local command such as the reload of its plugins, typed into every session at each mx release, moves it too."""
        times = []
        if session_page and session_page.is_file():
            records = [at[1] / 1e9 for p in (session_page.parent / "turns").glob("*.md") if p.name != self.page_reader.CARRIED and (at := self.disk.stamp(p))]
            times = [max(records)] if records else [session_page.stat().st_mtime]
        if entry and (ended := self.sources.turn_ended(entry, memo)):
            times.append(ended)
        elif entry and self.sources.shown_state(entry, memo) == "idle" and entry["changed"]:
            times.append(entry["changed"])
        return max(times, default=0)

    def resolve_path(self, path: Path, memo: Memo) -> Path:
        return memo.for_read(("resolve", path), path.resolve)

    def place_following(self, resolved: Path, memo: Memo) -> tuple[dict[str, str], dict[str, tuple[str, ...]]]:
        """Who follows whom directly under `resolved`, read in one pass and kept until a session directory or a `previous` file there changes."""
        def read() -> tuple[dict[str, str], dict[str, tuple[str, ...]]]:
            self.disk.looked(resolved, "*")
            return self.page_reader.following_in(resolved, self.disk.looked)

        return memo.once(("following", resolved), read)

    def following_index(self, memo: Memo):
        """Per-place `Following` lookups backed by `place_following`, shared profile homes, and per-read path resolution."""
        return self.page_reader.Following(
            before=lambda place, sid: self.place_following(self.resolve_path(place, memo), memo)[0].get(sid, ""),
            after=lambda place, sid: self.place_following(self.resolve_path(place, memo), memo)[1].get(sid, ()),
            homes=lambda: memo.once("page_homes", lambda: tuple(self.front_end.base_harness.homes())),
            resolve=lambda path: self.resolve_path(path, memo),
        )

    def session_following(self, directory: Path, memo: Memo) -> tuple:
        """Who goes on from `directory`'s session and the stamp of each successor's `turns/00.md` (`CARRIED`).
        A shared reader of its own per session directory, so a successor coming or going reads only the session it followed again, and warm reads pay one dict lookup."""
        def read() -> tuple:
            self.disk.looked(directory / self.page_reader.AGENT_REPO)
            token = self.page_reader.FOLLOWING.set(self.following_index(memo))
            try:
                after = self.page_reader.goes_on_in(directory)
            finally:
                self.page_reader.FOLLOWING.reset(token)
            return tuple((name, str(there), self.disk.stamp(there / "turns" / self.page_reader.CARRIED)) for name, there in sorted(after.items()))

        return memo.once(("following-of", directory), read)

    def page_says(self, directory: Path | None, memo: Memo, *, with_asks: bool = True) -> dict:
        """What a session's page directory says it needs: how many questions and to-dos are open, by the reader's own rule, when
        the newest turn record was written, and the status line, the newest turn's headline: a turn record's H1, or
        the first line of a chat turn's reply. A record's time is its file's, which the transcript would only confirm
        at the cost of reading all of it. Read again only once a record, or the session.md the reader also reads and may
        refuse, or the page or its successors have changed; without `with_asks`, open cards are rendered only once the
        session can take an answer."""
        if not directory:
            return NOTHING_SAID
        try:
            records = {p: p.stat() for p in sorted((directory / "turns").glob("*.md"))}
        except OSError:  # one gone between the glob and the stat: read at the next look
            return self.page_said.get(directory, ((), True, NOTHING_SAID))[2]
        following = self.session_following(directory, memo)
        signature = (self.disk.stamp(directory / "session.md"), self.disk.stamp(directory / "index.html"),
                     *((p.name, st.st_mtime_ns, st.st_size) for p, st in records.items()), following)
        if (hit := self.page_said.get(directory)) and hit[0] == signature and (not with_asks or hit[1]):
            return hit[2]
        written = lambda t: datetime.fromtimestamp(records[t.path].st_mtime, UTC) if t.path in records else None
        resolve_tickets = lambda tickets: memo.for_read(("resolver", self.resolve_path(tickets, memo)), lambda: self.page_reader.qualified.resolver(tickets))
        token = self.page_reader.FOLLOWING.set(self.following_index(memo))
        try:
            session = self.page_reader.read_session(directory, Path(os.devnull), registered={}, resolve_tickets=resolve_tickets)
            session = replace(session, turns=tuple(replace(t, written=written(t)) for t in session.turns))
            turns = list(session.turns)
            newest = self.page_reader.in_order(turns, list(session.chats))[-1:]
        except (self.page_reader.RecordError, OSError, ValueError) as e:  # a record the reader refuses, which the session's own hooks send back, or no UTF-8
            print(f"reading {directory}: {e}", file=sys.stderr, flush=True)
            said = NOTHING_SAID
        else:
            questions = self.page_reader.open_questions(session)
            todos = self.page_reader.open_todos(session)
            said = {"questions": len(questions), "todos": len(todos),
                    "asks": self.asks(session, questions, todos, memo) if with_asks else [],
                    "recorded": max((t.written.timestamp() for t in turns if t.written), default=0),
                    "status_line": "" if not newest else self.plain(first_line(newest[0].reply) if isinstance(newest[0], self.page_reader.Chat)
                                                               else newest[0].headline)}
        finally:
            self.page_reader.FOLLOWING.reset(token)
        self.page_said[directory] = signature, with_asks, said
        return said

    def asks(self, session, questions: list, todos: list, memo: Memo) -> list[dict]:
        """The open questions and to-dos as the session page's cards hold them, rendered by its own reader as it renders the
        page, so that a link resolves from the session's repo root: each one's handle, its kind, its headline, detail,
        recap and what an answer unblocks as HTML, a question's options and what the session would take, and the artefacts it leans on as the page links
        them. When the record asking it was written, by its file's time, is when it last changed, in whichever of the session's
        contexts that was. One of a
        kind without a field has it empty."""
        if not questions and not todos:
            return []
        agent = self.resolve_path(session.root / self.page_reader.AGENT, memo)
        cites = memo.for_read(("cites", agent), lambda: self.page_reader.qualified.cites(agent))
        def one(turn, item, kind: str) -> dict:
            links = [{"text": self.page_reader.strip_tags(self.page_reader.inline(link.text, paths=False)).strip() or link.path,
                      "href": self.page_reader.href(link.path, session.root, session.directory)} for link in getattr(item, "links", ())]
            if ticket := getattr(item, "ticket", ""):  # one put to the user for a ticket links the ticket, as its card does
                links.append({"text": f"{ticket.split()[0]}, its ticket",
                              "href": self.page_reader.href(self.page_reader.ticket_path(ticket.split()[0]), session.root, session.directory)})
            named = getattr(item, "named", None)
            detail = getattr(item, "detail", "") or (named.detail if named and not hasattr(item, "detail") else "")
            since, headline = turn.since.get(item.handle, turn.written), self.page_reader.inline(item.headline)
            written = since.timestamp() if since else 0
            return {"handle": item.handle, "kind": kind, "written": written, "headline": headline,
                    "sig": signed(headline, [o.letter for o in getattr(item, "options", ())], written), "detail": self.page_reader.inline(detail),
                    "recap": self.page_reader.block(item.recap) if getattr(item, "recap", "") else "",
                    "unblocks": self.page_reader.inline(getattr(item, "unblocks", "")),
                    "options": [{"letter": o.letter, "text": self.page_reader.inline(o.text), "pick": o.pick} for o in getattr(item, "options", ())],
                    "pick": self.page_reader.pick_line(item) if getattr(item, "options", ()) else "",
                    "links": links}

        def rendered() -> list[dict]:
            self.page_reader.ROOT.set(session.root)
            self.page_reader.DIRECTORY.set(session.directory)
            self.page_reader.NAMES.set(cites)
            return [one(t, q, "question") for t, q in questions] + [one(t, d, "todo") for t, d in todos]

        return contextvars.copy_context().run(rendered)

    def plain(self, markdown: str) -> str:
        """One line of markdown as text, rendered as the session page renders a headline, then stripped of its tags."""
        return self.page_reader.strip_tags(self.page_reader.inline(markdown, paths=False)).strip()

    def hub_view(self) -> dict:
        """Every unit that is still there, in the rail's order, as `container-hub --help` gives it."""
        return self.hub_read()[0]

    def hub_read(self) -> tuple[dict, dict[str, str]]:
        """hub_view, and the digest of each unit's details (DETAIL) as kept with its view: at once, as the last read had
        them, while units are left to read anew (stale), once any unit let go of at start has been read."""
        if self.stale and self.last:
            return self.last
        with self.disk.reading:
            return self.read_hub()

    def last_read(self) -> dict:
        at, live = self.last_from  # before last: a read that ends in between is no older than they are
        return {"at": at, "live": live, "read": self.last, "life": self.queue.life, "stood": self.queue.stood,
                "roots": {str(agent): str(root) for agent, root in list(self.sources.roots.items())}}

    def read_ahead(self, key: str) -> None:
        """A unit whose state the hub wrote is read before the others in stale."""
        if key in self.stale:
            self.stale[key] = AHEAD

    def publish(self, view: dict, details: dict[str, str], read_at: float) -> None:
        """Install a newly read snapshot for lock-free HTTP reads."""
        index = rail_index(view)
        rows = {u["unit"]: u for u in view["units"]}
        digest = self.view_digest_of(view, details)
        with self.snapshot_lock:
            self.last = view, details
            self.last_at = read_at
            self.last_index = index
            self.rows_snap = rows
            self.last_digest = digest

    def mark_stale_served(self) -> None:
        with self.kept.lock:
            qs = list(self.kept.listeners)
        if qs:
            with self.snapshot_lock:
                self.stale_listeners.update(qs)

    def serve_hub(self) -> tuple[dict, dict, float, bool]:
        """The last view, the rail's index for GET /api/hub, when its read began, and whether a newer one is due:
        never waits on Disk.reading once any read exists."""
        with self.snapshot_lock:
            view, index, read_at = self.last and self.last[0], self.last_index, self.last_at
        if index is None:
            self.hub_read()
            with self.snapshot_lock:
                return self.last[0], self.last_index, self.last_at, bool(self.stale)
        behind = bool(self.stale) or self.reading_now or self.disk.watch.has_pending()
        if behind:
            self.mark_stale_served()
            self.disk.watch.ask()
        return view, index, read_at, behind

    def serve_unit(self, key: str):
        """One unit for GET /api/u/<key> or /stand-in/<key>: from the snapshot without waiting on Disk.reading when held,
        or READING where the unit is not held and a read is under way."""
        with self.snapshot_lock:
            has_last, row, read_at = self.last is not None, self.rows_snap.get(key), self.last_at
        if has_last and row is not None:
            behind = (key in self.stale) or self.reading_now or self.disk.watch.is_due(key) or self.disk.watch.has_pending()
            if behind:
                self.disk.watch.ask()
                self.mark_stale_served()
                return {**row, "stale": {"at": read_at}}
            return row
        if self.disk.reading.acquire(blocking=False):
            try:
                return self.unit_read(key, sync=not has_last)
            finally:
                self.disk.reading.release()
        self.mark_stale_served()
        self.disk.watch.ask()
        return READING

    def take_stale_listeners(self) -> set:
        """Return and clear listeners that were connected when a stale HTTP answer went out, once the snapshot is fresh."""
        if self.stale or self.disk.watch.has_pending():
            return set()
        with self.snapshot_lock:
            if not self.stale_listeners:
                return set()
            taken, self.stale_listeners = self.stale_listeners, set()
            return taken

    def hand_on(self) -> int:
        """A descriptor to read the last read from, for take_up in the hub this one runs again as."""
        fd = os.memfd_create("container-hub-last")
        with os.fdopen(fd, "w", closefd=False) as f:
            json.dump(self.last_read(), f)
        os.lseek(fd, 0, os.SEEK_SET)
        return fd

    def kept_read_file(self) -> Path:
        return self.kept.state / "last-read.json.gz"

    def keep_reads(self) -> None:
        """Keep the last read in --state as it changes, for a hub started after this one is gone, however it went."""
        kept = None
        while True:
            self.news.wait()
            self.news.clear()
            try:
                if (now := self.keep_read(kept)) is kept:
                    continue
                kept = now
            except OSError as e:
                print(f"keeping what the hub last read: {e}", file=sys.stderr, flush=True)
                self.news.set()  # tried again, whether or not anything changes
            time.sleep(KEEP_EVERY)  # what changes meanwhile goes in one write

    def keep_read(self, kept: tuple | None) -> tuple | None:
        """Write the last read where it differs from the one `kept`, and return the one kept now. None is written while part
        of it is itself what was kept (stale)."""
        with self.disk.reading:  # a read under way takes its last unit from stale before last is its own
            said, now = self.last_read(), (self.last, dict(self.queue.life))
            if self.stale or not self.last or now == kept:
                return kept
        write_whole(self.kept_read_file(), gzip.compress(json.dumps({"version": READ_VERSION, **said}).encode(), 6, mtime=0))
        return now

    def last_kept(self) -> dict | None:
        """What keep_reads kept, None where nothing is."""
        try:
            return json.loads(gzip.decompress(self.kept_read_file().read_bytes()))
        except FileNotFoundError:
            return None

    def take_up(self, fd: int | None = None) -> None:
        """Start from what a hub before this one last read, handed on in `fd` (hand_on) or else kept, each session's unit as
        the registry has it now.
        A unit that cannot be taken up, and one begun or written to since, is read before the first answer while the rest is served as kept; a whole read that cannot be made into a rail, a torn file or other code's, is let go and everything read before the first answer."""
        try:
            if fd is None:
                last = self.last_kept()
            else:
                with os.fdopen(fd) as f:
                    last = json.load(f)
            if last is None:
                return
            life = last.get("life", {})  # whatever becomes of the units: without them, a source that fails now has none to keep
            self.queue.life.update({k: life[k] for k in self.queue.life if k in life})
            at = last.get("at", self.clock.time())  # a hub from before these hands on what it just read
            if last.get("read"):
                self.queue.take_up(last["read"][0].get("tracked"), last.get("stood"), at)
                self.sources.roots.update({Path(agent): Path(root) for agent, root in last.get("roots", {}).items()})
            if fd is None and last["version"] != READ_VERSION:
                raise ValueError(f"version {last['version']}")
            view, details = last["read"]
            live, rows, moved, marked = self.sources.registry(), {}, set(), set()
            before = last.get("live", live)
            if not (isinstance(view, dict) and isinstance(details, dict) and isinstance(view["units"], list)
                    and isinstance(before, dict) and isinstance(at, (int, float)) and not isinstance(at, bool)):
                raise TypeError("malformed kept read")
            row_digests, dropped = {}, False
            for i, unit in enumerate(view["units"]):
                try:
                    taken = self.take_up_unit(unit, details, live, before, at)
                except Exception as e:
                    name = unit["unit"] if isinstance(unit, dict) and isinstance(unit.get("unit"), str) and unit["unit"] else f"#{i}"
                    print(f"letting go of kept unit {name}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
                    dropped = True
                    continue
                if taken is None:
                    continue
                key, row, digest, row_digest, is_marked, is_moved = taken
                if is_marked:
                    marked.add(key)
                if is_moved:
                    moved.add(key)
                rows[key], row_digests[key] = (row, digest), row_digest
            since = lambda key: (state := self.disk.stamp(self.kept.state_file(key))) is not None and state[1] > at * 1e9
            names = (urllib.parse.unquote(name.removesuffix(".json")) for name in self.kept.unit_names())
            lacking = self.adopt_running({s: live[s] for s in live.keys() - before.keys()}) or dropped or bool(marked) or any(since(key) for key in names if key not in rows)
            # one kept by a hub from before set-aside work was read has none
            view = {**view, "set_aside": view.get("set_aside", ([], [])), "units": rail_order([dict(row) for row, _ in rows.values()])}
            details = {key: details[key] for key in rows}
            self.row_digests = row_digests
            digest = self.view_digest_of(view, details)
        except Exception as e:  # any shape another version's code may give it
            self.row_digests.clear()
            return print(f"starting from nothing: what the hub last read is not to be read ({type(e).__name__}: {e})", file=sys.stderr, flush=True)
        with self.snapshot_lock:
            self.last, self.last_from = None if lacking else (view, details), (at, live)
            if not lacking:
                self.last_at = at
                self.last_index = rail_index(view)
                self.rows_snap = {u["unit"]: u for u in view["units"]}
                self.last_digest = digest
        self.common["live"] = live
        self.rows.update(rows)
        running = {key for key, (row, _) in rows.items() if row["session"] in live}
        for key in (*moved, *running, *rows):  # the order they are read anew in
            self.stale.setdefault(key, AHEAD if key in marked else UNHEARD)

    def take_up_unit(self, unit: object, details: dict, live: dict, before: dict, at: float) -> tuple[str, dict, str, tuple, bool, bool] | None:
        """One kept unit, as the registry has it now and checked for the rail; None where its state file is gone."""
        if not isinstance(unit, dict):
            raise TypeError(f"unit: {type(unit).__name__}")
        key = unit["unit"]
        if not isinstance(key, str) or not key:
            raise TypeError(f"unit: {key!r}")
        if (state := self.disk.stamp(self.kept.state_file(key))) is None:  # gone since
            return None
        for field, types in KEPT_UNIT.items():
            value = unit[field]
            if not isinstance(value, types) or (isinstance(value, bool) and bool not in types):
                raise TypeError(f"{field}: {type(value).__name__}")
        if (pinned := unit["pinned"]) is not None and not (
            isinstance(pinned["place"], int) and not isinstance(pinned["place"], bool)
            and isinstance(pinned["at"], (int, float)) and not isinstance(pinned["at"], bool)
        ):
            raise TypeError("pinned")
        digest = details[key]
        if not isinstance(digest, str):
            raise TypeError(f"digest: {type(digest).__name__}")
        is_marked, session = state[1] > at * 1e9, unit["session"]
        is_moved = live.get(session) != before.get(session)
        if is_moved:
            unit = self.as_registered(unit, live.get(session))
        row = {**unit, "number": None}
        return key, row, digest, self.row_digest(row), is_marked, is_moved

    def as_registered(self, row: dict, entry: dict | None) -> dict:
        """A unit's row with what its session's registry entry says since the row was read. Whether a `busy` session's turn is
        over only its transcript says, which its read anew reads."""
        status = entry["status"] if entry else "ended"
        state = "idle" if status in ("background", "starting") else status
        same, quiet = state == row["state"], status not in RUNNING  # quiet: no run of its own is left, which no transcript need say
        return {**row, **self.in_registry(row["session"], entry, row["repo"]), "state": state, "killed": None if entry else row.get("killed"),
                "account": entry["account"] if entry else row["account"],
                "needs_you": row["needs_you"] if same else None, "handoff": row["handoff"] if entry else None,
                "asks": row["asks"] if entry else [], "context": row["context"] if entry else None, "tty_job": row["tty_job"] if entry else None,
                "background": [] if quiet else row["background"],
                "runs": [] if not entry else self.panes.still_runs(entry, Memo()) if quiet else row["runs"]}

    def units_as(self, anew: bool) -> list[dict]:
        """Every unit, `anew` as its own state is now, never as a hub before this one read it."""
        if anew:
            self.read_anew()
        return self.hub_view()["units"]

    def read_anew(self) -> None:
        """Read each unit in stale anew, one at a time, so that whoever waits on `reading` waits on one."""
        waiting = 0  # units in a row that went without a child process's answer
        while self.stale:
            left = len(self.stale)
            try:
                with self.disk.reading:
                    self.read_hub()
            except Exception as e:  # as without a hub before this one: the next read reads everything
                print(f"reading the units anew: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
                return self.stale.clear()
            waiting = waiting + 1 if len(self.stale) >= left else 0
            if waiting >= left:
                self.disk.behind.settled(self.disk.PACE)
                waiting = 0
            time.sleep(0.01)  # before Python 3.14, an RLock let go and taken again at once goes to none of those who wait
        if self.stale_listeners:
            self.disk.watch.ask()

    def read_hub(self, unless_quiet: bool = False) -> tuple[dict, dict[str, str]]:
        """What a read of the hub gives (last), rows brought up to what the disk watch heard since the last one;
        `unless_quiet`, the last read's where it heard nothing."""
        self.reading_now = True
        try:
            began = self.clock.time()
            heard = self.disk.watch.heard()
            if unless_quiet and heard == set():
                return self.last
            view, details = self.read_changed(heard)
            if not self.stale:
                self.last_from = began, self.common["live"]
            self.publish(view, details, self.last_from[0] if self.stale else began)
            if heard != set():
                for q in list(self.kept.listeners):  # a request may show it to that tab, and the next round find it undone
                    self.kept.seen_by.setdefault(q, []).append(self.last_digest)
            self.news.set()
            return self.last
        except BaseException:  # what it took is read again, with everything else
            self.disk.watch.whole = True
            raise
        finally:
            self.reading_now = False

    def read_changed(self, heard: set | None) -> tuple[dict, dict[str, str]]:
        """Every unit, read again where `heard` is None, else where it names the unit, what the units share that the unit
        reads changed, or the unit is new; the others as rows has them. Of the units in stale, one."""
        self.disk.shared.begin(anew=heard is None)
        memo, again, moved = self.disk.shared, set(), set()
        if heard is None or REGISTRY in heard or UNITS in heard or "live" not in self.common:
            self.disk.looking.memo = memo
            try:
                live, before = self.disk.watch.read(REGISTRY, self.sources.registry), self.common.get("live", {})
            finally:
                del self.disk.looking.memo
            self.disk.watch.processes(REGISTRY, {int(p["pid"]) for e in live.values() for p in e["processes"]})
            moved = {s for s in live.keys() | before.keys() if live.get(s) != before.get(s)}
            again |= moved
            self.common["live"] = live
            # a unit it makes is one of this read's, though the watch hears of its state file only by the next read
            if self.adopt_running(live if heard is None or UNITS in heard else {s: live[s] for s in moved if s in live}):
                self.common.pop("names", None)
        live = self.common["live"]
        if gone_on := self.go_on(live if heard is None else {s: live[s] for s in (moved | heard) & live.keys()}, live):
            self.common.pop("names", None)
            again |= gone_on
            for key in gone_on:  # its state file is another, which the watch hears of only by the next read
                memo.drop((key, "trackers"))
        if heard is None or KILLED in heard:
            killed = self.disk.watch.read(KILLED, lambda: self.sources.killed_sessions(memo))
            if self.adopt({session: record["cwd"] for session, record in killed.items() if not self.kept.state_file(session).exists()}):
                self.common.pop("names", None)
        if heard is None or RECORDER in heard or "recorder" not in self.common:
            self.common["recorder"] = recorder = self.disk.watch.read(RECORDER, self.sources.recorder)
            self.disk.watch.processes(RECORDER, {recorder["pid"]} - {None})
        if heard is None or STATUSLINES in heard or "inputs" not in self.common:
            inputs = self.disk.watch.read(STATUSLINES, lambda: self.sources.statusline_inputs(memo))
            contexts, before = context_use(inputs), self.common.get("contexts", {})
            again |= {s for s in contexts.keys() | before.keys() if contexts.get(s) != before.get(s)}
            self.common.update(inputs=inputs, contexts=contexts)
        contexts = self.common["contexts"]
        if heard is None or PLANS in heard or "plans" not in self.common:
            self.common["plans"] = self.disk.watch.read(PLANS, self.sources.declared_plans)
        if heard is None or HOURS in heard or "agent_hours" not in self.common:
            self.common["agent_hours"] = self.disk.watch.read(HOURS, lambda: self.sources.agent_hours(self.last and self.last[0].get("agent_hours")))
        if heard is None or JUDGED in heard or "judged" not in self.common:
            self.common["judged"] = self.disk.watch.read(JUDGED, self.queue.judgments)
        if heard is None or SET_ASIDE in heard or "set_aside" not in self.common:
            self.common["set_aside"] = self.disk.watch.read(SET_ASIDE, self.queue.set_aside)
        if heard is None or RANKING in heard or "ranking" not in self.common:
            self.common["ranking"] = ranking = self.disk.watch.read(RANKING, self.queue.ranking)
            self.disk.watch.processes(RANKING, {ranking["pid"]} if ranking and ranking["on"] else set())
        if heard is None or PURPOSES in heard or "purposes" not in self.common:
            self.common["purposes"] = purposes = self.disk.watch.read(PURPOSES, self.sources.purposes_state)
            self.disk.watch.processes(PURPOSES, {purposes["running"]["pid"]} if purposes and purposes["running"] else set())
        if heard is None or JOBS in heard or "running" not in self.common:
            # A hub that runs again waits for them at its first read: it would else show each unit it reads anew without its jobs.
            first = "running" not in self.common and bool(self.stale)
            self.common["running"] = self.disk.watch.read(JOBS, lambda: self.sources.running_jobs(wait=first))
            self.disk.watch.processes(JOBS, {j["pid"] for j in self.common["running"]})
            unread, before = self.sources.jobs_unread(), self.common.get("unread")
            again |= live.keys() if unread != before else set()
            self.common["unread"] = unread
        jobs, before = self.sources.session_jobs(self.common["running"], live), self.common.get("jobs", {})
        again |= {s for s in jobs.keys() | before.keys() if jobs.get(s) != before.get(s)}
        self.common["jobs"] = jobs
        if heard is None or UNITS in heard or "names" not in self.common:
            self.common["names"] = self.disk.watch.read(UNITS, self.kept.unit_names)
        keys = [urllib.parse.unquote(n.removesuffix(".json")) for n in self.common["names"]]
        rows, self.disk.watch.checking = (dict(self.rows) if heard is None and self.disk.watch.checking else None), False
        if rows is not None:
            self.disk.watch.checked = time.monotonic()
        again = set(keys) if heard is None else (again | heard | (set(keys) - self.rows.keys())) & set(keys)
        for key in self.stale.keys() - set(keys):
            self.stale.pop(key)
        if part := bool(self.stale):
            self.stale.update(dict.fromkeys((moved if heard is None else again) & self.stale.keys(), AHEAD))
            if self.last is None:
                again = again - {key for key, how in self.stale.items() if how != AHEAD}
            else:
                anew = next((k for k, how in list(self.stale.items()) if how == AHEAD), next(iter(self.stale)))
                if self.stale[anew] == AHEAD:
                    self.stale[anew] = ASKED
                again = again - self.stale.keys() | {anew}
            self.disk.watch.reads += 1
        self.disk.looking.unanswered = False
        units, details = [], {}
        for key in keys:
            if key in again:
                try:
                    read = self.disk.watch.read(key, lambda key=key: self.unit_row(key, live, contexts, jobs, memo))
                    if key in self.stale and self.disk.looking.unanswered:
                        self.stale[key] = self.stale.pop(key)  # the last in line: what it had stands until the answer comes
                    else:
                        self.rows[key] = read
                        self.stale.pop(key, None)
                except Exception as e:  # whatever this one unit is read from, the others stay on the rail
                    if self.unlisted.get(key) != (why := f"{type(e).__name__}: {e}"):  # it is read again at every round until it reads
                        self.unlisted[key] = why
                        print(f"listing {self.kept.state_file(key)}: {why}", file=sys.stderr, flush=True)
                    self.stale.pop(key, None)
                    self.rows.pop(key, None)
                    self.disk.watch.dirty.add(key)
                    continue
                self.unlisted.pop(key, None)
            row, digest = self.rows[key]
            if rows is not None and key in rows and rows[key] != self.rows[key]:
                print(f"the disk watch heard nothing of a change to unit {key}: a look it does not listen for", file=sys.stderr, flush=True)
            if row:
                units.append(dict(row))
                details[key] = digest
        shown = {Path(urllib.parse.unquote(u["board"].removeprefix("/f"))).parent for u in units if u["board"]}
        named = {agent for key in keys if (plan := self.states.get(key, (None,))[-1]) for _, agent, _ in plan[1]}
        agents = shown, named - shown, "\n".join(self.unlisted[key] for key in keys if key in self.unlisted)
        if heard is None or TRACKED in heard or agents != self.common.get("agents"):
            self.common.update(agents=agents, tracked=self.disk.watch.read(TRACKED, lambda: self.tracked(*agents, memo)))
        gone = (self.views.keys() | self.rows.keys() | self.unlisted.keys()) - set(keys)
        if heard is None and not part:  # and what units shared that none reads any more, and the answers none asked for
            gone |= memo.unused()
            self.handoff.forget(self.disk.behind.prune())  # each shared value was asked for anew
        for key in gone:
            self.views.pop(key, None)
            self.states.pop(key, None)
            self.rows.pop(key, None)
            self.unlisted.pop(key, None)
            self.disk.watch.drop(key)
            self.disk.watch.drop(("shared", (key, "trackers")))
        if gone:
            for reader in [r for r, users in self.disk.watch.users.items()
                           if not users and type(r) is tuple and r[0] == "shared"
                           and type(r[1]) is tuple and r[1][0] == "following-of"]:
                self.disk.watch.drop(reader)
                self.page_said.pop(reader[1][1], None)
        self.disk.watch.settled()
        limits = [{**row, **self.common["plans"].get(row["account"], {})} for row in usage(self.common["inputs"], self.sources.paying_account)]
        return {"units": rail_order(units), "usage": limits,
                "agent_hours": (hours := self.common["agent_hours"]) and hours | {"purposes": self.common["purposes"]},
                "tracked": self.common["tracked"], "judged": self.common["judged"], "set_aside": self.common["set_aside"], "ranking": self.common["ranking"], "kills_missed": self.common["recorder"]["missed"]}, details

    def tracked(self, shown: set[Path], named: set[Path], unlisted: str, memo: Memo) -> dict | None:
        """What waits in the trackers whose board a unit shows (`shown`). One of the others its pages sit in (`named`) may be another such once
        it is read, so it counts as unread until then."""
        there = lambda agents: [agent for agent in sorted(agents) if self.disk.is_dir(agent / "tickets")]
        # whether it was read, as a value of its own: a ticket changed in a tracker no unit shows then has nothing read
        waits = [agent for agent in there(named) if memo.once((agent, "unread"), lambda agent=agent: self.sources.tracker_of(agent, memo) is None)]
        trackers = {agent: self.sources.tracker_of(agent, memo) for agent in there(shown)} | dict.fromkeys(waits)
        return self.queue.tracked(trackers, {agent: self.sources.repo_of(agent) for agent, tracker in trackers.items() if not tracker}, unlisted)

    def unit_row(self, key: str, live: dict[str, dict], contexts: dict[str, dict], jobs: dict[str, list[dict]], memo: Memo) -> tuple[dict | None, str | None]:
        """A unit as rows holds it."""
        view, digest = self.kept_view(key, live, memo)
        return view and self.with_live(view, live, contexts, jobs, self.common["unread"], memo), digest

    def unit_read(self, key: str, sync: bool = True) -> dict | None:
        """One unit as hub_view has it, but for its number, which only the rail's order gives it. One in stale is given as
        its row has it, unless it was heard to have changed. What rows has no row of, and every unit where the hub cannot
        hear the disk, is read from that unit's inputs alone."""
        if self.stale.get(key) == UNHEARD and (row := self.rows.get(key)):  # which a read under way may just have let go
            return row[0]
        with self.disk.reading:
            if sync and self.disk.watch.on:
                self.read_hub(unless_quiet=True)
                if self.stale.get(key, UNHEARD) == UNHEARD and (row := self.rows.get(key)) and row[0]:
                    return row[0]
            live, memo, self.disk.looking.unanswered = self.sources.registry(), Memo(), False
            self.go_on(live, live)
            self.adopt_running(live)
            view, _ = self.kept_view(key, live, memo)
            if key in self.stale and self.disk.looking.unanswered:  # no digest, so that a tab given this is told again once the answers are in
                self.rows[key] = self.rows[key][0], None
            view = view or self.found_view(key, live, memo)
            return view and self.with_live(view, live, context_use(self.sources.statusline_inputs(memo)), self.sources.session_jobs(self.sources.running_jobs(), live), self.sources.jobs_unread(), memo)

    def with_live(self, view: dict, live: dict[str, dict], contexts: dict[str, dict], jobs: dict[str, list[dict]],
                  unread: str | None, memo: Memo) -> dict:
        """A unit's kept view with what every read adds to it: the handoff its box offers rests on a tmux pane as much as
        on disk, so it is never kept."""
        s = view["session"]
        own = jobs.get(s, []) if s in live else []
        waiting = min((j for j in own if j.get("waits")), key=lambda j: epoch_of(j["waits"]), default=None)
        return {**view, **self.sources.recorded(s), "context": contexts.get(s) if s in live else None,
                "tty_job": waiting and {"job": waiting["job"], "command": said_command(waiting), "at": epoch_of(waiting["waits"])},
                "background": [{"what": j["job"], "command": said_command(j), "at": j["at"],
                                "watcher": j["until_stopped"]} for j in own],
                "jobs_unread": unread if s in live else None,
                "handoff": self.handoff.handoff_offer(live.get(s), memo, own),
                "forked": self.owner.forked_mark(self.sources.host, s, self.sources.transcript(s, memo) if s else None, memo),
                "released": self.owner.released_mark(s, memo), "moves": bool(s and view["account"]) and self.sources.adapter_at(view["account"]).MOVES}

    def kept_view(self, key: str, live: dict[str, dict], memo: Memo) -> tuple[dict | None, str]:
        """A unit's view, built again where its inputs have changed, and the digest of its details. The inputs are read
        before the build, so one that changes while it runs is seen changed by the next read. A running session's unit
        that went (its tree retired) is one anew in the same read, as the next would make it."""
        seen = self.unit_inputs(key, live, memo)
        if (hit := self.views.get(key)) and hit[0] == seen:
            return hit[1:]
        with self.disk.watch.building():
            view = self.unit_view(key, live, memo)
        if view is None and key in live and self.adopt_running({key: live[key]}):
            seen = self.unit_inputs(key, live, memo)
            with self.disk.watch.building():
                view = self.unit_view(key, live, memo)
        digest = view and hashlib.sha1(json.dumps([view[k] for k in DETAIL], sort_keys=True).encode()).hexdigest()
        view = view and {**view, "digest": digest}
        self.views[key] = seen, view, digest
        return view, digest

    def unit_inputs(self, key: str, live: dict[str, dict], memo: Memo) -> tuple:
        """Everything unit_view reads a unit from, as cheaply as a change shows: a stamp for each file, and the value of
        what the units share (the registry, the trackers, the tickets the session committed on). It may hold more than unit_view reads,
        which costs a build too many, but never less, which would keep a view gone stale."""
        at, plan, trackers = memo.once((key, "trackers"), lambda: self.trackers_read(key, memo))
        if plan is None:
            return (at,)
        session, _, files, dirs = plan
        return (at, trackers,
                tuple((self.stamp_once(f, memo), self.watched(record)) for f, record in files),
                tuple(self.page_dir_inputs(*d, memo) for d in dirs),
                live.get(session) if session else None,
                session and self.sources.death(session, memo),
                session and self.transcript_inputs(session, memo))

    def trackers_read(self, key: str, memo: Memo) -> tuple[tuple | None, tuple | None, tuple]:
        """A unit's state file (its stamp, the paths it names), and what the unit's view reads of each tracker its pages sit in: a
        reader of the trackers and the logs of its own, so that a ticket no page or commit of the unit names has the unit read
        again no more than any other file does."""
        at, data, plan = self.unit_plan(key)
        if data is None:
            return at, None, ()
        session, roots, _, _ = plan
        return at, plan, tuple((root, self.disk.is_dir(root), tracker_reads(self.sources.tracker_of(agent, memo), session and self.sources.session_tickets(agent, session, memo), root, data),
                                self.disk.is_file(board)) for root, agent, board in roots)

    def unit_plan(self, key: str) -> tuple:
        """A unit's state file as states holds it: its stamp, what it holds, and the paths it names (`planned`)."""
        at = self.disk.stamp(self.kept.state_file(key))
        if not ((hit := self.states.get(key)) and hit[0] == at):
            data = self.kept.load(key)
            hit = self.states[key] = at, data, data and self.planned(data)
        return hit

    def planned(self, data: dict) -> tuple:
        """The paths unit_inputs stamps, as a unit's state file names them. Its session page may be under its account, under
        any tracker its pages sit in, or be a page of it."""
        session, members = data.get("session"), data["members"]
        roots = sorted({m.get("tracker") for m in members} - {None})
        agents = [Path(r).parent for r in roots]
        before = self.sources.contexts_before(session) if session else []
        dirs = list(dict.fromkeys([*(d for c in (session, *before) for d in self.pages.page_dirs(c)), *(a / "sessions" / session for a in agents),
                                   *(Path(m["path"]).parent for m in members if m["kind"] == "session" and m.get("path"))])) if session else []
        return (session, [(r, a, str(a / "board.html")) for r, a in zip(roots, agents)],
                [(m["path"], self.diffview and may_be_diffview(m["path"]) and str(self.diffview.watch_path(Path(m["path"]))))
                 for m in members if m.get("path")],
                [(str(d), str(d / "index.html"), str(d / "session.md"), str(d / "turns")) for d in dirs])

    def page_dir_inputs(self, directory: str, page: str, md: str, turns: str, memo: Memo) -> tuple | None:
        if not self.disk.is_dir(directory):
            return None
        at = self.disk.stamp(page)
        prev = self.disk.stamp(os.path.join(directory, self.page_reader.PREVIOUS))
        if prev is not None:
            place = ("following", self.resolve_path(Path(directory).parent, memo))
            if (held := memo.held.get(place)) is not None and os.path.basename(directory) not in held[0]:
                self.disk.watch.dirty.add(("shared", place))
        self.disk.looked(turns, "*.md")
        try:
            # in the order the directory lists them, which moves only once an entry is added or removed
            records = tuple((e.name, self.disk.stamp(e.path)) for e in os.scandir(turns) if e.name.endswith(".md"))
        except OSError:
            records = ()
        return at, self.disk.stamp(md), prev, records, self.links_in(page, at, memo), self.session_following(Path(directory), memo) if at is not None else ()

    def links_in(self, page: str, at: tuple | None, memo: Memo) -> tuple:
        """What the pages a session page links add to its unit's view beside their addresses: whether each is a
        diffview, which sets its lane, and another session's title, for a link to that session's page."""
        if at is None:
            return ()
        if not ((hit := self.links.get(page)) and hit[0] == at):
            hit = self.links[page] = at, tuple((p.url, str(p.path) if p.path and may_be_diffview(p.path) else None,
                                           str(p.path.parent / "session.md") if p.path and p.kind == "session" else None)
                                          for _, p in self.pages.session_links(Path(page)))
        return tuple((url, html and self.stamp_once(html, memo), md and self.stamp_once(md, memo)) for url, html, md in hit[1])

    def stamp_once(self, path: str, memo: Memo) -> tuple | None:
        """stamp, once per read of the hub: a session page mostly links its unit's members, and other units' pages."""
        self.disk.looked(path)
        if path not in memo.stamps:
            memo.stamps[path] = self.disk.stamp(path)
        return memo.stamps[path]

    def transcript_inputs(self, session: str, memo: Memo) -> tuple:
        """What a unit's view reads of its session's transcripts: the newest and what it says, the directory each records with
        whether it is there, and the one the session is resumed from, with the command that does. What they say rather than their
        stamps: a transcript grows at every step of a turn, and mostly says what it did."""
        said, written = self.sources.transcript_read(session, memo), []
        paths = self.sources.transcripts_of(session, memo)
        for p in paths:
            hit = self.cwds.get(p)
            adapter = hit[2] if hit else self.front_end.of(p)
            rests = self.disk.stamp(p), adapter.beside(p)
            if not hit or hit[0] != rests:
                hit = self.cwds[p] = rests, adapter.started_in(p)[0], adapter
            written.append((str(p), hit[1], bool(hit[1]) and self.disk.is_dir(hit[1])))
        last = self.front_end.newest(paths) if len(paths) > 1 else next(iter(paths), None)
        path, adapter = self.sources.transcripts.get(session), last and self.cwds[last][2]
        return path and str(path), said, tuple(written), last and (str(last), adapter.resume_in_a_shell(session, adapter.home_of(last)))

    def watched(self, record: str | None) -> tuple | None:
        """A watch record's stamp, and whether each repo it names is still there, which keeps its page in its unit
        (present)."""
        if not record or (at := self.disk.stamp(record)) is None:
            return None
        if not ((hit := self.watch_records.get(record)) and hit[0] == at):
            self.watch_records[record] = hit = at, self.diffview.watched_repos_in(Path(record))
        return at, tuple(self.disk.stamp(r) is not None for r in hit[1])

    def go_on(self, sessions: dict[str, dict], live: dict[str, dict]) -> set[str]:
        """The unit of each session's contexts before the one it runs in goes on as that one's; the sessions of which one
        did. A context that still runs keeps its unit."""
        moved = set()
        for session in sessions:
            contexts = self.sources.contexts_before(session)
            for before in reversed(contexts):
                if before not in live and self.pages.go_on(session, before, contexts):
                    moved.add(session)
        return moved

    def adopt_running(self, live: dict[str, dict]) -> bool:
        """Make a unit of every running session that has none, a session started in a terminal included, under the
        tracker of its working directory; True where it made one. A dispatched worker's session, and one that is not
        interactive, get none: the first reaches max through its orchestrator's unit, and nobody
        types into the second."""
        found = {}
        for session, entry in live.items():
            self.starts.launched.pop(session, None)  # registered: a resume is refused for running now
            pid = int(entry["pid"])
            if (session, pid) in self.off_rail or self.kept.state_file(session).exists():
                continue
            if not entry["interactive"] or self.sources.dispatched(pid):
                self.off_rail.add((session, pid))
                continue
            found[session] = entry.get("cwd")
        return self.adopt(found)

    def adopt(self, sessions: dict[str, str | None]) -> bool:
        """Make a unit of each session, under the tracker of the directory it worked in; True where there was one to make."""
        for session, cwd in sessions.items():
            agent, _ = agent_of(Path(cwd)) if cwd else (None, ())
            self.pages.adopt(session, str(agent / "tickets") if agent else None)
        return bool(sessions)

    def with_copies(self, host: str, body: dict | None, path: str) -> dict | None:
        """A read of a host that does not answer, answered from what its relay last read of it, where it did, and from
        the host's session copy: each unit whose session the copy holds marked with how current that copy is ("copy":
        {"state", "at"}), and in the rail's index, a unit for each session a person typed into that ran at the last pull
        and that the relay never read. None where neither knows what was asked."""
        memo = Memo()
        if path == "/api/hub":
            units = [dict(u) for u in body.get("units", [])] if body else []
            for u in units:
                if u.get("session") and (found := self.owner.copied(host, u["session"], memo)):
                    u["copy"] = copy_mark(found)
            known, c = {u.get("session") for u in units}, self.owner.copy_of(host)
            for session, entry in sorted(self.owner.copied_registry(c, memo).items()) if c else []:
                if entry["person"] and session not in known and (found := self.owner.copied(host, session, memo)):
                    units += [{**row, "copy": copy_mark(found)} for row in rail_index({"units": [self.copy_unit(session, found)]})["units"]]
            return {**(body or {"usage": []}), "units": units} if body or units else None
        session = urllib.parse.unquote(path.removeprefix("/api/u/"))
        if not (found := self.owner.copied(host, session, memo)):
            return body
        view = dict(body) if body else self.copy_unit(session, found)
        if (page := copy_page(session, found)) and view.get("session_page", {}).get("url", STAND_IN).startswith(STAND_IN):
            view["session_page"] = {"url": page, "id": member_id(page)}
        return {**view, "copy": copy_mark(found)}

    def copy_unit(self, session: str, found: dict) -> dict:
        """A unit of a session the relay never read, as the host's hub would show it, from its copy alone."""
        read = self.front_end.of(found["transcript"]).reading(found["transcript"]) or self.front_end.SessionState()
        page = copy_page(session, found) or stand_in_url(session)
        return {"unit": session, "session": session, "account": f"{found['copy'].home.rstrip('/')}/{found['account']}",
                "title": read.title or f"session {session[:8]}", "short": session[:8], "tree": None, "repo": "",
                **self.sources.recorded(session, found["copy"].root / self.front_end.base_harness.IN_A_HOME),
                "state": {"idle": "idle", "working": "busy"}.get(found["state"], "ended"), "killed": None,
                "waiting_for": None, "untyped": None, "pane": None, "panes": [], "last": found["transcript"].stat().st_mtime, "number": None,
                "dismissed": False, "unlisted": False, "pinned": None, "started": 0, "prompted": read.prompted, "project": "",
                "first": 0, "visited": 0, "status_line": "", "needs_you": None, "background": [], "jobs_unread": None, "refused": [], "resume": "",
                "tickets": [], "pages": [], "members": [], "board": None, "worked_on": [], "context": None, "tty_job": None,
                "handoff": None, "forked": None, "moves": self.front_end.of(found["transcript"]).MOVES, "session_page": {"url": page, "id": member_id(page)}}

    def view_digest(self) -> dict:
        """What a listener has seen of the hub: digests of the rail's index and of each unit's details, and the numbers
        themselves (ROW), which change at every step of a session's turn and at every visit, and redraw only the rail. The
        index is digested in no order and unnumbered: the tab orders and numbers the units itself."""
        if self.stale and self.last:
            return self.last_digest
        with self.disk.reading:
            self.read_hub()
            return self.last_digest

    def view_digest_of(self, view: dict, details: dict[str, str]) -> dict:
        self.row_digests = held = {u["unit"]: self.row_digest(u) for u in view["units"]}
        numbers = {"usage": view["usage"], "agent_hours": view.get("agent_hours"),
                   "accounts": self.sources.account_names(view), "rows": {key: rows for key, (_, _, rows) in held.items()}}
        index = [sorted((key, digest) for key, (_, digest, _) in held.items()), view.get("tracked"), view.get("judged"), view.get("ranking"), view.get("kills_missed"), view.get("set_aside")]
        return {"index": hashlib.sha1(json.dumps(index, sort_keys=True).encode()).hexdigest(), "numbers": numbers, "units": details}

    def row_digest(self, unit: dict) -> tuple[dict, str, dict]:
        unit = {**unit, "number": None}
        if (held := self.row_digests.get(unit["unit"])) and held[0] == unit:
            return held
        row = rail_index({"units": [unit]})["units"][0]
        numbers = {k: row.pop(k) for k in ROW}
        return unit, hashlib.sha1(json.dumps(row, sort_keys=True).encode()).hexdigest(), numbers


def rail_order(units: list[dict]) -> list[dict]:
    """The units in the rail's order, `container-hub --help`'s, each numbered or not. A place two units hold, as one this
    host's pin took from another host's would be, is the latest pin's."""
    live = [u for u in units if u["session"] and u["state"] != "ended" and not u["dismissed"]]
    places: dict[int, dict] = {}
    for u in sorted((u for u in units if u["session"] and not u["dismissed"] and u.get("pinned")), key=lambda u: u["pinned"]["at"]):
        places[u["pinned"]["place"]] = u
    pinned = [places[p] for p in sorted(places)]
    held = {u["unit"] for u in pinned}
    rest = sorted((u for u in live if u["unit"] not in held), key=lambda u: (not rises(u), u["started"], u["unit"]))
    for u in units:
        u["number"] = None
    for p, u in sorted(places.items()):
        u["number"] = p
    for n, u in enumerate(rest, max(places, default=0) + 1):
        u["number"] = n
    loose = [u for u in units if not u["session"]]
    ended = sorted((u for u in units if u["session"] and u["state"] == "ended" and u["unit"] not in held and not u["dismissed"]),
                   key=lambda u: -u["last"])
    aside = sorted((u for u in units if u["dismissed"]), key=last_used, reverse=True)
    return [*pinned, *rest, *loose, *ended, *aside]


def rises(unit: dict) -> bool:
    """Whether a unit rises to the top of the unpinned list: its session blocked in its terminal, or a job of its own
    waiting on you."""
    return unit["state"] == "waiting" or bool(unit["tty_job"])


def last_used(unit: dict) -> float:
    """When a unit was last used: the latest of its last turn's end and the last prompt the user sent it."""
    return max(unit["last"] or 0, unit["prompted"] or 0)


def modified(member: dict) -> float:
    try:
        return Path(member["path"]).stat().st_mtime if member.get("path") else 0
    except OSError:
        return 0


def first_line(markdown: str) -> str:
    """A chat reply's first line of prose, without the heading, list or quote marker it opens with: nothing in a code
    block is prose."""
    fenced = False
    for line in map(str.strip, markdown.splitlines()):
        if line.startswith("```"):
            fenced = not fenced
        elif line and not fenced:
            return BLOCK_MARKER.sub("", line)
    return ""


def needs_you(state: str | None, said: dict, visited: float) -> dict | None:
    """Why an idle session needs the user: its open questions and to-dos, and whether a turn record was written since
    they last visited its unit. None where nothing does, and for a session in any other state: a busy one shows busy,
    and a blocked one its block."""
    unseen = said["recorded"] > visited
    waits = said["questions"] or said["todos"] or unseen
    return {"questions": said["questions"], "todos": said["todos"], "unseen": unseen} if state == "idle" and waits else None


def tracker_reads(tracker: Tracker | None, committed: list[str] | None, root: str, data: dict) -> tuple | None:
    """What a unit's view reads of a tracker: where it is, each ticket the unit may show or be retired by (its session
    committed on it, a page of it sits under it, its tree was it), and the tree of each ticket the unit's tree may be
    read from (the one its session committed on last, any its pages sit under). A ticket changed elsewhere in the
    tracker builds no unit again."""
    if tracker is None:
        return None
    paged = {m["ticket"] for m in data["members"] if m.get("tracker") == root and m.get("ticket")}
    slugs = {*(committed or ()), *data.get("roots", {}).values(), *paged}
    last = next((s for s in committed or () if s in tracker.tickets), None)
    return (str(tracker.root), committed, tuple((s, tracker.tickets.get(s)) for s in sorted(slugs)),
            tuple(tracker.tree(s) for s in sorted({last, *paged} & tracker.tickets.keys())))


def rail_index(view: dict) -> dict:
    """Every unit without its details, but for what the hub tab reads of them for units it does not lay out: the
    pages that refuse to be framed, which a click anywhere checks, and the agents' opens the rail counts. What was set aside
    is among the life items."""
    view = {k: v for k, v in view.items() if k != "set_aside"}
    return {**view, "units": [{**{k: v for k, v in u.items() if k not in DETAIL},
                               "refusing": [p["url"] for p in u["pages"] if p.get("tab")],
                               "agent_opened_at": [m["at"] for m in u["members"] if m.get("by") == "agent" and m["at"] > u["visited"]]}
                              for u in view["units"]]}


def disk_event(seen: list[dict] | None, now: dict) -> dict | None:
    """What a listener that may have seen each of `seen` of the hub is told once it is `now`: the units whose details
    changed (`units`), every unit where what it had seen is not known, the numbers where nothing else changed, and
    nothing where nothing it reads changed."""
    if not seen:
        return {"type": "disk", "units": sorted(now["units"])}
    changed = sorted({k for was in seen for k in was["units"].keys() | now["units"].keys() if was["units"].get(k) != now["units"].get(k)})
    if changed or any(was["index"] != now["index"] for was in seen):
        return {"type": "disk", "units": changed}
    return {"type": "numbers", **now["numbers"]} if any(was["numbers"] != now["numbers"] for was in seen) else None
