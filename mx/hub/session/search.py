"""Every session a person started, for the search."""

import sys
import threading
import time
from pathlib import Path

from ..hub_state import Kept, read_json, write_json
from .facts import Sources, account_of
from ..pages import Pages, listed, page_records
from .ownership import Copy, Owner, RELEASE


INDEX_VERSION = 2
"""The shape of --state's session-index.json; one kept in another is read again from scratch."""


class Search:
    """An index of the transcripts on disk, read on as they grow."""

    SEARCH_READ = 2.0
    """Seconds one read of the session index spends reading transcripts; what it has not read by then, the next reads on."""

    def __init__(self, kept: Kept, sources: Sources, pages: Pages, owner: Owner, *, front_end):
        self.kept, self.sources, self.pages, self.owner, self.front_end = kept, sources, pages, owner, front_end
        self.index: dict = {}
        """What the index read of each transcript (`front_end.Indexed`), by its path. Kept in --state, so a hub started anew reads only what was
        written since."""
        self.index_lock = threading.Lock()
        self.index_kept = False
        """Whether index holds what --state kept of it."""
        self.listings: dict[tuple, dict] = {}
        """The last listing every_session made of each set of account directories, for a read that comes while another runs."""

    def index_file(self) -> Path:
        return self.kept.state / "session-index.json"

    def own_sessions(self) -> dict:
        """Every session this host's own transcripts hold, as every_session gives them, with what else finds each, the copy a
        fork started from left out: that session is another host's."""
        places = {a.resolve(): (a, account_of(a)) for a in self.sources.accounts()}
        return self.with_records(self.every_session(list(places.values()), agents=True, skip=set(self.owner.fork_sources())), self.front_end.base_harness.records())

    def copied_sessions(self, c: Copy) -> dict:
        """Every session a host's session copy holds, as every_session gives them, with what else finds each."""
        listing = self.every_session([(a, f"{c.home.rstrip('/')}/{a.name}") for a in self.front_end.homes_in(c.root)], agents=False, skip=set())
        return self.with_records(listing, c.root / self.front_end.base_harness.IN_A_HOME)

    def with_records(self, listing: dict, root: Path) -> dict:
        """The listing with "records": by the id of each session in it that mx keeps a record of, its code, the names
        and the ids the record gives it."""
        was = self.front_end.base_harness.given_up(root)
        return {**listing, "records": {s[0]: {"called": r["code"], "names": r["names"], "ids": self.front_end.base_harness.ids_of(r, was[r["id"]])}
                                       for s in listing["sessions"] if (r := self.front_end.base_harness.by_context(s[0], root))}}

    def every_session(self, places: list[tuple[Path, str]], agents: bool, skip: set[str]) -> dict:
        """Every session a person started whose transcript is under these account directories, each with its account's
        name as the hub names it: {"accounts": the names, "sessions": [[id, title, its account's place in accounts, when
        its transcript was last written]], "unread"}, the latest first. A title is the one its unit would have: its session
        page's heading, under one of these accounts or, with `agents`, in the agent repo of the directory it ran in
        (page_records); else the title its base harness keeps for it; else "". Left out: a dispatched worker's and an SDK's, a session released to another host, which is that host's, and those `skip` names. "unread" counts the
        transcripts the read ran out of time for, listed as far as they were read before. A read that comes while another
        runs gets that one's last listing, where there is one, rather than wait for it."""
        asked = tuple(str(a) for a, _ in places)
        if not self.index_lock.acquire(blocking=False):
            if asked in self.listings:
                return self.listings[asked]
            self.index_lock.acquire()
        try:
            self.listings[asked] = listing = self.read_index(places, agents, skip)
        finally:
            self.index_lock.release()
        return listing

    def read_index(self, places: list[tuple[Path, str]], agents: bool, skip: set[str]) -> dict:
        """every_session's listing, under the index's lock."""
        deadline, memo = time.monotonic() + self.SEARCH_READ, {}
        found, seen, unread, changed = {}, set(), 0, False
        if not self.index_kept:
            try:
                kept = read_json(self.index_file())
            except OSError as e:  # only what was read of the transcripts, which a read gets again
                print(f"the session index kept: {e}", file=sys.stderr, flush=True)
                kept = None
            if isinstance(kept, dict) and kept.get("version") == INDEX_VERSION:
                self.index.update((k, self.front_end.Indexed(*v)) for k, v in kept.get("transcripts", {}).items())
            self.index_kept = True
        roots = [a for a, _ in places]
        for n, account in enumerate(roots):
            adapter = self.front_end.at(account)
            for session, paths in adapter.transcripts(account).items():
                for path in paths if session not in skip else ():
                    if path.parent not in memo:
                        memo[path.parent] = {name for name in listed(path.parent) if name.endswith(RELEASE)}
                    if path.stem + RELEASE in memo[path.parent]:
                        continue
                    try:
                        st = path.stat()
                    except OSError:
                        continue
                    seen.add(key := str(path))
                    held = self.index.get(key)
                    if not held or (held.size, held.mtime_ns, held.beside) != (st.st_size, st.st_mtime_ns, adapter.beside(path)):
                        if time.monotonic() < deadline:
                            held = self.index[key] = adapter.indexed(path, st, held or self.front_end.Indexed())
                            changed = True
                        else:
                            unread += 1
                    if not held or not held.cwd or not held.person:
                        continue
                    page = page_records(session, roots, held.cwd if agents else None, memo)
                    title = (page and self.pages.page_title(page / "session.md")) or held.title
                    if session not in found or found[session][3] < st.st_mtime:
                        found[session] = [session, title, n, st.st_mtime]
        for key in [k for k in self.index if k not in seen and self.front_end.of(Path(k)).home_of(Path(k)) in roots]:
            del self.index[key]
            changed = True
        if changed:
            try:
                write_json(self.index_file(), {"version": INDEX_VERSION, "transcripts": self.index})
            except OSError as e:
                print(f"keeping the session index: {e}", file=sys.stderr, flush=True)
        return {"accounts": [name for _, name in places], "sessions": sorted(found.values(), key=lambda s: -s[3]), "unread": unread}
