"""What the user asked, in the page they read it on. The seam is the rendered page in headless Chromium, on its own or in a
hub tab that keeps what it stages; the oracle is the ticket the-session-page-keeps-his-questions-and-sorts-its-artefacts.
Run: pytest -m full_path test_questions_in_a_browser.py"""

import json
import os
import re
import shutil
from pathlib import Path

import pytest

import browsing
from session_checks import BEGAN, Context, hub_tab

pytestmark = pytest.mark.full_path

SHOW = Path(__file__).resolve().parents[1] / "show"
FIRST, SECOND, THIRD = "11111111-0000-4000-8000-000000000000", "22222222-0000-4000-8000-000000000000", "33333333-0000-4000-8000-000000000000"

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
    def again_loaded():  # the page in the tab, over what the hub kept of it
        page.evaluate("kept = saved.at(-1) ?? kept")
        frame().evaluate("window.old = true")
        with page.expect_event("framenavigated"):
            frame().evaluate("setTimeout(() => location.reload())")
        frame().wait_for_function("!window.old && document.readyState === 'complete'")
        settle()
    def folded():  # the fold of the earlier questions: open or not, and how many it says it holds; None where there is none
        settle()
        return frame().evaluate('''() => { const f = document.getElementById("asks-earlier"); return f.checkVisibility() ? [f.open, +f.querySelector("summary b").textContent] : null }''')
    unfold = lambda: frame().click("#asks-earlier > summary")
    pin = lambda title: ask(title).locator("summary [data-ask-act=pin]").click()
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


PINNED, SEEN, EARLIER = "Pinned", "Seen", "Not pinned"
FRESH, NONE, READ = "Not opened yet", "No answer yet", "Opened"


@pytest.mark.starts_process
def test_a_question_is_pinned_until_it_is_marked_seen_and_opening_it_only_reads_it() -> None:
    page = three_turns().render()
    out = drive(page, """
out["first"] = shown()
page.keyboard.press("o"); page.keyboard.press("o")
out["all of the page"] = shown()
ask("lamp").locator("summary").click()
out["opened"] = shown()
ask("lamp").locator("summary [data-ask-act=pin]").click()
out["seen"] = shown()
out["put away"] = ask("lamp").get_attribute("open")
page.reload()
out["reloaded"] = shown()
ask("lamp").locator("summary [data-ask-act=pin]").click()
out["pinned again"] = shown()
""")
    assert out["first"] == [["Is the lamp on?", FRESH, PINNED], ["Who pays?", NONE, PINNED], ["Why is the pump loud?", FRESH, PINNED]]
    assert out["all of the page"] == out["first"], "o on the whole page opens no question, which would mark it as read"
    assert out["opened"] == [["Is the lamp on?", READ, PINNED], *out["first"][1:]], "read, and where it was"
    assert out["seen"] == [*out["first"][1:], ["Is the lamp on?", READ, SEEN]]
    assert out["reloaded"] == out["seen"] and out["put away"] is None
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


def handed_off() -> tuple[Path, str, str, str]:
    """The page of a context after the one of `three_turns`, and the ids of that one's pump, payer and lamp questions."""
    three_turns()
    here = Context(SECOND, day=1, before=FIRST)
    here.turn("go on", "x")
    here.found(1, ("Is it raining?", "No."))
    return here.render(), *(f"{FIRST}/t0{n}.1" for n in (1, 2, 3))


@pytest.mark.starts_process
def test_a_handoff_folds_what_was_answered_before_it_pinned_or_not_and_leaves_what_waits_for_an_answer() -> None:
    page, pump, payer, lamp = handed_off()
    of_first = f"of session {FIRST[:8]} ({BEGAN:%Y-%m-%d})"
    before = {"staged": {}, "sent": {}, "asks": {pump: {"seen": True, "read": True}}, "again": {payer: f"Again, from turn 02 {of_first}: so who pays?"},
              "replies": {lamp: {"from": "turn 03", "quote": "so is the lamp on?", "words": "Since when?"}}}
    out = drive(page, """
out["list"], out["fold"] = shown(), folded()
out["batch"] = frame().evaluate("waitingBatch()")
out["left there"] = page.evaluate("[Object.values(elsewhere)[0].again, Object.values(elsewhere)[0].replies]")
out["bar"] = frame().evaluate("[...document.querySelectorAll('#scroll-bar .tick')].map((t) => t.getAttribute('aria-label').split('You asked').length - 1)")
page.evaluate("Object.values(elsewhere)[0].asks = {}")
unfold()
out["unfolded"] = shown()
again_loaded()
out["reloaded"] = [shown(), folded()]
""", tab=hub_tab(page, None, {FIRST: before}))
    assert out["list"] == [["Is it raining?", FRESH, PINNED], ["Who pays?", NONE, PINNED]] and out["fold"] == [False, 2]
    assert out["unfolded"] == [*out["list"], ["Is the lamp on?", FRESH, EARLIER], ["Why is the pump loud?", READ, EARLIER]]
    assert out["reloaded"] == [out["unfolded"], [True, 2]], "the fold stays as it was left, and the marks are kept here"
    assert out["bar"] == [1], "the scroll bar has this context's question alone"
    assert out["batch"] == (
        f"Again, my question from turn 02 {of_first}:\n> so who pays?\n\nOn my question from turn 03 {of_first}:\n> so is the lamp on?\n\nSince when?\n\n---"), "the first staged by a page from before replies"
    assert out["left there"] == [{}, {}], "staged on one page alone"


@pytest.mark.starts_process
def test_a_question_pinned_from_the_fold_stands_above_over_later_handoffs_until_it_is_unpinned() -> None:
    page, pump, _, lamp = handed_off()
    third = Context(THIRD, day=2, before=SECOND)
    third.turn("and on", "x")
    third.found(1, ("Where is the key?", "In the door."))
    later = third.render()
    out = drive(page, """
unfold(); pin("pump")
out["pinned"], out["fold"] = shown(), folded()
out["kept"] = page.evaluate("saved.at(-1)")
""", tab=hub_tab(page, None, {}))
    assert out["pinned"] == [["Is it raining?", FRESH, PINNED], ["Who pays?", NONE, PINNED], ["Why is the pump loud?", FRESH, PINNED], ["Is the lamp on?", FRESH, EARLIER]]
    assert out["fold"] == [True, 1]
    after = drive(later, """
out["list"], out["fold"] = shown(), folded()
pin("pump")
out["unpinned"], out["and the fold"] = shown(), folded()
again_loaded()
out["reloaded"] = [shown(), folded()]
""", tab=hub_tab(later, None, {SECOND: out["kept"]}))
    assert after["list"] == [["Where is the key?", FRESH, PINNED], ["Who pays?", NONE, PINNED], ["Why is the pump loud?", FRESH, PINNED]]
    assert after["fold"] == [False, 2], "the rain, pinned only as every new question is, and the lamp"
    assert after["unpinned"] == after["list"][:2] and after["and the fold"] == [False, 3]
    assert after["reloaded"] == [after["unpinned"], after["and the fold"]]


@pytest.mark.starts_process
def test_a_question_in_the_fold_opens_is_replied_to_and_is_reached_and_pinned_by_the_keys() -> None:
    page, *_ = handed_off()
    out = drive(page, """
at = lambda: page.evaluate("(document.activeElement.closest('.ask')?.querySelector('.ask-title').firstChild ?? document.activeElement.closest('summary'))?.textContent.trim() ?? null")
settle()
for key in ("U", "j", "j"):
    page.keyboard.press(key)
out["head"] = at()
page.keyboard.press("o"); page.keyboard.press("j"); page.keyboard.press("o"); settle()
out["opened"] = [at(), ask("lamp").locator(".ask-body").is_visible(), ask("lamp").locator(".ask-go").get_attribute("href"), shown()[2]]
page.keyboard.press("O"); settle(); out["shut"] = [at(), folded()]
page.keyboard.press("O"); settle(); out["fold shut"] = ["before the handoff" in at(), folded()]
page.keyboard.press("o"); page.keyboard.press("j"); settle()
page.keyboard.press("w"); settle(); out["batch"] = page.evaluate("waitingBatch()")
page.keyboard.press("Escape"); page.keyboard.press("Escape"); ask("lamp").locator("summary").focus()
page.keyboard.press("s"); settle(); out["pinned"] = [at(), shown()[1][0], folded()]
page.keyboard.press("s"); settle(); out["last"] = [folded(), at()]
""")
    assert "before the handoff" in out["head"]
    assert out["opened"][:2] == ["Is the lamp on?", True] and out["opened"][2].endswith("#t03") and out["opened"][3] == ["Is the lamp on?", READ, EARLIER]
    assert out["shut"] == ["Is the lamp on?", [True, 2]] and out["fold shut"] == [True, [False, 2]], "O closes the question, then the fold it is in, whose head takes the keys"
    assert out["batch"].endswith("\n> so is the lamp on?")
    assert out["pinned"] == ["Why is the pump loud?", "Is the lamp on?", [True, 1]], "the keys go on to the next one"
    assert out["last"] == [None, "Why is the pump loud?"], "with the fold gone, the keys stay on the question"


@pytest.mark.starts_process
def test_a_reply_quotes_the_question_over_the_users_words_and_is_sent_edited_and_taken_out() -> None:
    page = three_turns().render()
    out = drive(page, """
reply = lambda title: ask(title).locator("[data-ask-act=reply]")
batch = lambda: frame().evaluate("waitingBatch()")
field = frame().locator("#review .reply-to textarea")
ask("Who pays").locator("summary").click()
out["says"] = [reply("Who pays").inner_text(), reply("Who pays").get_attribute("data-tip")]
reply("Who pays").click(); settle()
out["keyboard"] = field.evaluate("(f) => [document.activeElement === f, f.value]")
out["quote"] = frame().inner_text("#review .quoted")
page.evaluate("words = ''")
out["asked again"] = [batch(), frame().evaluate("waitingStaged()")]
page.keyboard.type("and for the pump?")
out["worded"] = [batch(), frame().inner_text("#review .message"), frame().evaluate("reloadWouldLose()")]
page.keyboard.press("Enter")
out["done"] = frame().evaluate("reloadWouldLose()")
again_loaded()
out["reloaded"] = batch()
reply("Who pays").click(); settle()
out["pressed again"] = field.evaluate("(f) => [document.activeElement === f, f.value]")
page.keyboard.press("Escape"); page.keyboard.press("Escape")
ask("lamp").locator("summary").click()
reply("lamp").click(); settle()
reply_to = lambda n: frame().locator("#review .reply-to").nth(n)
reply_to(1).locator("textarea").fill("Since when?")
page.evaluate("words = 'and go'")
out["two"] = batch()
page.keyboard.press("Enter"); page.keyboard.press("Enter"); settle()
out["sent"] = [page.evaluate("sent"), batch()]
reply("Who pays").click(); settle()
reply_to(0).locator("[data-out]").click()
out["taken out"] = [batch(), frame().locator("#review .reply-to").count()]
""", tab=hub_tab(page, None))
    word, tip = out["says"]
    assert word == "reply" and "Quotes this question" in tip
    assert out["keyboard"] == [True, ""] and "turn 02" in out["quote"] and "so who pays?" in out["quote"]
    assert out["asked again"] == ["Again, my question from turn 02:\n> so who pays?", 1]
    worded = "On my question from turn 02:\n> so who pays?\n\nand for the pump?"
    assert out["worded"] == [worded, worded, True] and out["done"] is False and out["reloaded"] == worded
    assert out["pressed again"] == [True, "and for the pump?"], "a second press goes to the reply"
    two = f"{worded}\n\nOn my question from turn 03:\n> so is the lamp on?\n\nSince when?\n\n---"
    assert out["two"] == two, "each with its own words, and the box's under a rule"
    assert out["sent"] == [f"{two}\n\nand go", ""]
    assert out["taken out"] == ["", 0]


@pytest.mark.starts_process
def test_a_quote_leads_to_the_users_words_in_the_turn_that_asked_before_the_send_and_after_it() -> None:
    here = Context(FIRST)
    filler = ["A line of the turn, long enough to take some room.\n"] * 40
    here.turn("first of all\n\nso why is the pump loud?\n\nand go on", *filler)
    here.found(1, ("Why is the pump loud?", "The bearing."))
    here.turn("On my question from turn 01:\n> so why is the pump loud?\n\nSince when? > 2 days?\n\n---\n\nand go", *filler)
    chat = here.chat("is it raining?", "No.")
    here.found(chat, ("Is it raining?", "No."))
    ended = re.search(r'data-place="(the turn of [^"]+)"', here.render().read_text())[1]
    here.turn(f"Again, my question from {ended}:\n> so is it raining?", *filler)
    out = drive(here.render(), """
stands = lambda: frame().evaluate('''() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))).then(() => { const pane = document.getElementById("turns-pane").getBoundingClientRect()
  const p = [...document.querySelectorAll(".said.you .msg > p")].find((p) => p.textContent === "so why is the pump loud?" && p.checkVisibility()), r = p?.getBoundingClientRect()
  return !!r && r.top >= pane.top - 1 && r.bottom <= pane.bottom })''')
settle()
ask("pump").locator("summary").click()
ask("pump").locator("[data-ask-act=reply]").click()
page.click("#review .quoted"); out["before the send"] = stands()
page.reload(); settle()
page.evaluate("document.querySelectorAll('.turn').forEach((t) => { t.open = true })")
page.locator("#t02 .said.you > summary").click()
out["text"] = page.locator("#t02 .msg").evaluate("(m) => m.textContent")
out["shown"] = page.locator("#t02 .msg").inner_text()
page.click("#t02 .quoted"); out["after it"] = stands()
page.locator("#t03 .said.you > summary").click()
page.click("#t03 .quoted")
out["asked in chat"] = page.evaluate("blocks[cur].id.startsWith('chat-') && blocks[cur].querySelector('.said.you').open")
""")
    assert out["before the send"] and out["after it"] and out["asked in chat"]
    assert "> so why" not in out["shown"] and "Since when? > 2 days?" in out["shown"]
    assert out["text"] == "On my question from turn 01:> so why is the pump loud?Since when? > 2 days?---and go", "what the hub holds against what it sent"


@pytest.mark.starts_process
def test_the_keys_walk_the_questions_open_one_mark_it_and_leave_the_tasks_theirs() -> None:
    page = three_turns().render()
    out = drive(page, """
at = lambda: page.evaluate("document.activeElement.closest('.ask')?.querySelector('.ask-title').firstChild.textContent.trim() ?? null")
settle()
page.keyboard.press("U"); out["U"] = at()
page.keyboard.press("j"); out["j"] = at()
page.keyboard.press("k"); page.keyboard.press("o"); out["o"] = ask("lamp").get_attribute("open")
page.keyboard.press("s"); settle(); out["s"] = [at(), shown()[-1][0]]
page.keyboard.press("w"); settle(); out["w"] = page.evaluate("waitingBatch()")
page.keyboard.press("Escape"); page.keyboard.press("Escape"); out["Escape"] = at()
""")
    assert (out["U"], out["j"], out["o"]) == ("Is the lamp on?", "Who pays?", "")
    assert out["s"] == ["Who pays?", "Is the lamp on?"], "the keys go on to the next one"
    assert "who pays?" in out["w"] and out["Escape"] is None


@pytest.mark.starts_process
def test_every_symbol_of_the_list_says_what_it_means_on_hover_and_to_a_screen_reader() -> None:
    here = three_turns()
    here.found(here.chat("message", "x"), ("Is it raining?", "No."))
    out = drive(here.render(), """
settle()
ask("pump").locator("summary").click()
out["symbols"] = page.evaluate('''() => [...document.querySelectorAll("#asks svg, #asks .ask-state, .copy-session svg")].filter((x) => x.checkVisibility()).map((x) => {
  const words = x.closest("a, button")?.innerText.trim()
  return [!!(x.closest("[data-tip]")?.dataset.tip || words), !!(words || x.ariaLabel || x.closest("[aria-label]"))] })''')
ask("Who pays").locator(".ask-state").hover()
tip = lambda says: page.wait_for_function("(says) => document.querySelector('.tip.on')?.textContent.startsWith(says)", arg=says)
tip("No answer yet")
pin = ask("lamp").locator("summary [data-ask-act=pin]")
pin.hover(); tip("Pinned")
pin.click(); settle()
page.mouse.move(0, 0)
pin.hover(); tip("Seen")
""")
    assert len(out["symbols"]) >= 6 and all(hover and reader for hover, reader in out["symbols"])


@pytest.mark.starts_process
def test_many_questions_show_the_newest_and_the_rest_on_demand() -> None:
    here = Context(FIRST)
    for n in range(1, 13):
        here.turn(f"message {n}", "x")
        here.found(n, (f"What is number {n:02d}?", "It is the lamp."))
    out = drive(here.render(), """
out["first"] = shown()
page.click(".ask-more")
out["all"] = shown()
""")
    assert [t for t, _, _ in out["first"]] == [f"What is number {n:02d}?" for n in range(12, 4, -1)]
    assert [t for t, _, _ in out["all"]] == [f"What is number {n:02d}?" for n in range(12, 0, -1)]


@pytest.mark.starts_process
def test_by_touch_on_a_phone_a_question_is_opened_marked_replied_to_and_followed_to_its_turn() -> None:
    out = drive(three_turns().render(), """
settle()
page.tap("#views [data-view=question-rail]")
ask("pump").locator("summary").tap()
out["sizes"] = page.evaluate('''() => [...document.querySelectorAll("#asks :is(summary, button, a)")].filter((x) => x.checkVisibility()).map((x) => Math.round(x.getBoundingClientRect().height))''')
out["wide"] = page.evaluate("[...document.querySelectorAll('#asks *')].every((x) => x.getBoundingClientRect().right <= innerWidth + 1)")
ask("pump").locator("[data-ask-act=reply]").tap()
out["reply"] = page.evaluate("[document.activeElement.matches('#review .reply-to textarea'), [...document.querySelectorAll('#review *')].every((x) => x.getBoundingClientRect().right <= innerWidth + 1)]")
page.tap("#card-dialog [data-act=close]")
ask("pump").locator(".ask-body [data-ask-act=pin]").tap()
out["list"], out["batch"] = shown(), page.evaluate("waitingBatch()")
ask("pump").locator("summary").tap()
ask("pump").locator(".ask-go").tap()
settle()
out["view"] = page.get_attribute("body", "data-view")
out["turn"] = page.evaluate('''() => { const t = document.getElementById("t01"), p = document.getElementById("turns-pane").getBoundingClientRect(), r = t.getBoundingClientRect()
  return [t.open, r.top < p.bottom && r.bottom > p.top] }''')
""", phone=True)
    assert min(out["sizes"]) >= 40 and out["wide"] and out["reply"] == [True, True]
    assert out["list"][-1] == ["Why is the pump loud?", READ, SEEN] and "pump" in out["batch"]
    assert (out["view"], out["turn"]) == ("turns", [True, True])


# where the scroll bar has the mark of a turn, by its number
MARK = """
def mark(n):
    r = page.locator(f"#scroll-bar [href='#t{n:02d}']").bounding_box()
    return r["x"] + r["width"] / 2, r["y"] + r["height"] / 2
CARD = lambda: page.inner_text("#scroll-bar-card") if page.is_visible("#scroll-bar-card") else None
AT = '''() => { const p = document.getElementById("turns-pane"), top = p.getBoundingClientRect().top + 7
  return [[...p.querySelectorAll("[data-block]")].find((b) => b.getBoundingClientRect().bottom > top).id, Math.round(p.scrollTop)] }'''
settle()
"""


@pytest.mark.starts_process
def test_the_scroll_bar_marks_each_turn_and_where_the_user_asked_and_says_so_on_hover_and_to_a_screen_reader() -> None:
    here = three_turns()
    here.found(2, ("Who pays?", ""), ("Who comes?", "The plumber."))
    here.turn("message 4", *["A line of the turn.\n"] * 40)
    out = drive(here.render(), MARK + """
out["marks"] = page.evaluate("[...document.querySelectorAll('#scroll-bar .tick')].map((t) => [t.getAttribute('href'), t.dataset.state ?? null, t.getAttribute('aria-label')])")
out["order"] = [mark(n)[1] for n in (4, 3, 2, 1)]
out["cards"] = []
for n in (4, 3, 2):
    page.mouse.move(*mark(n))
    out["cards"].append(CARD())
page.mouse.move(300, 300)
out["left"] = CARD()
ask("lamp").locator("summary").click()
ask("Who comes").locator("summary").click()
settle()
out["two"] = page.get_attribute("#scroll-bar [href='#t02']", "data-state")
page.mouse.move(*mark(3))
out["read"] = [page.get_attribute("#scroll-bar [href='#t03']", "data-state"), CARD()]
""")
    assert [[turn, state] for turn, state, _ in out["marks"]] == [["#t04", None], ["#t03", "fresh"], ["#t02", "fresh"], ["#t01", "fresh"]]
    assert out["order"] == sorted(out["order"]) and len(set(out["order"])) == 4
    said = {turn: words for turn, _, words in out["marks"]}
    assert "Turn 02" in said["#t02"] and "Who pays?" in said["#t02"] and NONE in said["#t02"]
    plain, fresh, none = out["cards"]
    assert plain.split("\n")[-1] == "Turn 4" and "Turn 04" in plain, "a line alone is a turn, and nothing more to say"
    assert all(words in fresh for words in ("Turn 03", "Turn 3", "Is the lamp on?", FRESH)), "the turn, its headline, the question and what the mark means"
    assert all(words in none for words in ("Who pays?", NONE, "Who comes?", FRESH)), "each question of the turn"
    assert out["two"] == "none", "an answer not opened yet is marked before a question with none, and that before one opened"
    assert out["left"] is None
    assert out["read"][0] == "read" and READ in out["read"][1]


@pytest.mark.starts_process
def test_a_click_on_the_scroll_bar_goes_to_the_turn_and_a_drag_moves_the_turns() -> None:
    here = Context(FIRST)
    for n in range(1, 81):
        here.turn(f"message {n}", *["A line of the turn.\n"] * 40)
    out = drive(here.render(), MARK + """
page.mouse.click(*mark(70))
settle()
out["clicked"] = page.evaluate(AT)[0]
page.keyboard.press("N")
settle()
bar, before = page.locator("#scroll-bar").bounding_box(), page.evaluate(AT)[1]
x, y = bar["x"] + 9, bar["y"] + 40  # on the thumb
page.mouse.move(x, y)
page.mouse.down()
page.mouse.move(x, y + bar["height"] / 2, steps=5)
settle()
out["dragged"] = [page.evaluate(AT)[1] - before, page.evaluate("document.getElementById('turns-pane').scrollHeight / 2")]
page.mouse.up()
settle()
out["let go"], held = page.evaluate(AT), out["dragged"][0] + before
out["stays"] = abs(out["let go"][1] - held) < 2
out["cursor"] = page.get_attribute("#scroll-bar .tick.cur", "href")
page.mouse.wheel(0, -300)
settle()
out["wheel"] = page.evaluate(AT)[1] - out["let go"][1]
""")
    assert out["clicked"] == "t70"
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
bar = page.locator("#scroll-bar").bounding_box()
out["bar"] = [bar["width"], bar["x"] + bar["width"]]
out["text"] = page.evaluate("Math.max(...[...document.querySelectorAll('#t30 .prose p')].map((p) => p.getBoundingClientRect().right))") <= bar["x"]
devtools = context.new_cdp_session(page)
touch = lambda kind, *at: devtools.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": x, "y": y} for x, y in at]})
x, y = mark(20)
touch("touchStart", (x, y - 60))
for step in range(0, 61, 10):
    touch("touchMove", (x, y - 60 + step))
settle()
out["card"], box = CARD(), page.locator("#scroll-bar-card").bounding_box()
out["card in view"] = box["x"] >= 0 and box["x"] + box["width"] <= bar["x"]
out["moved"] = page.evaluate(AT)[1]
touch("touchEnd")
settle()
out["after"] = CARD()
page.touchscreen.tap(*mark(25))
settle()
out["tapped"] = page.evaluate(AT)[0]
""", phone=True)
    assert out["bar"] == [40, 390] and out["text"], "under a finger, and clear of the turns' words"
    assert "Who pays?" in out["card"] and out["card in view"] and out["moved"] > 0
    assert out["after"] is None and out["tapped"] == "t25"


@pytest.mark.starts_process
@pytest.mark.parametrize("phone", [False, True])
def test_a_link_leads_to_its_turn_and_the_folded_ones_stay_as_the_user_left_them(phone: bool) -> None:
    here = Context(FIRST)
    here.turn("one", "x", "\n## Links\n\n- [The ticket](agent/tickets/pump.md)\n- [The plan](show/plan.html)\n- [The sheet](https://www.example.org/sheet)\n")
    for n in range(2, 12):
        here.turn(f"message {n}", *["A line of the turn.\n"] * 20)
    out = drive(here.render(), """
if phone:
    page.tap("#views [data-view=right-rail]")
names = lambda: page.evaluate("[...document.querySelectorAll('#artefacts a.artefact')].filter((a) => a.checkVisibility()).map((a) => a.textContent)")
out["first"] = names()
press("#links-tickets > summary")
out["opened"] = names()
page.keyboard.press("O"); out["O"] = names()
page.keyboard.press("o"); out["o"] = names()
page.reload()
out["reloaded"] = names()
colour = lambda text: page.locator("#artefacts a.artefact", has_text=text).evaluate('''(a) => { const of = (ink) => { a.parentElement.style.color = ink; const c = getComputedStyle(a.parentElement).color; a.parentElement.style.color = ""; return c }
  return ["--accent", "--body", "--muted"].find((ink) => of(`var(${ink})`) === getComputedStyle(a).color) }''')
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
    assert out["first"] == ["The plan", "The sheet"] and out["opened"] == out["o"] == out["reloaded"] == [*out["first"], "The ticket"] and out["O"] == out["first"]
    assert out["marked"], "the hub's mark stands beside the link, on its line"
    assert out["colours"] == ["--accent", "--body", "--muted"] and out["view"] == "turns"


@pytest.mark.starts_process
def test_what_was_marked_on_a_page_that_asked_nothing_comes_along_from_the_middle_of_a_chain_of_handoffs() -> None:
    three_turns()
    middle = Context(SECOND, day=1, before=FIRST)
    middle.turn("go on", "x")
    here = Context(THIRD, day=2, before=SECOND)
    here.turn("and on", "x")
    pump, payer = f"{FIRST}/t01.1", f"{FIRST}/t02.1"
    out = drive(here.render(), """
out["list"], out["batch"] = shown(), frame().evaluate("waitingBatch()")
""", tab=hub_tab(here.render(), None, {SECOND: {"staged": {}, "sent": {}, "asks": {payer: {"seen": True}}, "again": {pump: "Again: why?"}}}))
    assert out["list"] == [["Who pays?", NONE, SEEN]] and out["batch"] == (
        f"On my question from turn 01 of session {FIRST[:8]} ({BEGAN:%Y-%m-%d}):\n> so why is the pump loud?\n\nAgain: why?\n\n---")


@pytest.mark.starts_process
def test_an_answer_that_comes_while_its_question_is_open_is_not_opened_yet() -> None:
    here = three_turns()
    page = here.render()
    first = page.with_name("first.html")
    first.write_text(page.read_text())
    here.turn("message 4", "The city.")
    here.found(4, answers={f"{FIRST}/t02.1": "The city."})
    here.render()
    out = drive(first, f"""
ask("Who pays").locator("summary").click()
page.goto({page.as_uri()!r})
settle()
out["answered"] = [ask("Who pays").get_attribute("open"), shown()[1]]
ask("Who pays").locator("summary").click()
out["put away"] = shown()[1]
""")
    assert out["answered"] == ["", ["Who pays?", FRESH, PINNED]] and out["put away"] == ["Who pays?", READ, PINNED]


@pytest.mark.starts_process
def test_a_button_of_the_review_takes_its_first_press_after_a_question_was_edited() -> None:
    page = three_turns().render()
    out = drive(page, """
settle()
ask("Who pays").locator("summary").click()
ask("Who pays").locator("[data-ask-act=reply]").click(); settle()
frame().locator("#review .reply-to textarea").fill("who?")
box = frame().locator("#review .reply-to [data-out]").bounding_box()
page.mouse.move(box["x"] + 5, box["y"] + 5)
page.mouse.down()
frame().evaluate("new Promise((done) => setTimeout(() => requestAnimationFrame(done), 50))")  # as long as a finger holds it
page.mouse.up(); settle()
out["batch"] = frame().evaluate("waitingBatch()")
""", tab=hub_tab(page, None))
    assert out["batch"] == ""


@pytest.mark.starts_process
def test_with_the_focus_in_a_question_no_key_acts_on_the_task_the_keys_were_on() -> None:
    here = three_turns()
    here.turn("message 4", "", "## Questions", "", "- [Q1] **Which pump?** Pick one.", "  - (a) The old one.", "  - (b) The new one.")
    out = drive(here.render(), """
settle()
page.keyboard.press("]")
out["on the task"] = page.locator(".t-row.at").count()
page.keyboard.press("U"); page.keyboard.press("o")
ask("lamp").locator(".ask-body [data-ask-act=reply]").focus()
page.keyboard.press("a")
page.keyboard.press("Enter"); settle()
out["batch"] = page.evaluate("waitingBatch()")
""")
    assert out["on the task"] == 1
    assert "lamp" in out["batch"] and "Q1" not in out["batch"], "Enter presses the button, and a letter picks no option"
