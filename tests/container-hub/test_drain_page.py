"""The hub and the drain: what the tabs hear of it, what a page may have it do, and the page of what each week went into.

The drain is a command of its own, whose answers are tests/test_drain.py's.
The oracle is the ticket the-battery-and-the-lever-in-one-panel and what `container-hub --help` says of /drain and /api/drain.
"""

import fcntl
import json
import os
import queue
import subprocess
import time
from pathlib import Path

import pytest

import browsing
import drained_week
from check import BIN, free_port, uv_homes
from fakes import Hub, InProcess, World, page, process_kept, request, started, with_trellis
from hub.drain import NONE
from hub.translation import Script
from hub_checks import ORCHESTRATOR

WEEK = {"running": True, "budgets": {"agy/gemini": {"name": "Gemini"}}}


class Command:
    """The hub's drain, whose command answers as each check lets it; `asked` holds the words of each run."""

    def __init__(self, w: InProcess):
        w.hub = w.loaded(w.hub.kept.state, drain=("drain",))
        self.of, self.asked, self.ends = w.hub.drain, [], ("", "", 0)
        self.of.run = self.run
        self.heard: queue.Queue = queue.Queue()
        w.hub.kept.page_listeners.append(self.heard)

    def run(self, args: tuple[str, ...]) -> subprocess.CompletedProcess:
        self.asked.append(args)
        if isinstance(self.ends, Exception):
            raise self.ends
        out, err, code = self.ends
        return subprocess.CompletedProcess(args, code, out, err)


@pytest.fixture
def drain(w: InProcess) -> Command:
    return Command(w)


def test_each_state_the_drain_says_is_told_and_once_it_says_no_more_why_with_the_last_state_kept(drain: Command) -> None:
    drain.of.hear([json.dumps(WEEK) + "\n", "ssh: connect to host pc port 22: No route to host\n", "\n"])
    assert [drain.heard.get_nowait() for _ in range(2)] == [
        {"type": "drain", "state": WEEK, "failed": ""},
        {"type": "drain", "state": WEEK, "failed": "ssh: connect to host pc port 22: No route to host"}]
    assert drain.of.told()["state"] == WEEK
    drain.of.hear([json.dumps(WEEK)])
    assert [drain.heard.get_nowait()["failed"] for _ in range(2)] == ["", "the drain is no longer followed"]


@pytest.mark.parametrize("line", ["12", "null", '{"error": "x"}', "{half"])
def test_a_line_that_is_no_state_is_taken_for_none(drain: Command, line: str) -> None:
    drain.of.hear([line])
    assert (drain.heard.get_nowait()["state"], drain.heard.empty()) == (None, True)


def test_a_page_has_the_drain_do_what_it_says_in_its_own_words(drain: Command) -> None:
    words = ["prompt", "--", "--all of it; $(rm)"]
    assert drain.of.act({"args": words}) == (200, {"ok": True})
    assert drain.asked == [tuple(words)]


@pytest.mark.parametrize("args", [[], ["run"], ["stop"], ["_item", "1"], "set", ["set", 3], [["set"]]])
def test_nothing_but_the_acts_of_a_page_reaches_the_command(drain: Command, args: object) -> None:
    assert (drain.of.act({"args": args})[0], drain.asked) == (400, [])


@pytest.mark.parametrize(("ends", "said"), [
    (("", "a line before\ndrain: --until is from 0 to 100\n", 2), (409, "drain: --until is from 0 to 100")),
    (("", "╭─ Error ─╮\n│ no such budget │\n╰─────────╯\n", 2), (409, "no such budget")),
    (("", "", 255), (409, "it ended with 255")),
    (subprocess.TimeoutExpired("drain", 60), (502, "the drain did not answer in 60 s"))])
def test_a_refusal_is_told_in_the_drains_own_last_words(drain: Command, ends: object, said: tuple[int, str]) -> None:
    drain.ends = ends
    want = said[0], {"error": said[1]}
    assert (drain.of.act({"args": ["pause"]}), drain.of.done("agy/gemini", "a", "b"), drain.of.result("distil", "x")) == (want, want, want)


def test_what_a_week_went_into_and_what_came_of_an_item_are_the_drains_own_answers(drain: Command) -> None:
    drain.ends = json.dumps({"items": []}), "", 0
    assert drain.of.done("--x", "2026-12-28 09:00", "2027-01-04 09:00") == (200, {"items": []})
    drain.ends = "---\nitem: a\n---\nIt holds.\n", "", 0
    assert drain.of.result("distil", "--x") == (200, {"text": "---\nitem: a\n---\nIt holds.\n"})
    assert [args[args.index("--"):] for args in drain.asked] == [("--", "--x"), ("--", "distil", "--x")]  # nothing named is taken for an option


def test_a_hub_with_no_drain_says_so_and_follows_none(w: InProcess) -> None:
    w.hub.drain.start()
    assert w.hub.drain.told() == {"state": None, "failed": NONE}
    assert w.hub.drain.act({"args": ["pause"]}) == (409, {"error": NONE})


def test_the_streams_name_the_version_of_the_drains_page(w: InProcess) -> None:
    w.hub.script = Script(translate=lambda _: b"")
    w.hub.drain_page = page(w.scratch / "drain.html", "one")
    one = w.hub.code_versions()["drain"]
    page(w.hub.drain_page, "two")
    assert w.hub.code_versions()["drain"] not in (one, None)


PROBE = r"""
import json, os, shutil, sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright

origin, drained, session, pictures = sys.argv[1], Path(sys.argv[2]), sys.argv[3], os.environ.get("DRAIN_PICTURES")
seen = {}
def until(done, what):
    deadline = time.monotonic() + 20
    while not done():
        assert time.monotonic() < deadline, f"waited for {what}"
        page.wait_for_timeout(50)  # the log is the drain's, which tells this probe nothing

logged = lambda kind: [line for line in map(json.loads, (drained / "state/log.jsonl").read_text().splitlines()) if line["type"] == kind]

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM") or shutil.which("chromium"))
    errors = []

    def opened(address, **how):
        page = browser.new_context(**{"viewport": {"width": 1300, "height": 950}, "reduced_motion": "reduce", "color_scheme": "light", **how}).new_page()
        page.set_default_timeout(10_000)
        page.on("pageerror", lambda e: (errors.append(e.stack or str(e)), print(errors[-1], file=sys.stderr)))
        page.goto(origin + address)
        return page

    def pictured(page, name, *schemes):
        for scheme in (schemes or ("light", "dark")) if pictures else ():
            page.emulate_media(color_scheme=scheme)
            page.screenshot(path=f"{pictures}/{name}-{scheme}.png")

    said = lambda page: page.locator(".said").inner_text()
    says = lambda page, text: page.wait_for_function("(t) => document.querySelector('.said').innerText.includes(t)", arg=text)
    typed = lambda page: page.locator("textarea").input_value()

    page = opened("/drain?budget=agy/gemini")
    page.wait_for_selector("h3")
    pictured(page, "page")
    seen["it opens on the subscription asked for, its limit in words"] = (page.locator("h1").inner_text(), said(page).split("\n")[0])

    dot = page.locator(".grip .dot").bounding_box()
    x, y = dot["x"] + 8, dot["y"] + 8
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x - 60, y - 20, steps=4)
    page.mouse.move(x - 130, y - 34, steps=4)
    pictured(page, "dragged", "light")
    page.mouse.up()
    page.wait_for_function("document.querySelector('textarea').value.includes('papers, take Gemini down to')")
    limit = logged("limit")[-1]["to"]
    seen["a drag writes its sentence into the prompt, and the limit is that sentence's"] = (limit["words"] in typed(page), logged("prompt")[-1]["to"] == typed(page), 60 < limit["until"] < 97, limit["by"] is not None)

    page.keyboard.press("g")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    page.wait_for_function("(t) => document.querySelector('textarea').value.includes(t)", arg=f"down to {100 - limit['until'] - 2:g}%")
    seen["the arrows move the point, and the keyboard stays on it"] = (logged("limit")[-1]["to"]["until"] - limit["until"], page.evaluate("document.activeElement.classList.contains('grip')"))

    page.click("[data-act=menu][data-menu=until]")
    pictured(page, "menu", "light")
    page.click(".menu button:last-child")
    page.wait_for_selector(".menu", state="detached")
    page.keyboard.press("f")
    says(page, "as fast as it can")
    page.keyboard.press("p")
    says(page, "paused")
    page.wait_for_function("document.querySelector('[data-pace=pause]').ariaChecked === 'true'")
    page.keyboard.press("e")
    says(page, "may take it")

    page.keyboard.press("w")
    page.keyboard.press("Control+End")
    page.keyboard.type(" And no more videos on Sundays.")
    page.keyboard.press("Enter")
    page.wait_for_selector(".words:not(.changed)")
    page.wait_for_function("document.activeElement === document.body")
    until(lambda: "Sundays" in logged("prompt")[-1]["to"], "the prompt in the log")
    seen["words typed and sent are the prompt"] = logged("prompt")[-1]["to"].endswith(" And no more videos on Sundays.")

    page.keyboard.press("j")
    page.wait_for_selector(".result:has-text('It holds up')")
    pictured(page, "result", "light")
    seen["a result opens under its item, without the head it is kept with"] = page.locator(".result").inner_text().split("\n")[0]
    page.keyboard.press("Escape")
    page.locator("[data-act=job][data-job=videos]").click()
    seen["a kind of work pressed lists its items alone"] = sorted(set(page.locator("section .kind").all_inner_texts()))
    page.keyboard.press("[")
    page.wait_for_selector(".who :text('wasted')")
    seen["an earlier week is as it went, with nothing to press"] = (page.locator(".lever, .words, .grip").count(), page.locator(".use rect").count() > 3)
    pictured(page, "earlier", "light")
    page.keyboard.press("]")
    page.keyboard.press("4")
    page.wait_for_selector("h1:text('agy Claude')")
    pictured(page, "fast")
    page.keyboard.press("1")
    page.wait_for_selector("h1:text-is('Claude')")
    pictured(page, "wasted")
    page.keyboard.press("?")
    page.wait_for_selector("dialog[open], .keys-card, [role=dialog]")
    pictured(page, "about", "light")

    tab = opened(f"/u/{session}", viewport={"width": 1500, "height": 950})
    tab.wait_for_selector("#batteries .battery")
    seen["the rail has a battery for each subscription"] = tab.locator("#batteries .name").all_inner_texts()
    framed = tab.frame_locator("iframe[src*='/drain']")
    tab.click("#batteries [data-budget='agy/gemini']")
    framed.locator("h1:text('Gemini')").wait_for()
    tab.click("#batteries [data-budget='claude/helferline']")
    framed.locator("h1:text('Helferline')").wait_for()
    framed.locator("h3").first.wait_for()
    tab.mouse.move(900, 400)
    pictured(tab, "tab")
    framed.locator("[data-pace=pause]").click()
    tab.wait_for_function("fetch('/api/drain').then((r) => r.json()).then((d) => d.state.budgets['claude/helferline'].paused)")
    seen["a press in the tab's frame reaches the drain"] = framed.locator("#batteries button").count()
    framed.locator("body").press("Control+Alt+Shift+U")
    tab.wait_for_selector("iframe[src*='/drain']", state="detached")

    tab.evaluate("location.hash = 'drain=agy/gemini'")
    framed.locator("h1:text('Gemini')").wait_for()
    asked = opened("/#drain=agy/3p", viewport={"width": 1500, "height": 950})
    asked.frame_locator("iframe[src*='/drain']").locator("h1:text('agy Claude')").wait_for()
    seen["an address opens a week over the tab, and is then the tab's own again"] = ["#" in t.url for t in (tab, asked)]

    phone = opened("/drain", viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
    phone.wait_for_selector("h3, .dim")
    pictured(phone, "phone")
    seen["no page is wider than a phone"] = phone.evaluate("document.documentElement.scrollWidth <= innerWidth")
    seen["errors"] = errors
    browser.close()
print(json.dumps(seen))
"""


@pytest.mark.full_path
@pytest.mark.starts_process
def test_the_drain_page(tmp_path: Path) -> None:
    """From the drain's log to the browser and back: a week read, limited by a drag and in words, and looked back at, alone and in the hub tab."""
    port = free_port()
    with process_kept():
        made = World(port, scratch=tmp_path)
    with_trellis(made.home)
    drained_week.write(tmp_path / "drained", time.time())
    hub = Hub(tmp_path, "desk", "--port", str(port), "--drain", f"{BIN.parents[1]}/bin/drain")
    hub.home, hub.env = made.home, {**made.env, **uv_homes(), "DRAIN_DIR": str(tmp_path / "drained/state"), "DRAIN_JOBS": str(tmp_path / "drained/jobs")}
    hub.start()
    running = subprocess.Popen(["sleep", "600"], env=hub.env)
    made.registered(ORCHESTRATOR, pid=running.pid, started=started(running.pid), name="Tending the lamp", at=time.time())
    try:
        request(port, "POST", "/api/open", {"target": str(page(made.home / "show/lamp/index.html")), "session": ORCHESTRATOR})
        with (tmp_path / "drained/state/loop.lock").open("w") as loop:  # held, as by a drain that runs
            fcntl.flock(loop, fcntl.LOCK_EX)
            seen = browsing.run(["probe", f"http://127.0.0.1:{port}", tmp_path / "drained", ORCHESTRATOR], code=PROBE, timeout=200, env=dict(os.environ))
    finally:
        running.kill()
        running.wait()
        hub.stop()
    assert seen.returncode == 0, seen.stderr[-3000:] + hub.log.read_text()[-2000:]
    assert json.loads(seen.stdout) == {
        "it opens on the subscription asked for, its limit in words": ["Gemini", "The drain may take it down to 3% every week."],
        "a drag writes its sentence into the prompt, and the limit is that sentence's": [True, True, True, True],
        "the arrows move the point, and the keyboard stays on it": [2, True],
        "words typed and sent are the prompt": True,
        "a result opens under its item, without the head it is kept with": "It holds up, with one doubt.",
        "a kind of work pressed lists its items alone": ["videos"],
        "an earlier week is as it went, with nothing to press": [0, True],
        "the rail has a battery for each subscription": ["Claude", "Helferline", "Gemini", "agy Claude"],
        "a press in the tab's frame reaches the drain": 0,
        "an address opens a week over the tab, and is then the tab's own again": [False, False],
        "no page is wider than a phone": True,
        "errors": [],
    }


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_drain_that_cannot_be_followed_says_why_on_the_page(w: InProcess, tmp_path: Path) -> None:
    broken = page(tmp_path / "broken", "#!/bin/sh\necho 'no route to host' >&2\nexit 255\n")
    broken.chmod(0o755)
    w.hub = w.loaded(w.hub.kept.state, drain=(str(broken),))
    heard: queue.Queue = queue.Queue()
    w.hub.kept.page_listeners.append(heard)
    w.hub.drain.start()
    assert heard.get(timeout=60) == {"type": "drain", "state": None, "failed": "no route to host"}
    assert w.hub.drain.act({"args": ["pause"]}) == (409, {"error": "no route to host"})
