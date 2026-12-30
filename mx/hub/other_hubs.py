"""Another host's hub: asking it, whether it is slow or gone, and what it last said."""

import collections
import gzip
import http.client
import json
import math
import sys
import threading
import time
import urllib.parse
from pathlib import Path

from .unix_http import PeerConnection
from .hub_state import Kept, read_json, write_json


RELAY = "/h/"

READ_WAIT = 5.0
"""Seconds a peer has to answer a read before it counts as unreachable: slow where it was heard within SILENT_STREAM,
gone otherwise, as a peer asleep behind a forward that does not know it yet is. One whose forward is down refuses at
once."""
SLOW_READ_WAIT = 15.0
"""Seconds a slow peer has to answer a read, until it answers one within READ_WAIT again (slow_peers)."""
FORK_ASKS, FORK_GAP = 3, 2.0
"""How often a fork asks whether the peer answers, and the seconds between: a hub's restart takes its unit's RestartSec
and uv's start (the dotfiles' nix/home/container-hub.nix)."""
LONG_WAIT = 330.0
"""Seconds a peer has to answer anything else: a start, a resume or a hand-off waits on a session there first, and a
diff renders on its first open in up to 300."""
SILENT_STREAM = 45.0
"""Seconds of silence after which a peer's event stream counts as gone: three of its --keepalive at the default."""
SLOW_STREAM = 15.0 + READ_WAIT
"""Seconds of silence after which the relay tells the tab that the peer answers too slowly: its --keepalive at the
default, and the wait a read has."""

ANSWERS_HOLD = 64 * 2**20
"""Bytes answers holds at most, the longest unused let go first."""


class Peers:
    """The other hosts' hubs this one relays: how each answers, and what it last said."""

    def __init__(self, kept: Kept, *, clock, peers: dict[str, Path]):
        self.kept, self.clock = kept, clock
        self.sockets = peers
        """The other hosts' hubs this one relays (--peer), by host name: the socket each is reached at."""
        self.last_heard: dict[str, float] = {}
        """When each peer last answered anything, its event stream included, by time.monotonic()."""
        self.slow_peers: set[str] = set()
        """The peers whose last request timed out while they were slow, and that have not answered one within READ_WAIT
        since."""
        self.failed: dict[str, tuple[Exception, float]] = {}
        """The peers whose index timed out, each with why and the seconds it was waited on. Its units' details are answered from
        what the relay keeps until the peer answers something, so a tab reading them all waits out one wait and not one a
        unit."""
        self.answers: collections.OrderedDict[tuple[str, str], tuple[http.client.HTTPMessage, bytes]] = collections.OrderedDict()
        """The last body each peer answered to a GET, as it came, with its headers, by host and target, the latest used last:
        asked again with its ETag, the peer sends a body only where it changed."""
        self.reads: dict[str, dict[str, dict]] = {}
        """What each peer last answered to a read of its rail's index (/api/hub) or of one of its units (/api/u/<key>), by
        host and path, as {"at", "body"}: what the hub tab shows of the peer while it does not answer. Kept in
        --state/peers/<host>.json, so a hub started while a peer sleeps has it too."""
        self.reads_written: dict[str, float] = {}
        self.tokens: dict[str, str] = {}
        """Each peer's token, which an action relayed to it carries in place of this hub's own."""
        self.lock = threading.Lock()
        self.reading_units: set[str] = set()
        """The peers whose unread units read_units reads now: one thread a peer, or a peer slow to answer is asked for the
        same units again at every read of its index, each ask waiting out its read_wait."""

    def peer_request(self, host: str, method: str, target: str, headers: dict[str, str], body: bytes | None,
                     timeout: float) -> tuple[int, http.client.HTTPMessage, bytes]:
        """The peer's answer, whole. Raises OSError or HTTPException where it does not answer."""
        conn, asked_at = PeerConnection(self.sockets[host], timeout), time.monotonic()
        try:
            try:
                conn.request(method, target, body=body, headers=headers)
                answer = conn.getresponse()
            except (OSError, http.client.HTTPException) as e:
                self.heard(host, asked_at, e)
                raise
            self.heard(host, asked_at)
            return answer.status, answer.headers, answer.read()
        finally:
            conn.close()

    def peer_get(self, host: str, target: str, headers: dict[str, str], timeout: float) -> tuple[int, http.client.HTTPMessage, bytes]:
        """The peer's answer to a GET, its body decompressed, brought over only where it is not the one answers holds. A
        peer that finds its body unchanged since the client's own If-None-Match answers 304, with no body here."""
        with self.lock:
            held = self.answers.get((host, target))
        if held:
            headers = {**headers, "If-None-Match": held[0]["ETag"]}
        status, got, body = self.peer_request(host, "GET", target, {**headers, "Accept-Encoding": "gzip"}, None, timeout)
        if status == 304 and held:
            status, (got, body) = 200, held
        if status == 200 and got.get("ETag") and len(body) <= ANSWERS_HOLD:
            with self.lock:
                self.answers[host, target] = got, body
                self.answers.move_to_end((host, target))
                while sum(len(kept) for _, kept in self.answers.values()) > ANSWERS_HOLD:
                    self.answers.popitem(last=False)
        return status, got, gzip.decompress(body) if got.get("Content-Encoding") == "gzip" else body

    def heard(self, host: str, asked_at: float, failed: Exception | None = None) -> bool:
        """Note how the peer met a request sent at `asked_at`, by time.monotonic(): with an answer, or `failed`. Whether
        it is slow now."""
        now = time.monotonic()
        if failed is None:
            self.last_heard[host] = now
            self.failed.pop(host, None)
            if now - asked_at <= READ_WAIT:
                self.slow_peers.discard(host)
        elif self.slow(host, failed):
            self.slow_peers.add(host)
        else:
            self.slow_peers.discard(host)
        return host in self.slow_peers

    def read_wait(self, host: str) -> float:
        """Seconds the peer has to answer a read."""
        return SLOW_READ_WAIT if host in self.slow_peers else READ_WAIT

    def wait_for(self, host: str, method: str, path: str) -> float:
        """Seconds the peer has to answer a request the relay carries."""
        read = path == "/api/copies" or (method == "GET" and path.startswith("/api/"))
        return self.read_wait(host) if read else LONG_WAIT

    def slow(self, host: str, failed: Exception) -> bool:
        """Whether a peer that failed to answer is slow, there but too busy: it took the request and said nothing in time,
        and was heard within SILENT_STREAM. Otherwise it is gone."""
        return isinstance(failed, TimeoutError) and time.monotonic() - self.last_heard.get(host, -math.inf) < SILENT_STREAM

    def peer_answers(self, host: str) -> bool:
        """Whether the peer's hub answers at all. A socket here that refuses is a forward that is down, so no route to the
        peer; any other failure, the forward up and the hub behind it not answering, is asked again, FORK_ASKS times
        FORK_GAP seconds apart: a hub that restarts is a host that answers, which a fork must not take for one that is
        down."""
        for ask in range(FORK_ASKS):
            if ask:
                time.sleep(FORK_GAP)
            try:
                self.peer_request(host, "GET", "/.health", {}, None, self.read_wait(host))
                return True
            except (ConnectionRefusedError, FileNotFoundError):
                return False
            except (OSError, http.client.HTTPException):
                pass
        return False

    def peer_token(self, host: str, again: bool = False) -> str:
        """The peer's token, asked of it as a local tool asks for the hub tab, which is what this hub is to it."""
        if again or host not in self.tokens:
            status, _, body = self.peer_request(host, "GET", "/api/token", {}, None, self.read_wait(host))
            if status != 200:
                raise http.client.HTTPException(f"its hub would not give its token ({status})")
            self.tokens[host] = json.loads(body)["token"]
        return self.tokens[host]

    def last_reads_file(self, host: str) -> Path:
        return self.kept.state / "peers" / f"{host}.json"

    def last_reads(self, host: str) -> dict[str, dict]:
        with self.lock:
            if host not in self.reads:
                try:
                    self.reads[host] = read_json(self.last_reads_file(host)) or {}
                except OSError as e:
                    print(f"what {host} last answered: {e}", file=sys.stderr, flush=True)
                    self.reads[host] = {}
            return self.reads[host]

    def remember(self, host: str, path: str, body: bytes) -> None:
        """A read the peer answered, kept for when it does not. Its rail's index lets go of the units it no longer has."""
        try:
            data = json.loads(body)
        except ValueError:
            return
        reads, now = self.last_reads(host), self.clock.time()
        unread = []
        with self.lock:
            changed = reads.get(path, {}).get("body") != data
            reads[path] = {"at": now, "body": data}
            if path == "/api/hub":
                units = {"/api/u/" + u["unit"] for u in data.get("units", [])}
                gone = [p for p in reads if p.startswith("/api/u/") and p not in units]
                for p in gone:
                    del reads[p]
                changed = changed or bool(gone)
                unread = sorted(units - reads.keys())
            # a read that changed nothing is written once a minute, for the time it was read at
            if changed or now - self.reads_written.get(host, 0) > 60:
                try:
                    write_json(self.last_reads_file(host), reads)
                    self.reads_written[host] = now
                except OSError as e:
                    print(f"keeping what {host} answered: {e}", file=sys.stderr, flush=True)
        with self.lock:  # a unit no tab has read yet still has its details while the peer sleeps
            if not unread or host in self.reading_units:
                return
            self.reading_units.add(host)
        threading.Thread(target=self.read_units, args=(host, unread), daemon=True).start()

    def read_units(self, host: str, paths: list[str]) -> None:
        """The peer's units read once, as the hub tab would read them, for the relay to keep."""
        try:
            for path in paths:
                if not self.read_anew(host, path):
                    return
        finally:
            with self.lock:
                self.reading_units.discard(host)

    def read_anew(self, host: str, path: str) -> bool:
        """One read of the peer, kept as the relay keeps it; whether the peer answered at all."""
        try:
            status, _, body = self.peer_get(host, urllib.parse.quote(path), {}, self.read_wait(host))
        except (OSError, http.client.HTTPException):
            return False
        if status == 200:
            self.remember(host, path, body)
        return True


def silent(host: str, is_slow: bool) -> str:
    """What a peer that does not answer is said to do."""
    return f"{host} answers too slowly" if is_slow else f"{host} does not answer"


def kept_read(path: str) -> bool:
    """A read of a peer whose answer the relay keeps."""
    return path == "/api/hub" or path.startswith("/api/u/")


def relayed_location(host: str, location: str) -> str:
    """A redirect the peer answers, to a path of its own, as the address it has under the relay."""
    return RELAY + host + location if location.startswith("/") and not location.startswith("//") else location
