"""The hub's landscape: when it is drawn, what the drawing is asked, what stands while one fails, and the view that pages and tools share.

The drawing itself is mx/landscape/test_landscape.py's, but for the full-path checks at the end, which run it.
The oracle is the ticket the-work-as-a-graph and what `container-hub --help` says of /landscape and /api/landscape.
"""

import contextlib
import json
import os
import queue
import select
import subprocess
import time
from pathlib import Path

import pytest

import browsing
from check import free_port
from fakes import Hub, InProcess, World, page, process_kept, request, started, with_trellis
from hub import landscape
from hub.landscape import VIEW, printed
from hub.translation import Script
from hub_checks import ORCHESTRATOR, TREE


class Drawings:
    """The hub's landscape, whose command each check lets end as it says; `asked` holds what each run was asked."""

    def __init__(self, w: InProcess):
        self.w, self.of, self.asked = w, w.hub.landscape, []
        self.of.run = self.run
        self.ends: queue.Queue = queue.Queue()
        self.heard: queue.Queue = queue.Queue()
        self.heard_in_the_tab: queue.Queue = queue.Queue()
        w.hub.kept.page_listeners.append(self.heard)
        w.hub.kept.listeners.append(self.heard_in_the_tab)

    def run(self, asked: bytes) -> bytes:
        self.asked.append(json.loads(asked))
        said = self.ends.get(timeout=120)
        if isinstance(said, Exception):
            raise said
        return said

    def told(self) -> dict:
        """What a page of it hears next, as a hub tab does."""
        event = self.heard.get(timeout=120)
        while (tab := self.heard_in_the_tab.get(timeout=120))["type"] != event["type"]:
            pass  # a hub tab hears of its units too
        assert tab == event
        return event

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


@pytest.mark.parametrize("opened", [0, 1])
def test_with_its_page_closed_nothing_is_drawn(drawings: Drawings, opened: int) -> None:
    drawings.w.registered(ORCHESTRATOR)
    for _ in range(opened):
        drawings.drawn(b"one")
    drawings.w.clock.tick(86400)
    drawings.w.rail()
    assert (drawings.of.state()["drawing"], len(drawings.asked)) == (False, opened)


def test_a_drawing_is_made_as_the_page_opens_and_the_pages_hear_of_its_start_and_its_end(drawings: Drawings) -> None:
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


def test_the_streams_name_the_pages_version_which_changes_with_the_page_and_is_none_without_it(w: InProcess) -> None:
    w.hub.landscape_page = page(w.scratch / "landscape.html", "one")
    w.hub.script = Script(translate=lambda _: b"")
    one = w.hub.code_versions()["landscape"]
    assert one == w.hub.code_versions()["landscape"]
    page(w.hub.landscape_page, "two")
    assert w.hub.code_versions()["landscape"] not in (one, None)
    w.hub.landscape_page.unlink()
    assert w.hub.code_versions()["landscape"] is None


def test_the_view_is_what_was_set_last_and_every_listener_hears_what_moved_and_by_whom(drawings: Drawings) -> None:
    drawings.of.look({"view": {"ask": "quiet", "selected": "alpha:map-columns"}, "by": "a page"})
    code, said = drawings.of.look({"view": {"selected": None, "show": ["alpha:csv-import"]}})
    assert (code, said["view"]) == (200, {"ask": "quiet", "show": ["alpha:csv-import"]})
    assert [drawings.told() for _ in range(2)] == [
        {"type": "landscape-view", "view": {"ask": "quiet", "selected": "alpha:map-columns"}, "by": "a page"},
        {"type": "landscape-view", "view": {"selected": None, "show": ["alpha:csv-import"]}, "by": None}]


def test_a_question_set_after_measures_and_a_span_of_ones_own_comes_with_its_own(drawings: Drawings) -> None:
    drawings.of.look({"view": {"height": "agents", "colour": "priority", "size": "same", "back": "1h", "selected": "alpha:map-columns"}})
    assert drawings.of.look({"view": {"ask": "waiting"}})[1]["view"] == {"ask": "waiting", "selected": "alpha:map-columns"}


@pytest.mark.parametrize("view", [{"zoom": "2"}, {"show": "alpha:csv-import"}, {"height": "presing"}])
def test_a_view_no_address_can_hold_is_refused_and_moves_nothing(drawings: Drawings, view: dict) -> None:
    code, said = drawings.of.look({"view": {"ask": "quiet", **view}})
    assert (code, next(iter(view)) in said["error"]) == (400, True)
    assert (drawings.of.view, drawings.heard.empty()) == ({}, True)


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_drawing_that_takes_too_long_is_ended_with_all_it_started(w: InProcess, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    hangs = page(tmp_path / "hangs", f"#!/bin/sh\nsleep 600 &\necho $! > {tmp_path}/pid\nwait\n")
    hangs.chmod(0o755)
    monkeypatch.setattr(landscape, "DRAWS", hangs)
    w.hub.landscape.LONGEST = 10.0
    with pytest.raises(RuntimeError, match="it took over 10 s"):
        w.hub.landscape.run(b"{}")
    with contextlib.suppress(ProcessLookupError):  # which says it is gone
        assert select.select([os.pidfd_open(int((tmp_path / "pid").read_text()))], [], [], 120)[0], "what it started runs on"


PROBE = r"""
import json, os, shutil, sys, time, urllib.parse, urllib.request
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
    browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM") or shutil.which("chromium"))
    errors = []

    def opened(address, **how):
        page = browser.new_context(**{"viewport": {"width": 1300, "height": 850}, "reduced_motion": "reduce", **how}).new_page()
        page.set_default_timeout(120_000)
        page.on("pageerror", lambda e: errors.append(e.stack or str(e)))
        page.goto(origin + address)
        return page

    title = lambda page: page.locator("#side h2").inner_text()
    heads = lambda page, text: page.wait_for_function("(t) => document.querySelector('#side h2')?.textContent === t", arg=text)
    counts = lambda page, n: page.wait_for_function("(n) => tickets.length === n", arg=n)
    held = lambda page: page.evaluate("Object.fromEntries(new URLSearchParams(location.search))")
    asks = lambda page: page.locator("#picks .pill[aria-pressed=true]").inner_text()
    camera = lambda page: page.evaluate("[cam.x, cam.y, cam.k]")

    def press(page, *keys):
        for key in keys:
            page.keyboard.press(key)

    page = opened("/landscape")
    press(page, "v")
    seen["with nothing drawn yet an hour buys no NaN"] = "NaN" not in title(page)
    press(page, "v")
    counts(page, 9)
    seen["the first drawing lands on the page that asked for it"] = page.locator("#when").inner_text().strip() != ""
    seen["a ticket is as old as its first commit"] = page.evaluate("since(days(X.get('lamp:restore-drill').born))")
    seen["the view's words are the page's"] = page.evaluate("({ ask: Object.keys(ASK), ...MAY, back: Object.keys(BACK), still: Object.keys(STILL) })")

    press(page, "f")
    page.keyboard.type("restore drill")
    press(page, "Enter", "Enter")
    heads(page, "Restore drill")
    seen["what the user selects is in the address and heard over the hub"] = [held(page)["selected"], asked("/api/landscape")["view"]["selected"]]
    page.click("#side button.thread")
    seen["a thread opened out of a find empties the box"] = page.input_value("#find")
    press(page, "f")
    page.keyboard.type("restore drill")
    seen["a find lets go of the thread"] = "thread" in held(page)
    press(page, "Enter", "Enter")
    heads(page, "Restore drill")

    press(page, "Escape")
    second = page.evaluate("+nth(1).dataset.v")
    press(page, "j", "j", "o")
    seen["o goes into the row in hand"] = page.evaluate("S.thread") == second
    press(page, "O", "Escape", "o")
    into = [title(page)]
    for key in "oOO":
        press(page, key)
        into.append(title(page))
    seen["o goes into the first thread, and once more into the first thing in it, and O comes back out"] = [
        into[0] == into[2], into[1] not in (into[0], into[3]), "threads" in into[3]]
    # nine tickets that wait, of which the hour view lists eight
    long = opened("/landscape")
    counts(long, 9)
    long.evaluate("() => { S.view = 'hour'; hour.all = Array.from({ length: 9 }, () => hour.all[0]); S.time = 1e6; sidebar(); }")
    cut = lambda: long.evaluate("[!!side.querySelector('[data-act=all]'), S.all]")
    states = [cut()]
    for key in "oO":
        press(long, key)
        states.append(cut())
    seen["with no row in hand o shows the rest of a list cut short, and O cuts it again"] = states
    long.close()

    press(page, "f")
    page.keyboard.type("restore drill")
    press(page, "Enter", "Enter")
    heads(page, "Restore drill")

    page.click("[data-act=more]")
    page.click("[data-act=more]")
    near = camera(page)
    (tickets / "offsite-copy.md").write_text((tickets / "restore-drill.md").read_text().replace("Restore drill", "Offsite copy"))
    drawn_anew()
    counts(page, 10)
    seen["a new drawing is swapped in under the zoom and the selection"] = [camera(page) == near, title(page), held(page)["selected"]]

    asked("/api/landscape/view", {"view": {"selected": "lamp:keymap-layers", "ask": "pressing"}})
    heads(page, "Keymap layers")
    seen["a view set over the hub shows on the open page"] = [held(page)["ask"], asks(page)]
    seen["what a ticket is tied to"] = page.locator("#side .local [data-tie]").all_inner_texts()
    press(page, "Escape", "v")
    seen["an hour of the user's"] = [held(page)["view"], title(page), page.locator("#side .r[data-id]").all_inner_texts()]
    longer = opened("/landscape?view=hour&time=90")
    heads(longer, "1.5 h buys 100% of what waits on you")
    seen["the best use of a minute comes first"] = longer.locator("#side .r[data-id]").all_inner_texts()
    thread = longer.evaluate("D.threads[X.get('lamp:phoneme-table').thread]")
    seen["an address opens the rest of what it holds"] = []
    for view in ({"view": "hour", "time": "90", "thread": thread}, {"view": "land", "height": "quiet", "colour": "priority", "size": "agents", "back": "3d", "still": "14"}):
        one = opened("/landscape?" + urllib.parse.urlencode(view))
        one.wait_for_function("tickets.length > 0 && addressed")
        seen["an address opens the rest of what it holds"].append(view.items() <= held(one).items())
    with one.expect_navigation():
        one.evaluate("void hear({ type: 'code', landscape: 'newer' })")
    one.wait_for_function("tickets.length > 0 && addressed")
    seen["a page that runs older code reloads where it was"] = held(one)["height"]
    press(page, "v", "5")
    seen["a digit asks its question"] = [held(page)["view"], held(page)["ask"]]

    (state / "landscape-names.json").write_text("{not json")
    drawn_anew()
    page.wait_for_function("document.querySelector('#when').textContent.includes('failed')")
    late = opened("/landscape?ask=spent&selected=lamp:vocoder-pitch")
    heads(late, "Vocoder pitch")
    late.wait_for_function("document.querySelector('#when').textContent.includes('failed')")
    seen["a drawing that fails says so and the last one stays"] = [page.evaluate("tickets.length"), late.evaluate("tickets.length"), "JSONDecodeError" in late.locator("#when").get_attribute("data-tip")]
    seen["an address opens what it holds"] = asks(late)
    late = opened("/landscape?height=agents&colour=priority&size=same&show=lamp:restore-drill,lamp:mel-spectrogram")
    heads(late, "2 things shown")
    seen["measures and what is shown too"] = [late.locator("#legend select").evaluate_all("(all) => all.map((s) => s.value)"), late.locator("#side .r").count(), late.locator("#picks .pill[aria-pressed=true]").count()]
    (state / "landscape-names.json").unlink()

    (state / "landscape.json").write_text('{"at": 1, "things": [{"id": "lamp:restore-drill", "at": [0, 0], "thread": 0}]}')
    os.utime(state / "landscape.json", (time.time() - 100,) * 2)
    old = opened("/landscape")
    counts(old, 10)
    seen["a last drawing the page cannot read is replaced"] = asked("/api/landscape")["failed"]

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
    def landscape(n):
        tab.wait_for_function("[...document.querySelectorAll('iframe')].some((f) => f.contentWindow?.location.pathname === '/landscape' && f.contentDocument.querySelector('#when'))")
        frame = next(f for f in tab.frames if "/landscape" in f.url)
        frame.wait_for_function("(n) => tickets.length === n", arg=n)
        return frame
    frame = landscape(10)
    asked("/api/landscape/view", {"view": {"selected": "lamp:restore-drill"}})
    heads(frame, "Restore drill")
    seen["the hub tab passes a view set over the hub on"] = held(frame)["selected"]
    (tickets / "third-copy.md").write_text((tickets / "restore-drill.md").read_text().replace("Restore drill", "Third copy"))
    drawn_anew()
    landscape(11)  # a new drawing reaches it through the hub tab
    frame.click("#list")
    tab.wait_for_selector("#queue-overlay.on")
    tab.keyboard.press("Escape")
    asked("/api/landscape/view", {"view": {"selected": session}})
    heads(frame, "Tending the lamp")
    frame.click("#side .go a")
    tab.wait_for_function("(s) => localStorage.getItem('hub:current') === s", arg=session)
    seen["a session opens in the hub tab"] = [len(tab.context.pages), tab.evaluate("localStorage.getItem('hub:over')")]
    tab.click("#landscape")
    frame = landscape(11)
    asked("/api/landscape/view", {"view": {"selected": "lamp:restore-drill"}})
    heads(frame, "Restore drill")
    frame.click("#side .go a")
    tab.wait_for_function("[...document.querySelectorAll('iframe')].some((f) => f.contentWindow?.location.pathname.endsWith('/tickets/restore-drill.md'))")
    seen["a ticket opens in the hub tab"] = [len(tab.context.pages), tab.evaluate("localStorage.getItem('hub:over')")]
    tab = opened("/", viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
    tab.tap("#landscape")
    landscape(11)  # from a phone's hub tab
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
        for slug, says in {"mel-spectrogram": "status: review\npriority: 2\nsize: S\n", "phoneme-table": "status: review\npriority: 3\nsize: M\n",
                           "prune-snapshots": "status: review\npriority: 4\nsize: XS\n", "vocoder-pitch": "status: open\nblocked-by: [phoneme-table]\npriority: 1\nsize: S\n",
                           "chord-modifier": "status: open\nblocked-by: [keymap-layers]\npriority: 2\nsize: S\n"}.items():
            path = agent / "tickets" / f"{slug}.md"
            path.write_text(path.read_text().replace("status: open\npriority: 2\nsize: S\n", says))
        made.commit(agent, "title the tickets", "tickets")
        page(agent / "board.html")
    with_trellis(made.home)
    hub = Hub(tmp_path, "desk", "--port", str(port))
    hub.home, hub.env = made.home, made.env
    hub.start()
    running = subprocess.Popen(["sleep", "600"], env=hub.env)
    made.registered(ORCHESTRATOR, pid=running.pid, started=started(running.pid), name="Tending the lamp", at=time.time())
    try:
        request(port, "POST", "/api/open", {"target": str(agent / "tickets/restore-drill.md"), "session": ORCHESTRATOR})  # which puts the session in the tracker
        seen = browsing.run(["probe", f"http://127.0.0.1:{port}", tmp_path / "desk/state", agent / "tickets", ORCHESTRATOR], code=PROBE, timeout=400, env=dict(os.environ))
    finally:
        running.kill()
        running.wait()
        hub.stop()
    assert seen.returncode == 0, seen.stderr[-3000:] + hub.log.read_text()[-2000:]
    assert json.loads(seen.stdout) == {
        "with nothing drawn yet an hour buys no NaN": True,
        "the first drawing lands on the page that asked for it": True,
        "a ticket is as old as its first commit": "1 day",
        "the view's words are the page's": {key: [*VIEW[key]] for key in ("ask", "height", "colour", "size", "back", "still")},
        "what the user selects is in the address and heard over the hub": ["lamp:restore-drill"] * 2,
        "a thread opened out of a find empties the box": "",
        "a find lets go of the thread": False,
        "o goes into the row in hand": True,
        "with no row in hand o shows the rest of a list cut short, and O cuts it again": [[True, False], [False, True], [True, False]],
        "o goes into the first thread, and once more into the first thing in it, and O comes back out": [True, True, True],
        "a new drawing is swapped in under the zoom and the selection": [True, "Restore drill", "lamp:restore-drill"],
        "a view set over the hub shows on the open page": ["pressing", "What is pressing?"],
        "what a ticket is tied to": ["Tending the lamp\nsession", "Chord modifier"],
        # worth 8 for 20 min, 4 + 16 for 60 and 2 for 10, so the second does not fit the hour and the third does
        "an hour of the user's": ["hour", "1 h buys 33% of what waits on you", ["Mel spectrogram\nP2, 20 min", "Prune snapshots\nP4, 10 min"]],
        "the best use of a minute comes first": ["Mel spectrogram\nP2, 20 min", "Phoneme table\nopens 1, P3, 1 h", "Prune snapshots\nP4, 10 min"],
        "an address opens the rest of what it holds": [True, True],
        "a page that runs older code reloads where it was": "quiet",
        "a digit asks its question": ["land", "alive"],
        "a drawing that fails says so and the last one stays": [10, 10, True],
        "an address opens what it holds": "Where do agents work?",
        "measures and what is shown too": [["agents", "priority", "same"], 2, 0],
        "a last drawing the page cannot read is replaced": "",
        "light at 390 px runs off no side": 390,
        "dark at 390 px runs off no side": 390,
        "day and night differ": True,
        "the hub tab passes a view set over the hub on": "lamp:restore-drill",
        "a session opens in the hub tab": [1, ""],
        "a ticket opens in the hub tab": [1, ""],
        "errors": [],
    }
