"""The house style's keys.js in Chromium and Firefox, on a page that has one key of each kind.

The browsers are conftest.py's. Run: make test-full-path TESTS=mx/skills/show/test_keys.py.
"""

import json
import subprocess
from pathlib import Path

import pytest

import house_css

pytestmark = pytest.mark.full_path

KEYS = Path(__file__).with_name("house-style") / "keys.js"
PAGE = """<!doctype html><title>herbarium</title><style>%s</style>
<header><button id="scheme" class="scheme">day</button></header>
<template id="about"><p>Every sheet of the herbarium.</p><details><summary>Where it is read from</summary><p>The index.</p></details></template>
<button id="export">export</button> <button id="publish" disabled>publish</button> <button id="gone" hidden>gone</button> <button id="copy">copy the sheet</button>
<ol><li id="row" style="width:20rem">h-0114</li></ol>
<form><input id="note"><button type="button" id="save">save</button></form>
<textarea id="remark"></textarea>
<p data-keys="below"><button id="day">day</button><button id="week">week</button></p>
<button id="far" style="margin-top:3000px">far</button>
<script>%s</script><script>
const did = []
addEventListener("copy", () => did.push("the browser's copy"))
for (const b of document.querySelectorAll("button")) b.addEventListener("click", () => did.push(b.id))
pageKeys([
  { key: "e", does: "export the sheet", at: "#export" },
  { key: "p", does: "publish it", at: "#publish" },
  { key: "g", does: "bring it back", at: "#gone" },
  { key: ["j", "ArrowDown"], does: "next sheet", at: () => document.getElementById("row"), run: (e) => did.push(e.key) },
  { key: "Enter", does: "open the sheet", at: () => document.getElementById("row"), run: () => did.push("open") },
  { key: "D", does: "one day", at: "#day" },
  { key: "w", does: "one week", at: "#week" },
  { key: "f", does: "to the end", at: "#far" },
  { key: "c", does: "copy the sheet", at: "#copy" },
  { key: "ctrl+Enter", does: "save the note", at: () => document.activeElement.id === "note" ? document.getElementById("save") : null },
  { key: [..."123456789"], does: "the nth sheet", at: true, run: (e) => did.push(e.key) },
  { key: "Enter", typing: true, does: "keep the remark", at: () => document.activeElement.id === "remark" && document.activeElement, run: () => did.push("keep") },
  { key: "Tab", does: "to the notes", at: () => document.activeElement.id === "day" && document.activeElement, run: () => did.push("notes") },
  { key: "i", does: "day or night", at: "#scheme" },
], "Herbarium")
const refused = (entry) => { try { pageKeys([entry]) } catch (e) { return e.message } }
</script>"""

PROBE = r"""
import json, sys
from playwright.sync_api import sync_playwright
name, url, demo = sys.argv[1:]
seen = {}
with sync_playwright() as pw:
    page = getattr(pw, name).launch().new_page(viewport={"width": 900, "height": 700})
    page.goto(url)
    did = lambda: page.evaluate("did.splice(0)")
    chips = lambda: sorted(page.locator(".key-layer kbd").all_text_contents())
    def hold():
        page.keyboard.down("Control")
        page.wait_for_selector(".key-layer:popover-open")
    shown = lambda: page.locator(".key-layer:popover-open").count()

    # In one step of the page's: over the protocol, the time between two keys can be longer than it takes the keys to show.
    page.evaluate('''() => {
      for (const [type, key] of [["keydown", "Control"], ["keydown", "e"], ["keyup", "e"], ["keyup", "Control"]])
        dispatchEvent(new KeyboardEvent(type, { key, ctrlKey: key === "e" || type === "keydown", cancelable: true })) }''')
    seen["ctrl+e at once"] = did()

    hold()
    seen["held"] = chips()
    seen["e's chip from its control"] = page.evaluate('''() => {
      const box = (el) => el.getBoundingClientRect(), e = box([...document.querySelectorAll(".key-spot kbd")].find((k) => k.textContent === "e")), at = box(document.getElementById("export"))
      return [e.left - at.right, e.top < at.bottom && e.bottom > at.top] }''')
    seen["D's chip from its control"] = page.evaluate('''() => {
      const box = (el) => el.getBoundingClientRect(), d = box([...document.querySelectorAll(".key-spot kbd")].find((k) => k.textContent === "D")), day = box(document.getElementById("day"))
      return [Math.abs((d.left + d.right) - (day.left + day.right)) < 2, d.top > (day.top + day.bottom) / 2 && d.top < day.bottom] }''')
    seen["dashed"] = page.locator(".key-spot .after").all_text_contents()
    seen["in the strip"] = page.locator(".key-panel").inner_text().split("\n")
    for key in ("e", "j", "Enter", "p", "g"):
        page.keyboard.press(key)
        seen[f"ctrl+{key}"] = [did(), shown()]
    page.evaluate("dispatchEvent(new KeyboardEvent('keydown', { key: 'w', ctrlKey: true, cancelable: true }))")  # a real one closes the tab
    seen["ctrl+w"] = did()
    page.keyboard.up("Control")
    seen["let go"] = shown()

    page.keyboard.down("Control")
    page.keyboard.down("Alt")
    page.wait_for_selector(".key-layer:popover-open")
    page.keyboard.press("e")
    seen["ctrl+alt+e"] = did()
    page.keyboard.up("Alt")
    page.keyboard.up("Control")

    hold()
    page.keyboard.press("?")
    page.wait_for_selector(".page-card[open]")
    page.wait_for_function("document.querySelector('.key-layer').textContent === '?'")
    spot = page.locator(".key-spot").bounding_box()
    with_it = page.screenshot(clip=spot)
    page.evaluate("document.querySelector('.key-layer').style.visibility = 'hidden'")
    seen["? is over the card"] = with_it != page.screenshot(clip=spot)
    page.evaluate("document.querySelector('.key-layer').style.visibility = ''")
    page.keyboard.up("Control")
    page.keyboard.press("Escape")

    hold()
    page.mouse.click(5, 300)
    seen["after a press of the pointer"] = shown()
    page.keyboard.up("Control")

    page.evaluate("getSelection().selectAllChildren(document.getElementById('row'))")
    hold()
    page.keyboard.press("c")
    seen["ctrl+c on a selection"] = did()
    page.keyboard.up("Control")
    page.evaluate("getSelection().removeAllRanges()")

    for key in ("e", "ArrowDown", "p", "g", "w", "f", "i"):
        page.keyboard.press(key)
    seen["pressed"] = did()

    page.evaluate("scrollTo(0, 0)")
    page.click("#note")
    page.keyboard.type("jeep")
    hold()
    seen["held in a field"] = chips()
    page.keyboard.press("Enter")
    page.keyboard.up("Control")
    seen["in a field"] = [page.input_value("#note"), did()]
    page.click("#remark")
    page.keyboard.type("on 3 scree")
    page.keyboard.press("Shift+Enter")
    page.keyboard.press("Enter")
    seen["in a longer field"] = [page.input_value("#remark"), did()]
    page.focus("#day")
    page.keyboard.press("Tab")
    page.keyboard.press("Shift+Tab")
    seen["tab"] = [did(), page.evaluate("document.activeElement.id")]
    page.evaluate("document.activeElement.blur()")

    page.click("[aria-label='about this page, and its keys']")
    page.wait_for_selector(".page-card[open]")
    seen["card"] = page.locator(".page-card dl kbd").all_text_contents()
    page.keyboard.press("e")
    seen["behind the card"] = did()
    page.keyboard.press("?")
    seen["card after ?"] = page.locator(".page-card[open]").count()
    page.keyboard.press("?")
    seen["card after another"] = page.locator(".page-card[open]").count()
    page.click(".page-card [aria-label=close]")
    seen["card after its close button"] = page.locator(".page-card[open]").count()
    page.keyboard.press("?")
    page.mouse.click(5, 5)
    seen["card after a click beside it"] = page.locator(".page-card[open]").count()

    seen["for the hub"] = json.loads(page.locator("#page-keys").text_content())
    seen["refused"] = {what: page.evaluate("refused", entry) for what, entry in {
        "no run": {"key": "z", "does": "the next one", "at": True},
        "no words": {"key": "e", "at": "#export"}, "no place": {"key": "e", "does": "export"},
        "nothing there": {"key": "e", "does": "export", "at": "#exprot"}}.items()}

    page.goto(demo)
    hold()
    seen["demo held"] = chips()
    seen["demo listed"] = sorted(page.locator(".page-card dl kbd").all_text_contents())
print(json.dumps(seen))
"""


@pytest.mark.starts_process
@pytest.mark.parametrize("browser", ["chromium", "firefox"])
def test_the_keys_shown_the_keys_that_act_and_the_keys_listed_are_the_pages_one_list(browser, playwright, tmp_path):
    command, env = playwright
    page = tmp_path / "page.html"
    page.write_text(PAGE % (house_css.house_tokens(), KEYS.read_text()))
    done = subprocess.run([*command, browser, page.as_uri(), (KEYS.parent / "demo.html").as_uri()], input=PROBE, capture_output=True, text=True, timeout=600, env=env)
    assert done.returncode == 0, done.stderr[-2000:]
    seen = json.loads(done.stdout)

    assert seen["held"] == sorted(["e", "j", "↓", "⏎", "D", "w", "w", "f", "c", "1", "9", "i", "?"]), "neither the disabled control's key nor the hidden one's"
    left, level = seen["e's chip from its control"]
    assert 0 <= left < 8 and level, "beside its control"
    assert seen["ctrl+e at once"] == [], "a Ctrl key pressed before the keys show is the browser's"
    assert seen["ctrl+c on a selection"] == ["the browser's copy"]
    assert seen["D's chip from its control"] == [True, True], "under its control, where controls stand too close for one beside"
    assert seen["dashed"] == ["w"], "the letter that is the browser's on Ctrl"
    assert " ".join(seen["in the strip"]) == "f to the end 1 to 9 the nth sheet w one week, without ctrl", "the control out of sight, and what to do about w"
    assert seen["ctrl+w"] == [], "the browser's"
    assert seen["ctrl+alt+e"] == ["export"]
    assert [seen[f"ctrl+{k}"] for k in ("e", "j", "Enter", "p", "g")] == [[["export"], 1], [["j"], 1], [["open"], 1], [[], 0], [[], 0]]
    assert seen["? is over the card"]
    assert seen["let go"] == seen["after a press of the pointer"] == 0
    assert seen["pressed"] == ["export", "ArrowDown", "week", "far", "scheme"]
    assert seen["held in a field"] == ["ctrl+enter"]
    assert seen["in a field"] == ["jeep", ["save"]]
    assert seen["in a longer field"] == ["on 3 scree\n", ["keep"]]
    assert seen["tab"] == [["notes"], "remark"], "Shift+Tab goes back, as everywhere"

    listed = ["e", "p", "g", "j", "↓", "⏎", "D", "w", "f", "c", "ctrl+enter", "1", "9", "⏎", "tab", "i", "?", "ctrl"]
    assert seen["card"] == listed
    assert [k for entry in seen["for the hub"]["keys"] for k in entry["keys"].split(" ") if k != "to"] == listed
    assert seen["for the hub"]["title"] == "Herbarium"
    assert seen["behind the card"] == []
    assert (seen["card after ?"], seen["card after another"]) == (0, 1)
    assert seen["card after its close button"] == seen["card after a click beside it"] == 0
    for what, reason in {"no run": "needs a run", "no words": "needs a key", "no place": "needs a key",
                         "nothing there": "#exprot"}.items():
        assert reason in (seen["refused"][what] or ""), what

    assert set(seen["demo listed"]) - set(seen["demo held"]) == {"p", "ctrl"}, "publish is disabled, and ctrl is held"


HOLDING = r"""
import json, sys
from playwright.sync_api import sync_playwright
name, url = sys.argv[1:]
seen = {}
with sync_playwright() as pw:
    page = getattr(pw, name).launch().new_page()
    page.clock.install()
    page.goto(url)
    page.clock.pause_at(page.evaluate("Date.now()") + 1000)
    def after(ms):
        page.clock.run_for(ms)
        return page.locator(".key-layer:popover-open").count()
    down, up = page.keyboard.down, page.keyboard.up
    down("Control")
    seen["held"] = [after(799), after(1)]
    up("Control")
    seen["let go"] = after(0)
    down("Control")
    after(500)
    down("b")
    up("b")
    seen["another key pressed meanwhile"] = after(5000)
    up("Control")
    down("Control")
    page.evaluate("dispatchEvent(new Event('blur'))")
    down("Control")  # a second one is the held key's repeat
    seen["the keyboard gone elsewhere and back"] = after(5000)
    down("Alt")
    seen["and alt pressed then"] = after(5000)
    up("Alt")
    up("Control")
    down("Control")
    seen["pressed anew"] = after(800)
print(json.dumps(seen))
"""


@pytest.mark.starts_process
@pytest.mark.parametrize("browser", ["chromium", "firefox"])
def test_the_keys_show_once_a_ctrl_pressed_on_the_page_has_been_held_alone_for_800_ms(browser, playwright, tmp_path):
    command, env = playwright
    page = tmp_path / "page.html"
    page.write_text(PAGE % (house_css.house_tokens(), KEYS.read_text()))
    done = subprocess.run([*command, browser, page.as_uri()], input=HOLDING, capture_output=True, text=True, timeout=600, env=env)
    assert done.returncode == 0, done.stderr[-2000:]
    assert json.loads(done.stdout) == {"held": [0, 1], "let go": 0, "another key pressed meanwhile": 0,
                                       "the keyboard gone elsewhere and back": 0, "and alt pressed then": 0, "pressed anew": 1}


# Two sheets with notes in them, and a remark that has none. The second page takes the sheet clicked in hand, whose photo is a level of its own.
DETAIL = """<!doctype html><title>herbarium</title><button id="scheme">day</button><template id="about"><p>Every sheet.</p><details><summary>Source</summary></details></template>
<details id="s1"><summary>h-0114</summary><details id="n1"><summary>notes</summary>on scree</details></details>
<details id="s2"><summary>h-0115</summary><details id="n2"><summary>notes</summary>on lime</details></details>
<details id="r"><summary>remark</summary>none</details><details id="away" hidden><summary>away</summary></details><input id="q">
<script>%s</script><script>
const $ = (id) => document.getElementById(id)
let held = null
const photo = { open: false }, sheet = (n) => [$("s" + n), $("n" + n), n === 1 ? photo : null]
if (location.hash) pageKeys([], "Herbarium", { of: "sheet, notes, photo", hand: () => held && sheet(held), all: () => [1, 2].map(sheet) })
else pageKeys([])
const refused = (key) => { try { pageKeys([{ key, does: "press it flat", at: true, run() {} }]) } catch (e) { return e.message } }
</script>"""

PRESSING = r"""
import json, sys
from playwright.sync_api import sync_playwright
name, url = sys.argv[1:]
seen = {}
with sync_playwright() as pw:
    page = getattr(pw, name).launch().new_page()
    opened = lambda: " ".join(page.evaluate("[...document.querySelectorAll('details[open]')].map((d) => d.id).concat(photo.open ? ['photo'] : [])"))
    def walk(keys):
        after = []
        for key in keys:
            page.keyboard.press(key)
            after.append(opened())
        return after
    page.goto(url)
    seen["the page's own details"] = walk("oooOOO")
    for _ in range(3):
        page.keyboard.down("o")
    page.keyboard.up("o")
    seen["held down"] = opened()
    page.keyboard.press("O")
    page.focus("#q")
    seen["typed"] = [walk("oO"), page.input_value("#q")]
    seen["listed"] = page.locator(".page-card dl kbd").all_text_contents()
    seen["refused"] = [page.evaluate("refused", key) for key in ("o", ["Enter", "O"])]
    page.goto(url + "#held")
    page.reload()
    page.evaluate("held = 1")
    seen["in hand"] = walk("oooo")
    page.evaluate("held = 2")
    seen["another in hand"] = walk("ooo")
    page.evaluate("held = null")
    seen["let go"] = walk("OOOO")
print(json.dumps(seen))
"""


@pytest.mark.starts_process
@pytest.mark.parametrize("browser", ["chromium", "firefox"])
def test_o_opens_one_more_level_of_what_is_in_hand_or_of_the_whole_page_and_shift_o_closes_one(browser, playwright, tmp_path):
    command, env = playwright
    page = tmp_path / "page.html"
    page.write_text(DETAIL % KEYS.read_text())
    done = subprocess.run([*command, browser, page.as_uri()], input=PRESSING, capture_output=True, text=True, timeout=600, env=env)
    assert done.returncode == 0, done.stderr[-2000:]
    seen = json.loads(done.stdout)

    sheets, notes = "s1 s2 r", "s1 n1 s2 n2 r"
    assert seen["the page's own details"] == [sheets, notes, notes, sheets, "", ""]
    assert seen["held down"] == sheets, "one level a press, however long it is held"
    assert seen["typed"] == [["", ""], "oO"]
    assert seen["listed"][:2] == ["o", "O"]
    assert all("another key" in (said or "") for said in seen["refused"])
    assert seen["in hand"] == ["s1", "s1 n1", "s1 n1 photo", "s1 n1 photo"]
    assert seen["another in hand"] == ["s1 n1 s2 photo", "s1 n1 s2 n2 photo", "s1 n1 s2 n2 photo"]
    assert seen["let go"] == ["s1 n1 s2 n2", "s1 s2", "", ""], "the innermost level open anywhere closes everywhere"
