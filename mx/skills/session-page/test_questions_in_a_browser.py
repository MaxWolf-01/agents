"""What the user asked, in the page they read it on. The seam is the rendered page in headless Chromium, on its own or in a
hub tab that keeps what it stages; the oracle is the ticket the-session-page-keeps-his-questions-and-sorts-its-artefacts.
Run: pytest -m full_path test_questions_in_a_browser.py"""

import json
import os
import shutil
from pathlib import Path

import pytest

import browsing
from session_checks import Context, hub_tab

pytestmark = pytest.mark.full_path

SHOW = Path(__file__).resolve().parents[1] / "show"
FIRST, SECOND = "11111111-0000-4000-8000-000000000000", "22222222-0000-4000-8000-000000000000"

# `list` reads the questions as the user does: those in view, in their order, each with its turn, its state's words and
# whether it is pinned.
PROBE = r"""
import functools, http.server, json, os, shutil, sys, threading
from playwright.sync_api import sync_playwright
from page_cache import default_root, serve

steps, url, args = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
LIST = '''() => [...document.querySelectorAll("#asks .ask")].filter((a) => a.checkVisibility()).map((a) => [
  a.querySelector(".ask-title").firstChild.textContent.trim(), a.querySelector(".ask-state").getAttribute("aria-label"),
  a.querySelector("summary [data-ask-act=pin]").getAttribute("aria-label").split(":")[0]])'''

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=shutil.which("chromium"),
                                 args=[f"--mx-run={os.environ.get('MX_RUN') or os.getcwd()}", "--disable-smooth-scrolling"])
    phone = args.get("phone")
    context = browser.new_context(viewport={"width": 390, "height": 844} if phone else {"width": 1440, "height": 900}, reduced_motion="reduce",
                                  **({"has_touch": True, "is_mobile": True} if phone else {}))
    if not args["root"]:  # the cache would keep a page by its port
        serve(context, default_root())
    page = context.new_page()
    page.set_default_timeout(15_000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    if args["root"]:  # a frame reads what its tab holds only where both came over http
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *_): pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=args["root"]))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}/{url}"
    page.goto(url)
    page.wait_for_load_state()
    def frame():
        return page.frames[1] if len(page.frames) > 1 else page.frames[0]
    def settle():
        frame().evaluate("read.then(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))))")
    def ask(title):
        return frame().locator(".ask", has=frame().locator(".ask-title", has_text=title))
    def shown():
        settle()
        return frame().evaluate(LIST)
    press = page.tap if phone else page.click
    out = {}
    exec(steps)
    out["errors"] = errors
    context.close()
    browser.close()
print(json.dumps(out))
"""


def drive(page: Path, steps: str, tab: str = "", **args: object) -> dict:
    for tool in ("uv", "chromium"):
        if not shutil.which(tool):
            pytest.skip(f"no {tool} to drive the page with")
    url = tab or page.as_uri()
    done = browsing.run(["probe", steps, url, json.dumps(args | {"root": str(page.parent) if tab else ""})], code=PROBE, env=os.environ | {"PYTHONPATH": str(SHOW)})
    assert done.returncode == 0, f"probe: {done.stderr.strip()[-2000:]}"
    out = json.loads(done.stdout)
    assert out.pop("errors") == []
    return out


def three_turns() -> Context:
    """Three questions, the middle one unanswered."""
    here = Context(FIRST)
    for n in (1, 2, 3):
        here.turn(f"message {n}", *["A line of the turn, long enough to take some room.\n"] * 12)
    here.found(1, ("Why is the pump loud?", "The bearing."))
    here.found(2, ("Who pays?", ""))
    here.found(3, ("Is the lamp on?", "It is on."))
    return here


PINNED, SEEN = "Pinned", "Seen"
FRESH, NONE, READ = "Not opened yet", "No answer yet", "Opened"


@pytest.mark.starts_process
def test_a_question_is_pinned_until_it_is_marked_seen_and_opening_it_only_reads_it() -> None:
    page = three_turns().render()
    out = drive(page, """
out["first"] = shown()
ask("lamp").locator("summary").click()
out["opened"] = shown()
ask("lamp").locator("summary [data-ask-act=pin]").click()
out["seen"] = shown()
out["still open"] = ask("lamp").get_attribute("open")
page.reload()
out["reloaded"] = shown()
out["open after the reload"] = ask("lamp").get_attribute("open")
ask("lamp").locator("summary [data-ask-act=pin]").click()
out["pinned again"] = shown()
""")
    assert out["first"] == [["Is the lamp on?", FRESH, PINNED], ["Who pays?", NONE, PINNED], ["Why is the pump loud?", FRESH, PINNED]]
    assert out["opened"] == [["Is the lamp on?", READ, PINNED], *out["first"][1:]], "read, and where it was"
    assert out["seen"] == [*out["first"][1:], ["Is the lamp on?", READ, SEEN]]
    assert out["reloaded"] == out["seen"] and out["still open"] == out["open after the reload"] == ""
    assert out["pinned again"] == out["opened"]


@pytest.mark.starts_process
def test_the_newest_turn_comes_first_among_the_pinned_and_among_the_seen_and_a_new_turn_keeps_the_marks() -> None:
    here = three_turns()
    page = here.render()
    here.turn("message 4", "x")
    here.found(4, ("Is it raining?", "No."))
    later = (page.parent / "later.html")
    later.write_text(here.render().read_text())
    out = drive(page, f"""
for title in ("pump", "lamp"):
    ask(title).locator("summary [data-ask-act=pin]").click()
out["marked"] = shown()
page.goto({later.as_uri()!r})
out["a turn later"] = shown()
""")
    titles = lambda rows: [title for title, _, _ in rows]
    assert titles(out["a turn later"]) == ["Is it raining?", "Who pays?", "Is the lamp on?", "Why is the pump loud?"]
    assert [pin for _, _, pin in out["a turn later"]] == [PINNED, PINNED, SEEN, SEEN]


@pytest.mark.starts_process
def test_the_marks_of_the_context_before_come_along_over_a_handoff_and_so_does_what_was_to_be_asked_again() -> None:
    three_turns()
    here = Context(SECOND, day=1, before=FIRST)
    here.turn("go on", "x")
    here.found(1, ("Is it raining?", "No."))
    page, pump = here.render(), f"{FIRST}/t01.1"
    before = {"staged": {}, "sent": {}, "asks": {pump: {"seen": True, "read": True}}, "again": {f"{FIRST}/t02.1": "Again: who pays?"}}
    out = drive(page, """
out["list"] = shown()
out["batch"] = frame().evaluate("waitingBatch()")
out["left there"] = page.evaluate("Object.values(elsewhere)[0].again")
out["kept here"] = page.evaluate("saved.at(-1)")
page.evaluate("kept = saved.at(-1)")
page.evaluate("Object.values(elsewhere)[0].asks = {}")
frame().evaluate("location.reload()")
page.wait_for_timeout(300)
out["reloaded"] = shown()
""", tab=hub_tab(page, None, {FIRST: before}))
    assert out["list"] == [["Is it raining?", FRESH, PINNED], ["Is the lamp on?", FRESH, PINNED], ["Who pays?", NONE, PINNED], ["Why is the pump loud?", READ, SEEN]]
    assert out["reloaded"] == out["list"]
    assert out["batch"] == "Again: who pays?" and out["left there"] == {}, "staged on one page alone"


@pytest.mark.starts_process
def test_ask_again_stages_the_question_in_the_users_words_and_a_second_press_takes_it_out() -> None:
    page = three_turns().render()
    out = drive(page, """
again = lambda: ask("Who pays").locator("[data-ask-act=again]")
ask("Who pays").locator("summary").click()
out["says"] = [again().inner_text(), again().get_attribute("data-tip")]
again().click(); settle()
out["staged"] = [frame().evaluate("waitingBatch()"), frame().evaluate("waitingStaged()"), again().get_attribute("aria-pressed")]
frame().evaluate("location.reload()"); page.wait_for_timeout(300); settle()
out["reloaded"] = frame().evaluate("waitingBatch()")
again().click(); settle()
out["taken out"] = [frame().evaluate("waitingBatch()"), frame().evaluate("waitingStaged()"), again().get_attribute("aria-pressed")]
again().click(); settle()
frame().click("[data-act=review]")
field = frame().locator("#review .again textarea")
field.fill("Again: who pays for the pump?")
out["edited"] = [frame().evaluate("waitingBatch()"), frame().inner_text("#review .message"), frame().evaluate("reloadWouldLose()")]
field.press("Enter")
out["done"] = frame().evaluate("reloadWouldLose()")
page.evaluate("words = 'and go'")
page.keyboard.press("Enter"); settle()
out["sent"] = [page.evaluate("sent"), frame().evaluate("waitingBatch()"), again().get_attribute("aria-pressed")]
again().click(); settle()
frame().click("[data-act=review]")
frame().click("#review .again button")
out["out in the review"] = [frame().evaluate("waitingBatch()"), frame().locator("#review .again").count()]
""".replace('frame().evaluate("location.reload()")', 'page.evaluate("kept = saved.at(-1)"); frame().evaluate("location.reload()")'), tab=hub_tab(page, None))
    word, tip = out["says"]
    assert "message" in word and "message" in tip, "where it goes is said by its label and on hover"
    assert out["staged"][0].endswith("so who pays?") and "turn 02" in out["staged"][0] and out["staged"][1:] == [1, "true"]
    assert out["reloaded"] == out["staged"][0]
    assert out["taken out"] == ["", 0, "false"]
    assert out["edited"] == ["Again: who pays for the pump?", "Again: who pays for the pump?\n\nand go", True] and out["done"] is False
    assert out["sent"] == ["Again: who pays for the pump?\n\nand go", "", "false"]
    assert out["out in the review"] == ["", 0]


@pytest.mark.starts_process
def test_the_keys_walk_the_questions_open_one_mark_it_and_leave_the_tasks_theirs() -> None:
    page = three_turns().render()
    out = drive(page, """
at = lambda: page.evaluate("document.activeElement.closest('.ask')?.querySelector('.ask-title').firstChild.textContent.trim() ?? null")
settle()
page.keyboard.press("U"); out["U"] = at()
page.keyboard.press("j"); out["j"] = at()
page.keyboard.press("k"); page.keyboard.press("Enter"); out["Enter"] = ask("lamp").get_attribute("open")
page.keyboard.press("s"); settle(); out["s"] = [at(), shown()[-1][0]]
page.keyboard.press("w"); settle(); out["w"] = page.evaluate("waitingBatch()")
page.keyboard.press("Escape"); out["Escape"] = at()
""")
    assert (out["U"], out["j"], out["Enter"]) == ("Is the lamp on?", "Who pays?", "")
    assert out["s"] == ["Who pays?", "Is the lamp on?"], "the keys go on to the next one"
    assert "who pays?" in out["w"] and out["Escape"] is None


@pytest.mark.starts_process
def test_every_symbol_of_the_list_says_what_it_means_on_hover_and_to_a_screen_reader() -> None:
    page = three_turns().render()
    out = drive(page, """
settle()
ask("pump").locator("summary").click()
out["symbols"] = page.evaluate('''() => [...document.querySelectorAll("#asks svg, #asks .ask-state")].filter((x) => x.checkVisibility()).map((x) => {
  const said = x.closest("[data-tip]"), words = x.closest("a, button")?.innerText.trim() || x.closest(".find")?.querySelector("input").ariaLabel
  return [!!said || !!words, !!(words || x.ariaLabel || x.closest("[aria-label]"))] })''')
ask("Who pays").locator(".ask-state").hover()
page.wait_for_function("document.querySelector('.tip.on')")
out["tip"] = page.inner_text(".tip.on")
""")
    assert len(out["symbols"]) >= 6 and all(hover and reader for hover, reader in out["symbols"])
    assert out["tip"].startswith("No answer yet")


@pytest.mark.starts_process
def test_many_questions_show_the_newest_and_the_rest_on_demand_or_by_a_search() -> None:
    here = Context(FIRST)
    for n in range(1, 13):
        here.turn(f"message {n}", "x")
        here.found(n, (f"What is number {n:02d}?", f"It is the {'pump' if n == 2 else 'lamp'}."))
    out = drive(here.render(), """
out["first"] = shown()
page.click(".ask-more")
out["all"] = shown()
page.reload()
page.fill("#asks-find", "PUMP it")
out["found"] = shown()
page.fill("#asks-find", "no such words")
out["none"] = [shown(), page.inner_text("#asks-list")]
""")
    assert [t for t, _, _ in out["first"]] == [f"What is number {n:02d}?" for n in range(12, 4, -1)]
    assert len(out["all"]) == 12 and [t for t, _, _ in out["found"]] == ["What is number 02?"], "by the words of its answer"
    assert out["none"][0] == [] and out["none"][1]


@pytest.mark.starts_process
def test_by_touch_on_a_phone_a_question_is_opened_marked_asked_again_and_followed_to_its_turn() -> None:
    out = drive(three_turns().render(), """
settle()
page.tap("#views [data-view=tasks]")
ask("pump").locator("summary").tap()
out["sizes"] = page.evaluate('''() => [...document.querySelectorAll("#asks :is(summary, button, a)")].filter((x) => x.checkVisibility()).map((x) => Math.round(x.getBoundingClientRect().height))''')
out["wide"] = page.evaluate("[...document.querySelectorAll('#asks *')].every((x) => x.getBoundingClientRect().right <= innerWidth + 1)")
ask("pump").locator(".ask-body [data-ask-act=pin]").tap()
ask("pump").locator("[data-ask-act=again]").tap()
out["list"], out["batch"] = shown(), page.evaluate("waitingBatch()")
ask("pump").locator(".ask-go").tap()
settle()
out["view"] = page.get_attribute("body", "data-view")
out["turn"] = page.evaluate('''() => { const t = document.getElementById("t01"), p = document.getElementById("turns-pane").getBoundingClientRect(), r = t.getBoundingClientRect()
  return [t.open, r.top < p.bottom && r.bottom > p.top] }''')
""", phone=True)
    assert min(out["sizes"]) >= 40 and out["wide"]
    assert out["list"][-1] == ["Why is the pump loud?", READ, SEEN] and "pump" in out["batch"]
    assert (out["view"], out["turn"]) == ("turns", [True, True])


# where the scroll bar has the mark of a turn, by its number
MARK = """
def mark(n):
    r = page.locator(f"#strip [href='#t{n:02d}']").bounding_box()
    return r["x"] + r["width"] / 2, r["y"] + r["height"] / 2
CARD = lambda: page.inner_text("#strip-card") if page.is_visible("#strip-card") else None
AT = '''() => { const p = document.getElementById("turns-pane"), top = p.getBoundingClientRect().top + 7
  return [[...p.querySelectorAll("[data-block]")].find((b) => b.getBoundingClientRect().bottom > top).id, Math.round(p.scrollTop)] }'''
settle()
"""


@pytest.mark.starts_process
def test_the_scroll_bar_marks_each_turn_and_where_the_user_asked_and_says_so_on_hover_and_to_a_screen_reader() -> None:
    here = three_turns()
    here.turn("message 4", *["A line of the turn.\n"] * 40)
    out = drive(here.render(), MARK + """
out["marks"] = page.evaluate("[...document.querySelectorAll('#strip .tick')].map((t) => [t.getAttribute('href'), t.dataset.state ?? null, t.getAttribute('aria-label')])")
out["order"] = [mark(n)[1] for n in (4, 3, 2, 1)]
out["cards"] = []
for n in (4, 3, 2):
    page.mouse.move(*mark(n))
    out["cards"].append(CARD())
page.mouse.move(300, 300)
out["left"] = CARD()
ask("lamp").locator("summary").click()
settle()
page.mouse.move(*mark(3))
out["read"] = [page.get_attribute("#strip [href='#t03']", "data-state"), CARD()]
""")
    assert [[turn, state] for turn, state, _ in out["marks"]] == [["#t04", None], ["#t03", "fresh"], ["#t02", "none"], ["#t01", "fresh"]]
    assert out["order"] == sorted(out["order"]) and len(set(out["order"])) == 4
    said = {turn: words for turn, _, words in out["marks"]}
    assert "Turn 02" in said["#t02"] and "Who pays?" in said["#t02"] and NONE in said["#t02"]
    plain, fresh, none = out["cards"]
    assert "Turn 04" in plain and "no question" in plain
    assert all(words in fresh for words in ("Turn 03", "Turn 3", "Is the lamp on?", FRESH)), "the turn, its headline, the question and what the mark means"
    assert "Who pays?" in none and NONE in none
    assert out["left"] is None
    assert out["read"][0] == "read" and READ in out["read"][1]


@pytest.mark.starts_process
def test_a_click_on_the_scroll_bar_goes_to_the_turn_and_a_drag_moves_the_turns() -> None:
    here = Context(FIRST)
    for n in range(1, 31):
        here.turn(f"message {n}", *["A line of the turn.\n"] * 40)
    out = drive(here.render(), MARK + """
page.mouse.click(*mark(12))
settle()
out["clicked"] = page.evaluate(AT)[0]
page.keyboard.press("N")
settle()
bar, before = page.locator("#strip").bounding_box(), page.evaluate(AT)[1]
x, y = bar["x"] + 9, bar["y"] + 10
page.mouse.move(x, y)
page.mouse.down()
page.mouse.move(x, y + bar["height"] / 2, steps=5)
settle()
out["dragged"] = [page.evaluate(AT)[1] - before, page.evaluate("document.getElementById('turns-pane').scrollHeight / 2")]
page.mouse.up()
settle()
out["let go"], held = page.evaluate(AT), out["dragged"][0] + before
out["stays"] = abs(out["let go"][1] - held) < 2
out["cursor"] = page.get_attribute("#strip .tick.cur", "href")
page.mouse.wheel(0, -300)
settle()
out["wheel"] = page.evaluate(AT)[1] - out["let go"][1]
""")
    assert out["clicked"] == "t12"
    moved, half = out["dragged"]
    assert abs(moved - half) < half * 0.05, "the thumb stays under the pointer: half the bar is half the turns"
    assert out["stays"] and out["cursor"] == f"#{out['let go'][0]}", "a drag ends where it was let go, and the cursor follows as after a scroll"
    assert out["wheel"] == -300


@pytest.mark.starts_process
def test_by_touch_on_a_phone_a_finger_down_the_scroll_bar_moves_the_turns_and_names_them() -> None:
    here = Context(FIRST)
    for n in range(1, 31):
        here.turn(f"message {n}", *["A line of the turn.\n"] * 40)
    here.found(20, ("Who pays?", ""))
    out = drive(here.render(), MARK + """
bar = page.locator("#strip").bounding_box()
out["bar"] = [bar["width"], bar["x"] + bar["width"]]
out["text"] = page.evaluate("Math.max(...[...document.querySelectorAll('#t30 .prose p')].map((p) => p.getBoundingClientRect().right))") <= bar["x"]
devtools = context.new_cdp_session(page)
touch = lambda kind, *at: devtools.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": x, "y": y} for x, y in at]})
x, y = mark(20)
touch("touchStart", (x, y - 60))
for step in range(0, 61, 10):
    touch("touchMove", (x, y - 60 + step))
settle()
out["card"], box = CARD(), page.locator("#strip-card").bounding_box()
out["card in view"] = box["x"] >= 0 and box["x"] + box["width"] <= bar["x"]
out["moved"] = page.evaluate(AT)[1]
touch("touchEnd")
settle()
out["after"] = CARD()
page.touchscreen.tap(*mark(5))
settle()
out["tapped"] = page.evaluate(AT)[0]
""", phone=True)
    assert out["bar"] == [24, 390] and out["text"], "under a finger, and clear of the turns' words"
    assert "Who pays?" in out["card"] and out["card in view"] and out["moved"] > 0
    assert out["after"] is None and out["tapped"] == "t05"


@pytest.mark.starts_process
@pytest.mark.parametrize("phone", [False, True])
def test_a_link_leads_to_its_turn_and_the_folded_ones_stay_as_the_user_left_them(phone: bool) -> None:
    here = Context(FIRST)
    here.turn("one", "x", "\n## Links\n\n- [The ticket](agent/tickets/pump.md)\n- [The plan](show/plan.html)\n- [The sheet](https://www.example.org/sheet)\n")
    for n in range(2, 12):
        here.turn(f"message {n}", *["A line of the turn.\n"] * 20)
    out = drive(here.render(), """
if phone:
    page.tap("#views [data-view=links]")
names = lambda: page.evaluate("[...document.querySelectorAll('#artefacts a.artefact')].filter((a) => a.checkVisibility()).map((a) => a.textContent)")
out["first"] = names()
press("#links-tickets > summary")
out["opened"] = names()
page.reload()
out["reloaded"] = names()
colour = lambda text: page.locator("#artefacts a.artefact", has_text=text).evaluate("(a) => getComputedStyle(a).color")
out["colours"] = [colour(text) for text in ("The plan", "The sheet", "The ticket")]
# the hub's mark goes in right before the link
out["marked"] = page.evaluate('''() => { const a = document.querySelector("#artefacts a.artefact"), was = a.getBoundingClientRect().top
  const mark = Object.assign(document.createElement("span"), {className: "hub-mark", textContent: "●"})
  a.before(mark)
  return Math.abs(a.getBoundingClientRect().top - was) < 3 && mark.getBoundingClientRect().right <= a.getBoundingClientRect().left }''')
page.locator("#artefacts li", has_text="The plan").locator(".turn-ref").click()
page.wait_for_function("document.querySelector('#t01').open")
out["view"] = page.get_attribute("body", "data-view")
""", phone=phone)
    assert out["first"] == ["The plan", "The sheet"] and out["opened"] == out["reloaded"] == [*out["first"], "The ticket"]
    assert out["marked"], "the hub's mark stands beside the link, on its line"
    assert len(set(out["colours"])) == 3 and out["view"] == "turns"
