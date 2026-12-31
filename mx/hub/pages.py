"""What a page is, read off how it was named: its kind, its lane, its title, and a session's page directory."""

import hashlib
import html
import json
import os
import re
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from .disk_watch import Disk, Memo
from .hub_state import Kept, LOOSE, key_path
from .session.facts import Sources, Tracker


LANES = ("session", "concept", "output", "code")
"""A unit's lanes, left to right: from the highest level of abstraction to the lowest."""
FIGURE = re.compile(r"\.(svg|png|jpe?g|gif|webp|avif)$", re.IGNORECASE)


@dataclass
class Page:
    url: str
    """Where the hub tab loads it: /f/<path> for a file, the URL itself otherwise. One page, one url."""
    path: Path | None = None
    """The file, where there is one; a page whose file is gone leaves its unit."""
    agent: Path | None = None
    """The agent directory it sits in, or the one of the repo it sits in, or, for a session page under an account, the
    one its `agent-repo` names."""
    slug: str | None = None
    kind: str = "page"
    """"session" for a session page itself alone: what its session keeps beside it, in its own `show/`, is a "show"
    with no slug."""
    session: str | None = None
    """The session a session page is of."""


PAGES = "session-pages"
"""Where the mx plugin keeps a session's page and the records it is rendered from, under the session's account:
`<account>/session-pages/<session id>/`, outside every checkout. Its `agent-repo` names the agent repo they are
committed into as the session ends, under `sessions/<session id>/`, which is where an older mx kept the page. The
layout is the mx plugin's, whose `session-page/session_page.py` is its home: the hub follows it there."""

DATA_MARK = b"const DATA = "

# The part of a session page's right rail that lists every artefact its turns link, and the attribute each link to an artefact
# carries there: the absolute path of the file it opens, or the URL as written. The renderer is the mx plugin's.
COLUMN = re.compile(rb'<aside\b[^>]*\bid="artefacts"[^>]*>(.*?)</aside>', re.DOTALL)
ARTEFACT = re.compile(rb'\bdata-artefact="([^"]*)"')

STAND_IN = "/pages/"


class Pages:
    """The pages this host holds, each read off its path, and a session's own."""

    def __init__(self, disk: Disk, kept: Kept, sources: Sources, *, clock):
        self.disk, self.kept, self.sources, self.clock = disk, kept, sources, clock
        self.diffviews: dict[Path, tuple[tuple[int, int], bool]] = {}
        self.column_links: dict[Path, tuple[tuple[int, int], list[tuple[str, Page]]]] = {}
        self.page_titles: dict[Path, tuple] = {}
        """The heading of each session.md the index read, by its stamp then."""

    def kept_page_dir(self, path: Path) -> Path | None:
        """The session's page directory under an account that `path` sits in or is, if any. `path` is one the caller has
        resolved, so it is matched against each account's resolved directory, a linked account's included, and a `..` in
        it cannot climb out of one."""
        if PAGES not in path.parts:  # nearly every page, and asked of each
            return None
        resolved = {a.resolve() for a in self.sources.accounts()}
        return next((d for d in (path, *path.parents) if d.parent.name == PAGES and d.parent.parent in resolved), None)

    def page_dirs(self, session: str) -> list[Path]:
        """Where each account would keep the session's page directory, there or not."""
        return [account / PAGES / session for account in self.sources.accounts()]

    def session_dir(self, session: str | None, tracker, account: str | None = None) -> Path | None:
        """A session's page directory: the one under its account, else under another account, which it ran under before it
        moved to this one, else the one in its unit's agent repo, where an older mx kept it. None for a unit of no session,
        and for one whose tracker is unknown that has none of them."""
        if not session:
            return None
        own = [Path(account) / PAGES / session] if account else []
        kept = next((d for d in (*own, *self.page_dirs(session)) if d.is_dir()), None)
        return kept or (tracker.agent / "sessions" / session if tracker else None)

    def page_of_path(self, path: Path, query: str = "") -> Page:
        path = path.resolve()
        url = "/f" + urllib.parse.quote(str(path)) + (f"?{query}" if query else "")
        if kept := self.kept_page_dir(path):
            try:
                agent = Path((kept / "agent-repo").read_text().strip())
            except OSError:  # one an mx plugin is still writing: the page comes with it
                agent = None
            agent = agent if agent and (agent / "tickets").is_dir() else None
            if path == kept / "index.html":
                return Page(url=url, path=path, agent=agent, kind="session", session=kept.name)
            return Page(url=url, path=path, agent=agent, kind="show" if path.is_relative_to(kept / "show") else "page")
        agent, rel = agent_of(path)
        page = Page(url=url, path=path, agent=agent)
        match rel:
            case ("show", slug, *_):
                page.slug, page.kind = slug, "show"
            case ("prototypes", slug, *_):
                page.slug, page.kind = slug, "prototype"
            case ("diffviews", name) if name.endswith(".html"):
                page.slug, page.kind = name.removesuffix(".html"), "diff"
            case ("tickets", name) if name.endswith(".md"):
                page.slug = name.removesuffix(".md")
            case ("sessions", session, "index.html"):
                page.kind, page.session = "session", session
            case ("sessions", _, "show", *_):
                page.kind = "show"
            case ("board.html",):
                page.kind = "board"
        return page

    def read_target(self, target: str, cwd: str | None, origins: tuple[str, ...]) -> Page:
        """A path, a file:// URL, one of this hub's URLs (at one of its origins) or any other URL, as the page it names."""
        parts = urllib.parse.urlsplit(target)
        if parts.scheme in ("http", "https") and f"{parts.scheme}://{parts.netloc}" in origins:
            if parts.path in ("", "/"):  # read on as a path, it would name the opener's directory, or the root of the disk
                raise ValueError(f"{target} is the hub tab, which is no page of a unit")
            return self.read_target(urllib.parse.urlunsplit(("", "", parts.path, parts.query, "")), cwd, origins)
        if parts.scheme == "file":
            return self.page_of_path(Path(urllib.parse.unquote(parts.path)), parts.query)
        if not parts.scheme and target.startswith("/f/"):
            return self.page_of_path(Path(urllib.parse.unquote(parts.path.removeprefix("/f"))), parts.query)
        if not parts.scheme and (key := stand_in_key(parts.path)):
            return Page(url=stand_in_url(key), kind="session", session=key)
        if not parts.scheme and parts.path == "/diff":
            query = urllib.parse.parse_qs(parts.query)
            tracker, ticket = query.get("tracker", [""])[0], query.get("ticket", [""])[0]
            return Page(url=diff_url(Path(tracker), ticket), agent=Path(tracker).parent, slug=ticket, kind="diff")
        if parts.scheme:
            return page_of_url(target)
        path = expanded(target)
        if not path.is_absolute():
            path = Path(cwd or ".") / path
        return self.page_of_path(path)

    def is_diffview(self, path: Path | None) -> bool:
        """A diffview page, wherever it was written; read again only once the file has changed."""
        if not path or not may_be_diffview(path) or not path.is_file():
            return False
        stat = path.stat()
        if (hit := self.diffviews.get(path)) and hit[0] == (stat.st_mtime_ns, stat.st_size):
            return hit[1]
        found = diffview_payload(path.read_bytes()) is not None
        self.diffviews[path] = (stat.st_mtime_ns, stat.st_size), found
        return found

    def lane_of(self, page: Page) -> str:
        """The lane a page goes to, from what it is, as `container-hub --help` gives it."""
        if page.kind == "session":
            return "session"
        if page.kind == "diff" or self.is_diffview(page.path):
            return "code"
        if FIGURE.search(urllib.parse.urlsplit(page.url).path) or page.kind == "show":
            return "concept"
        return "output"

    def member_lane(self, member: dict) -> str:
        """The lane an agent put a member in, else the one it follows from what it is."""
        return member.get("lane") or self.lane_of(Page(url=member["url"], path=Path(member["path"]) if member.get("path") else None,
                                                  kind=member.get("kind", "page")))

    def ticket_of(self, page: Page, session: str | None, cwd: str | None) -> tuple[str | None, Tracker | None]:
        """The ticket a page is of: the one its path names; else the one its session last committed on. And the
        tracker of the repo the page or its opener sits in. Read from files alone."""
        opener = agent_of(Path(cwd).resolve() if cwd else None)[0]
        tracker = self.sources.tracker_at(page.agent, wait=True) or self.sources.tracker_at(opener, wait=True)
        if tracker and page.slug in tracker.tickets:
            return page.slug, tracker
        if session and tracker:
            for slug in self.sources.session_tickets(tracker.agent, session, Memo(), wait=True):
                if slug in tracker.tickets:
                    return slug, tracker
        return None, tracker

    def session_links(self, path: Path | None) -> list[tuple[str, Page]]:
        """What a session page's artefact column links, in its order, once each: every `data-artefact` value with the
        page it names. Read again only once the file has changed; nothing for a page with no column."""
        if not path or not path.is_file():
            return []
        stat = path.stat()
        if (hit := self.column_links.get(path)) and hit[0] == (stat.st_mtime_ns, stat.st_size):
            return hit[1]
        column = COLUMN.search(path.read_bytes())
        values = dict.fromkeys(html.unescape(v.decode(errors="replace")) for v in ARTEFACT.findall(column[1] if column else b""))
        found = [(v, page) for v in values if v and (page := self.linked_page(v))]
        self.column_links[path] = (stat.st_mtime_ns, stat.st_size), found
        return found

    def linked_page(self, value: str) -> Page | None:
        """The page a `data-artefact` value names, None for one that names none, such as a URL whose host is a placeholder in
        brackets."""
        try:
            return self.page_of_path(Path(value)) if value.startswith("/") else page_of_url(value)
        except (ValueError, OSError, RuntimeError):
            return None

    def session_entry(self, path: Path | None) -> dict | None:
        """Where a unit's session page is served, and the id it has as a member, before anyone opened it."""
        if not path or not path.is_file():
            return None
        url = self.page_of_path(path).url
        return {"url": url, "id": member_id(url), "written": path.stat().st_mtime_ns}

    def page_title(self, md: Path) -> str | None:
        at = self.disk.stamp(md)
        if at is None:
            return None
        if not ((hit := self.page_titles.get(md)) and hit[0] == at):
            try:
                hit = self.page_titles[md] = at, session_title(md.parent)
            except (OSError, UnicodeDecodeError):
                return None
        return hit[1]

    def adopt(self, session: str, tracker: str | None) -> None:
        """The session is a unit from now on, before it opens any page: its stand-in for a session page, under `tracker`,
        the tracker of the agent repo it works in, where there is one. Its session page takes the stand-in's place once
        rendered."""
        url = stand_in_url(session)
        with self.kept.lock:
            data = self.kept.load(session) or self.kept.new_unit(session)
            if all(m["url"] != url for m in data["members"]):
                data["members"].append(session_member(Page(url=url, kind="session", session=session), tracker, self.clock.time()))
            self.kept.save(data)

    def current(self, key: str) -> str:
        """The unit that `key` names: its own, or that of the session it is the code or an earlier context of."""
        if key == LOOSE or self.kept.state_file(key).exists():
            return key
        contexts = self.sources.contexts_of(key)
        return next((c for c in reversed(contexts) if self.kept.state_file(c).exists()), contexts[-1] if contexts else key)

    def addressed(self, body):
        """A request's body, its "unit" the one it names now."""
        return {**body, "unit": self.current(body["unit"])} if isinstance(body, dict) and isinstance(body.get("unit"), str) else body

    def go_on(self, session: str, before: str, contexts: list[str]) -> bool:
        """The unit of `before`, one of the `contexts` a session had before the one it runs in, is that one's from now on: its
        pages, its place, the user's marks on it and the words in its box. False where `before` has no unit."""
        with self.kept.lock:
            was = self.kept.load(before)
            if was is None:
                return False
            now = self.kept.load(session) or {"members": []}
            members = {m["id"]: m for m in (*was["members"], *now["members"])}.values()
            self.kept.goes_on({**was, "session": session, "members": [m for m in members if not stand_in(m)],
                               "roots": {**was.get("roots", {}), **now.get("roots", {})}, "pinned": now.get("pinned") or was.get("pinned"),
                               **{k: max(was.get(k) or 0, now.get(k) or 0) for k in ("visited", "dismissed")}}, session)
            if not any(page_context(m) in (session, *contexts) for m in members):
                self.adopt(session, next((m["tracker"] for m in members if stand_in(m)), None))
        return True


def agent_of(directory: Path | None) -> tuple[Path | None, tuple[str, ...]]:
    """The agent directory a path sits in or under, and the path's parts below it."""
    if directory is None:
        return None, ()
    for d in (directory, *directory.parents):
        if d.name == "agent" and (d / "tickets").is_dir():
            return d, directory.relative_to(d).parts
        if (d / "agent" / "tickets").is_dir():
            return d / "agent", ()
    return None, ()


def expanded(path: str) -> Path:
    """The path, its ~ the home directory it names; a ~name of no user of this host is a name like any other."""
    try:
        return Path(path).expanduser()
    except RuntimeError:
        return Path(path)


def page_of_url(url: str) -> Page:
    """A page on another origin, spelled as a browser spells it, so a link to it in a page names the same member. The
    fragment stays: in a running app it is often the screen the app opens at."""
    parts = urllib.parse.urlsplit(url)
    return Page(url=urllib.parse.urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path or "/", parts.query, parts.fragment)))


def diff_url(tracker_root: Path, ticket: str) -> str:
    return "/diff?" + urllib.parse.urlencode({"tracker": str(tracker_root), "ticket": ticket})


def diffview_payload(page: bytes) -> dict | None:
    """The data a diffview page carries, None for any other page."""
    at = page.find(DATA_MARK)
    if at < 0:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(page[at + len(DATA_MARK):].decode(errors="replace"))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def may_be_diffview(path: Path | str) -> bool:
    """A file the hub would take for a diffview page, were it one: an HTML page."""
    return str(path).endswith(".html")


def agent_facing(page: Page) -> str | None:
    """Why a page is for agents and never opens in front of the user, or None."""
    if page.kind == "show" and page.path and page.path.name == "report.md" and page.path.parent.name == page.slug:
        return "a worker's report is for agents"
    payload = diffview_payload(page.path.read_bytes()) if page.path and page.path.suffix == ".html" and page.path.is_file() else None
    sources = (payload or {}).get("sources") or []
    files = [(s, f) for s in sources for f in s.get("files") or []]
    if files and all(s.get("kind") == "git" and (Path(s.get("root", "/")) / "tickets").is_dir()
                     and f.get("path", "").startswith("tickets/") for s, f in files):
        return "a diffview of tracker files is for agents"
    return None


def member_id(url: str) -> str:
    return "m" + hashlib.sha1(url.encode()).hexdigest()[:10]


def title_of(page: Page) -> str:
    if not page.path:
        return urllib.parse.urlsplit(page.url).path.rsplit("/", 1)[-1] or page.url
    if page.kind == "session":
        return session_title(page.path.parent) or f"session {page.session[:8]}"
    if page.slug and page.kind in ("show", "prototype"):
        under = page.path.relative_to(page.agent / {"show": "show", "prototype": "prototypes"}[page.kind] / page.slug)
        return str(under) if under.parts else page.path.name  # a page right in show/, which is its own slug
    if page.kind == "show":  # one in a session's own show/
        return str(page.path.relative_to(next(d for d in page.path.parents if d.name == "show")))
    return page.path.name


def session_title(directory: Path) -> str | None:
    """A session's title: the heading of the session.md its session page is rendered from."""
    md = directory / "session.md"
    return next((line[2:] for line in md.read_text(errors="replace").splitlines() if line.startswith("# ")), None) if md.is_file() else None


def stand_in_url(key: str) -> str:
    return STAND_IN + key_path(key)


def stand_in_key(path: str) -> str | None:
    return urllib.parse.unquote(path.removeprefix(STAND_IN)) if path.startswith(STAND_IN) else None


def stand_in(member: dict) -> bool:
    return member["url"].startswith(STAND_IN)


def page_context(member: dict) -> str | None:
    """The context whose session page a unit's member is, None for a stand-in and for any other page."""
    return Path(member["path"]).parent.name if member["kind"] == "session" and member.get("path") else None


def page_records(session: str, roots: list[Path], cwd: str | None, memo: dict) -> Path | None:
    """A session's page directory, where it has one: under one of the account directories `roots`, else, given the
    directory it ran in, in that directory's agent repo, where an older mx kept it and every mx commits it."""
    for root in roots:
        if ("pages", root) not in memo:
            memo["pages", root] = set(listed(root / PAGES))
        if session in memo["pages", root]:
            return root / PAGES / session
    return session_records(cwd, session, memo) if cwd else None


def listed(directory: Path) -> list[str]:
    try:
        return os.listdir(directory)
    except OSError:
        return []


def session_records(cwd: str, session: str, memo: dict) -> Path | None:
    """A session's page directory in the agent repo of the directory it ran in, where it has one there."""
    if cwd not in memo:
        memo[cwd] = agent = agent_of(Path(cwd))[0]
        if agent and agent not in memo:
            memo[agent] = set(listed(agent / "sessions"))
    agent = memo[cwd]
    return agent / "sessions" / session if agent and session in memo[agent] else None


def session_member(page: Page, tracker: str | None, at: float) -> dict:
    """A unit's member for its session's page, or for the stand-in of one, opened at `at`."""
    return {"id": member_id(page.url), "url": page.url, "path": str(page.path) if page.path else None, "tracker": tracker,
            "ticket": None, "kind": "session", "title": title_of(page), "first": at, "closed": False, "at": at, "by": "user"}
