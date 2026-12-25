"""What the relay keeps of a peer's answers, the peer stood in for where its socket would be; the relay between two live
hubs is relay.test's."""

import gzip
import http.client

import pytest

from fakes import InProcess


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
    monkeypatch.setattr(w.hub, "peer_request", peer.request)
    return peer


def test_a_peers_page_is_brought_over_again_only_where_it_changed(w: InProcess, peer: Peer) -> None:
    look = lambda target: w.hub.peer_get("laptop", target, {}, 1)[::2]
    assert [look("/a"), look("/a"), look("/b")] == [(200, b"first"), (200, b"first"), (200, b"other")]
    peer.pages["/a"] = b"second"
    assert [look("/a"), look("/a"), look("/b")] == [(200, b"second"), (200, b"second"), (200, b"other")]
    assert peer.brought == ["/a", "/b", "/a"]


def test_a_browser_that_holds_a_page_the_relay_does_not_is_told_it_is_unchanged(w: InProcess, peer: Peer) -> None:
    assert w.hub.peer_get("laptop", "/a", {"If-None-Match": f'"{b"first".hex()}"'}, 1)[::2] == (304, b"")


def test_the_relay_lets_go_of_the_page_looked_at_longest_ago_first(w: InProcess, peer: Peer, monkeypatch: pytest.MonkeyPatch) -> None:
    peer.pages["/c"] = b"third"
    monkeypatch.setattr(w.hub, "ANSWERS_HOLD", 2 * len(gzip.compress(b"first")))  # each of the three as long
    for target in ("/a", "/b", "/a", "/c", "/a", "/b"):
        w.hub.peer_get("laptop", target, {}, 1)
    assert peer.brought == ["/a", "/b", "/c", "/b"]


def test_only_a_peer_that_says_nothing_has_its_units_answered_without_asking_it(w: InProcess) -> None:
    def met(failed: Exception | None) -> bool:
        w.hub.heard("laptop", 0.0, failed)
        return "laptop" in w.hub.PEER_FAILED
    assert [met(failed) for failed in (TimeoutError(), ConnectionRefusedError(), TimeoutError(), None)] == [True, False, True, False]
