"""The server: the routes and their guards, the event streams, the rounds of the disk watch, and the hub they are all of."""

import contextlib
import gzip
import hashlib
import http.client
import json
import os
import queue
import re
import secrets
import select
import shlex
import socket
import sys
import textwrap
import threading
import time
import urllib.parse
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Callable, Protocol

from .mx_programs import Programs
from .disk_watch import (
    Disk, GONE, IN_CLOSE_WRITE, IN_DELETE, IN_DELETE_SELF, IN_IGNORED, IN_MOVED_TO, IN_MOVE_SELF, IN_Q_OVERFLOW, Inotify,
)
from .hub_state import Kept, REVIEW_SAYS
from .session.facts import Sources
from .pages import Pages, STAND_IN, expanded
from .session.ownership import Owner
from .other_hubs import Peers, RELAY, SILENT_STREAM, SLOW_STREAM, drain_relay, kept_read, posted_units, relayed_location, silent
from .session.panes import DROP_LIMIT, Panes
from .session.handoff import Handoff
from .session.start import Starts
from .session.transfer import Moves
from .user_queue.ranking import Queue, with_set_aside
from .user_queue.actions import Acts, later_times
from .units import READING, Units, disk_event
from .session.search import Search
from .reports import Reports
from .landscape import Landscape
from .drain import Drain
from .file_responses import (
    FONTS, MARKDOWN_SUFFIXES, Serving, TEXT, TOKENS, TRELLIS, TRELLIS_PATH, TRELLIS_VERSION, after_body, banner,
    content_type, copy_banner, fork_line, gzipped_json, house_font, html_type, listing, markdown_page, renders_with,
    review_badge, stream_headers, takes_gzip, unreachable_page, with_links_caught,
)
from .translation import DIFFVIEW, DRAIN_CODE, Script, for_script_element, sources


@dataclass(frozen=True)
class Settings:
    """What a hub is made from: its arguments, each read, checked and resolved (`container-hub --help`)."""
    state: Path
    url: str
    """The hub tab's address on this host (--url), with no trailing slash."""
    tailnet: str
    """Where `tailscale serve` puts the hub's port (--tailnet), as an origin; empty where it puts none."""
    port: int | None
    """The loopback port the hub listens on (--port); None where it has its socket alone."""
    host: str
    peers: dict[str, Path]
    """The other hosts' hubs, by host name: the socket each is reached at."""
    copies: Path
    tmux_socket: Path | None
    """None for tmux's default server."""
    clear_wait: float
    start_wait: float
    keepalive: float
    pull: str
    agent_hours: str
    sort_purposes: str
    judgments: Path | None
    rank: str
    lifelog: tuple[str, ...]
    """The command that runs lifelog, which `sql --json <query>` follows; empty where this hub lists no life items."""
    drain: tuple[str, ...]
    """The command that is the drain; empty where this hub follows none."""
    review: bool

    @property
    def tab_origins(self) -> tuple[str, ...]:
        """Every address a browser on this host may have the hub's tab at, the one to open it at first."""
        loopback = () if self.port is None else (f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}")
        return tuple(dict.fromkeys(filter(None, (*loopback, self.url, self.tailnet))))


class RunningCode(Protocol):
    """The code this process runs, as whoever started it knows it."""
    files: tuple[Path, ...]

    def changed(self) -> bool:
        """Whether what is on disk now is to run in its place."""


IMMUTABLE = "public, max-age=31536000, immutable"

ONE_ADDRESS = "https://hub.mwolf.dev"
"""The page that opens whichever hub is up (`container-hub-address`), which reads /.health to tell one that answers."""


def health(hub) -> dict:
    lead = hub.programs.leading.heard()
    return {"saves": hub.programs.diffview is not None, "lead": {"number": lead.number, "machine": lead.name}, "origins": hub.tab_origins, "url": hub.serving.url}


@dataclass(frozen=True)
class Route:
    """An address the hub answers at, and what it asks of a request there before it answers."""
    method: str
    """GET, POST, or * for either."""
    address: str
    """As --help shows it. A <part> stands for the rest of the path, which the request's `rest` holds: every path that
    starts as the address does up to it is this route's. A ?query is what the route reads of the query."""
    answer: Callable[["Handler"], tuple[int, Any] | None]
    """The status and the JSON it answers, or None where it sent its answer itself."""
    doc: str = ""
    """What --help says of it; a route it does not list has none."""
    token: bool = False
    """A write that wants the hub tab's X-Hub-Token: it acts in a session's terminal, or saves what it is given."""
    tool: Callable[["Handler"], bool] | None = None
    """For a route only a local tool asks, whether the request is one's; the relay carries it to no peer."""
    unforked: bool = False
    """A write into a session, which the relay carries to no peer's session forked here."""
    guarded: bool = True
    """A POST is refused as write_refused says; the relay guards the path it carries instead."""
    review: bool = False
    """A write of a mark of the user's to the hub's own state alone, which a review hub keeps in its copy of it."""


def local_tool(h: "Handler") -> bool:
    """A local tool on the socket, to which `tailscale serve` forwards no request of a page's."""
    return h.on_socket() and top_level(h.headers) and not h.headers.get("X-Forwarded-Host")


def no_page(h: "Handler") -> bool:
    """Sent by no page: a page in the hub tab must not widen what it can read."""
    return not h.headers.get("Origin")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # Chromium revalidates by an ETag only on an HTTP/1.1 response

    @property
    def hub(self) -> "Hub":
        return self.server.hub

    def log_message(self, *_):
        pass

    def send_response(self, code: int, message: str | None = None) -> None:
        """One request to a connection: an event stream sends no length that would end it, so each answer closes its
        connection."""
        with self.hub.answered:  # its work is done: what is left is for the client to read
            self.hub.working.discard(self)
            self.hub.answered.notify_all()
        super().send_response(code, message)
        self.send_header("Connection", "close")
        self.send_header("X-Content-Type-Options", "nosniff")  # a page loads no file as a script or stylesheet it is not

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError):  # the client went before its answer: a relay done waiting, a tab closed
            self.close_connection = True
        finally:
            with self.hub.answered:
                self.hub.answering.discard(self)
                self.hub.working.discard(self)
                self.hub.answered.notify_all()

    def send(self, code: int, body: bytes, ctype: str, headers: dict | None = None) -> None:
        """A GET answered 200 carries its body's hash as its ETag, and the browser keeps it but asks again on every use:
        a body unchanged since it last had it is a 304, any change a new body. Text goes gzipped to a client that
        takes it. The event streams answer by hand, neither cached nor compressed."""
        if self.hub.kept.review and ctype.startswith("text/html") and body:
            body = review_badge(body)
        kept = code == 200 and self.command == "GET"
        headers = {"Cache-Control": "no-cache" if kept else "no-store", **(headers or {})}
        if kept:
            headers["ETag"] = f'W/"{hashlib.sha256(body).hexdigest()[:32]}"'
            if headers["ETag"] in re.split(r"\s*,\s*", self.headers.get("If-None-Match") or ""):
                code, body = 304, b""
        if TEXT.match(ctype):
            headers["Vary"] = "Accept-Encoding"
            if body and takes_gzip(self.headers.get("Accept-Encoding")):
                zipped = gzipped_json(body) if ctype == "application/json" else gzip.compress(body, 6, mtime=0)
                body, headers["Content-Encoding"] = zipped, "gzip"
        self.send_response(code)
        if code != 304:
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def send_page(self, page: bytes, ctype: str = "text/html; charset=utf-8") -> None:
        """A page the hub tab may frame."""
        ctype = html_type(page) if ctype == "text/html" else ctype
        self.send(200, with_links_caught(page), ctype)

    def send_json(self, obj, code: int = 200, headers: dict | None = None) -> None:
        self.send(code, json.dumps(obj).encode(), "application/json", headers)

    def send_file(self, path: Path) -> None:
        # a shared directory with no index.html lists its pages
        if path.is_dir() and not (path / "index.html").is_file() and any(path.is_relative_to(d) for d in self.hub.serving.shared):
            return self.send_page(listing(path))
        if path.is_dir():
            path = path / "index.html"
        if not path.is_file():
            if found := self.hub.serving.retired(path):
                name, body, sha = found
                ctype = content_type(name, body)
                if name.suffix in MARKDOWN_SUFFIXES:
                    body, ctype = markdown_page(name, body), "text/html"
                if ctype == "text/html":
                    return self.send_page(after_body(self.hub.serving.current(body), banner(f"retired in {sha}; shown from the agent repo's history")), ctype)
                return self.send(200, body, ctype)
            return self.send(404, f"{path} does not exist".encode(), "text/plain")
        body = path.read_bytes()
        ctype = content_type(path, body)
        if path.suffix in MARKDOWN_SUFFIXES:
            return self.send_page(markdown_page(path, body), "text/html; charset=utf-8")
        if ctype == "text/html" and path.name == "index.html" and (line := fork_line(path.parent)):
            # a fork's page opens with a link to the forked session's page, under its heading where it has one
            body = body.replace(b"</h1>", b"</h1>" + line, 1) if b"</h1>" in body else after_body(body, line)
        if ctype == "text/html":
            return self.send_page(self.hub.serving.current(body), ctype)
        self.send(200, body, ctype)

    def on_socket(self) -> bool:
        return self.server.address_family == socket.AF_UNIX

    def local(self) -> bool:
        """A web page can point a name it owns at 127.0.0.1, so on the port only the Host headers of the hub's own
        origins are answered: a page cannot send another name's. Nothing a page names reaches the socket: only this
        user's processes and tailscaled open it."""
        if self.on_socket():
            return True
        return (self.headers.get("Host") or "").lower() in {urllib.parse.urlsplit(o).netloc for o in self.mine()}

    def mine(self) -> tuple[str, ...]:
        """The origins a page of the hub's own sends from over this connection. On the port, they are its two names
        and its --tailnet. On the socket, it is the address `tailscale serve` was asked at, as tailscaled forwards it,
        and none for a local tool. X-Forwarded-Host counts on the socket alone, since on the port a page that pointed
        a name at 127.0.0.1 can send one too."""
        if not self.on_socket():
            port = self.server.server_address[1]
            return f"http://127.0.0.1:{port}", f"http://localhost:{port}", *([self.hub.tailnet] if self.hub.tailnet else [])
        host = self.headers.get("X-Forwarded-Host")
        return (f"{self.headers.get('X-Forwarded-Proto') or 'http'}://{host}",) if host else ()

    def origins(self) -> tuple[str, ...]:
        """Every origin a URL of this hub may carry for this request, the hub tab's that sent it first, and the hub's
        --url last."""
        mine, sent = self.mine(), self.headers.get("Origin")
        home = urllib.parse.urlunsplit(urllib.parse.urlsplit(self.hub.serving.url)[:2] + ("", "", ""))
        return tuple(dict.fromkeys([*([sent] if sent in mine else []), *mine, home]))

    def own_origin(self) -> bool:
        """Sent by no page, or by one of the hub's own, since a page on another site can POST to the hub all the same."""
        return self.headers.get("Origin") in (None, *self.mine())

    def do_GET(self):
        self.answer(urllib.parse.urlsplit(self.path).path)

    def do_POST(self):
        self.answer(urllib.parse.unquote(urllib.parse.urlsplit(self.path).path))

    def answer(self, path: str) -> None:
        """A request answered by the route its path takes (ROUTES). A route that raises KeyError, ValueError or
        TypeError answers 400, a request it could not read; one that raises OSError answers 500, the hub's disk
        failing it."""
        if not self.local():
            self.skip_body()
            return self.send(403, b"forbidden", "text/plain")
        found, self.rest = route(self.command, path) or (None, "")
        with self.hub.answered:
            self.hub.answering.add(self)
            if not path.startswith(RELAY):  # a relay is a peer's work, which goes on there
                self.hub.working.add(self)
        if self.command == "POST" and (not found or found.guarded) and self.write_refused(path):
            return
        if not found:
            self.skip_body()
            return self.send(404, b"not found", "text/plain") if self.command == "GET" else self.send_json({"error": "no such route"}, 404)
        if found.tool and not found.tool(self):
            return self.tool_only(found)
        try:
            said = found.answer(self)
        except (KeyError, ValueError, TypeError) as e:
            said = 400, {"error": f"{type(e).__name__}: {e}"}
        except OSError as e:  # the hub's own disk failed it, a file it keeps unreadable or a write refused
            said = 500, {"error": f"{type(e).__name__}: {e}"}
        if said:
            self.send_json(said[1], said[0])

    def tool_only(self, refused: Route) -> None:
        self.skip_body()
        self.send_json({"error": f"only a local tool asks {refused.address}"}, 403)

    def skip_body(self) -> None:
        """A request refused unread has its body read all the same: a hub that closes on unread bytes resets the
        connection, and a client still sending them gets a broken pipe in place of the answer. One announced over a
        mebibyte is refused for its size, unread."""
        size = int(self.headers.get("Content-Length") or 0)
        if not 0 < size <= 1 << 20:
            return
        self.connection.settimeout(5)  # the backstop for a client that announces a body and never sends it
        try:
            self.rfile.read(size)
        except OSError:
            pass
        finally:
            self.connection.settimeout(None)

    def json(self, as_posted: bool = False):
        """What was posted, its "unit" the one it names now but for `as_posted`."""
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        return body if as_posted else self.hub.pages.addressed(body)

    def query(self) -> dict[str, list[str]]:
        return urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)

    def tab(self) -> None:
        raw = self.hub.tab_page()
        tab = raw.decode().replace('"__RESTART__"', json.dumps(restart_command())).replace('"__CODE__"', json.dumps(self.hub.tab_version(raw)))
        tab = tab.replace("__TOKEN__", self.hub.kept.token if top_level(self.headers) else "").replace("__TRELLIS__", TRELLIS_PATH)
        self.send(200, tab.encode(), "text/html; charset=utf-8")

    def trellis(self) -> None:
        if self.rest not in TRELLIS:
            return self.send(404, b"not found", "text/plain")
        try:
            body = (file := self.hub.serving.trellis(self.rest)).read_bytes()
            self.send(200, body, content_type(file, body), {"Cache-Control": IMMUTABLE})
        except OSError as e:
            print(f"trellis {self.rest}: {e}", file=sys.stderr, flush=True)
            self.send(502, f"trellis could not be served: {e}".encode(), "text/plain")

    def house_tokens(self) -> None:
        self.send(200, self.hub.programs.house_css.house_tokens().encode(), "text/css; charset=utf-8")

    def drawing(self) -> None:
        try:
            self.send(200, self.hub.landscape.drawn.read_bytes(), "application/json")
        except FileNotFoundError:
            self.send_json(None, 404)

    def stand_in(self) -> None:
        view = self.hub.units.serve_unit(self.hub.pages.current(urllib.parse.unquote(self.rest)))
        if view is READING:
            return self.send(503, b"reading unit", "text/plain")
        self.send_page(self.hub.serving.stand_in_page(view)) if view else self.send(404, b"no such unit", "text/plain")

    def diff(self) -> None:
        query = self.query()
        page, status, why = self.hub.serving.render_diff(Path(query.get("tracker", [""])[0]), query.get("ticket", [""])[0])
        if not page:
            return self.send(status, why.encode(), "text/plain; charset=utf-8")
        self.send(302, b"", "text/plain", {"Location": "/f" + urllib.parse.quote(str(page))})

    def file(self) -> None:
        parts = urllib.parse.urlsplit(self.path)
        target = Path(urllib.parse.unquote(parts.path.removeprefix("/f"))).resolve()
        how, dest = self.hub.serving.serving(target), self.headers.get("Sec-Fetch-Dest")
        if not how or (how == "rendered" and not renders_with(dest, target)):
            only = "" if not how or dest == "document" else " but as what a page renders with, never to a script"
            return self.send(403, f"the hub does not serve {target}{only}".encode(), "text/plain; charset=utf-8")
        if self.hub.programs.diffview and (page := self.hub.programs.diffview.page_beside(target, TOLD)) and page.is_file():
            self.hub.followed.follow(page)
        if self.hub.programs.diffview and (page := self.hub.programs.diffview.page_beside(target, (".watch.json",))) and page.is_file():
            return self.send_json(self.hub.programs.diffview.watch_record(page))  # with whether its watcher still runs
        if not target.exists() and self.hub.programs.diffview and self.hub.programs.diffview.is_beside_page(target):
            return self.send(200, b"null", "application/json")  # nothing saved beside the page yet
        if target.is_dir() and not parts.path.endswith("/"):  # the pages in it link relative to it
            return self.send(301, b"", "text/plain", {"Location": parts.path + "/" + (f"?{parts.query}" if parts.query else "")})
        self.send_file(target)

    def save(self) -> tuple[int, dict] | None:
        """A diffview page's write beside it: its state, or a request for its summary again."""
        if not self.hub.programs.diffview:
            return 404, {"error": "no such route"}
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        target = Path("/" + self.rest).resolve()
        if self.hub.serving.servable(target) and self.hub.programs.diffview.is_beside_page(target, (".summary.json",)):
            page = self.hub.programs.diffview.page_beside(target)
            if self.hub.programs.diffview.request_summary(page) or self.hub.programs.diffview.retry_summary(page):
                return self.send(204, b"", "text/plain")
            return self.send(409, b"this page has a summary, and no diffview watcher runs to write it again", "text/plain")
        if not self.hub.serving.servable(target) or not self.hub.programs.diffview.is_state_file(target):
            return self.send(403, b"forbidden", "text/plain")
        code, body = self.hub.programs.diffview.write_state(target, raw)
        self.send(code, body, "application/json" if code == 409 else "text/plain")

    def drop(self) -> tuple[int, dict]:
        query, size = self.query(), int(self.headers.get("Content-Length") or 0)
        if size > DROP_LIMIT:
            return 413, {"error": f"over {DROP_LIMIT // 2**20} MB; give the session its path instead"}
        unit = query.get("unit", [None])[0]
        return self.hub.panes.drop(unit and self.hub.pages.current(unit), query.get("name", [""])[0], self.rfile.read(size))

    def stream(self, pages: bool = False) -> None:
        """A listener goes the moment its tab closes rather than at the next write that fails. One to the pages' events
        alone is no listener of the disk watch's, which reads the disk only while a hub tab listens."""
        q: queue.Queue = queue.Queue()
        if pages:
            with self.hub.kept.lock:
                self.hub.kept.page_listeners.append(q)
        else:
            if (digest := self.hub.units.last_digest) is not None:
                self.hub.kept.seen_by[q] = [digest]
            self.hub.kept.join(q)
        try:
            self.begin_stream()
            self.wfile.write(b"retry: 1000\n: connected\n\n" + f"data: {json.dumps(self.hub.code_versions())}\n\n".encode())  # a dropped stream is back within a second
            self.wfile.flush()
            told = time.monotonic()
            while not self.peer_gone():
                try:
                    self.wfile.write(f"data: {json.dumps(q.get(timeout=1))}\n\n".encode())
                except queue.Empty:
                    if time.monotonic() - told < self.hub.keepalive:
                        continue
                    self.wfile.write(keepalive())
                told = time.monotonic()
                self.wfile.flush()
        except OSError:
            pass
        finally:
            with self.hub.kept.lock:
                (self.hub.kept.page_listeners if pages else self.hub.kept.listeners).remove(q)

    def relay(self) -> None:
        """A request under /h/<host>/, carried to that host's hub as the same request to its own path. This hub's
        guards go first, as they would on its own routes; the peer then sees what a page of this hub's origin sent
        through `tailscale serve`, with the peer's token in place of this hub's."""
        method, parts = self.command, urllib.parse.urlsplit(self.path)
        host, _, rest = parts.path.removeprefix(RELAY).partition("/")
        host, path = urllib.parse.unquote(host), "/" + rest
        asked = urllib.parse.unquote(path)
        carried = (route(method, asked) or (None,))[0]
        if host not in self.hub.peers.sockets:
            return self.send(404, f"this hub relays no host {host}".encode(), "text/plain")
        if path == "/" or path.startswith("/u/"):  # the peer's own hub tab: this one shows its units
            tab = f"/u/{urllib.parse.quote(host)}/{path.removeprefix('/u/')}" if path.startswith("/u/") else "/"
            return self.send(302, b"", "text/plain", {"Location": tab})
        if carried and carried.tool:  # this hub's to know, and local tools' to ask
            return self.tool_only(carried)
        body = None
        if method == "POST":
            if self.write_refused(asked):
                return
            if asked == "/api/queue":
                code, said = self.hub.acts.on_peer(host, self.json())
                if code == 200:
                    self.hub.peers.ask_after_write(host, ())
                return self.send_json(said, code)
            if self.hub.kept.review:
                self.skip_body()
                return self.send_json({"error": REVIEW_SAYS}, 403)
            size = int(self.headers.get("Content-Length") or 0)
            if size > DROP_LIMIT:  # the relay holds a body whole, so every one it carries has the drop's limit
                return self.send_json({"error": f"over {DROP_LIMIT // 2**20} MB; give the session its path instead"}, 413)
            body = self.rfile.read(size)
            if carried and carried.unforked and (why := self.hub.owner.relayed_refusal(host, body)):
                return self.send_json({"error": why}, 409)
        tab = urllib.parse.urlsplit(self.origins()[0])
        headers = {"X-Forwarded-Host": tab.netloc, "X-Forwarded-Proto": tab.scheme,
                   **{k: v for k in ("Origin", "Content-Type", "Accept", "Sec-Fetch-Dest") if (v := self.headers.get(k))}}
        if asked in ("/events", "/events/pages"):
            return self.relay_stream(host, asked, headers)
        if method == "GET" and not kept_read(asked) and (tag := self.headers.get("If-None-Match")):
            headers["If-None-Match"] = tag
        target = path + (f"?{parts.query}" if parts.query else "")
        if method == "GET" and kept_read(asked):
            code, said = self.hub.relay_kept_answer(host, asked, target, headers)
            return self.send_json(said, code)
        tokened = bool(carried and carried.token)
        if method == "GET" and asked == "/api/sessions" and (failed := self.hub.peers.failed.get(host)):
            return self.unreachable(host, asked, method, failed[0], failed[1])
        wait = self.hub.peers.wait_for(host, method, asked)
        try:
            for again in (False, True):
                if tokened:
                    headers["X-Hub-Token"] = self.hub.peers.peer_token(host, again)
                status, got, answer = (self.hub.peers.peer_get(host, target, headers, wait) if method == "GET" else
                                       self.hub.peers.peer_request(host, method, target, headers, body, wait))
                if not (tokened and status == 403):  # a token the peer made anew since it was asked
                    break
        except (OSError, http.client.HTTPException, ValueError, KeyError, EOFError) as e:
            return self.unreachable(host, asked, method, e, wait)
        if status == 304:  # the browser holds the body
            return self.not_modified(got)
        if method == "POST" and status == 200 and asked != "/api/visit":
            self.hub.peers.ask_after_write(host, posted_units(body), headers)
        extra = {k: v for k in ("Cache-Control",) if (v := got.get(k))}
        if location := got.get("Location"):
            extra["Location"] = relayed_location(host, location)
        self.send(status, answer, got.get("Content-Type") or "application/octet-stream", extra)

    def not_modified(self, got: http.client.HTTPMessage) -> None:
        self.send_response(304)
        for name in ("ETag", "Cache-Control", "Vary"):
            if value := got.get(name):
                self.send_header(name, value)
        self.end_headers()

    def unreachable(self, host: str, path: str, method: str, failed: Exception, wait: float) -> None:
        """A peer that does not answer (kept reads are answered by relay_kept_answer): /api/sessions and /f/ are served
        from local copies where present; anything else is refused, saying so, slow or gone as Peers.failure tells."""
        is_slow, why, said = self.hub.peers.failure(host, failed, wait)
        if method == "GET" and path == "/api/sessions" and (c := self.hub.owner.copy_of(host)):
            return self.send_json({**self.hub.search.copied_sessions(c), "unreachable": {"at": c.at, "why": said, "slow": is_slow}})
        if method == "GET" and path.startswith("/f/") and (local := self.hub.owner.copy_of_path(host, path.removeprefix("/f"))) and local.exists():
            return self.send_copy(host, local)
        if method == "POST" or path.startswith("/api/"):
            return self.send_json({"error": said, "unreachable": {"at": None, "why": said, "slow": is_slow}}, 502)
        if self.headers.get("Sec-Fetch-Dest") in ("document", "iframe", "frame"):  # a page, in the tab or a tab of its own
            read = self.hub.peers.last_reads(host).get("/api/hub", {}).get("at")
            return self.send(502, with_links_caught(unreachable_page(host, read, why, is_slow)), "text/html; charset=utf-8")
        self.send(502, f"{said}; its pages show once it does".encode(), "text/plain; charset=utf-8")

    def send_copy(self, host: str, local: Path) -> None:
        """A file of a session page directory of a host that does not answer, from this host's copy of it; a page says
        so above it."""
        if local.is_dir() and not self.path.split("?")[0].endswith("/"):  # the pages in it link relative to it
            return self.send(301, b"", "text/plain", {"Location": self.path.split("?")[0] + "/"})
        if local.is_dir():
            local = local / "index.html"
        if not local.is_file():
            return self.send(404, f"{host}'s copy holds no {local.name}".encode(), "text/plain")
        body = local.read_bytes()
        ctype = content_type(local, body)
        if ctype != "text/html":
            return self.send(200, body, ctype)
        at = c.at if (c := self.hub.owner.copy_of(host)) else None
        self.send_page(after_body(self.hub.serving.current(body), copy_banner(host, at)))

    def begin_stream(self) -> None:
        """Send an event stream's head: it ends only with the client, so no restart waits for it."""
        with self.hub.answered:
            self.hub.answering.discard(self)
        self.send_response(200)
        for name, value in stream_headers(self.headers.get("Origin"), self.mine()).items():
            self.send_header(name, value)
        self.end_headers()

    def relay_stream(self, host: str, path: str, headers: dict[str, str]) -> None:
        """The peer's event stream, after an event of the relay's own: {"type": "reached"} once the peer answers, or
        {"type": "unreachable"} where it does not, and the stream ends there, to be opened again in 5 seconds. A peer
        that falls silent for SLOW_STREAM is said to be slow in one such event, and the stream goes on. The
        stream ends with the peer's, and a hub tab's EventSource opens it again as it would its own hub's. Spoken by
        hand rather than through PeerConnection: select() tells when the peer's socket has bytes, but not whether an
        HTTPResponse's buffer still holds some."""
        self.begin_stream()
        q: queue.Queue | None = queue.Queue() if path == "/events" else None
        wake: int | None = os.eventfd(0, os.EFD_NONBLOCK | os.EFD_CLOEXEC) if q is not None else None
        if q is not None and wake is not None:
            self.hub.peers.join_relay(host, q, wake)
        peer, wait, asked_at = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM), self.hub.peers.read_wait(host), time.monotonic()
        try:
            peer.settimeout(wait)
            try:
                peer.connect(str(self.hub.peers.sockets[host]))
                peer.sendall(f"GET {path} HTTP/1.0\r\nHost: hub\r\n".encode() + b"".join(f"{k}: {v}\r\n".encode() for k, v in headers.items())
                             + b"\r\n")
                head = b""
                while b"\r\n\r\n" not in head:
                    if not (got := peer.recv(4096)):
                        raise ConnectionError("its hub closed the stream before answering")
                    head += got
                head, _, rest = head.partition(b"\r\n\r\n")
                if head.split(b" ", 2)[1:2] != [b"200"]:
                    raise ConnectionError(head.split(b"\r\n", 1)[0].decode(errors="replace"))
            except (OSError, IndexError) as e:
                self.hub.peers.heard(host, asked_at, e)
                is_slow, why, _ = self.hub.peers.failure(host, e, wait)
                self.wfile.write(b"retry: 5000\n" + self.silent_event(host, is_slow, why))
                return
            self.hub.peers.heard(host, asked_at)
            self.wfile.write(b'data: {"type": "reached"}\n\n' + rest)
            self.wfile.flush()
            last = told = self.hub.peers.last_heard[host]
            said_slow = False
            between = rest.endswith(b"\n\n") or not rest  # between two of the peer's events, where one of the relay's fits
            while True:
                watching = [peer, self.connection, *([wake] if wake is not None and between else [])]
                ready = select.select(watching, [], [], 1)[0]
                if self.connection in ready and self.peer_gone():
                    return
                if q is not None and wake is not None and between and (wake in ready or not q.empty()):
                    if framed := drain_relay(q, wake):
                        self.wfile.write(framed)
                        self.wfile.flush()
                        told = time.monotonic()
                if peer in ready:
                    if not (got := peer.recv(65536)):
                        return
                    was_failed = self.hub.peers.clear_failed(host, exclude=q)
                    self.wfile.write((b'data: {"type": "reached"}\n\n' if (said_slow or was_failed) else b"") + got)
                    self.wfile.flush()
                    last, said_slow = time.monotonic(), False
                    self.hub.peers.last_heard[host] = last
                    between = got.endswith(b"\n\n")
                elif time.monotonic() - last > SILENT_STREAM:  # a peer gone to sleep behind a forward that holds
                    return
                elif between and not said_slow and time.monotonic() - last > SLOW_STREAM:
                    said_slow = True
                    self.wfile.write(self.silent_event(host, True, "nothing on its event stream"))
                    self.wfile.flush()
                # the relay's own keepalive, for a peer whose hub sends one no page hears (an older hub's comment)
                if between and time.monotonic() - told >= self.hub.keepalive:
                    self.wfile.write(keepalive())
                    self.wfile.flush()
                    told = time.monotonic()
        except OSError:
            pass  # the hub tab went
        finally:
            peer.close()
            if q is not None and wake is not None:
                self.hub.peers.leave_relay(host, q)
                with contextlib.suppress(OSError):
                    os.close(wake)

    @staticmethod
    def silent_event(host: str, is_slow: bool, why: str) -> bytes:
        said = {"type": "unreachable", "why": f"{silent(host, is_slow)}: {why}", "slow": is_slow}
        return f"data: {json.dumps(said)}\n\n".encode()

    def peer_gone(self) -> bool:
        """An event stream's client sends nothing after its request, so its socket turning readable means it closed."""
        if not select.select([self.connection], [], [], 0)[0]:
            return False
        try:
            return self.connection.recv(1, socket.MSG_PEEK) == b""
        except OSError:
            return True

    def write_refused(self, path: str) -> bool:
        """Whether a write to `path` is refused, having answered why: any but a mark of the user's on a review hub, else a
        diffview page's save from an origin not the
        hub's, else a write a page on another site sent, since one can POST to loopback (only this origin's pages and
        local tools, which send no Origin, may write), else an action without the hub tab's token."""
        if self.hub.kept.review and not ((found := route("POST", path)) and found[0].review):
            self.skip_body()
            self.send_json({"error": REVIEW_SAYS}, 403)
            return True
        if path.startswith("/f/") and self.hub.programs.diffview:
            refused = self.hub.programs.diffview.write_refusal(self.headers, self.mine())
            if refused:
                self.skip_body()
                self.send(refused[0], refused[1], "text/plain")
            return bool(refused)
        if not self.own_origin():
            self.skip_body()
            self.send(403, b"forbidden", "text/plain")
            return True
        if (found := route("POST", path)) and found[0].token and not secrets.compare_digest(self.headers.get("X-Hub-Token") or "", self.hub.kept.token):
            self.skip_body()
            self.send_json({"error": "only the hub tab itself acts on a session; reload the tab if it is one"}, 403)
            return True
        return False


OWN_CODE = ("code",)
"""The disk watch's reader of the hub's own code and its pages'."""

TOLD = (".state.json", ".watch.json")
"""What diffview keeps beside a page that the page follows: its state file, which another page saving writes, and the
watch record its diffview watcher writes at each build. The watcher holds its record open for writing for as long as it
runs, so its exit, a kill included, closes the file, which the kernel tells of (IN_CLOSE_WRITE) just before it lets go of
the record's lock: SETTLE later, the record reads as no longer held."""


class Followed:
    """The diffview pages the hub tells of what is kept beside them: every page a state file or watch record was asked
    for of, until the page is deleted. Each change is told to every listener, a hub tab's stream and a page's own
    (/events/pages), which pick their own page's out by its url."""

    MASK = IN_CLOSE_WRITE | IN_MOVED_TO | IN_DELETE | IN_DELETE_SELF | IN_MOVE_SELF

    def __init__(self, hub: "Hub"):
        self.hub = hub
        self.lock = threading.Lock()
        self.notices: Inotify | None = None
        self.dirs: dict[int, str] = {}  # a watch -> its directory, as the /f/ route resolves it
        self.followed: dict[str, set[str]] = {}  # directory -> the names of the pages followed in it

    def follow(self, page: Path) -> None:
        d, name = str(page.parent), page.name
        with self.lock:
            if name in self.followed.get(d, ()):
                return
            try:
                if self.notices is None:
                    self.notices = Inotify()
                    threading.Thread(target=self.tell, args=(self.notices,), daemon=True).start()
                self.dirs[self.notices.add(d, self.MASK)] = d
            except OSError as e:  # the page is told nothing, and follows its file only when it comes to the front
                return print(f"telling {page} of its changes: {e}", file=sys.stderr, flush=True)
            self.followed.setdefault(d, set()).add(name)

    def tell(self, notices: Inotify) -> None:
        """Tell of each change the kernel's notices name, SETTLE after the first, so the writes of one save or one
        build are told once."""
        waiting = select.poll()
        waiting.register(notices.fd, select.POLLIN)
        while True:
            waiting.poll()
            time.sleep(self.hub.disk.SETTLE)
            try:
                changed = set(self.heard(notices.read()))
            except OSError as e:
                print(f"telling the pages: {e}", file=sys.stderr, flush=True)
                continue
            for page, kept in changed:
                try:
                    event = {"type": "page", "url": "/f" + urllib.parse.quote(str(page))}
                    if kept == ".state.json":
                        event["saved"] = True
                    elif (record := self.hub.programs.diffview.watch_record(page)) is None:
                        continue  # dropped, by a render without --watch: the page has nothing to follow
                    else:
                        event["watch"] = record
                except Exception as e:  # one page's record (another user's, malformed) stops the telling of none other
                    print(f"telling {page}: {e}", file=sys.stderr, flush=True)
                    continue
                self.hub.kept.broadcast(event, pages=True)

    def heard(self, notices: list[tuple[int, int, str]]) -> list[tuple[Path, str]]:
        """The pages the notices name a change beside, each with what changed; a page deleted is followed no more."""
        found = []
        with self.lock:
            for wd, mask, name in notices:
                if mask & IN_Q_OVERFLOW:  # some notices lost: every page is told, as if all had changed
                    found += [(Path(d) / page, kept) for d, pages in self.followed.items() for page in pages for kept in TOLD]
                if (d := self.dirs.get(wd)) is None:
                    continue
                pages = self.followed.get(d, set())
                if mask & GONE:
                    self.followed.pop(d, None)
                    del self.dirs[wd]
                    if not mask & IN_IGNORED:
                        self.notices.remove(wd)
                elif mask & IN_DELETE and name in pages:
                    pages.discard(name)
                elif (page := self.hub.programs.diffview.page_beside(Path(name), TOLD)) and page.name in pages:
                    found.append((Path(d) / page.name, name.removeprefix(page.name)))
        return found


SEND_WAIT = 0.5
"""Seconds a restart gives the answers going out, and the peers' under way, before it cuts them off."""


class Hub:
    """One hub: its parts, each made from those before it, and what it answers and tells."""

    BACKSTOP = 600.0
    """Seconds between two reads of every unit the watch heard nothing of, which log a unit found changed: a change no
    notice named, a look the read path makes without noting it."""

    def __init__(self, settings: Settings, programs: Programs, own_code: RunningCode, clock=time):
        self.programs, self.own_code, self.clock = programs, own_code, clock
        self.disk = Disk(programs.front_end.looks, clock)
        self.kept = Kept(self.disk, clock=clock, state=settings.state, review=settings.review)
        self.sources = Sources(self.disk, front_end=programs.front_end, clock=clock, agent_hours=settings.agent_hours,
                               sort_purposes=settings.sort_purposes, host=settings.host)
        self.pages = Pages(self.disk, self.kept, self.sources, clock=clock)
        self.owner = Owner(self.disk, self.kept, self.sources, front_end=programs.front_end, copies=settings.copies)
        self.peers = Peers(self.kept, clock=clock, peers=settings.peers)
        self.panes = Panes(self.kept, self.sources, self.owner, front_end=programs.front_end, clock=clock,
                           tmux_socket=settings.tmux_socket)
        self.starts = Starts(self.kept, self.sources, self.panes, front_end=programs.front_end, clock=clock,
                             start_wait=settings.start_wait, machines=programs.leading.listed, peers=settings.peers)
        self.handoff = Handoff(self.disk, self.kept, self.sources, self.pages, self.owner, self.panes, self.starts,
                               front_end=programs.front_end, handoff_hooks=programs.handoff_hooks, clock=clock,
                               clear_wait=settings.clear_wait)
        self.moves = Moves(self.kept, self.sources, self.pages, self.owner, self.peers, self.panes, self.starts,
                           front_end=programs.front_end, clock=clock, pull=settings.pull)
        self.queue = Queue(self.disk, self.kept, self.owner, unfinished=programs.unfinished, clock=clock, judgments=settings.judgments, rank=settings.rank, lifelog=settings.lifelog,
                           employers=programs.employers, report_page=programs.report_page)
        self.units = Units(self.disk, self.kept, self.sources, self.pages, self.owner, self.panes, self.handoff, self.starts,
                           self.queue, front_end=programs.front_end, page_reader=programs.page_reader,
                           diffview=programs.diffview, clock=clock)
        self.acts = Acts(self.kept, self.owner, self.peers, self.handoff, self.queue, self.units, clock=clock)
        self.search = Search(self.kept, self.sources, self.pages, self.owner, front_end=programs.front_end)
        self.reports = Reports(self.sources, clock=clock)
        self.landscape = Landscape(self.kept, self.queue, self.units, clock=clock)
        self.drain = Drain(self.kept, settings.drain)
        self.serving = Serving(self.kept, self.sources, self.pages, self.owner, self.reports, diffview=programs.diffview,
                               clock=clock, url=settings.url)
        self.tailnet, self.tab_origins = settings.tailnet, settings.tab_origins
        self.keepalive = settings.keepalive
        """Seconds an event stream goes quiet before the hub sends it a keepalive."""
        self.followed = Followed(self)
        self.code_heard = self.disk.watch.apart(OWN_CODE, self.look_at_code)
        """Set by the disk watch once the hub's own code or its pages' changed."""
        self.tab = self.sources.bin / "container-hub.html"
        self.script = Script()
        """What the hub tab runs, translated."""
        self.streams = self.sources.bin / "container-hub-streams.js"
        self.landscape_page = self.sources.bin / "container-hub-landscape.html"
        self.drain_page = self.sources.bin / "container-hub-drain.html"
        self.page_code = (self.tab, *sources(self.script.page), self.streams, self.landscape_page, self.drain_page, *DRAIN_CODE, self.sources.bin / "diffview.html", *sources(DIFFVIEW), TOKENS, FONTS / "fonts.css",
                          *sorted(programs.house_css.SCHEMES.glob("*.css")), *programs.house_css.SCRIPTS.values())
        """The pages' code, which the hub reads at each request: a change to it is told to every event stream (tell_code)."""
        self.answering: set["Handler"] = set()
        """The requests under way, those whose client does not read the answer or whose peer does not give one included, but for
        the event streams: one ends with the exec, which closes its socket, and its tab connects again a second later."""
        self.working: set[object] = set()
        """The requests this hub works on itself, a peer's left out, until their answer starts to go out, and the kept hand-offs it
        carries out (at_work): what a restart would
        cut in half, such as a hand-off between its /clear and its pickup line."""
        self.answered = threading.Condition()
        """Notified as a request leaves answering or working, which change under it alone."""
        self.pages_told = tuple(map(self.disk.stamp, self.page_code))
        """The pages' code on disk as every stream was last told of it."""

    def staged(self, body: dict) -> tuple[int, dict]:
        return self.kept.under_way("staged", dict, body, self.pages.current(str(body["unit"])))

    def hub_answer(self) -> tuple[int, dict]:
        view, index, read_at, is_stale = self.units.serve_hub()
        life = with_set_aside(self.queue.life_answer(), view)
        answer = {**index, "accounts": self.sources.account_names(index, *self.sources.accounts()),
                  "host": self.sources.host, "peers": sorted(self.peers.sockets),
                  "queue": self.acts.marks_of({**view, "life": life}), "life": life,
                  "read_at": read_at}
        if is_stale:
            answer["stale"] = {"at": read_at}
        return 200, answer

    def relay_kept_answer(self, host: str, asked: str, target: str, headers: dict[str, str]) -> tuple[int, dict]:
        """Answer a read of a peer's index or unit at once from what the relay last read, asking the peer behind it once
        for all tabs."""
        last = self.peers.last_reads(host).get(asked)
        with self.peers.lock:
            failed = self.peers.failed.get(host)
            confirmed = (host, asked) in self.peers.confirmed
            is_slow = host in self.peers.slow_peers
        if failed is not None:
            self.peers.ask_behind(host, asked, target, headers)
            err, wait, _ = failed
            slow_now, _, said = self.peers.failure(host, err, wait)
            if body := self.units.with_copies(host, last and last["body"], asked):
                out = {**self.owner.marked(host, body), "unreachable": {"at": last and last["at"], "why": said, "slow": slow_now}}
                if asked == "/api/hub":
                    out["read_at"] = last and last["at"]
                return 200, out
            return 502, {"error": said, "unreachable": {"at": None, "why": said, "slow": slow_now}}
        if last is not None:
            said = self.owner.marked(host, dict(last["body"]))
            if self.kept.review and asked == "/api/hub":
                said["queue"] = self.acts.review_marks(host, said)
            at = last["at"]
            if asked == "/api/hub":
                said.setdefault("read_at", at)
                said["heard_at"] = at
            behind = (not confirmed) or is_slow or (self.peers.clock.time() - at > self.peers.read_wait(host))
            if behind and "stale" not in said:
                said["stale"] = {"at": at}
            self.peers.ask_behind(host, asked, target, headers)
            return 200, said
        if body := self.units.with_copies(host, None, asked):
            c = self.owner.copy_of(host)
            at = c.at if c else None
            said = {**self.owner.marked(host, body), "stale": {"at": at}}
            if asked == "/api/hub":
                said["read_at"] = at
            self.peers.ask_behind(host, asked, target, headers)
            return 200, said
        if asked == "/api/hub":
            self.peers.ask_behind(host, asked, target, headers)
            out = {"units": [], "usage": [], "host": host, "read_at": None, "stale": {"at": None}}
            if self.kept.review:
                out["queue"] = self.acts.review_marks(host, out)
            return 200, out
        self.peers.ask_behind(host, asked, target, headers)
        return 503, {"error": f"reading {host}", "reading": True, "stale": {"at": None}}

    def unit_answer(self, key: str) -> tuple[int, dict]:
        view = self.units.serve_unit(self.pages.current(key))
        if view is READING:
            return 503, {"error": f"reading {self.sources.host}", "reading": True, "stale": {"at": None}}
        return (200, view) if view else (404, {"error": "no such unit"})

    def watch_step(self, longest: float | None = None) -> bool:
        """One wait of the disk watch, at most `longest` seconds (PACE), and the round it makes due. True once the hub's
        code has changed on disk. Without the kernel's notices (Watch.on), a round every PACE, as `own_code` is asked."""
        longest = self.disk.PACE if longest is None else longest
        if not self.disk.watch.on:
            time.sleep(longest)
            asked, _ = self.disk.watch.take_ask()
            if self.own_code.changed():
                return True
            self.tell_code()
            self.disk.watch.failing = self.watch_round(self.disk.watch.failing, force=asked)
            return False
        with self.kept.lock:
            listening = bool(self.kept.listeners)
        wanted = self.disk.watch.wanted or self.disk.watch.asked
        due = self.disk.watch.due() if (listening or wanted) else None
        if listening and due is None and time.monotonic() >= self.disk.watch.checked + self.BACKSTOP:
            self.disk.watch.whole = self.disk.watch.checking = True
        woke_at = None
        if self.code_heard.is_set() or self.disk.watch.wait(longest if due is None else min(longest, max(0.0, due - time.monotonic()))):
            woke_at = time.monotonic()
            time.sleep(self.disk.SETTLE)  # the writes that come with the one heard wait in the kernel's queue: one wake for them all
        with self.disk.reading:
            self.disk.watch.drain(at=woke_at)
            if code := self.code_heard.is_set():  # listened for again, in a directory made in place of the one it was in too
                self.code_heard.clear()
                self.disk.watch.read(OWN_CODE, self.look_at_code)
        if code and self.own_code.changed():
            return True
        if code:
            self.tell_code()
        with self.kept.lock:
            listening = bool(self.kept.listeners)
        wanted = self.disk.watch.wanted
        if (listening or wanted) and (due := self.disk.watch.due()) is not None and time.monotonic() >= due:
            self.disk.watch.last = time.monotonic()
            self.disk.watch.failing = self.watch_round(self.disk.watch.failing, force=wanted)
        return False

    def look_at_code(self) -> None:
        for path in (*self.own_code.files, *self.page_code):
            self.disk.looked(path)

    def watch_round(self, failing: frozenset[str], force: bool = False) -> frozenset[str]:
        """Tell each listener what changed since it last heard. `failing`, which the round before returned, holds the
        errors since a round last succeeded: each is printed once, and their end once."""
        if not self.kept.listeners and not force:
            return failing
        try:
            with self.disk.reading:
                digest, read = self.units.view_digest(), self.disk.watch.reads
                stale_qs = self.units.take_stale_listeners()
                read_at = self.units.last_at
                with self.kept.lock:
                    watching = list(self.kept.listeners)  # after the read, so one that joined during it hears of it
                told = [(q, disk_event(self.kept.seen_by.get(q), digest)) for q in watching]
                self.kept.seen_by.update((q, [digest]) for q in watching)
        except Exception as e:  # a ticket or page changing under the read: the next round reads it again
            if (why := f"{type(e).__name__}: {e}") not in failing:
                print(f"watching: {why}", file=sys.stderr, flush=True)
            return failing | {why}
        if failing:
            print("watching again", file=sys.stderr, flush=True)
        for q, event in told:
            if event:
                q.put(event)
            if q in stale_qs and (not event or event["type"] != "disk"):
                q.put({"type": "fresh", "read_at": read_at})
        with self.disk.reading:
            self.disk.watch.told = read
            self.disk.watch.wanted = False
            if not (self.disk.watch.dirty or self.disk.watch.whole or self.disk.watch.reads > read):
                self.disk.watch.since = None
        return frozenset()

    @contextmanager
    def at_work(self):
        """The block is work of the hub's own that a restart waits for, as for a request's."""
        work = object()
        with self.answered:
            self.working.add(work)
        try:
            yield
        finally:
            with self.answered:
                self.working.discard(work)
                self.answered.notify_all()

    def work_done(self, within: float) -> bool:
        """Whether working empties within that many seconds."""
        with self.answered:
            return self.answered.wait_for(lambda: not self.working, timeout=within)

    def tab_page(self) -> bytes:
        """The hub tab, its script in it, before what is of one request or one hub is written in."""
        return self.tab.read_bytes().replace(b"__HUB_TAB__", for_script_element(self.script.read()))

    def tab_version(self, tab: bytes) -> str:
        """The version of the code a hub tab runs: its page as tab_page has it, the shared worker holding its streams, and the trellis it loads."""
        return version_of(tab + self.streams.read_bytes() + TRELLIS_VERSION.encode())

    def drain_page_for(self, tab: bool) -> bytes:
        """The drain's page; a `tab` of its own acts with the token, which a page that frames it could read."""
        page = self.drain_page.read_bytes().replace(b"__CODE__", (self.page_version(self.drain_page, *DRAIN_CODE) or "").encode())
        return page.replace(b"__TOKEN__", self.kept.token.encode() if tab else b"")

    def page_version(self, *code: Path) -> str | None:
        try:
            return version_of(b"".join(path.read_bytes() for path in code))
        except OSError:
            return None

    def code_versions(self) -> dict:
        """The event each stream opens with: the version of the code a hub tab, a diffview page, the landscape and the drain's page would be served now,
        which a page that runs other code reloads on, once that loses nothing typed. None for a page the hub cannot serve."""
        try:
            tab = self.tab_version(self.tab_page())
        except OSError:
            tab = None
        return {"type": "code", "hub": tab, "landscape": self.page_version(self.landscape_page), "drain": self.page_version(self.drain_page, *DRAIN_CODE), "diffview": self.programs.diffview.template_version() if self.programs.diffview else None}

    def tell_code(self) -> None:
        """Every event stream hears the versions anew once the pages' code changed on disk and held still for a moment, so a
        page running other code reloads. A file still being written is heard again once its next write lands."""
        if (now := tuple(map(self.disk.stamp, self.page_code))) == self.pages_told:
            return
        time.sleep(0.5)
        if tuple(map(self.disk.stamp, self.page_code)) != now:
            return
        self.pages_told, event = now, self.code_versions()
        self.kept.broadcast(event, pages=True)


def version_of(code: bytes) -> str:
    return hashlib.sha256(code).hexdigest()[:16]


def drain_code(name: str) -> tuple[int, bytes, str]:
    file = next((path for path in DRAIN_CODE if path.name == name), None)
    return (200, file.read_bytes(), "text/javascript; charset=utf-8") if file else (404, b"not found", "text/plain")


def top_level(headers) -> bool:
    """A load of the hub tab itself, not a fetch or a frame from a page it shows: the browser says which, in a header
    no page can set. A client that says nothing is no page either."""
    return headers.get("Sec-Fetch-Dest") in (None, "document")


def typed_dir(asked: str) -> bool:
    """Whether a path typed into the start form, ~ expanded, is a directory here."""
    return bool(asked) and expanded(asked).is_dir()


def route(method: str, path: str) -> tuple[Route, str] | None:
    """The route a request for `path` takes, and the rest of the path its address leaves open."""
    if found := EXACT.get((method, path)):
        return found, ""
    return next(((r, path.removeprefix(start)) for r, start in OPEN if r.method in (method, "*") and path.startswith(start)), None)


def routes_help() -> str:
    """ROUTES as --help lists them, each route's doc beside its method and address."""
    def listed(r: Route) -> str:
        first, _, rest = r.doc.partition("\n")
        address = f"{r.address:<20} " if len(r.address) <= 20 else f"{r.address}   "
        return f"    {r.method:<4} {address}{first}" + ("\n" + textwrap.indent(textwrap.dedent(rest), " " * 30) if rest else "")
    return "\n".join(listed(r) for r in ROUTES if r.doc)


def restart_command() -> str:
    """What brings this hub back once it is gone: its user service where it runs as one, else the command that
    started it."""
    try:
        service = Path("/proc/self/cgroup").read_text().strip().endswith("/container-hub.service")
    except OSError:
        service = False
    return "systemctl --user restart container-hub" if service else shlex.join(["setsid", "-f", str(Path(sys.argv[0]).resolve()), *sys.argv[1:]])


def keepalive() -> bytes:
    """What a quiet event stream is told: an event of its own name, which a page's script hears only by asking for it
    by name, since EventSource's onmessage hears unnamed events alone; so a page running older code hears nothing of
    it. Its data has a type, as every event's does, for a reader that takes each data line for an event."""
    return b'event: keepalive\ndata: {"type": "keepalive"}\n\n'


ROUTES = (
    Route("GET", "/", lambda h: h.tab(),
          doc="""the hub tab"""),
    Route("GET", "/u/<key>", lambda h: h.tab(),
          doc="""the hub tab at a unit: `loose`, or a session by the code mx gave it or the id of any
          context it has had, as every address and every body's "unit" takes one"""),
    Route("GET", "/events", lambda h: h.stream(),
          doc="""server-sent events: something in the hub changed. One stream per browser, which its hub tabs share
          through /static/streams.js, a shared worker. A change on disk
          is {"type": "disk", "units"}, naming the units whose details (as /api/hub leaves them
          out) changed, or, where only the numbers did, {"type": "numbers", "usage", "agent_hours", "accounts",
          "rows"}: the usage, the agent hours and the names of the accounts in sight as /api/hub gives them, and of each unit, by its key, what its row there holds of ROW. Each
          stream opens with {"type": "code", "hub", "diffview", "landscape", "drain"}, the versions of the code each
          page would be served now, and hears it again once that code changes on disk. A start, resume, move or
          fork under way is {"type": "launch", "phase", "unit", "ask"}: "phase" "environment" while the new
          window's shell loads the project's environment, then "session" once the base harness starts; "unit" the
          session started, "ask" what the request that asked for it named it. When a read asked for after a stale
          answer finishes with no rail change, {"type": "fresh", "read_at", "heard_at"?, "stale"?} tells the tab."""),
    Route("GET", STAND_IN + "<key>", lambda h: h.stand_in(),
          doc="""a unit's stand-in for its session page, while it has none."""),
    Route("POST", "/api/open", lambda h: h.hub.serving.open_page(h.json(), h.origins(), from_page=h.headers.get("Origin") is not None),
          review=True,
          doc="""{"target", "session"?, "cwd"?, "unit"?, "title"?, "by"?, "lane"?, "aside"?}: a path,
          file:// URL or URL becomes a member of its unit, or comes forward again if it is one.
          Every answer carries "say", the line the caller prints, and "open", the URL the hub
          tab opens as a browser tab, or null to open nothing. Nothing an agent opens opens a
          tab: a hub tab that listens shows it, and the user opens the hub when they look.
          Beside them: {"unit", "id", "action", "view"} for a member; {"skipped": why} for an
          agent's page; {"tab": why} for a link clicked in the hub tab to a page that refuses
          framing, which joins no unit, and open is that URL as given; {"board": its url} for a
          board, which an open hub tab shows over itself; {"copy": its path} for a link clicked in the hub tab to a directory or to a
          file the hub does not serve, whose path the tab copies. "unit" is the hub tab's own:
          the unit a link was clicked in; a link to a session page goes to that session's unit.
          "aside", from a hub tab on a phone, leaves every hub tab's layout as it was: a page new
          to its unit joins it minimized, with action "listed" and the event {"type": "listed",
          "unit", "id"}, and a member stays as it is, with action "kept", the event only where it
          is minimized; neither answer has a view. A minimized page the phone opened
          is the one ctrl+alt+shift+w brings back first. From a local tool, "aside" files a page
          the same way, and serves it as any page an agent opens; the Stop hook sends each file
          the session page links so, with "by" "turn", which numbers no unit as an agent's open does."""),
    Route("POST", "/api/copies", lambda h: h.hub.serving.copying(h.json(), h.origins()),
          review=True,
          doc="""{"targets": [...]}: answers {"copies": [...]}, those of the targets, as /api/open takes
          them, a click in the hub tab copies the path of."""),
    Route("POST", "/api/close", lambda h: h.hub.kept.mark("close", h.json()),
          review=True,
          doc="""{"unit", "id"}: minimize a member; it stays a member, and an open brings it back."""),
    Route("POST", "/api/visit", lambda h: h.hub.kept.mark("visit", h.json()),
          review=True,
          doc="""{"unit"}: the user looked at a unit; what was new there is not. Tells every hub tab
          {"type": "visit", "unit", "visited"}, the time the unit was visited at."""),
    Route("POST", "/api/dismiss", lambda h: h.hub.panes.set_aside(h.json()), token=True,
          doc="""{"unit", "force"?}, from the hub tab with its X-Hub-Token: set the unit aside, out of the
          numbers and unpinned until the user brings it back, pins it, resumes it or sends its session a
          prompt, and close its session as /api/close-panes does, answering as it does. One whose turn is
          under way or that left a command or an agent running in the background is set aside but left
          running, answering {"closed": [], "runs": [what still runs, in words]}, unless "force"."""),
    Route("POST", "/api/mark-read", lambda h: h.hub.sources.mark_read(h.json()), token=True,
          doc="""{"unit"}, from the hub tab with its X-Hub-Token: the user has read that its session closed unexpectedly, which makes
          it an ended one like any other."""),
    Route("POST", "/api/recall", lambda h: h.hub.kept.mark("recall", h.json()),
          review=True,
          doc="""{"unit"}: bring a unit set aside back into the numbers."""),
    Route("POST", "/api/unlist", lambda h: h.hub.kept.mark("unlist", h.json()),
          review=True,
          doc="""{"unit"}: take a unit set aside off the rail's list of them; it stays a unit, set aside.
          Setting it aside anew lists it again."""),
    Route("POST", "/api/relist", lambda h: h.hub.kept.mark("relist", h.json()),
          review=True,
          doc="""{"unit"}: put it back on that list."""),
    Route("POST", "/api/pin", lambda h: h.hub.kept.mark("pin", h.json()),
          review=True,
          doc="""{"unit", "place"}: pin the unit to place 1 to 5, bringing it back where it was set aside;
          the unit of this host that held the place lets it go."""),
    Route("POST", "/api/unpin", lambda h: h.hub.kept.mark("unpin", h.json()),
          review=True,
          doc="""{"unit"}: the unit leaves its place."""),
    Route("POST", "/api/type", lambda h: h.hub.handoff.say(h.json()), token=True, unforked=True,
          doc="""{"unit", "text"}, from the hub tab with its X-Hub-Token: type the text into the unit's
          session and press Enter, once a hand-off of it that is due or under way is through. 409 {"error": why} where nothing may be typed; 502 {"error",
          "pane", "stuck": true} where it was typed, but the session did not take it."""),
    Route("POST", "/api/enter", lambda h: h.hub.panes.enter_into(h.json()), token=True, unforked=True,
          doc="""{"unit"}, from the hub tab with its X-Hub-Token: press Enter in the unit's session, for a
          text /api/type left stuck there; only where the session is idle and its input box holds
          something. Answers as /api/type does."""),
    Route("POST", "/api/hand-off", lambda h: h.hub.handoff.hand_off(h.json()), token=True, unforked=True,
          doc="""{"unit", "offer", "path"?, "at"?, "behind"?, "unheard"?, "working"?, "on"?, "ask"?}, from the hub tab with its X-Hub-Token: what the
          unit's box offered, as /api/u/<key> gave its "handoff", "working": whether it showed the session at work, "offer" the one clicked: "update" is
          also taken where it offered to hand off, and "on" what the next context goes on in, where that was picked: {"harness"?, "account"?, "model"?,
          "effort"?}, each left out as it is now, or the default of another base harness. "hand-off" answers {"unit", "view", "pane", "handoff"},
          "unit" the new context's, or, of a session at work, {"kept": true}: it is carried out once the turn has ended
          and the handoff is fresh, which /events tells as {"type": "handed-off", "unit", "to"}, "to" the
          new context's unit; the offer "take-back" lets go of it, and of what its failure said, and answers {"taken_back": true};
          "write" or "update" answers {"asked", "pane", "queued"}, "queued" where the session is at work and the request waits its turn there;
          409 {"error": why, "unit"?} where a step is refused, "unit" the new context's once it started."""),
    Route("POST", "/api/drop?unit=&name=", lambda h: h.drop(), token=True,
          doc="""a file's bytes, from the hub tab with its X-Hub-Token: saved, answers {"path"}. With no
          unit, it is for the first prompt of a session not started yet."""),
    Route("POST", "/api/staged", lambda h: h.hub.staged(h.json(as_posted=True)), token=True,
          doc="""{"unit", "staged"?, "by"?}, from the hub tab with its X-Hub-Token: what the user staged on
          the items of the unit's session page, kept in --state until they send it or clear it. With
          "staged" (an object, or null to drop it) answers {"ok"}; without, {"staged"}, null where
          none is kept. "unit" is the context the page is of, which the unit may have gone on from: the page of the next
          context takes from there what is staged."""),
    Route("POST", "/api/draft", lambda h: h.hub.kept.under_way("draft", str, h.json()), token=True,
          doc="""{"unit", "draft"?, "by"?}, as /api/staged, for the words in the unit's box: a string, or
          null or "" to drop them. /events tells of a change to either as {"type": "under-way",
          "kind": "staged"|"draft", "unit", "by"}, "by" the tab that made it."""),
    Route("POST", "/api/jump", lambda h: h.hub.panes.jump(h.json()), token=True,
          doc="""{"unit"}, from the hub tab with its X-Hub-Token: the tmux client last typed in to the
          session's next pane. Answers {"pane", "of", "client"}; 409 {"error": why} where it goes nowhere."""),
    Route("POST", "/api/close-panes", lambda h: h.hub.panes.close_panes(h.json()), token=True,
          doc="""{"unit", "force"?}, from the hub tab with its X-Hub-Token: kill every pane holding the
          session. Answers {"closed": [panes], "left"?: [its jobs, which still run],
          "jobs_unread"?: why those could not be read, "left" as last read}; 409
          {"error": why, "runs"?: [what still runs, in words]} where it closes none, as for a session at
          work or with something left running in the background, unless "force"."""),
    Route("POST", "/api/sort-purposes", lambda h: h.hub.sources.sort_purposes(), token=True,
          doc="""from the hub tab with its X-Hub-Token: start a sorting of the agents' hours by purpose, whose state
          "agent_hours" then shows. Answers {"ok"}; 409 {"error": why} where one is under way or this hub starts none, 502
          where it did not start."""),
    Route("GET", "/api/move-targets", lambda h: (200, h.hub.moves.targets()),
          doc="""where this host offers a session a move: {"profiles", "harnesses", "slots"}, all but the last as /api/start gives
          them, and "slots" {"held", "slots"}, the tmux-job slots its workers hold of all it has, or null where
          it counts none."""),
    Route("GET", "/api/start", lambda h: (200, h.hub.starts.start_form()),
          doc="""what the form that starts a session offers: {"projects": [{"path", "agent", "at",
          "last"?}], "profiles", "hidden", "harnesses", "last", "home", "starts_on"}, a
          project's "at" when a session last ran in it, its "last" what its last start here picked
          ({"harness", "account", "model", "effort", "mode", "at"}); "profiles" those a start is offered under
          (~/.config/container-hub/profiles.json), each {"name",
          "dir", "paths", "colour", "default"}, and "hidden" those it is not; "harnesses"
          the base harnesses, the default first, each {"id", "name", "accounts", "models",
          "efforts", "modes"}: "accounts" whether a profile is picked for it, "models" those offered, each
          {"name", "efforts"}, and "efforts" what its default model and any other may take; "last" what the last
          start on this host picked, "home" the home directory a project's path shows as ~, and "starts_on" the host a start goes to where none is picked:
          the first in the machines list (`hosts --help`) that runs the user's sessions and is this host or a peer."""),
    Route("GET", "/api/dir?path=", lambda h: (200, {"dir": typed_dir(h.query().get("path", [""])[0])}),
          doc="""{"dir"}: whether the path, ~ expanded, is a directory here, which puts it ahead of the
          projects the form finds by what was typed."""),
    Route("POST", "/api/start", lambda h: h.hub.starts.start(h.json()), token=True,
          doc="""{"project", "harness"?, "account"?, "model"?, "effort"?, "mode"?, "prompt"?, "ask"?}, from the
          hub tab with its X-Hub-Token: start a session on the base harness whose id "harness" is, else
          the one its model runs on; an empty choice is
          that one's own default, and "ask" names
          the request in /events' launch events, as it does for /api/resume, /api/move-profile and /api/fork. Answers
          {"unit", "view", "pane"}; 409 {"error": why, "pane"?, "unit"?} where it did not start, or
          started but took no first prompt. "said" beside either is what kept the project's checkout from being
          brought up to date with its remote."""""),
    Route("POST", "/api/resume", lambda h: h.hub.moves.resume(h.json()), token=True, unforked=True,
          doc="""{"unit", "ask"?}, from the hub tab with its X-Hub-Token: resume the unit's ended session. Answers
          as /api/start does, with "restored" ({"model", "effort", "mode"}, those its transcript
          records), "defaulted" (the names of those it does not, left to its base harness), and, for a
          session another host released here, "taken" (that host) and "said" (the worktree made). Where a
          window has the session already, starts nothing, puts the tmux client last typed in on it, and
          answers {"open", "went"}: where that is, in words, and {"host", "unit"}, the context it is open in."""),
    Route("POST", "/api/move-profile", lambda h: h.hub.moves.move_profile(h.json()), token=True, unforked=True,
          doc="""{"unit", "to", "ask"?}, from the hub tab with its X-Hub-Token: move the unit's idle or ended session to
          the profile whose directory is `to`, and resume it there. Answers as /api/resume does, with
          "moved" (that directory) once the session's transcript and page are copied there; 409
          {"error"} where it is refused, as a release refuses it."""),
    Route("POST", "/api/fork", lambda h: h.hub.moves.fork(h.json()), token=True,
          doc="""{"host", "session", "pulled"?, "ask"?}, from the hub tab with its X-Hub-Token: fork a session of a
          peer that does not answer onto this host, from its copy. Answers as /api/resume does, the
          unit the fork's, with "forks" (the session forked), "directory" and "said" (the worktree
          made for it, if any). 409 {"error", "confirm": {"state", "at"}} where the copy is not of an
          ended session and "pulled" does not name its pull."""),
    Route("POST", "/api/release", lambda h: h.hub.moves.release(h.json(), h.hub.units.units_as), token=True,
          doc="""{"to", "unit"?, "accounts"?}, with the hub tab's token, which a peer's hub asks for as a
          local tool does: release the unit's session to the host `to`, or every idle or ended one
          without a unit, refusing one mx has no record of with a job of its own still running, and one whose account is none of `accounts`, the account directories
          `to` has, where it names them. Answers {"released": [{"unit", "title", "at"}], "refused": [{"unit", "title",
          "error"}]}; 409 {"error"} where the one unit asked for is refused, with the "open" and "went" of
          /api/resume where a window has its session in a later context or on another host."""),
    Route("POST", "/api/receive", lambda h: h.hub.moves.receive(h.json()), token=True,
          doc="""{"host", "unit"?}, from the hub tab with its X-Hub-Token: have the peer `host` release the
          unit's session, or every idle or ended one, to this host, pull its copy, and take each
          over. Answers as /api/release does, with "taken" (the sessions taken over) and "pulled"
          (why the pull did not bring every release, "" where it did)."""),
    Route("GET", "/api/reports", lambda h: (200, h.hub.reports.reports_answer()),
          doc="""the reports, which the hub tab's home lists: {"days", "reports": [{"job", "page", "title", "group",
          "last_run": {"at", "outcome", "reason"}, "changed", "changes", "looked", "looks", "fresh", "headline",
          "was"}]}, each a page a job's run log names (`run-log --page`). Times are epoch seconds; "changes" and
          "looks" hold the last "days" days'; "headline" and "was" are [label, value] pairs, now and at the last look,
          or null."""),
    Route("POST", "/api/look", lambda h: h.hub.reports.look(h.json()),
          doc="""{"job"}: the user looked at that job's report, a line in ~/logs/looks.jsonl. Answers
          as GET /api/reports does."""),
    Route("GET", "/landscape", lambda h: h.send_page(h.hub.landscape_page.read_bytes().replace(b"__CODE__", h.hub.page_version(h.hub.landscape_page).encode())),
          doc="""the unfinished tickets of this host's trackers and its open sessions as a landscape, drawn as the page is
          opened, with the last drawing there meanwhile. Its address holds the view, which a link opens it at: ?view=land
          or hour (what an hour of the user's buys, "time" minutes long), "show" what is lit up, one id or several
          with commas between, "selected" one id, "thread" a thread by its name, "ask" a question by its key, or "height", "colour" and "size" each a
          measure, and "back" and "still" (days) what a measure looks back over. POST /api/landscape/view names the
          words of each when it refuses one. An id is <repo>:<slug> for a ticket, a unit's key for a session,
          <unit>/<handle> for a question or to-do."""),
    Route("GET", "/api/landscape", lambda h: (200, h.hub.landscape.state()),
          doc="""{"drawing": whether one is under way, "failed": why the latest failed, else "", "view": what the user looks
          at, as the page's address has it, "show" a list}."""),
    Route("GET", "/api/landscape/drawing", lambda h: h.drawing(),
          doc="""the last drawing, as draw_landscape.py prints it; 404 before the first. The names of its threads are an
          agent's to give, in landscape-names.json in --state: {name: [the ids of its members]}."""),
    Route("POST", "/api/landscape/draw", lambda h: h.hub.landscape.open(),
          review=True,
          doc="""a page of it opened: draw it anew, unless a drawing is under way or a minute old at most. Answers as GET
          /api/landscape does. /events and /events/pages say {"type": "landscape", "drawing", "failed"} as one starts and
          ends."""),
    Route("POST", "/api/landscape/view", lambda h: h.hub.landscape.look(h.json()),
          review=True,
          doc="""{"view", "by"?}: set the view on every open page, what "view" leaves out as it is and null as an address
          without it has it; with "by", a page saying what the user moved on it. Answers as GET /api/landscape does. The
          event streams say {"type": "landscape-view", "view", "by"}."""),
    Route("GET", "/drain", lambda h: h.send_page(h.hub.drain_page_for(top_level(h.headers))),
          doc="""what each subscription's week goes into, and how far down the drain may take it (--drain): ?budget= opens it at
          one."""),
    Route("GET", "/api/drain", lambda h: (200, h.hub.drain.told()),
          doc="""{"state": what the drain said last, as its `status --json` has it, null before it did, "failed": why it is not
          followed now, else ""}. /events and /events/pages say {"type": "drain", "state", "failed"} as either changes."""),
    Route("POST", "/api/drain", lambda h: h.hub.drain.act(h.json()), token=True,
          doc="""{"args"}, from the hub tab with its X-Hub-Token: run the drain's command with these words, the first of them set,
          pause, resume, prompt or retry. Answers {"ok"}; 409 {"error"} with what it said where it refused."""),
    Route("GET", "/api/drain/done?budget=&since=&before=", lambda h: h.hub.drain.done(*(h.query().get(key, [""])[0] for key in ("budget", "since", "before"))),
          doc="""what the drain's `done --json` says of that budget and period."""),
    Route("GET", "/api/drain/result?job=&item=", lambda h: h.hub.drain.result(*(h.query().get(key, [""])[0] for key in ("job", "item"))),
          doc="""{"text"}: what came of one item of a job, as the drain's `results` has it. It is a model's text on text from
          the web."""),
    Route("POST", "/api/serve", lambda h: h.hub.serving.share(h.json()), tool=no_page,
          doc="""{"path"}: from a local tool only, serve a page with what sits beside it, or a
          directory with everything under it, without making it a member. Answers {"url"}, at
          the hub's --url."""),
    Route("POST", "/api/queue", lambda h: h.hub.acts.act(h.json()), token=True,
          review=True,
          doc="""{"id", "act", "sig"?, "until"?, "past_deadline"?, "word"?, "place"?}: an act on an item of what waits on
          the user. Its id is <unit key>/<handle> for a question or to-do of a session's, life/<id> for a life item, and
          as "tracked" has it for a ticket or a finding, as GET /api/hub lists them; one that waits on a peer alone is acted on there. With "sig", the item's as listed, an
          item changed since is left alone (409). The acts, of which an item is under one at most:
          "skip", to the foot of the list for 12 hours; "later", off the list "until" a name GET /api/later lists, an ISO
          8601 time or epoch seconds, refused past the item's deadline (409, with "past_deadline", the deadline)
          unless "past_deadline" is true; "done", off the list, "<handle>: done, <word>" typed into the session that
          asked as /api/type does, and refused where that is; "let-go", off the list, its session not told; "take-back"
          undoes any of these, and tells the session where it was told; "place" puts the item in a quadrant of the
          matrix ([urgent, important], each 0 or 1), or back where its judgment has it (null).
          Each holds until the item changes. Answers {"ok", "mark", "queue"}: the item's mark, null
          where none is left, and every item's as GET /api/hub has them; 404 has "waits", the title of each item by its id."""),
    Route("POST", "/api/queue/away", lambda h: h.hub.kept.tell_queue_closed(h.json()), token=True,
          review=True,
          doc="""{"back"}: the list of what waits on the user, opened by the hub tab's address
          (#waiting), was closed: "back" true where the user put it away, false where they went on in the tab from
          it. /events/pages says {"type": "queue-away", "back"} to what brought
          the tab forward, whichever tab it was. Answers {"ok"}."""),
    Route("GET", "/api/later", lambda h: (200, {"times": [{"name": n, "until": t} for n, t in later_times(h.hub.clock.time()).items()]}),
          doc="""{"times": [{"name", "until"}]}: the times an item is put off to by name, null for one that has begun."""),
    Route("POST", "/api/rank", lambda h: h.hub.queue.rank(), token=True,
          doc="""from the hub tab with its X-Hub-Token: have what waits on the user ranked now (--rank), which "ranking" in
          GET /api/hub then shows. Answers {"ok"}; 409 {"error": why} where one is under way or this hub asks for none, 502
          where the command failed."""),
    Route("GET", "/api/hub", lambda h: h.hub.hub_answer(),
          doc="""{"units": [...], "usage": [...], "agent_hours", "accounts"}: the rail's index. Every unit, the numbered ones
          first in the rail's order, then the loose pages, then the ended, the latest turn first,
          then the dismissed, the latest used first, as /api/u/<key> has it but for its details:
          "members", "pages", "tickets" and "session_page", whose "digest" both have: the details
          read with one are those of every index that names it. In their place "refusing", the urls
          of its pages that refuse to be framed, and "agent_opened_at", the times an agent opened
          a page of it since the unit's last visit. Beside the units, the newest "limits" of each
          account's plan, where a session has any, with the "name" of its profile and whether its
          plan is "shared" where it is a declared one's; "agent_hours", what this host
          counts (--agent-hours), null before it has or where there are none, with "purposes", null where this host sorts
          none: the "result", "failed" and "running" that --sort-purposes says, and "can_sort", whether /api/sort-purposes starts one;
          "accounts", what each account's directory is called; "host", this host's name, and "peers", the hosts it relays.
          "queue", what the acts on what waits on the user left of it (POST /api/queue), by item id, as it holds now:
          {"sig", "at", "act"?, "until"?, "word"?, "place"?}, an item off the list under "later", "done" and "let-go";
          "life", the life items lifelog lists where this hub reads it
          (--lifelog), and the unfinished work that was set aside, of "source" "unfinished" and with "due" null: {"items": [{"id", "source", "title", "detail", "at" or "due", "sig"}], "failed":
          [{"source", "why", "read", and for set-aside work in place of "read" "of": the <user>@<host> whose it is}], "at"}, "at" an appointment's start and "due" a deadline, a failed source's items
          those of when it was last "read", null for never, and all of it null until lifelog was first asked; "tracked", what waits on the
          user in the trackers whose board a unit shows, an employer's left out: {"items": [{"id", "kind": "ticket" or
          "finding", "of": the repo, "title", "detail", "says", "options": what it asks, "asks": the handles a session asks
          those under, "unblocks", "links", "sig"}], "read": the repos whose tracker was read, "failed": [{"source", "why",
          "ids": what the ids of its items begin with, each on a colon or a slash, or a ticket's whole id where that ticket alone does not read, "read": when it was last read, null for never}]}. The items of what failed are
          still listed, as of then. One that is not listed, and whose id no "ids" covers, is gone. All of it is null while a hub with no kept
          read has not read the trackers. An item is a ticket that is proposed or has an open
          question, and a finding of the retro's report that nothing has taken up; "judged",
          the judgments of the queue's items --judgments holds: {"items": {id: {"urgent",
          "important", "why", "step", "left"}}, "failed"}; "ranking", how the ranking that writes them stands, null where this hub can
          ask for none (--rank): {"on": whether what ranks runs, "running": whether a ranking is under way, "pid", "last",
          "next", "every"}, the last four as --rank says, null before the first; "kills_missed", whether those that close
          unexpectedly go unrecorded though this host has a unit for `killed-sessions`, since that does not run;
          "read_at", the hub's time when the read began; "heard_at" on relayed answers, when the relay last heard
          from the peer; and "stale": {"at"} while a newer read is due. Write routes carry "at", the hub's time
          when the write landed. GET /api/u/<key> answers 503 {"reading": true} while a read is under way for a
          unit not yet in the snapshot."""),
    Route("GET", "/api/sessions", lambda h: (200, h.hub.search.own_sessions()),
          doc="""every session the search lists of this host's: {"accounts", "sessions": [[id, title,
          its account's place in "accounts", when its transcript was last written]], "unread",
          "records": what mx's record of each gives it, by its id: {"called", "names", "ids"}},
          the latest first, its title "" where it has none, and "unread" how many transcripts the
          read ran out of time for, which a read again gets to."""),
    Route("GET", "/api/token", lambda h: (200, {"token": h.hub.kept.token}), tool=local_tool,
          doc="""{"token"}: to a local tool on the socket alone, the token the hub tab acts with."""),
    Route("*", RELAY + "<host>/<path>", lambda h: h.relay(), guarded=False,
          doc="""a peer's /<path>, relayed, but for its hub tab (/ and /u/<key> go to this hub's tab at
          /u/<host>/<key>), its /api/token and its /api/serve. A read of /api/hub or /api/u/<key>
          while the peer does not answer is what it last answered, and what its copy holds, with
          "unreachable": {"at": when it was read, "why", "slow": whether the peer took the read
          and said nothing in time, though heard of late} and each unit its copy holds a "copy":
          {"state", "at"}; a read of /api/sessions is what its copy holds, with "unreachable":
          {"at": when the copy was pulled, "why"}; a file of its session page directories is its
          copy's; anything else is 502, {"error", "unreachable"} for the API."""),
    Route("GET", "/api/u/<key>", lambda h: h.hub.unit_answer(urllib.parse.unquote(h.rest)),
          doc="""one unit, its "number" null (the rail's index has it), or, for a session the search lists
          that has no unit, the unit it would be, kept nowhere: {"unit", "session", "account", "title", "short", "called" (the code mx gave it, "" where it
          has none), "contexts" (the ids of the contexts it had before this one, the oldest first), "started_by" (what the session that started it is called, "" where none did), "tree", "repo", "state",
          "killed" (where its session closed unexpectedly and has not gone on since (`killed-sessions --help`): {"at", "cause"},
          else null), "waiting_for",
          "untyped" (why the hub cannot type into its session, where its base harness gives no way to), "moves" (whether
          its base harness's sessions move to another host or profile),
          "pane", "panes" (every pane its session's processes run in, as the registry names them),
          "context" (its running session's context use, and the model and effort it runs on, as the
          statusline last had them),
          "last", "number", "status_line", "needs_you" ({"questions", "todos", "unseen"},
          where it needs you), "asks" (its session page's open questions and to-dos while it runs,
          as its cards hold them: [{"handle", "kind", "written", "headline", "sig", "detail",
          "recap", "unblocks", "options": [{"letter", "text", "pick"}], "pick", "links": [{"text", "href"}]}], the words HTML), "tty_job" (the job it started that waits on you, the one
          waiting longest: {"job", "command", "at"}), "board", "worked_on" (the tickets the board
          marks),
          "dismissed", "unlisted" (dismissed, and taken off the rail's list of those), "pinned"
          ({"place", "at"}, where it is pinned), "started" (when the hub first saw it), "prompted" (when the user last sent its session a prompt), "project" (its
          tracker's repo, else the directory its session runs in),
          "handoff" (what its box offers: {"offer", "path"?, "url"?, "at"?, its last commit,
          "harness"?, what it runs on, where the hand-off may pick another, "background"?, it left something running that such a hand-off waits for, "behind"?, a prompt sent since that commit or a newer handoff asked for, "unheard"?, what it left running would tell the new
          session nothing of its end, "kept"?: {"waits"?, since when a hand-off is kept, "held"?, why it was refused though due,
          "failed"?, where one stopped after its /clear, "asked"?, when a request was typed that still waits its turn}}, as above),
          "background" (its session's jobs that still run, the oldest first: [{"what", the job's name,
          "command", "at", "watcher"}]), "jobs_unread" (why those could not be read, "background" as last
          read, else null), "runs" (what keeps a close from killing it without its force, in
          words: its turn, or what its base harness runs in the background),
          "forked" (where its session was forked from a copy: {"on", "session", "at", "pulled",
          "after": {"bytes", "turns"}, what its transcript holds past the fork's starting point}),
          "released" (where this host released its session: {"to", "at"}),
          "members": [{"id", "url", "closed", "lane", "tab"?, ...}], "pages",
          ...}. A member's url is where the hub serves it, relative to here, and its "tab" why it
          refuses to be framed, where it does. "pages" is every page
          of the unit as its session page lists it: [{"url", "artefact", "linked", ...}];
          "session_page" {"url", "id", "written"} where that page is, "written" its mtime in
          ns, or {"url", "id"} of its stand-in while it has none."""),
    Route("GET", "/diff?tracker=&ticket=", lambda h: h.diff(),
          doc="""a ticket's recorded `code@` ranges, rendered by diffview on first open"""),
    Route("GET", "/f/<path>", lambda h: h.file(),
          doc="""a file under $HOME or the temp dir; a shared directory without an index.html lists
          its pages. A file in a shared directory or beside an opened page goes only to a request
          whose Sec-Fetch-Dest fits its type, as what a page renders with, never to a script's
          fetch(); a file an agent repo deleted (a retired ticket's show directory) as it
          stood before the commit that deleted it. <page>.watch.json is the watch record of a page
          `diffview --watch` keeps current, with "alive": whether its diffview watcher still runs. A
          watched page follows its rebuilds by it, and leaves its unit once a repo it watched is gone.
          A page whose state file or watch record was asked for is told of each change to either
          (/events/pages), until the page is deleted."""),
    Route("POST", "/f/<file>", lambda h: h.save(),
          doc="""<page>.state.json: a diffview page saving its comments. <page>.summary.json: a page
          asking for its summary again: of its diffview watcher, or, with none running and no summary yet, of
          the hub itself; 409 where neither can"""),
    Route("GET", "/events/pages", lambda h: h.stream(pages=True),
          doc="""an event stream for a diffview page, a landscape or a drain's page in no hub tab, and a program of the desktop's: the
          events of those two, that of POST /api/queue/away, and
          {"type": "page", "url", "saved": true} once the page's state file is written, and
          {"type": "page", "url", "watch"} with its watch record as GET answers it, once its watcher
          writes the record or exits; and the "code" events of /events"""),
    Route("GET", "/.health", lambda h: h.send_json(health(h.hub), headers={"Access-Control-Allow-Origin": ONE_ADDRESS}),
          doc="""{"saves": true, "url", "origins", "lead": {"number", "machine"}}: diffview pages served here can save; the hub's
          --url; every address a browser on this host may have the hub tab at, its port's two, --url and --tailnet, the one to
          open it at first; which machine leads, as this one has heard, and the number of that move, 0 before the first.
          Readable from hub.mwolf.dev too, which tells by it a hub that answers from a tailscale serve
          answering for one that is down, and opens the hub of the machine that leads"""),
    Route("GET", TRELLIS_PATH + "/<name>", lambda h: h.trellis()),
    Route("GET", "/static/tokens.css", lambda h: h.house_tokens(),
          doc="""the house tokens and every colour scheme: the one palette every page the hub writes links."""),
    Route("GET", "/static/schemes.js", lambda h: h.send(200, h.hub.programs.house_css.SCRIPTS["schemes"].read_bytes(), "text/javascript; charset=utf-8"),
          doc="""what every page the hub writes wears its colour scheme by."""),
    Route("GET", "/static/keys.js", lambda h: h.send(200, h.hub.programs.house_css.SCRIPTS["keys"].read_bytes(), "text/javascript; charset=utf-8"),
          doc="""what a page of the hub's own binds and shows its keys by."""),
    Route("GET", "/static/drain/<name>", lambda h: h.send(*drain_code(h.rest))),
    Route("GET", "/static/fonts/<name>", lambda h: h.send(*house_font(h.rest)),
          doc="""the house fonts: `fonts.css` and the files it names."""),
    Route("GET", "/static/streams.js", lambda h: h.send(200, h.hub.streams.read_bytes().replace(b"__KEEPALIVE__", str(h.hub.keepalive).encode()),
                                                          "text/javascript; charset=utf-8")),
)
"""Every address the hub answers at, in the order --help lists them."""


EXACT = {(r.method, r.address.partition("?")[0]): r for r in ROUTES if "<" not in r.address}


OPEN = [(r, r.address.partition("<")[0]) for r in ROUTES if "<" in r.address]
