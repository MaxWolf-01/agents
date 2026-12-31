"""What the relay keeps of a peer's answers, the peer stood in for where its socket would be; the relay between two live
hubs is relay.test's."""

import gzip
import http.client
import json
import os
import queue
import select
import threading
import time

import pytest

from fakes import InProcess
from hub import other_hubs


class Peer:
    """A peer whose hub serves `pages`, each under an ETag of its content. `brought` is the bodies sent, by target."""

    def __init__(self, pages: dict[str, bytes]):
        self.pages, self.brought = pages, []

    def request(self, host, method, target, headers, body, timeout) -> tuple[int, http.client.HTTPMessage, bytes]:
        got, page = http.client.HTTPMessage(), self.pages[target]
        got["ETag"] = tag = f'"{page.hex()}"'
        if headers.get("If-None-Match") == tag:
            return 304, got, b""
        self.brought.append(target)
        got["Content-Encoding"] = "gzip"
        return 200, got, gzip.compress(page)


@pytest.fixture
def peer(w: InProcess, monkeypatch: pytest.MonkeyPatch) -> Peer:
    peer = Peer({"/a": b"first", "/b": b"other"})
    monkeypatch.setattr(w.hub.peers, "peer_request", peer.request)
    return peer


def test_a_peers_page_is_brought_over_again_only_where_it_changed(w: InProcess, peer: Peer) -> None:
    look = lambda target: w.hub.peers.peer_get("laptop", target, {}, 1)[::2]
    assert [look("/a"), look("/a"), look("/b")] == [(200, b"first"), (200, b"first"), (200, b"other")]
    peer.pages["/a"] = b"second"
    assert [look("/a"), look("/a"), look("/b")] == [(200, b"second"), (200, b"second"), (200, b"other")]
    assert peer.brought == ["/a", "/b", "/a"]


def test_a_browser_that_holds_a_page_the_relay_does_not_is_told_it_is_unchanged(w: InProcess, peer: Peer) -> None:
    assert w.hub.peers.peer_get("laptop", "/a", {"If-None-Match": f'"{b"first".hex()}"'}, 1)[::2] == (304, b"")


def test_the_relay_lets_go_of_the_page_looked_at_longest_ago_first(w: InProcess, peer: Peer, monkeypatch: pytest.MonkeyPatch) -> None:
    peer.pages["/c"] = b"third"
    monkeypatch.setattr(other_hubs, "ANSWERS_HOLD", 2 * len(gzip.compress(b"first")))  # each of the three as long
    for target in ("/a", "/b", "/a", "/c", "/a", "/b"):
        w.hub.peers.peer_get("laptop", target, {}, 1)
    assert peer.brought == ["/a", "/b", "/c", "/b"]


def test_a_page_too_large_to_keep_costs_none_of_those_kept(w: InProcess, peer: Peer, monkeypatch: pytest.MonkeyPatch) -> None:
    peer.pages["/b"] = bytes(range(256))
    monkeypatch.setattr(other_hubs, "ANSWERS_HOLD", 100)
    for target in ("/a", "/b", "/a"):
        w.hub.peers.peer_get("laptop", target, {}, 1)
    assert peer.brought == ["/a", "/b"]


@pytest.fixture
def ended(w: InProcess, monkeypatch: pytest.MonkeyPatch) -> queue.Queue:
    """Gets the path of each ask behind an answer as that ask ends, once its listeners are told."""
    ended, run_ask = queue.Queue(), w.hub.peers.run_ask

    def run_and_say(host, path, target, headers):
        try:
            run_ask(host, path, target, headers)
        finally:
            ended.put(path)

    monkeypatch.setattr(w.hub.peers, "run_ask", run_and_say)
    return ended


def an_end(ended: queue.Queue) -> str:
    try:
        return ended.get(timeout=30)
    except queue.Empty:
        pytest.fail("no ask behind an answer ended within 30 s")


def told(q: queue.Queue) -> list[dict]:
    return [q.get_nowait() for _ in range(q.qsize())]


def test_a_silent_peer_answers_at_once_from_last_read_and_coalesces_one_ask(
    w: InProcess, ended: queue.Queue, monkeypatch: pytest.MonkeyPatch,
) -> None:
    hub = w.hub
    hub.peers.sockets["laptop"] = w.home / "laptop.sock"
    old_body = {"units": [{"unit": "s1", "session": "s1", "state": "idle"}], "usage": [], "host": "laptop"}
    new_body = {"units": [{"unit": "s1", "session": "s1", "state": "busy"}], "usage": [], "host": "laptop"}
    t0 = w.clock.now
    hub.peers.reads["laptop"] = {"/api/hub": {"at": t0, "body": old_body}}

    release = threading.Event()
    calls: list[str] = []
    reply = [new_body]

    def blocked_request(host, method, target, headers, body, timeout):
        calls.append(target)
        release.wait(30)
        raw = json.dumps(reply[0]).encode()
        got = http.client.HTTPMessage()
        got["Content-Type"] = "application/json"
        return 200, got, raw

    monkeypatch.setattr(hub.peers, "peer_request", blocked_request)
    q: queue.Queue = queue.Queue()
    wake = os.eventfd(0, os.EFD_NONBLOCK | os.EFD_CLOEXEC)
    hub.peers.join_relay("laptop", q, wake)
    try:
        began = time.monotonic()
        answers = [hub.relay_kept_answer("laptop", "/api/hub", "/api/hub", {}) for _ in range(5)]
        assert ended.empty() and time.monotonic() - began < other_hubs.READ_WAIT, "the relay waited for the peer"
        for code, said in answers:
            assert code == 200
            assert said["units"][0]["state"] == "idle"
            assert said["read_at"] == t0 and said["stale"] == {"at": t0}

        # When the peer answers with a different body, listeners are told via wake + queue
        release.set()
        assert an_end(ended) == "/api/hub"
        assert calls.count("/api/hub") == 1, "concurrent tabs coalesce into one peer ask"
        assert select.select([wake], [], [], 0)[0]
        assert {"type": "disk", "units": []} in told(q)
        code, fresh = hub.relay_kept_answer("laptop", "/api/hub", "/api/hub", {})
        assert code == 200 and fresh["units"][0]["state"] == "busy" and "stale" not in fresh
        an_end(ended)

        # An unchanged re-ask emits no disk event (no refresh loop), including right after a peer recovers from failure
        hub.peers.failed["laptop"] = (TimeoutError("timed out"), 5.0, time.monotonic() - 2.0)
        told(q)
        os.eventfd_read(wake)
        w.clock.tick(10)  # past fresh window so it asks again and marks stale
        code, cached = hub.relay_kept_answer("laptop", "/api/hub", "/api/hub", {})
        assert code == 200 and "unreachable" in cached
        an_end(ended)
        assert select.select([wake], [], [], 0)[0]
        events = told(q)
        assert all(e["type"] != "disk" for e in events)
        assert any(e["type"] == "fresh" and "heard_at" in e for e in events)
    finally:
        release.set()
        hub.peers.leave_relay("laptop", q)
        os.close(wake)


def test_a_never_answered_silent_peer_answers_at_once_and_marks_unreachable_once_timed_out(
    w: InProcess, ended: queue.Queue, monkeypatch: pytest.MonkeyPatch,
) -> None:
    hub = w.hub
    hub.peers.sockets["silent"] = w.home / "silent.sock"
    release = threading.Event()

    def silent_request(host, method, target, headers, body, timeout):
        release.wait(30)
        raise TimeoutError("timed out")

    monkeypatch.setattr(hub.peers, "peer_request", silent_request)
    q: queue.Queue = queue.Queue()
    wake = os.eventfd(0, os.EFD_NONBLOCK | os.EFD_CLOEXEC)
    hub.peers.join_relay("silent", q, wake)
    try:
        began = time.monotonic()
        code, index = hub.relay_kept_answer("silent", "/api/hub", "/api/hub", {})
        u_code, _ = hub.relay_kept_answer("silent", "/api/u/s1", "/api/u/s1", {})
        assert ended.empty() and time.monotonic() - began < other_hubs.READ_WAIT, "the relay waited for the peer"
        assert code == 200 and index["units"] == [] and index["read_at"] is None and index["stale"] == {"at": None}
        assert u_code == 503

        release.set()
        assert {an_end(ended), an_end(ended)} == {"/api/hub", "/api/u/s1"}
        assert select.select([wake], [], [], 0)[0]
        assert any(e["type"] == "unreachable" and not e["slow"] for e in told(q))

        release.clear()
        err, wait, _ = hub.peers.failed["silent"]
        hub.peers.failed["silent"] = err, wait, time.monotonic() - 2.0  # past the second in which nothing is asked again
        began = time.monotonic()
        code, failed = hub.relay_kept_answer("silent", "/api/hub", "/api/hub", {})
        assert ended.empty() and time.monotonic() - began < other_hubs.READ_WAIT, "the relay waited for the peer"
        assert code == 502 and failed["unreachable"]["at"] is None and not failed["unreachable"]["slow"]

        # Per-unit reads do not start a background ask while the peer's index has failed
        assert not hub.peers.ask_behind("silent", "/api/u/s1", "/api/u/s1", {})
        assert hub.relay_kept_answer("silent", "/api/u/s1", "/api/u/s1", {})[0] == 502
    finally:
        release.set()
        hub.peers.leave_relay("silent", q)
        os.close(wake)


def test_relay_kept_answer_serves_copies_review_marks_and_write_refreshes(
    w: InProcess, monkeypatch: pytest.MonkeyPatch,
) -> None:
    hub = w.hub
    hub.peers.sockets["laptop"] = w.home / "laptop.sock"
    hub.kept.review = True
    asked: list[tuple[str, str, bool]] = []
    monkeypatch.setattr(hub.peers, "ask_behind", lambda host, path, target, headers, force_again=False: asked.append((host, path, force_again)) or True)

    # Never answered, no copy, in review mode: carries review queue marks.
    code, empty = hub.relay_kept_answer("laptop", "/api/hub", "/api/hub", {})
    assert code == 200 and "queue" in empty and empty["stale"] == {"at": None}

    # With a local copy and no prior read: answers from copy marked stale with copy's timestamp.
    copy_body = {"units": [{"unit": "c1", "session": "c1", "state": "ended"}], "usage": [], "host": "laptop"}
    monkeypatch.setattr(hub.units, "with_copies", lambda host, body, path: copy_body if path == "/api/hub" else None)
    monkeypatch.setattr(hub.owner, "copy_of", lambda host: type("Copy", (), {"at": 1234.0})())
    code, copied = hub.relay_kept_answer("laptop", "/api/hub", "/api/hub", {})
    assert code == 200 and copied["read_at"] == 1234.0 and copied["stale"] == {"at": 1234.0}

    # With a failed peer and a copy: answers 200 marked unreachable with last/copy time.
    hub.peers.failed["laptop"] = (TimeoutError("timed out"), 5.0, time.monotonic())
    code, down = hub.relay_kept_answer("laptop", "/api/hub", "/api/hub", {})
    assert code == 200 and "unreachable" in down and down["read_at"] is None

    # clear_failed restores reachability once stream bytes arrive, and notifies other open streams.
    q1: queue.Queue = queue.Queue()
    q2: queue.Queue = queue.Queue()
    w1, w2 = os.eventfd(0, os.EFD_NONBLOCK | os.EFD_CLOEXEC), os.eventfd(0, os.EFD_NONBLOCK | os.EFD_CLOEXEC)
    hub.peers.join_relay("laptop", q1, w1)
    hub.peers.join_relay("laptop", q2, w2)
    try:
        hub.peers.slow_peers.add("laptop")
        assert hub.peers.clear_failed("laptop", exclude=q1) is True
        assert "laptop" not in hub.peers.failed and "laptop" not in hub.peers.slow_peers
        assert q1.empty()
        assert q2.get_nowait() == {"type": "reached"}
    finally:
        hub.peers.leave_relay("laptop", q1)
        hub.peers.leave_relay("laptop", q2)
        os.close(w1)
        os.close(w2)

    # Cached read in review mode also attaches review queue marks.
    hub.peers.reads["laptop"] = {"/api/hub": {"at": 1250.0, "body": copy_body}}
    code, cached = hub.relay_kept_answer("laptop", "/api/hub", "/api/hub", {})
    assert code == 200 and "queue" in cached and cached["heard_at"] == 1250.0

    # ask_after_write + posted_units + drain_relay helpers.
    asked.clear()
    assert other_hubs.posted_units(b'{"unit": "u1"}') == ("u1",)
    assert other_hubs.posted_units(b"not-json") == ()
    assert other_hubs.posted_units(None) == ()
    hub.peers.ask_after_write("laptop", other_hubs.posted_units(b'{"unit": "u1"}'), {"X": "1"})
    assert asked == [("laptop", "/api/hub", True), ("laptop", "/api/u/u1", True)]

    q: queue.Queue = queue.Queue()
    wake = os.eventfd(0, os.EFD_NONBLOCK | os.EFD_CLOEXEC)
    try:
        q.put({"type": "fresh", "read_at": 1250.0})
        os.eventfd_write(wake, 1)
        framed = other_hubs.drain_relay(q, wake)
        assert framed == b'data: {"type": "fresh", "read_at": 1250.0}\n\n'
    finally:
        os.close(wake)


@pytest.mark.parametrize("method, path, seconds", [
    ("GET", "/api/move-targets", 5), ("POST", "/api/copies", 5), ("GET", "/diff", 330), ("POST", "/api/start", 330),
])
def test_a_peer_that_hangs_is_waited_on_for_minutes_only_where_it_may_take_them(w: InProcess, method: str, path: str, seconds: float) -> None:
    assert w.hub.peers.wait_for("laptop", method, path) == seconds
