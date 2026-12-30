"""A file as an HTTP body: what may be served and how, and the pages the hub writes itself or writes on; and a page handed to
the hub, filed into its unit."""

import gzip
import hashlib
import html
import json
import mimetypes
import os
import re
import subprocess
import sys
import tempfile
import threading
import urllib.parse
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal

from markdown_it import MarkdownIt
from markdown_it.common.normalize_url import validateLink

from .mx_programs import SKILLS
from .hub_state import Kept, LOOSE, UNITS, key_path, read_json, write_json
from .session.facts import GIT_UNTRUSTED, Sources, Tracker, git_env
from .pages import LANES, Page, Pages, agent_facing, agent_of, expanded, member_id, session_title, title_of
from .session.ownership import FORK_RECORD, Owner
from .other_hubs import silent
from .reports import Reports


TOKENS = SKILLS / "show" / "house-style" / "tokens.css"
FONTS = SKILLS / "show" / "fonts"
TRELLIS = {  # fetched, not committed: its licence asks a sponsorship for commercial use
    "index.js": "239bc6506cdc4b4391a34a091d87fe4dc7ab46a2152f24781bd261621a652220",
    "style.css": "b9a87ed7f7b1ecb8c23928c35a1e6361ff27461babc0b49d13be0916b59a603c",
}
TRELLIS_VERSION = "0.3.0"
TRELLIS_URL = f"https://cdn.jsdelivr.net/npm/@danfessler/trellis@{TRELLIS_VERSION}/dist/"
TRELLIS_PATH = f"/static/trellis/{TRELLIS_VERSION}"
"""Where the hub serves trellis: a new version is a new URL, so a browser keeps each file for good (IMMUTABLE)."""

RENDERS = {"style": "text/css", "script": "(text|application)/javascript", "image": "image/.+",
           "font": "font/.+|application/(x-)?font-.+",
           "audio": "(audio|video)/.+", "video": "(audio|video)/.+", "track": "text/vtt",
           **dict.fromkeys(("document", "iframe", "frame"), "text/html|(image|audio|video)/.+")}
"""What a page renders with: each kind of request the browser names in Sec-Fetch-Dest, and the types of file it may
load. A page loads an image or a recording as a document too, which reads nothing an image or media request could not.
A kind not named here, a script's fetch() (`empty`) above all, loads nothing served "rendered"."""

INLINE = re.compile(r"text/(html|plain|css|javascript)|application/(json|pdf)|(image|audio|video)/.+")
"""The types a browser shows in the page rather than downloading."""

NAMES_CHARSET = re.compile(rb"<(?:meta\b[^>]*\bcharset|\?xml\b[^>]*\bencoding)\s*=|^(?:\xef\xbb\xbf|\xff\xfe|\xfe\xff)", re.I)

TEXT = re.compile(r"text/|application/(json|javascript|xml)|application/[\w.+-]+\+(json|xml)|image/svg\+xml")
"""The types a response is gzipped in."""

MARKDOWN_SUFFIXES = (".md", ".markdown")


def file_links(self, tokens, idx, options, env) -> str:
    """A link to an absolute or ~ path would resolve against the hub's address, so it is written as a file:// URL for CATCH_LINKS to handle."""
    path, rest = re.fullmatch(r"([^?#]*)(.*)", tokens[idx].attrGet("href") or "", re.DOTALL).groups()
    if path.startswith(("/", "~/")):  # percent-encoded already, as every link's address is once parsed
        tokens[idx].attrSet("href", Path(urllib.parse.unquote(path)).expanduser().as_uri() + rest)
    return self.renderToken(tokens, idx, options, env)


MARKDOWN = MarkdownIt("commonmark", {"html": False, "linkify": True}).enable(["table", "strikethrough", "linkify"])
MARKDOWN.linkify.set({"fuzzy_link": False, "fuzzy_email": False})  # `container-hub.py` is no domain
MARKDOWN.validateLink = lambda url: url.strip().lower().startswith("file:") or validateLink(url)
MARKDOWN.add_render_rule("link_open", file_links)

MARKDOWN_PAGE = """<!doctype html><meta charset="utf-8"><title>__TITLE__</title>
<link rel="stylesheet" href="/static/fonts/fonts.css">
<link rel="stylesheet" href="/static/tokens.css">
<script src="/static/schemes.js"></script>
<style>
  :root { --size-body: 16px; }
  main { padding: 1.5rem 1.75rem 4rem; }
  h1 { font-weight: 600; font-size: 1.6em; line-height: 1.2; color: var(--strong); margin: 0 0 1rem; }
  .prose h4, .prose h5, .prose h6 { font-weight: 600; margin-top: 1.5em; }
  .prose li > p { margin: 0; }
  .prose pre { background: var(--ground-2); padding: 0.75em 1em; border-radius: var(--radius); overflow-x: auto; font-size: 0.85em; line-height: 1.5; }
  .prose pre code { background: none; padding: 0; font-size: inherit; }
  .prose img { max-width: 100%; }
  .prose hr { border: 0; border-top: 1px solid var(--edge); }
  .front { font: 0.8125rem/1.5 var(--font-mono); color: var(--muted); background: none !important; padding: 0 0 0.75em !important;
    border-bottom: 1px solid var(--edge); border-radius: 0 !important; white-space: pre-wrap; }
  /* the copy button shows while the pointer is on the page, as a session page turn's does on the turn */
  #copy { position: fixed; top: 0.75rem; right: 0.75rem; display: inline-flex; padding: 0.3rem; border: 1px solid var(--edge);
    border-radius: var(--radius); background: var(--ground-2); color: var(--muted); cursor: pointer; opacity: 0;
    transition: opacity 150ms, color 150ms, border-color 150ms; }
  body:hover #copy, #copy:focus-visible { opacity: 1; }
  #copy:hover, #copy.done { color: var(--accent); border-color: var(--accent); }
  @media (hover: none) { #copy { opacity: 1; } }
</style>
<body><main class="prose">
__BODY__</main>
<button id="copy" type="button" aria-label="copy the markdown" title="copy the markdown (y)"><svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round" aria-hidden="true"><rect x="5.5" y="5.5" width="8" height="8" rx="1.5"/><path d="M10.5 5.5V3.5a1 1 0 0 0-1-1h-6a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2"/></svg></button>
<script type="application/json" id="source">__SOURCE__</script>
<script>
  const button = document.getElementById("copy"), source = JSON.parse(document.getElementById("source").textContent);
  const copy = async () => {
    try { await navigator.clipboard.writeText(source); }
    catch {  // a frame the clipboard API refuses
      const ta = Object.assign(document.createElement("textarea"), { value: source });
      document.body.append(ta); ta.select(); document.execCommand("copy"); ta.remove();
    }
    button.classList.add("done"); button.title = "copied";
    setTimeout(() => { button.classList.remove("done"); button.title = "copy the markdown (y)"; }, 1200);
  };
  button.addEventListener("click", copy);
  addEventListener("keydown", (e) => {
    if (e.key === "y" && !(e.ctrlKey || e.metaKey || e.altKey) && !e.target.matches("input, textarea, [contenteditable]")) copy();
  });
</script></body>
"""

DEFAULT_PORTS = {"http": "80", "https": "443"}
ANCESTOR = re.compile(r"(?:(?P<scheme>[a-z][a-z0-9+.-]*)://)?(?P<host>[^/:]+)(?::(?P<port>\*|\d+))?(?:/.*)?")

STAND_IN_PAGE = """<!doctype html><meta charset="utf-8"><title>__TITLE__</title>
<link rel="stylesheet" href="/static/tokens.css">
<script src="/static/schemes.js"></script>
<style>
  body { margin: 0; background: var(--ground); color: var(--body); font: 15px/1.6 Newsreader, Georgia, serif; }
  .bar { display: flex; align-items: center; min-height: 2.3rem; padding: 0 1.25rem; border-bottom: 1px solid var(--edge);
    font: 12px/1.5 "IBM Plex Mono", ui-monospace, monospace; color: var(--muted); }
  .bar .where { flex: 1; }
  main { padding: 1.5rem; }
  h1 { font: 600 17px/1.4 Newsreader, Georgia, serif; margin: 0; }
  .meta { font: 12px/1.5 "IBM Plex Mono", ui-monospace, monospace; color: var(--muted); margin: 2px 0 1.25rem; }
  #artefacts { font: 13px/1.5 "IBM Plex Mono", ui-monospace, monospace; max-width: 40rem; }
  #artefacts .group { display: grid; grid-template-columns: 2.25rem minmax(0, 1fr); align-items: baseline; }
  #artefacts .turn-ref { color: var(--muted); }
  #artefacts ol { list-style: none; padding: 0; margin: 4px 0 0; }
  #artefacts li { display: grid; grid-template-columns: 1.2rem minmax(0, 1fr); gap: 0 6px; align-items: baseline; padding: 4px 0;
    border-bottom: 1px solid var(--edge); }
  #artefacts a { color: var(--accent); text-decoration: none; overflow-wrap: anywhere; } #artefacts a:hover { text-decoration: underline; }
</style>
<header class="bar"><span class="where">__WHERE__</span></header>
<main><h1>__TITLE__</h1>__FORKED__
<p class="meta">__WHY__</p>
<aside class="column" id="artefacts"></aside></main>
"""

LISTING = """<!doctype html><meta charset="utf-8"><title>__TITLE__</title>
<link rel="stylesheet" href="/static/tokens.css">
<script src="/static/schemes.js"></script>
<style>
  body { margin: 0; padding: 3rem 2rem; background: var(--ground); color: var(--body); font: 15px/1.6 "IBM Plex Mono", ui-monospace, monospace; }
  h1 { font: 600 17px/1.4 Newsreader, Georgia, serif; margin: 0 0 1rem; }
  ul { list-style: none; padding: 0; margin: 0; max-width: 60rem; }
  li { padding: 6px 0; border-bottom: 1px solid var(--edge); }
  a { color: var(--accent); text-decoration: none; font-weight: 500; } a:hover { text-decoration: underline; }
</style>
<h1>__HEAD__</h1><ul>__ROWS__</ul>
"""

# First in every page the hub serves, so the hub tab (wcCatch) has the page's links before any of them can be clicked.
# Outside the hub tab, a browser refuses file:// links on an http page, so each points at /f/<path> under any /h/<host> prefix.
CATCH_LINKS = r"""<script>(() => {
  let caught;
  try { caught = top.wcCatch; } catch {}
  if (caught) { try { caught(window); } catch {} return; }
  const relay = location.pathname.match(/^\/h\/[^/]+(?=\/)/)?.[0] ?? "";
  const FILE = 'a[href^="file:" i]';
  const served = (a) => { try { const u = new URL(a.href); a.href = `${relay}/f${u.pathname}${u.search}${u.hash}`; } catch {} };
  addEventListener("DOMContentLoaded", () => document.querySelectorAll(FILE).forEach(served));
  // one a script put there since, as it is about to be followed
  for (const ev of ["pointerdown", "focusin", "click"]) addEventListener(ev, (e) => { const a = e.target.closest?.(FILE); if (a) served(a); }, true);
})();</script>""".encode()
# The call goes after a byte order mark and a doctype; ahead of either, it would put the page in quirks mode.
FIRST = re.compile(rb"(?:\xef\xbb\xbf)?(?:(?:\s|<!--.*?-->)*<!doctype[^>]*>)?", re.I | re.S)

LOCAL_TIMES = """<script>for (const t of document.querySelectorAll("time[data-at]")) {
  const at = new Date(t.dataset.at * 1000), hm = { hour: "2-digit", minute: "2-digit", hourCycle: "h23" };
  t.textContent = at.toDateString() === new Date().toDateString() ? at.toLocaleTimeString([], hm)
    : at.toLocaleString([], { day: "numeric", month: "short", ...hm });
}</script>
"""

UNREACHABLE_PAGE = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="hub-unreachable" content="__HOST__"><title>__SILENT__</title>
<link rel="stylesheet" href="/static/tokens.css">
<script src="/static/schemes.js"></script>
<style>
  body { margin: 0; min-height: 100vh; display: grid; place-items: center; background: var(--ground); color: var(--body);
    font: 15px/1.6 Newsreader, Georgia, serif; }
  main { box-sizing: border-box; width: min(34rem, 100%); padding: 2rem 1.5rem; }
  h1 { font: 600 17px/1.4 Newsreader, Georgia, serif; color: var(--strong); margin: 0 0 0.5rem; }
  p { margin: 0 0 0.5rem; }
  .why { font: 12px/1.5 "IBM Plex Mono", ui-monospace, monospace; color: var(--muted); overflow-wrap: anywhere; }
</style>
<main><h1>__SILENT__</h1>
<p>Its pages show here once it does. __WHEN__</p>
<p class="why">__WHY__</p></main>
""" + LOCAL_TIMES


class Serving:
    """What this hub serves, and what it files a page it is handed under."""

    def __init__(self, kept: Kept, sources: Sources, pages: Pages, owner: Owner, reports: Reports, *, diffview, clock, url: str):
        self.kept, self.sources, self.pages, self.owner, self.reports = kept, sources, pages, owner, reports
        self.diffview, self.clock = diffview, clock
        self.url = url
        """The hub tab's address on this host (--url), with no trailing slash."""
        self.shared: set[Path] = set()
        """The directories a local tool asked to have served whole (`POST /api/serve`)."""
        self.temp = Path(tempfile.gettempdir()).resolve()

    def servable(self, path: Path) -> bool:
        return self.serving(path) is not None

    def serving(self, path: Path) -> Literal["whole", "rendered"] | None:
        """How /f/ serves a path. "whole", to any request: the agent directories and the session page directories under
        the accounts, the files git tracks in the repos around them, the hub's own renders, a page an agent opened or a
        tool shared, and a report (report_page). "rendered", only as what a page renders with (renders_with): a file in a
        directory a local tool shared, or beside a page an agent opened or a tool shared, though never for a page opened
        from all of $HOME or the temp dir. A page clicked open in ~/repos/foo needs its stylesheet beside it, while every
        page in the hub tab shares the hub's origin, and none may read ~/repos/foo/.env. None, where /f/ serves it not at all."""
        agent, inside = agent_of(path)
        if path.is_relative_to(self.kept.state) or inside or self.pages.kept_page_dir(path) or path in self.kept.opened or self.reports.report_page(path):
            return "whole"
        if agent and path.is_file() and self.sources.git(agent.parent, "ls-files", "--error-unmatch", "--", str(path)):
            return "whole"
        # what diffview keeps beside a page goes where the page goes, so a page served on its own still saves
        if self.diffview and self.diffview.is_beside_page(path) and self.servable(self.diffview.page_beside(path)):
            return "whole"
        if any(path.is_relative_to(d) for d in tuple(self.shared)) or any(
                not self.too_broad(base := f if f.is_dir() else f.parent) and path.is_relative_to(base) for f in tuple(self.kept.opened)):  # another request may open a page meanwhile
            return "rendered"
        return None

    def retired(self, path: Path) -> tuple[Path, bytes, str] | None:
        """A file an agent repo once held and a commit deleted, as it stood just before that commit: its name, its
        bytes and that commit's short sha. A retired ticket's show directory is the case: session pages and handoffs
        keep linking its pages, and a page's relative links reach its images the same way. A directory is read as
        its index.html. None where the agent repo's history never held the path."""
        agent, _ = agent_of(path)
        if agent is None or not path.is_relative_to(agent):
            return None
        for rel in (path.relative_to(agent), path.relative_to(agent) / "index.html"):
            sha = self.sources.git(agent, "log", "-1", "--format=%h", "--diff-filter=D", "--", str(rel)).strip()
            if not sha:
                continue
            shown = subprocess.run(["git", "-C", str(agent), *GIT_UNTRUSTED, "cat-file", "blob", f"{sha}^:{rel}"], capture_output=True, check=False,
                                   env=git_env())
            if shown.returncode == 0:
                return rel, shown.stdout, sha
        return None

    def too_broad(self, directory: Path) -> bool:
        """A directory holding all of $HOME or the temp dir, which /f/ never serves whole."""
        return self.sources.home.is_relative_to(directory) or self.temp.is_relative_to(directory)

    def shared_file(self) -> Path:
        return self.kept.state / "served.json"

    def share(self, body: dict) -> tuple[int, dict]:
        """Serve a page, or a directory of them, for a local tool. Kept on disk, so a page left open in a tab
        still saves once the hub has restarted."""
        path = expanded(body["path"]).resolve()
        if not path.exists():
            return 404, {"error": f"{path} does not exist"}
        if path.is_dir() and self.too_broad(path):
            return 403, {"error": f"{path} holds all of your home or the temp dir, which the hub never serves whole"}
        with self.kept.lock:
            if path not in self.kept.opened | self.shared:
                write_json(self.shared_file(), [*self.load_shared(), str(path)])  # first, so a share that cannot be kept is not served either
                (self.shared if path.is_dir() else self.kept.opened).add(path)
        return 200, {"url": self.url + "/f" + urllib.parse.quote(str(path)) + ("/" if path.is_dir() else "")}

    def serve_again(self) -> None:
        """Serve what the hub before this one did: each page an agent opened or a local tool shared, while it is there."""
        for path in (self.kept.state / "units").glob("*.json"):
            try:
                data = self.kept.load(urllib.parse.unquote(path.stem)) or {"members": []}
            except OSError as e:  # the hub starts without that unit's pages; the file is left as it is
                print(f"starting without {path}: {e}", file=sys.stderr, flush=True)
                continue
            self.kept.opened.update(Path(m["path"]) for m in data["members"] if m.get("path") and m.get("agent"))
        try:
            listed = self.load_shared()
        except OSError as e:  # left as it is, like an unreadable unit
            print(f"starting without what {self.shared_file()} shares: {e}", file=sys.stderr, flush=True)
            return
        kept = [p for p in listed if Path(p).exists()]  # a page deleted since stops being served
        for path in map(Path, kept):
            (self.shared if path.is_dir() else self.kept.opened).add(path)
        if kept != listed:
            write_json(self.shared_file(), kept)

    def load_shared(self) -> list[str]:
        listed = read_json(self.shared_file())
        return [p for p in listed if isinstance(p, str)] if isinstance(listed, list) else []

    def open_page(self, body: dict, origins: tuple[str, ...], from_page: bool) -> tuple[int, dict]:
        """from_page says the hub tab asked, for a link clicked in a page in it. The tab may open only what it could
        already read, so no page can widen what /f/ serves. `origins` are the hub's own, the first the hub tab's that
        would frame the page."""
        if (lane := body.get("lane")) is not None and lane not in LANES:
            return 400, {"error": f"no lane {lane}; the lanes are {', '.join(LANES)}"}
        page = self.pages.read_target(body["target"], body.get("cwd"), origins)
        if from_page and page.path and (forked := self.owner.copy_page_session(page.path)):  # a fork's page links the copy of the one it forks
            host, session = forked
            return 200, {"unit": session, "host": host, "say": f"session {session[:8]} of {host}", "open": None, "at": self.clock.time()}
        refused = framing_refusal(page.url, origins[0]) if not page.path and not page.url.startswith("/") else None
        if refused and from_page:  # a link the user clicked, and a click is what may open a tab
            return 200, {"tab": refused, "say": f"opens as a browser tab, since {refused}", "open": body["target"]}
        if page.path and not page.path.exists():
            return 404, {"error": f"{page.path} does not exist"}
        if page.path and from_page and self.copies(page.path):
            why = "a directory" if page.path.is_dir() else "a file the hub does not serve"
            return 200, {"copy": str(page.path), "say": f"copy {page.path}, {why}", "open": None}
        if why := agent_facing(page):
            return 200, {"skipped": why, "say": f"not opened, {why}", "open": None}
        session = body.get("session") or None
        # a session page heads its own session's unit, wherever it was clicked; the hub tab names the unit any other link
        # was clicked in; anything else goes to the session's
        key = self.pages.current(page.session or (from_page and body.get("unit")) or session or LOOSE)
        by = body.get("by") or "agent"
        if page.kind == "board":
            return 200, self.open_board(page, key, by)
        # a tap on the phone, or a file a turn's end files, which leaves the desk's layout and focus as they were; a
        # session page is no pane anyway
        aside = body.get("aside") and page.kind != "session"
        ticket, tracker = self.pages.ticket_of(page, key if key != LOOSE else None, body.get("cwd"))
        mid = member_id(page.url)
        with self.kept.lock:
            now = self.clock.time()
            data = self.kept.load(key) or self.kept.new_unit(key)
            member = next((m for m in data["members"] if m["id"] == mid), None)
            if aside and member:
                saved = False
                if not from_page:
                    member["agent"] = True
                    self.kept.save(data)
                    saved = True
                    if page.path:
                        self.kept.opened.add(page.path)
                elif member.get("closed"):  # the minimized page the phone looked at last, as below
                    member["closed_at"] = now
                    self.kept.save(data)
                    saved = True
                    self.kept.broadcast({"type": "listed", "unit": key, "id": mid})
                if saved:
                    self.kept.disk.watch.ask(key)
                return 200, {"unit": key, "id": mid, "action": "kept", "say": f"in unit {key}, as it was", "open": None, "at": self.clock.time()}
            action = "reopened" if member else "added"
            if not member:
                member = {"id": mid, "url": page.url, "path": str(page.path) if page.path else None,
                          "tracker": str(tracker.root) if tracker else None,
                          # a session page heads its unit, under no ticket
                          "ticket": None if page.kind == "session" else ticket,
                          "kind": page.kind, "title": body.get("title") or title_of(page), "first": now}
                data["members"].append(member)
            if aside:  # minimized; the desk's ctrl+alt+shift+w brings back what the phone looked at last, by closed_at
                member.update(closed=True, at=now, by=by, **({"closed_at": now} if from_page else {"agent": True}))
                self.kept.save(data)
                if page.path and not from_page:
                    self.kept.opened.add(page.path)
                self.kept.disk.watch.ask(key, UNITS)
                self.kept.broadcast({"type": "listed", "unit": key, "id": mid})
                return 200, {"unit": key, "id": mid, "action": "listed", "say": f"in unit {key}, minimized", "open": None, "at": self.clock.time()}
            if member["kind"] != page.kind:  # filed by a hub that read what it is otherwise
                member.update(kind=page.kind, title=body.get("title") or title_of(page))
            member.update(closed=False, at=now, by=by)
            if refused:
                member["tab"] = refused
            else:  # asked again at every open: a server restarted may have changed its mind
                member.pop("tab", None)
            if lane:
                member["lane"] = lane
            if not from_page:
                member["agent"] = True  # what an agent opened is served with what sits beside it: see servable
            self.kept.save(data)
            if page.path and not from_page:
                self.kept.opened.add(page.path)
            self.kept.disk.watch.ask(key, UNITS)
            self.kept.broadcast({"type": action, "unit": key, "id": mid, "by": by})
        if refused:
            say = f"in unit {key}, listed on its session page, where a click opens it as a browser tab ({refused})"
        else:
            say = f"in unit {key}, lane {self.pages.member_lane(member)}"
        return 200, {"unit": key, "id": mid, "action": action, "view": "/u/" + key_path(key), "say": say, "open": None, "at": self.clock.time()}

    def copies(self, path: Path) -> bool:
        """A path a link in the hub tab copies rather than opens: a directory, or a file /f/ does not serve to a frame. A
        worktree or a source file, say, is a path to take to a shell or an editor."""
        how = self.serving(path) if path.is_file() else None
        return not (how == "whole" or (how == "rendered" and renders_with("iframe", path)))

    def copying(self, body: dict, origins: tuple[str, ...]) -> tuple[int, dict]:
        """Which of a page's links a click copies, so the hub tab draws them as the code they are rather than as links."""
        return 200, {"copies": [t for t in body["targets"] if self.click_copies(t, origins)]}

    def click_copies(self, target: str, origins: tuple[str, ...]) -> bool:
        try:
            page = self.pages.read_target(target, None, origins)
        except ValueError:  # no address, such as a URL whose host is a placeholder in brackets, which no click opens either
            return False
        return bool(page.path and page.path.exists() and self.copies(page.path))

    def open_board(self, page: Page, key: str, by: str) -> dict:
        """A board handed to the hub: shown over the hub tab, with the opener's unit, whose tickets it marks where it is
        that unit's tree's board."""
        self.kept.broadcast({"type": "board", "unit": key, "url": page.url, "by": by})
        return {"board": page.url, "say": "an open hub tab shows the board over it", "open": None}

    def stand_in_page(self, view: dict) -> bytes:
        """The page that lists a unit's pages while it has no session page. It is the session page's column, empty, for
        the hub tab to fill."""
        why = ("Pages no session opened. The hub lists them here, as a session page lists its own." if not view["session"]
               else "This session has rendered no session page yet. The hub lists its pages here until it does.")
        where = " · ".join(x for x in (view["tree"], view["repo"]) if x)
        forked = next((line for d in self.pages.page_dirs(view["session"]) if (line := fork_line(d))), b"") if view["session"] else b""
        return (STAND_IN_PAGE.replace("__TITLE__", html.escape(view["title"])).replace("__WHERE__", html.escape(where))
                .replace("__WHY__", html.escape(why)).encode().replace(b"__FORKED__", forked))

    def render_diff(self, tracker_root: Path, ticket: str) -> tuple[Path | None, int, str]:
        """The page of a ticket's recorded code ranges, rendered on first use; else None, the status to answer, and why."""
        tracker = self.sources.tracker_at(tracker_root.parent, wait=True)
        ranges = code_ranges(tracker, ticket) if tracker else []
        if not ranges:
            return None, 404, "no code range recorded for this ticket"
        code = tracker_root.parent.parent
        specs = [f"{code}@{r.removeprefix('code@')}" for r in ranges]
        out = self.kept.state / "diffs" / f"{ticket}-{hashlib.sha1(' '.join(specs).encode()).hexdigest()[:8]}.html"
        if out.exists():
            return out, 200, ""
        out.parent.mkdir(parents=True, exist_ok=True)
        said = self.run_diffview([*specs, "-o", str(out), "--no-auto-summary", "--title", f"{ticket} · diff"], code)
        if out.exists():
            return out, 200, ""
        why = f"diffview {' '.join(specs)} {said or 'wrote no page'}"
        print(f"rendering {ticket}'s diff: {why}", file=sys.stderr, flush=True)
        return None, 502, why

    def run_diffview(self, args: list[str], cwd: Path) -> str:
        """How the run failed, empty where it did not."""
        try:
            run = subprocess.run([str(self.sources.bin / "diffview"), *args], cwd=cwd, capture_output=True, text=True, check=False, timeout=300, env=git_env())
        except subprocess.TimeoutExpired:
            return "took over 300 s"
        return f"failed: {run.stderr.strip()[-500:]}" if run.returncode else ""

    def trellis(self, name: str) -> Path | None:
        """A cached file is checked on every use, and one that fails stays put: it is refused, never fetched over."""
        cache = Path(os.environ.get("XDG_CACHE_HOME") or self.sources.home / ".cache") / "container-hub" / f"trellis-{TRELLIS_VERSION}"
        path = cache / name
        if path.is_file():
            if hashlib.sha256(path.read_bytes()).hexdigest() != TRELLIS[name]:
                raise OSError(f"{path} does not match its pinned sha256; delete it to fetch it again")
        else:
            cache.mkdir(parents=True, exist_ok=True)
            # curl rather than urllib: uv's Python finds no CA bundle on NixOS
            run = subprocess.run(["curl", "-fsSL", "--max-time", "30", TRELLIS_URL + name], capture_output=True, check=False)
            body = run.stdout
            if run.returncode != 0:
                raise OSError(f"curl {TRELLIS_URL}{name}: {run.stderr.decode(errors='replace').strip()}")
            if hashlib.sha256(body).hexdigest() != TRELLIS[name]:
                raise OSError(f"{TRELLIS_URL}{name} does not match the pinned sha256")
            tmp = path.with_name(f"{name}.{os.getpid()}.{threading.get_ident()}.tmp")  # its own, as two hubs may fetch at once
            tmp.write_bytes(body)
            os.replace(tmp, path)
        return path

    def current(self, page: bytes) -> bytes:
        """A page as it runs the code on disk: a diffview page carries the template it was rendered with in its file."""
        return (self.diffview.on_current_template(page) if self.diffview else None) or page


def renders_with(dest: str | None, path: Path) -> bool:
    """Whether a request of the kind `dest` (its Sec-Fetch-Dest) may load `path` where it is served "rendered"
    (serving). One that names no kind comes from no browser (curl, a local tool), which runs on the machine already. A
    file is typed as it goes out: a directory is the page its address serves, its index.html or its listing, and a
    markdown file the page it is rendered to."""
    if dest is None:
        return True
    page = path.is_dir() or path.suffix in MARKDOWN_SUFFIXES
    kind = "text/html" if page else mimetypes.guess_type(path.name)[0] or ""
    return dest in RENDERS and re.fullmatch(RENDERS[dest], kind) is not None


def content_type(path: Path, body: bytes) -> str:
    """Text a browser would download (TOML, YAML, Nix, shell) goes out as plain text, for the pane to show. Text in UTF-8
    says so: a browser takes text that names no encoding for windows-1252."""
    guessed = mimetypes.guess_type(path.name)[0]
    if guessed and INLINE.fullmatch(guessed) and guessed not in ("text/plain", "text/css", "text/javascript"):
        return guessed
    try:
        body.decode()
    except UnicodeDecodeError:
        return guessed or "application/octet-stream"
    return f"{guessed if guessed and INLINE.fullmatch(guessed) else 'text/plain'}; charset=utf-8"


def html_type(page: bytes) -> str:
    """The type of an HTML page, naming its encoding where it is UTF-8 and the page itself names none, for the browser to
    read it by, as content_type does."""
    if NAMES_CHARSET.search(page[:1024]):  # as far as a browser looks for it
        return "text/html"
    try:
        page.decode()
    except UnicodeDecodeError:
        return "text/html"
    return "text/html; charset=utf-8"


@lru_cache(maxsize=16)
def gzipped_json(body: bytes) -> bytes:
    """An answer of the API, gzipped once: a hub tab asks for the rail's index and a unit's details again at every
    event, mostly unchanged, and compressing the index was half of its answer's time."""
    return gzip.compress(body, 6, mtime=0)


def stream_headers(origin: str | None, mine: tuple[str, ...]) -> dict[str, str]:
    """An event stream's headers to a page at `origin`. The hub tab hears its streams from the port's other name, another
    origin to the browser, which lets a page read them only where they name it."""
    return {"Content-Type": "text/event-stream", "Cache-Control": "no-store", **({"Access-Control-Allow-Origin": origin} if origin in mine else {})}


def takes_gzip(accepted: str | None) -> bool:
    """Whether an Accept-Encoding takes gzip: named, or as *, and not at q=0."""
    for coding in (accepted or "").split(","):
        name, _, params = coding.partition(";")
        if name.strip().lower() in ("gzip", "*"):
            return not re.fullmatch(r"\s*q\s*=\s*0(\.0*)?\s*", params)
    return False


def house_font(name: str) -> tuple[int, bytes, str]:
    """The answer to a request for one of the house fonts' files: its status, its body and its type."""
    font = FONTS / name
    if not re.fullmatch(r"[\w-]+\.(css|woff2)", name) or not font.is_file():
        return 404, b"no such house font", "text/plain"
    return 200, font.read_bytes(), "text/css; charset=utf-8" if font.suffix == ".css" else "font/woff2"


def markdown_page(path: Path, body: bytes) -> bytes:
    """A markdown file as a page in the house style: its frontmatter as the YAML it is, then its text rendered,
    titled by its first heading, with a button and the key y that copy the file as written. Raw HTML in it shows as
    text, since a page served here can act on the hub tab."""
    text = body.decode(errors="replace")
    front = re.match(r"---\n(.*?)\n---\n", text, re.S)
    tokens = MARKDOWN.parse(text[front.end():] if front else text)
    title = next((tokens[i + 1].content for i, t in enumerate(tokens) if t.type == "heading_open" and t.tag == "h1"), path.name)
    parts = {"TITLE": html.escape(title),
             "SOURCE": json.dumps(text).replace("<", "\\u003c"),  # no text in the file ends its script element
             "BODY": (f'<pre class="front">{html.escape(front.group(1))}</pre>\n' if front else "")
             + MARKDOWN.renderer.render(tokens, MARKDOWN.options, {})}
    return re.sub(r"__(TITLE|SOURCE|BODY)__", lambda m: parts[m[1]], MARKDOWN_PAGE).encode()


def framing_refusal(url: str, tab: str) -> str | None:
    """Why a page on another origin refuses to be framed in the hub tab at origin `tab`, read off the headers it
    answers with, since the browser tells the tab nothing of a frame it refused. None where it allows framing, and
    where it does not answer at all: a server not up yet is framed, and shows once it is opened again."""
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        return "a frame shows only a page at an http or https address"
    try:  # curl rather than urllib: uv's Python finds no CA bundle on NixOS; -g: brackets in a URL are its own, no range to fetch
        run = subprocess.run(["curl", "-sS", "-g", "-L", "--max-redirs", "5", "--max-time", "4", "-o", os.devnull, "-D", "-", url],
                             capture_output=True, text=True, errors="replace", check=False, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    # a block of headers per response, a redirect's before the page's own
    last = next((b for b in reversed(re.split(r"\r?\n\r?\n", run.stdout.strip())) if b.startswith("HTTP/")), "")
    fields = [(k.strip().lower(), v.strip()) for k, _, v in (line.partition(":") for line in last.splitlines()[1:])]
    ancestors = [d.split()[1:] for k, v in fields if k == "content-security-policy"
                 for d in re.split(r"[;,]", v) if d.split()[:1] and d.split()[0].lower() == "frame-ancestors"]
    if ancestors:  # where a page sets frame-ancestors, the browser ignores its X-Frame-Options
        shut = next((s for s in ancestors if not any(admits_hub(x, tab) for x in s)), None)
        return None if shut is None else f"its Content-Security-Policy has frame-ancestors {' '.join(shut) or "'none'"}"
    options = [v for k, v in fields if k == "x-frame-options"]
    refuses = {o.strip().lower() for v in options for o in v.split(",")} & {"deny", "sameorigin"}
    return f"its X-Frame-Options is {', '.join(options)}" if refuses else None


def admits_hub(source: str, tab: str) -> bool:
    """A frame-ancestors source the hub tab's origin `tab` matches. Read loosely where CSP is strict: a source with no
    scheme counts whatever the page's own scheme, an http one counts for https too, and a path never narrows it."""
    source, parts = source.lower(), urllib.parse.urlsplit(tab)
    if source in ("*", "http:", f"{parts.scheme}:"):
        return True
    if not (found := ANCESTOR.fullmatch(source)) or found["scheme"] not in (None, "http", parts.scheme):
        return False
    source_port = found["port"] or DEFAULT_PORTS.get(found["scheme"] or parts.scheme)
    tab_port = str(parts.port or DEFAULT_PORTS[parts.scheme])
    host = found["host"]
    named = parts.hostname.endswith(host[1:]) if host.startswith("*.") else parts.hostname == host  # *.a.b: any name under a.b
    return named and source_port in ("*", tab_port)


def listing(directory: Path) -> bytes:
    """Every page under a directory, linked relative to it, so a directory's address is somewhere to start."""
    pages = sorted(directory.rglob("*.html"))
    rows = "".join(f'<li><a href="{urllib.parse.quote(str(p.relative_to(directory)))}">{html.escape(str(p.relative_to(directory)))}</a></li>'
                   for p in pages) or "<li>no pages here yet</li>"
    return LISTING.replace("__TITLE__", html.escape(directory.name)).replace("__HEAD__", html.escape(str(directory))).replace("__ROWS__", rows).encode()


def code_ranges(tracker: Tracker, ticket: str) -> list[str]:
    """The `code@` ranges a ticket's `diff:` field records. Its `agent@` ranges are left out: on a worker's branch
    they hold its report and its show files, which are pages of their own."""
    return [r for r in tracker.tickets.get(ticket, {}).get("diff") or [] if r.startswith("code@")]


def with_links_caught(page: bytes) -> bytes:
    at = FIRST.match(page).end()
    return page[:at] + CATCH_LINKS + page[at:]


def local_time(at: float) -> str:
    """A time a page names, in UTC as served, which LOCAL_TIMES puts in the reader's clock, with its date where that
    is not today: a host can be down for days."""
    return f'<time data-at="{at}">{datetime.fromtimestamp(at, UTC):%Y-%m-%d %H:%M} UTC</time>'


def unreachable_page(host: str, read: float | None, why: str, slow: bool) -> bytes:
    """What a page of a peer that does not answer shows in its place: that it does not, or answers too slowly, and
    when the relay last read it, in the reader's own clock. The hub tab knows it by its `hub-unreachable` meta, and
    loads it again once the peer answers."""
    when = (f"The hub last read {html.escape(host)} at {local_time(read)}." if read else f"The hub has not read {html.escape(host)} yet.")
    return (UNREACHABLE_PAGE.replace("__SILENT__", html.escape(silent(host, slow))).replace("__HOST__", html.escape(host))
            .replace("__WHEN__", when).replace("__WHY__", html.escape(why)).encode())


def fork_line(directory: Path) -> bytes:
    """The line a fork's session page opens with, where `directory` is a fork's: a link to the page of the session it
    forks, as this host keeps the copy of it, which the hub tab follows to that session's unit."""
    try:
        said = json.loads((directory / FORK_RECORD).read_text())
        forked, host, session = Path(said["page"]), str(said["host"]), str(said["session"])
    except (OSError, ValueError, KeyError, TypeError):
        return b""
    title = session_title(forked) if forked.is_dir() else None
    return (f'<p class="handoffs" id="forked-from"><span class="handoff"><span class="v-meta">forks</span> '
            f'<a href="{html.escape((forked / "index.html").as_uri())}" title="{html.escape(session)}">{html.escape(title or f"session {session[:8]}")}</a> '
            f'<span class="v-meta">of {html.escape(host)}</span></span></p>').encode()


def banner(text: str) -> bytes:
    """A line over a page the hub serves other than as it is on disk, saying how; `text` is HTML."""
    return f'<div style="font:12px/1.6 monospace;padding:2px 10px;background:light-dark(#e8d9b5, #3a2f22);color:light-dark(#3b2f20, #ede3d2)">{text}</div>'.encode()


def after_body(page: bytes, put: bytes) -> bytes:
    return re.sub(rb"(<body[^>]*>)", lambda m: m.group(1) + put, page, count=1)


def review_badge(page: bytes) -> bytes:
    """A page as a review hub serves it: with a badge over its bottom left corner, which clicks pass through, saying
    what the hub will not do. Put after all of the page rather than inside its <body>, which a page may leave out; a
    browser takes it into the body."""
    badge = ('<div style="position:fixed;bottom:0;left:0;z-index:2147483647;pointer-events:none;'
             'font:600 11px/1.8 monospace;padding:0 12px;border-radius:0 6px 0 0;background:#b8432f;color:#fff8ee">'
             'review hub: acts on no session</div>').encode()
    return page + badge  # after the page's own end, which a browser parses into its body all the same


def copy_banner(host: str, at: float | None) -> bytes:
    when = local_time(at) if at else "a time it did not record"
    return banner(f"{html.escape(host)} does not answer; this is its copy, as this host last pulled it at {when}") + LOCAL_TIMES.encode()
