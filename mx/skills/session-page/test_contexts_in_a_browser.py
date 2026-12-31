# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""One page over the contexts a session has had. The seam is the rendered pages of a chain of contexts, served over http as the
hub serves them, in headless Chromium; the oracle is the ticket conversations-renew-their-context.
Run: pytest -m full_path test_contexts_in_a_browser.py"""

import json
import os
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

import base_harness
import browsing
from session_checks import Context
from session_page import CARRIED, HANDOFF, PAGE, read_session, write_page

pytestmark = pytest.mark.full_path

SHOW = Path(__file__).resolve().parents[1] / "show"
FIRST, SECOND, THIRD = "11111111-0000-4000-8000-000000000000", "22222222-0000-4000-8000-000000000000", "33333333-0000-4000-8000-000000000000"

PROBE = r"""
import functools, http.server, json, os, shutil, sys, threading
from playwright.sync_api import sync_playwright

steps, root, first = sys.argv[1:4]

class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_): pass

server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=root))
threading.Thread(target=server.serve_forever, daemon=True).start()
with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=shutil.which("chromium"),
                                 args=[f"--mx-run={os.environ.get('MX_RUN') or os.getcwd()}", "--disable-smooth-scrolling"])
    context = browser.new_context(permissions=["clipboard-read", "clipboard-write"], viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    page = context.new_page()
    page.set_default_timeout(15_000)
    errors, out = [], {}
    page.on("pageerror", lambda e: errors.append(str(e)))
    turns = lambda: page.evaluate("[...document.querySelectorAll('.turns [data-block]')].map((b) => b.id)")
    marks = lambda: page.evaluate("[...document.querySelectorAll('#scroll-bar .tick')].map((t) => t.getAttribute('href').slice(1))")
    stops = lambda: page.evaluate("[...document.querySelectorAll('.context-end .stop')].filter((s) => s.checkVisibility()).map((s) => s.innerText.trim())")
    more = lambda: page.evaluate("[...document.querySelectorAll('.earlier-turns')].filter((s) => s.checkVisibility()).map((s) => s.innerText.trim().replace(/\\s+/g, ' '))")
    shows = lambda id: page.wait_for_selector("#" + id, state="attached")
    where = lambda: page.evaluate("document.querySelector('.blk.cur')?.id ?? null")
    page.goto(f"http://127.0.0.1:{server.server_port}/{first}/index.html" if first else root)
    page.wait_for_load_state()
    exec(steps)
    out["errors"] = errors
    browser.close()
print(json.dumps(out))
"""


def drive(page: Path, steps: str, over_http: bool = True) -> dict:
    for tool in ("uv", "chromium"):
        if not shutil.which(tool):
            pytest.skip(f"no {tool} to drive the page with")
    where = [str(page.parent.parent), page.parent.name] if over_http else [page.as_uri(), ""]
    done = browsing.run(["probe", steps, *where], code=PROBE, env=os.environ | {"PYTHONPATH": str(SHOW)})
    assert done.returncode == 0, f"probe: {done.stderr.strip()[-2000:]}"
    out = json.loads(done.stdout)
    assert out.pop("errors") == []
    return out


LINES = ["A line of the turn, long enough to take some room.\n"] * 12


def rendered(context: Context) -> Path:
    write_page(read_session(context.directory, context.transcript), datetime.now(UTC))
    return context.directory / PAGE


def numbered_on(session: str, before: Context, day: int) -> Context:
    here = Context(session, day=day, before=before.directory.name)
    here.count = before.count
    (here.directory / HANDOFF).write_text("# Go on\n")
    return here


def three_contexts(long: int = 1) -> tuple[Context, Context, Context]:
    first = Context(FIRST)
    for n in (1, 2):
        first.turn(f"message {n}", *LINES)
    calls = [{"type": "assistant", "timestamp": first.at.isoformat(), "message": {"id": "m1", "role": "assistant", "content": [
        {"type": "tool_use", "id": "c1", "name": "Bash", "input": {"command": "echo the first context"}}]}}]
    with first.transcript.open("a") as f:
        f.writelines(json.dumps(call) + "\n" for call in calls)
    second = numbered_on(SECOND, first, day=1)
    second.turn("message 3", *LINES, "It rests on [turn 01](#t01).")
    third = numbered_on(THIRD, second, day=2)
    for n in (4, 5):
        third.turn(f"message {n}", *LINES * long)
    one_session(first, second, third)
    for context in (first, second, third):
        rendered(context)
    return first, second, third


def one_session(*contexts: Context) -> None:
    """The contexts are those of one session on record, by whose code each page keeps the reader's place."""
    base_harness.save(base_harness.DEFAULTS | {"id": "k7m4xffffffffff2", "code": "k7m4", "contexts": [
        {"id": context.directory.name, "harness": "claude", "since": 0, "why": "new"} for context in contexts]})


@pytest.mark.starts_process
def test_the_page_opens_on_the_newest_contexts_turns_and_lengthens_by_one_context_at_a_time_back_to_the_first() -> None:
    *_, newest = three_contexts()
    out = drive(rendered(newest), """
read = lambda: [turns(), marks(), stops(), more()]
out["opened"] = read()
page.click(".context-end:not([hidden]) .earlier-turns")
shows("t03")
out["once"] = [*read(), where()]
page.click("#scroll-bar-more")
shows("t01")
out["twice"] = [*read(), page.is_visible("#scroll-bar-more")]
out["open"] = page.evaluate("[...document.querySelectorAll('.turns details.turn[open]')].map((t) => t.id)")
out["handoffs"] = page.evaluate("[...document.querySelectorAll('.stop a')].map((a) => a.href.split('/').slice(-2))")
page.evaluate("window.was = true; setTimeout(() => location.reload())")
page.wait_for_function("!window.was && document.getElementById('t01')")
out["reloaded"] = turns()
""")
    own, second, first = ["t05", "t04"], ["t03"], ["t02", "t01"]
    ids, bar, stops, more = out["opened"]
    assert (ids, bar, [s.split() for s in stops]) == (own, own, [["fresh", "context", "handoff"]]) and re.fullmatch(r"1 earlier turn \d{4}-\d\d-\d\d", *more)
    ids, bar, stops, more, at = out["once"]
    assert (ids, bar, len(stops), at) == (own + second, own + second, 2, "t03") and re.match("2 earlier turns", *more)
    ids, bar, stops, more, control = out["twice"]
    assert (ids, bar, len(stops), more, control) == (own + second + first,) * 2 + (2, [], False)
    assert out["open"] == ["t05"] and out["handoffs"] == [[THIRD, HANDOFF], [SECOND, HANDOFF]]
    assert out["reloaded"] == ids, "a reload, as each turn's end brings one, keeps what the reader asked for"


@pytest.mark.starts_process
def test_a_turn_of_an_earlier_context_is_reached_by_its_number_a_link_to_it_and_a_link_to_its_page() -> None:
    first, _, newest = three_contexts()
    # what it took over from the context before is no turn of its own
    (newest.directory / "turns" / CARRIED).write_text("---\ndate: 2026-10-05\n---\n\n# Carried over from the context before\n")
    newest.turn("message 6", "See [turn 02](#t02).", f"And [the first]({(first.directory / PAGE).as_uri()}#t01).")
    page = rendered(newest)
    out = drive(page, """
page.click("#t06 a[href='#t02']")
shows("t02")
page.wait_for_function("document.querySelector('.blk.cur')?.id === 't02'")
out["link"] = page.evaluate("document.getElementById('t02').open")
def fresh(url):  # a tab of its own, which keeps no place yet
    global page
    page = page.context.new_page()
    page.goto(url)
base = page.url.split("#")[0]
fresh(base)
page.click("#t06 a[href$='/index.html#t01']")
page.wait_for_function("document.querySelector('.blk.cur')?.id === 't01'")
out["page"] = page.url
fresh(base)
for key in ("t", "1", "Enter"):
    page.keyboard.press(key)
page.wait_for_function("document.querySelector('.blk.cur')?.id === 't01'")
fresh(base + "#t03")
page.wait_for_function("document.querySelector('.blk.cur')?.id === 't03'")
""")
    assert out["link"] and f"/{THIRD}/index.html" in out["page"], "it stays on the session's page"


@pytest.mark.starts_process
def test_a_reader_among_the_turns_stays_there_when_the_context_is_replaced_under_them() -> None:
    first, second, third = three_contexts(long=4)
    page = rendered(third)
    fourth = numbered_on("44444444-0000-4000-8000-000000000000", third, day=3)
    fourth.turn("message 6", *LINES)
    one_session(first, second, third, fourth)
    rendered(fourth)
    out = drive(page, f"""
for key in ("G", "o"):
    page.keyboard.press(key)
page.mouse.move(400, 500); page.mouse.wheel(0, 1000)
page.wait_for_function("document.querySelector('.blk.cur')?.id === 't04'")
page.goto(page.url.replace({THIRD!r}, {fourth.directory.name!r}))
shows("t04")
page.wait_for_function("document.querySelector('.blk.cur')?.id === 't04'")
out["turns"] = turns()
""")
    assert out == {"turns": ["t06", "t05", "t04"]}


@pytest.mark.starts_process
def test_the_log_of_an_earlier_contexts_turn_is_read_from_that_context() -> None:
    *_, newest = three_contexts()
    out = drive(rendered(newest), """
page.keyboard.press("t"); page.keyboard.press("2"); page.keyboard.press("Enter")
shows("t02")
page.wait_for_function("document.querySelector('.blk.cur')?.id === 't02'")
page.keyboard.press("l")
page.wait_for_function("document.body.innerText.includes('echo the first context')")
""")
    assert out == {}


@pytest.mark.starts_process
def test_contexts_that_each_began_at_turn_one_stand_on_one_page_and_each_link_stays_in_its_own() -> None:
    """As sessions of before numbers ran on, whose Q1 is each another question."""
    first = Context(FIRST)
    first.turn("message 1", *LINES)
    first.turn("message 2", "As [turn 01](#t01) says.")
    first.found(1, ("How deep is the pond?", "Two metres."))
    record = first.directory / "turns" / "01.md"
    record.write_text(record.read_text() + "\n## Questions\n\n- [Q1] **Which pump?**\n  - (a) the old\n  - (b) the new\n")
    answered = first.directory / "turns" / "02.md"
    answered.write_text(answered.read_text().replace("---\n\n#", "answered:\n  Q1: a\n---\n\n#", 1))
    rendered(first)
    second = Context(SECOND, day=1, before=FIRST)
    second.turn("message 1", *LINES)
    out = drive(rendered(second), """
page.click(".earlier-turns")
page.wait_for_function("document.querySelectorAll('.turns [data-block]').length === 3")
out["turns"] = turns()
page.evaluate("document.getElementById('t02').open = true")
page.click("#t02 .prose a[href*='t01']")
out["turn"] = where()
page.click("#t02 .answers a")
out["asked"] = where()
page.keyboard.press("y")
out["copied"] = page.evaluate("navigator.clipboard.readText()")
out["marked"] = page.evaluate("[...document.querySelectorAll('#scroll-bar .tick[data-state]')].map((t) => t.getAttribute('href').slice(1))")
page.keyboard.press("l")
out["log"] = page.wait_for_selector(".log-head .v-num").inner_text()
""")
    theirs = f"{FIRST[:8]}-t01"
    assert "**Which pump?**" in out.pop("copied")
    assert out == {"turns": ["t01", "t02", theirs], "turn": theirs, "asked": theirs, "marked": [theirs], "log": "01"}


@pytest.mark.starts_process
def test_a_context_that_has_said_nothing_yet_opens_on_the_turns_of_the_one_before() -> None:
    _, _, third = three_contexts()
    fourth = numbered_on("44444444-0000-4000-8000-000000000000", third, day=3)
    out = drive(rendered(fourth), """
shows("t05")
out["turns"] = turns()
out["open"] = page.evaluate("[...document.querySelectorAll('.turns details.turn[open]')].map((t) => t.id)")
""")
    assert out == {"turns": ["t05", "t04"], "open": ["t05"]}


@pytest.mark.starts_process
def test_a_page_opened_as_a_file_leads_to_the_page_before() -> None:
    _, second, newest = three_contexts()
    out = drive(rendered(newest), """
page.click(".context-end:not([hidden]) .earlier-turns")
page.wait_for_url("**/22222222*/index.html")
out["turns"] = turns()
""", over_http=False)
    assert out == {"turns": ["t03"]}


@pytest.mark.starts_process
def test_the_quote_of_a_reply_leads_into_the_turn_of_the_context_that_asked() -> None:
    before = Context(FIRST)
    before.turn("first of all\n\nso why is the pump loud?\n\nand go on", *LINES)
    before.found(1, ("Why is the pump loud?", "The bearing."))
    rendered(before)
    here = Context(SECOND, day=1, before=FIRST)
    here.turn("Again, my question from turn 01 of session 11111111 (2026-12-28):\n> so why is the pump loud?", *LINES)
    here.found(1, ("Why is the pump loud?", "Still the bearing."))
    out = drive(rendered(here), """
page.evaluate("document.querySelector('#t01').open = true")
page.click("#t01 .said.you > summary")
page.click("#t01 .quoted")
page.wait_for_function("joined.size === 1 && [...document.querySelectorAll('.said.you .msg > p')].some((p) => p.textContent === 'so why is the pump loud?' && p.checkVisibility())")
out["turns"] = turns()
""")
    assert out["turns"] == ["t01", "11111111-t01"]
