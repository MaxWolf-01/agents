"""The house style's schemes.js in Chromium and Firefox: pages of two kinds and one that frames them, served from one
origin, and one opened as a file. The browsers are conftest.py's. Run: make test-full-path TESTS=mx/skills/show/test_schemes.py.
"""

import json
import shutil
import subprocess
import urllib.parse
from pathlib import Path

import pytest

import house_css

pytestmark = pytest.mark.full_path

PAGE = """<!doctype html><html data-kind="%s"><title>herbarium</title>
<link rel="stylesheet" href="house-style/tokens.css"><script src="house-style/schemes.js"></script>
<script>window.worn = () => { const { theme, day, night } = document.documentElement.dataset; return `${theme}: ${theme === "day" ? day : night}` }
const first = worn(), changes = []; addEventListener("schemechange", () => changes.push(worn()))</script>
<header style="display:flex"><button id="scheme" style="margin-left:auto">scheme</button></header>
<p style="background:var(--ground)">Silene acaulis</p>%s<template id="about"><p>Every sheet.</p></template>
<script src="house-style/keys.js"></script><script>pageKeys([...schemeKeys])</script>"""

PROBE = r"""
import functools, http.server, json, sys, threading
from pathlib import Path
from playwright.sync_api import sync_playwright

name, root = sys.argv[1:]
class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args): pass
server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=root))
threading.Thread(target=server.serve_forever, daemon=True).start()
origin, seen, threw = f"http://127.0.0.1:{server.server_port}", {}, []
with sync_playwright() as pw:
    browser = getattr(pw, name).launch()
    context = browser.new_context(viewport={"width": 700, "height": 600}, color_scheme="light", reduced_motion="reduce")
    context.set_default_timeout(120_000)
    context.on("weberror", lambda e: threw.append(str(e.error)))
    def opened(address):
        page = context.new_page()
        page.goto(address)
        return page
    worn = lambda page: page.evaluate("worn()")
    sample = lambda scheme, half="night": f'.scheme-card [aria-label="{scheme}, by {half}"]'
    away = lambda page: page.mouse.move(300, 500)
    diff, report = opened(f"{origin}/diff.html"), opened(f"{origin}/report.html")

    seen["before a pick"] = [worn(diff), worn(report)]
    diff.click("#scheme")
    seen["offered"] = diff.locator(".scheme-card [aria-pressed]").evaluate_all("all => all.map((el) => el.ariaLabel)")
    box, button = diff.locator(".scheme-card").bounding_box(), diff.locator("#scheme").bounding_box()
    seen["the card hangs at its button, in the window"] = [0 <= box["y"] - button["y"] - button["height"] < 12, box["x"] >= 0, box["x"] + box["width"] <= 700]
    seen["sample's ground"] = diff.locator(sample("Soot") + " i").evaluate("el => getComputedStyle(el).backgroundColor")
    diff.hover(sample("Slate"))
    seen["under the pointer"] = [worn(diff), diff.evaluate("getComputedStyle(document.querySelector('p')).backgroundColor")]
    away(diff)
    seen["pointer gone"] = worn(diff)
    diff.click(sample("Soot"))
    away(diff)
    seen["clicked"] = [worn(diff), worn(report)]
    diff.click("#scheme")
    seen["a second click on the button"] = diff.locator(".scheme-card:popover-open").count()
    diff.reload()
    seen["reloaded"] = [worn(diff), diff.evaluate("[first, ...changes]")]

    report.bring_to_front()
    report.keyboard.press("I")
    seen["opened by key, the keyboard is on"] = report.evaluate("document.activeElement.ariaLabel")
    def arrow(*keys):
        for key in keys: report.keyboard.press("Arrow" + key)
        return report.evaluate("document.activeElement.ariaLabel ?? document.activeElement.className")
    seen["arrowed"] = [arrow("Up"), worn(report)]
    seen["across"] = [arrow("Left"), arrow("Right"), arrow("Right"), arrow("Right")]
    seen["down"] = [arrow("Down"), arrow("Right"), arrow("Down"), worn(report), arrow("Down")]
    seen["back up"] = [arrow("Up"), arrow("Up"), arrow("Up")]
    seen["after a move across"] = [arrow("Left"), arrow("Down"), arrow("Up")]
    arrow("Down")
    report.keyboard.press("Shift+Tab")
    seen["after a tab"] = arrow("Down", "Up")
    report.keyboard.press("Escape")
    seen["escaped"] = [worn(report), report.locator(".scheme-card:popover-open").count()]
    report.keyboard.press("I")
    arrow("Up", "Right")
    report.keyboard.press("Enter")
    report.keyboard.press("Escape")
    seen["picked by key"] = worn(report)
    report.keyboard.press("i")
    seen["i"] = worn(report)
    report.emulate_media(color_scheme="dark")
    report.wait_for_function("worn() === 'night: slate'")
    report.emulate_media(color_scheme="light")
    report.wait_for_function("worn() === 'day: house'")
    report.keyboard.press("i")
    seen["i again"] = worn(report)

    report.keyboard.press("I")
    every = report.locator(".scheme-card .every")
    seen["the button says"] = every.inner_text()
    away(report)
    every.click()
    seen["then"] = every.inner_text()
    diff.bring_to_front()  # a page behind another draws no frame, which the wait goes by
    diff.wait_for_function("worn() === 'night: slate'")
    seen["on every page"] = [worn(diff), worn(report), worn(opened(f"{origin}/other.html"))]
    report.bring_to_front()
    report.click(sample("House", "day"))
    seen["a pick after it"] = [worn(report), worn(diff), every.inner_text()]

    pinned = opened(f"{origin}/diff.html?theme=day")
    seen["?theme="] = worn(pinned)
    pinned.evaluate("localStorage.clear()")

    # Playwright's emulated scheme reaches into every frame, where otherwise a frame's is that of the page it stands in
    context.close()
    context = browser.new_context(color_scheme="null")
    context.set_default_timeout(120_000)
    context.on("weberror", lambda e: threw.append(str(e.error)))
    hub = opened(f"{origin}/hub.html")
    framed = lambda: [worn(hub), *(worn(next(f for f in hub.frames if f.url.endswith(kind))) for kind in ("diff.html", "report.html"))]
    settle = lambda *all: hub.wait_for_function("all => [worn(), ...Array.from({ length: frames.length }, (_, i) => frames[i].worn?.())].join() === all.join()", arg=all)
    settle("day: house", "day: house", "day: house")
    hub.keyboard.press("i")
    settle("night: house", "night: house", "night: house")
    seen["frames follow their page"] = framed()
    hub.frame_locator("iframe").first.locator("#scheme").click()
    hub.frame_locator("iframe").first.locator(sample("House", "day")).click()
    seen["but for one with a pick"] = framed()
    hub.reload()
    settle("night: house", "day: house", "night: house")
    seen["reloaded in its frame"] = [framed(), hub.frames[1].evaluate("[first, ...changes]")]
    second = hub.frame_locator("iframe").nth(1)
    second.locator("#scheme").click()
    second.locator(sample("Soot")).click()
    seen["a night picked by night in a frame"] = [framed()[2], worn(opened(f"{origin}/report.html"))]
    hub.bring_to_front()
    second.locator(".every").click()
    settle("night: soot", "night: soot", "night: soot")
    seen["used on every page from a frame"] = [framed(), worn(opened(f"{origin}/other.html"))]

    file = opened((Path(root) / "diff.html").as_uri())
    file.click("#scheme")
    seen["as a file"] = [worn(file), file.locator(".scheme-card [aria-pressed]").evaluate_all("all => all.map((el) => el.ariaLabel)")]
    alone = opened((Path(root) / "alone.html").as_uri())
    alone.click("#scheme")
    alone.click(sample("Soot"))
    alone.mouse.move(300, 500)
    seen["alone, as a file"] = [worn(alone)]
    alone.reload()
    seen["alone, as a file"].append(worn(alone))
seen["threw"] = threw
print(json.dumps(seen))
"""


@pytest.mark.starts_process
@pytest.mark.parametrize("browser", ["chromium", "firefox"])
def test_a_scheme_is_shown_picked_kept_and_followed(browser, playwright, tmp_path):
    command, env = playwright
    house = tmp_path / "house-style"
    shutil.copytree(house_css.TOKENS.parent, house)
    frames = '<iframe src="diff.html" width="600" height="400"></iframe><iframe src="report.html" width="600" height="400"></iframe>'
    for kind, inside in (("diff", ""), ("report", ""), ("other", ""), ("hub", frames)):
        (tmp_path / f"{kind}.html").write_text(PAGE % (kind, inside))
    (tmp_path / "alone.html").write_text(house_css.filled(PAGE % ("diff", ""), house_css.house_tokens()))
    done = subprocess.run([*command, browser, str(tmp_path)], input=PROBE, capture_output=True, text=True, timeout=600, env=env)
    assert done.returncode == 0, done.stderr[-3000:]
    seen = json.loads(done.stdout)

    assert seen["before a pick"] == ["day: house", "day: house"]
    assert seen["offered"] == ["House, by night", "Slate, by night", "Soot, by night", "House, by day"]
    assert seen["the card hangs at its button, in the window"] == [True, True, True]
    assert seen["sample's ground"] == "rgb(11, 11, 11)", "a sample wears its own scheme on a page that wears another"
    assert seen["under the pointer"] == ["night: slate", "rgb(11, 15, 20)"]
    assert seen["pointer gone"] == "day: house"
    assert seen["clicked"] == ["night: soot", "day: house"], "a pick is its kind of page's alone"
    assert seen["a second click on the button"] == 0
    assert seen["reloaded"] == ["night: soot", ["night: soot"]], "worn from the first, with no other before it"

    assert seen["opened by key, the keyboard is on"] == "House, by day"
    assert seen["arrowed"] == ["House, by night", "night: house"]
    assert seen["across"] == ["House, by night", "Slate, by night", "Soot, by night", "Soot, by night"], "a row has two ends"
    assert seen["down"] == ["House, by day", "House, by day", "every", "day: house", "every"], "the shorter row's last, then the button, and no further"
    assert seen["back up"] == ["House, by day", "Soot, by night", "Soot, by night"], "the column the way down left"
    assert seen["after a move across"] == ["Slate, by night", "House, by day", "Slate, by night"]
    assert seen["after a tab"] == "Soot, by night"
    assert seen["escaped"] == ["day: house", 0]
    assert seen["picked by key"] == "night: slate"
    assert seen["i"] == "day: house", "and the system's own half of the day is no pick, so the page follows the system from it"
    assert seen["i again"] == "night: slate"

    assert (seen["the button says"], seen["then"]) == ("Use Slate on every page", "Slate is on every page")
    assert seen["on every page"] == ["night: slate"] * 3
    assert seen["a pick after it"] == ["day: house", "night: slate", "Use House on every page"]
    assert seen["?theme="] == "day: house"

    assert seen["frames follow their page"] == ["night: house"] * 3
    assert seen["but for one with a pick"] == ["night: house", "day: house", "night: house"]
    assert seen["reloaded in its frame"] == [["night: house", "day: house", "night: house"], ["day: house"]]

    assert seen["a night picked by night in a frame"] == ["night: soot"] * 2, "the pick holds outside the frame, where the system has day"
    assert seen["used on every page from a frame"] == [["night: soot"] * 3, "night: soot"]
    assert seen["as a file"][0] == "day: house"
    assert {"House, by night", "House, by day"} <= set(seen["as a file"][1])
    assert seen["alone, as a file"] == ["night: soot", "day: house"], "kept while the page is open"
    assert seen["threw"] == []


REAL = r"""
import functools, http.server, json, os, sys, threading
from playwright.sync_api import sync_playwright

root, *paths = sys.argv[1:]
class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args): pass
server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=root))
threading.Thread(target=server.serve_forever, daemon=True).start()
seen = {}
with sync_playwright() as pw:
    browser = pw.chromium.launch(args=[f"--mx-run={os.environ.get('MX_RUN') or os.getcwd()}"])
    context = browser.new_context(viewport={"width": 700, "height": 700}, color_scheme="light")
    context.set_default_timeout(120_000)
    for path in paths:
        page, threw = context.new_page(), []
        page.on("pageerror", lambda e: threw.append(str(e)))
        worn = lambda: page.evaluate("(({ theme, day, night }) => [theme, theme === 'day' ? day : night, getComputedStyle(document.body).backgroundColor])(document.documentElement.dataset)")
        opens = lambda: page.evaluate("[...document.querySelectorAll('details.ticket')].filter((row) => row.open).length")
        page.goto(f"http://127.0.0.1:{server.server_port}/{path}")
        did = [worn()]
        page.keyboard.press("j")  # an item in hand, which Enter acts on
        page.click("#scheme")
        page.click('.scheme-card [aria-label="Slate, by night"]')
        page.keyboard.press("Escape")
        page.reload()
        did.append(worn())
        page.keyboard.press("j")
        before = opens()
        page.keyboard.press("I")
        page.keyboard.press("ArrowRight")
        page.keyboard.press("Enter")
        page.keyboard.press("Escape")
        did += [worn(), opens() - before]
        page.keyboard.press("i")
        did += [worn(), threw]
        seen[path] = did
        page.close()
print(json.dumps(seen))
"""


@pytest.mark.starts_process
def test_every_page_has_the_card_and_keeps_a_pick_of_its_own(playwright, tmp_path, board):
    import report_page
    import session_page

    command, env = playwright
    skills = house_css.HERE.parent
    fixtures = skills / "session-page/fixtures"
    (tmp_path / "old.py").write_text("one = 1\n")
    (tmp_path / "new.py").write_text("one = 2\n")
    subprocess.run([str(skills.parent / "bin/diffview"), f"{tmp_path}/old.py={tmp_path}/new.py", "-o", str(tmp_path / "diffview.html"), "--no-open", "--no-auto-summary"], check=True, capture_output=True, timeout=120)
    (tmp_path / "session.html").write_text(session_page.render_session(fixtures / "session", fixtures / "transcript.jsonl"))
    (tmp_path / "report.html").write_text(report_page.page_of(REPORT, [], None, tmp_path, tmp_path / "report.html"))
    for name in ("house-style", "fonts"):
        shutil.copytree(house_css.HERE / name, tmp_path / name)
    paths = ["diffview.html", "session.html", "report.html", "house-style/demo.html", str(Path(urllib.parse.urlparse(board).path).relative_to(tmp_path))]
    done = subprocess.run([*command, str(tmp_path), *paths], input=REAL, capture_output=True, text=True, timeout=600, env=env)
    assert done.returncode == 0, done.stderr[-3000:]
    house, slate, soot = ["day", "house", "rgb(244, 228, 205)"], ["night", "slate", "rgb(11, 15, 20)"], ["night", "soot", "rgb(11, 11, 11)"]
    # each page begins in the house, so no page before it left its pick on it
    assert json.loads(done.stdout) == {path: [house, slate, soot, 0, house, []] for path in paths}


REPORT = "# Workflow retro: herbarium\n\nRun 2026-12-25, over 2026-12-23 to 2026-12-25.\n\n## Findings\n\n- **F1 (new).** Sheets lose their labels.\n"
