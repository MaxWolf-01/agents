"""The hub's landscape: when it is drawn, what the drawing is asked, what stands while one fails, and the view that pages and tools share.

The drawing itself is mx/landscape/test_landscape.py's, but for the full-path checks at the end, which run it.
The oracle is the ticket the-work-as-a-graph and what `container-hub --help` says of /landscape and /api/landscape.
"""

import json
import os
import queue
import subprocess
import time
from pathlib import Path

import pytest

import browsing
from check import free_port
from fakes import Hub, InProcess, World, page, process_kept, started, with_trellis
from hub.landscape import printed
from hub_checks import ORCHESTRATOR, TREE


class Drawings:
    """The hub's landscape, whose command each check lets end as it says; `asked` holds what each run was asked."""

    def __init__(self, w: InProcess):
        self.w, self.of, self.asked = w, w.hub.landscape, []
        self.of.run = self.run
        self.ends: queue.Queue = queue.Queue()
        self.heard: queue.Queue = queue.Queue()
        w.hub.kept.page_listeners.append(self.heard)

    def run(self, asked: bytes) -> bytes:
        self.asked.append(json.loads(asked))
        said = self.ends.get(timeout=30)
        if isinstance(said, Exception):
            raise said
        return said

    def told(self) -> dict:
        return self.heard.get(timeout=30)

    def drawn(self, says: bytes | Exception) -> dict:
        """A drawing made from its start to its end; what the pages are told last."""
        self.of.open()
        self.told()
        self.ends.put(says)
        return self.told()

    def later(self, seconds: float) -> None:
        """The hub's clock that long after the last drawing landed."""
        self.w.clock.now = self.of.drawn.stat().st_mtime + seconds


@pytest.fixture
def drawings(w: InProcess) -> Drawings:
    return Drawings(w)


def test_a_drawing_is_made_as_the_page_opens_and_the_pages_hear_of_its_start_and_its_end(drawings: Drawings) -> None:
    assert (drawings.of.state()["drawing"], drawings.asked) == (False, []), "a hub nobody opened it on draws nothing"
    assert drawings.of.open() == (200, {"drawing": True, "failed": "", "view": {}})
    assert drawings.told() == {"type": "landscape", "drawing": True, "failed": ""}
    drawings.of.open()  # a second page
    drawings.ends.put(b"one")
    assert drawings.told() == {"type": "landscape", "drawing": False, "failed": ""}
    assert (drawings.of.drawn.read_bytes(), len(drawings.asked)) == (b"one", 1)


def test_a_page_opened_within_a_minute_of_a_drawing_takes_that_one(drawings: Drawings) -> None:
    drawings.drawn(b"one")
    drawings.later(50)
    assert drawings.of.open()[1]["drawing"] is False
    drawings.later(70)
    drawings.drawn(b"two")
    assert (drawings.of.drawn.read_bytes(), len(drawings.asked)) == (b"two", 2)


def test_a_drawing_that_fails_says_why_and_the_last_one_stays_until_one_lands(drawings: Drawings) -> None:
    drawings.drawn(b"one")
    drawings.later(70)
    assert drawings.drawn(RuntimeError("no tracker at ~/lamp")) == {"type": "landscape", "drawing": False, "failed": "no tracker at ~/lamp"}
    assert (drawings.of.state()["failed"], drawings.of.drawn.read_bytes()) == ("no tracker at ~/lamp", b"one")
    assert drawings.drawn(b"two")["failed"] == "" == drawings.of.state()["failed"]


@pytest.mark.parametrize(("stderr", "why"), [(b"Traceback:\n  a line\ntracker.Refused: no such field\n", "tracker.Refused: no such field"), (b"", "it exited with 3")])
def test_a_run_that_failed_is_told_by_the_last_line_it_said(stderr: bytes, why: str) -> None:
    assert printed(subprocess.CompletedProcess([], 0, b"drawn", stderr)) == b"drawn"
    with pytest.raises(RuntimeError, match=f"^{why}$"):
        printed(subprocess.CompletedProcess([], 3, b"half", stderr))


def test_the_drawing_is_asked_with_the_units_their_session_pages_and_the_judgments(w: InProcess) -> None:
    agent = w.repo("alpha", TREE) / "agent"
    page(agent / "board.html")
    w.registered(ORCHESTRATOR)
    judgments = page(w.home / "judged.json", json.dumps({f"{ORCHESTRATOR}/Q1": {"urgent": 3, "important": 1}}))
    w.hub = w.loaded(w.hub.kept.state, judgments=judgments)
    drawings = Drawings(w)
    drawings.drawn(b"")
    kept = w.home / ".claude/session-pages" / ORCHESTRATOR
    w.turn_record(kept, 1, "Lamps", questions=("Q1",))
    page(kept / "index.html")
    w.opened(agent / "tickets/map-columns.md", ORCHESTRATOR)
    drawings.later(70)
    drawings.drawn(b"")
    [before], [after] = (asked["units"] for asked in drawings.asked)
    assert (before["page"], after["page"]) == ("", str(kept))
    assert (after["unit"], after["repo"], [a["handle"] for a in after["asks"]], after["board"]) == (ORCHESTRATOR, "alpha", ["Q1"], f"/f{agent}/board.html")
    assert drawings.asked[1]["judged"][f"{ORCHESTRATOR}/Q1"]["urgent"] == 3


def test_the_view_is_what_was_set_last_and_every_listener_hears_what_moved_and_by_whom(drawings: Drawings) -> None:
    drawings.of.look({"view": {"ask": "quiet", "selected": "alpha:map-columns"}, "by": "a page"})
    code, said = drawings.of.look({"view": {"selected": None, "show": ["alpha:csv-import"]}})
    assert (code, said["view"]) == (200, {"ask": "quiet", "show": ["alpha:csv-import"]})
    assert [drawings.told() for _ in range(2)] == [
        {"type": "landscape-view", "view": {"ask": "quiet", "selected": "alpha:map-columns"}, "by": "a page"},
        {"type": "landscape-view", "view": {"selected": None, "show": ["alpha:csv-import"]}, "by": None}]


@pytest.mark.parametrize("view", [{"zoom": "2"}, {"show": "alpha:csv-import"}, {"selected": 3}])
def test_a_view_no_address_can_hold_is_refused_and_moves_nothing(drawings: Drawings, view: dict) -> None:
    code, said = drawings.of.look({"view": {"ask": "quiet", **view}})
    assert (code, next(iter(view)) in said["error"]) == (400, True)
    assert (drawings.of.view, drawings.heard.empty()) == ({}, True)


PROBE = r"""
import json, os, sys, time, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

origin, state, tickets, session = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
seen = {}

def asked(address, body=None):
    request = urllib.request.Request(origin + address, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(request))

def drawn_anew():
    # as a page opened a while after the last drawing has it
    os.utime(state / "landscape.json", (time.time() - 100,) * 2)
    asked("/api/landscape/draw", {})

with sync_playwright() as pw:
    browser = pw.chromium.launch()
    errors = []

    def opened(address, of=browser, **how):
        page = of.new_context(**{"viewport": {"width": 1300, "height": 850}, **how}).new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(origin + address)
        return page

    heads = lambda page, text: page.wait_for_function("(t) => document.querySelector('#side h2')?.textContent === t", arg=text)
    counts = lambda page, n: page.wait_for_function("(n) => tickets.length === n", arg=n)
    held = lambda page: dict(part.split("=") for part in page.evaluate("decodeURIComponent(location.search.slice(1))").split("&"))

    page = opened("/landscape")
    counts(page, 9)
    seen["the first drawing lands on the page that asked for it"] = page.locator("#when").inner_text().strip() != ""

    page.keyboard.press("f")
    page.keyboard.type("restore drill")
    page.keyboard.press("Enter")
    heads(page, "Restore drill")
    page.keyboard.press("Escape")
    page.keyboard.press("f")
    page.keyboard.type("restore drill")
    page.keyboard.press("Enter")
    heads(page, "Restore drill")
    seen["what the user selects is in the address and heard over the hub"] = [held(page)["selected"], asked("/api/landscape")["view"]["selected"]]

    page.click("[data-act=more]")
    page.click("[data-act=more]")
    page.wait_for_timeout(600)  # the picture's own flight
    near = page.evaluate("cam.k")
    (tickets / "offsite-copy.md").write_text((tickets / "restore-drill.md").read_text().replace("Restore drill", "Offsite copy"))
    drawn_anew()
    counts(page, 10)
    seen["a new drawing is swapped in under the zoom and the selection"] = [page.evaluate("cam.k") == near, page.locator("#side h2").inner_text(), held(page)["selected"]]

    asked("/api/landscape/view", {"view": {"selected": "lamp:keymap-layers", "ask": "quiet"}})
    heads(page, "Keymap layers")
    seen["a view set over the hub shows on the open page"] = [held(page)["ask"], page.locator("#picks .pill[aria-pressed=true]").inner_text()]

    (state / "landscape-names.json").write_text("{not json")
    drawn_anew()
    page.wait_for_function("document.querySelector('#when').textContent.includes('failed')")
    late = opened("/landscape?ask=quiet&selected=lamp:keymap-layers")
    heads(late, "Keymap layers")
    late.wait_for_function("document.querySelector('#when').textContent.includes('failed')")
    seen["a drawing that fails says so and the last one stays"] = [page.evaluate("tickets.length"), late.evaluate("tickets.length"), "JSONDecodeError" in late.locator("#when").get_attribute("data-tip")]
    seen["an address opens what it holds"] = [late.locator("#picks .pill[aria-pressed=true]").inner_text(), late.locator("#side h2").inner_text()]
    (state / "landscape-names.json").unlink()

    (state / "landscape.json").write_text('{"at": 1, "things": [{}]}')
    os.utime(state / "landscape.json", (time.time() - 100,) * 2)
    old = opened("/landscape")
    counts(old, 10)
    seen["a last drawing the page cannot read is replaced"] = True
    errors.clear()  # what the page said of that one

    shades = {}
    for scheme in ("light", "dark"):
        phone = opened("/landscape", viewport={"width": 390, "height": 844}, color_scheme=scheme, has_touch=True, is_mobile=True)
        counts(phone, 10)
        shades[scheme] = phone.evaluate("getComputedStyle(document.body).backgroundColor")
        seen[f"{scheme} at 390 px runs off no side"] = phone.evaluate("document.documentElement.scrollWidth")
    seen["day and night differ"] = shades["light"] != shades["dark"]

    tab = opened("/")
    tab.wait_for_selector(f".unit[data-unit='{session}'], #landscape")
    tab.wait_for_function("document.getElementById('status').textContent === 'hub: connected'")
    tab.keyboard.press("Control+Alt+Shift+L")
    def landscape():
        tab.wait_for_function("[...document.querySelectorAll('iframe')].some((f) => f.contentWindow?.location.pathname === '/landscape' && f.contentDocument.querySelector('#when'))")
        frame = next(f for f in tab.frames if "/landscape" in f.url)
        frame.wait_for_function("tickets.length === 10")
        return frame
    frame = landscape()
    asked("/api/landscape/view", {"view": {"selected": "lamp:restore-drill"}})
    heads(frame, "Restore drill")
    seen["the hub tab passes a view set over the hub on"] = held(frame)["selected"]
    frame.click("#list")
    tab.wait_for_selector("#queue-overlay.on")
    tab.keyboard.press("Escape")
    asked("/api/landscape/view", {"view": {"selected": session}})
    heads(frame, "Tending the lamp")
    frame.click("#side .go a")
    tab.wait_for_function("(s) => localStorage.getItem('hub:current') === s", arg=session)
    seen["a session opens in the hub tab"] = [len(tab.context.pages), tab.evaluate("localStorage.getItem('hub:over')")]
    tab.click("#landscape")
    frame = landscape()
    asked("/api/landscape/view", {"view": {"selected": "lamp:restore-drill"}})
    heads(frame, "Restore drill")
    frame.click("#side .go a")
    tab.wait_for_function("[...document.querySelectorAll('iframe')].some((f) => f.contentWindow?.location.pathname.endsWith('/tickets/restore-drill.md'))")
    seen["a ticket opens in the hub tab"] = [len(tab.context.pages), tab.evaluate("localStorage.getItem('hub:over')")]
    seen["errors"] = errors
print(json.dumps(seen))
"""

SLUGS = ("restic-bucket", "prune-snapshots", "restore-drill", "keymap-layers", "debounce-firmware", "chord-modifier", "vocoder-pitch", "phoneme-table", "mel-spectrogram")


@pytest.mark.full_path
@pytest.mark.starts_process
def test_the_landscape_page(tmp_path: Path) -> None:
    """A hub's page from its tracker in git to the browser: drawn, swapped, failed, addressed, and opened over the hub tab."""
    port = free_port()
    with process_kept():
        made = World(port, scratch=tmp_path)
        agent = made.repo("lamp", [(slug, None, ORCHESTRATOR) for slug in SLUGS]) / "agent"
        for slug in SLUGS:
            path = agent / "tickets" / f"{slug}.md"
            path.write_text(path.read_text().replace(f"# {slug}\n", f"# {slug.replace('-', ' ').capitalize()}\n"))
        made.commit(agent, "title the tickets", "tickets")
        page(agent / "board.html")
    with_trellis(made.home)
    hub = Hub(tmp_path, "desk", "--port", str(port))
    hub.home, hub.env = made.home, made.env
    hub.start()
    running = subprocess.Popen(["sleep", "600"], env=hub.env)
    made.registered(ORCHESTRATOR, pid=running.pid, started=started(running.pid), name="Tending the lamp", at=time.time())
    try:
        seen = browsing.run(["probe", f"http://127.0.0.1:{port}", tmp_path / "desk/state", agent / "tickets", ORCHESTRATOR], code=PROBE, timeout=150, env=dict(os.environ))
    finally:
        running.kill()
        running.wait()
        hub.stop()
    assert seen.returncode == 0, seen.stderr[-3000:] + hub.log.read_text()[-2000:]
    assert json.loads(seen.stdout) == {
        "the first drawing lands on the page that asked for it": True,
        "what the user selects is in the address and heard over the hub": ["lamp:restore-drill"] * 2,
        "a new drawing is swapped in under the zoom and the selection": [True, "Restore drill", "lamp:restore-drill"],
        "a view set over the hub shows on the open page": ["quiet", "Untouched"],
        "a drawing that fails says so and the last one stays": [10, 10, True],
        "an address opens what it holds": ["Untouched", "Keymap layers"],
        "a last drawing the page cannot read is replaced": True,
        "light at 390 px runs off no side": 390,
        "dark at 390 px runs off no side": 390,
        "day and night differ": True,
        "the hub tab passes a view set over the hub on": "lamp:restore-drill",
        "a session opens in the hub tab": [1, ""],
        "a ticket opens in the hub tab": [1, ""],
        "errors": [],
    }
