"""What the relay keeps of a peer's answers, the peer stood in for where its socket would be; the relay between two live
hubs is relay.test's."""

import gzip
import http.client

import pytest

from fakes import InProcess
from hub import peers as hub_peers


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
    monkeypatch.setattr(hub_peers, "ANSWERS_HOLD", 2 * len(gzip.compress(b"first")))  # each of the three as long
    for target in ("/a", "/b", "/a", "/c", "/a", "/b"):
        w.hub.peers.peer_get("laptop", target, {}, 1)
    assert peer.brought == ["/a", "/b", "/c", "/b"]


def test_a_page_too_large_to_keep_costs_none_of_those_kept(w: InProcess, peer: Peer, monkeypatch: pytest.MonkeyPatch) -> None:
    peer.pages["/b"] = bytes(range(256))
    monkeypatch.setattr(hub_peers, "ANSWERS_HOLD", 100)
    for target in ("/a", "/b", "/a"):
        w.hub.peers.peer_get("laptop", target, {}, 1)
    assert peer.brought == ["/a", "/b"]


@pytest.mark.parametrize("method, path, seconds", [
    ("GET", "/api/hub", 5), ("GET", "/api/move-targets", 5), ("GET", "/api/dir", 5),
    ("GET", "/diff", 330), ("POST", "/api/start", 330),
])
def test_a_peer_that_hangs_is_waited_on_for_minutes_only_where_it_may_take_them(w: InProcess, method: str, path: str, seconds: float) -> None:
    assert w.hub.peers.wait_for("laptop", method, path) == seconds
