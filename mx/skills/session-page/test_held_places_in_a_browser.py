"""What the user looks at in a rail stays at its height. The seam is the rendered page in headless Chromium, at a desk, on a phone
and in a hub's sidebar; the oracle is the ticket the-question-rail-holds-still, and every height is the browser's own.
Run: pytest -m full_path test_held_places_in_a_browser.py"""

from pathlib import Path

import pytest

from page_probe import FIRST, SECOND, drive
from session_checks import Context, hub_tab

pytestmark = pytest.mark.full_path

LAYOUTS = ["desk", "phone", "sidebar"]
LONG = "\n\n".join(f"Paragraph {n} of an answer that is longer than the rail is high, so that its end is read far below its head." for n in range(1, 31))
WATER = "Where does the water go?"  # the one long answer, in the middle of the list

# `tops` is the height in the window of each row in sight; `frames` every height each row was painted at since the page last loaded.
STEPS = """
RAILS = {"question": "#open-questions", "right": "#right-rail"}
WATCH = '''window.frames_ = []; const look = () => { requestAnimationFrame(look); if (document.readyState !== "loading") frames_.push(TOPS()) }
window.TOPS = () => Object.fromEntries([...document.querySelectorAll(".ask, .t-row, #your-answers > summary, #right-rail li, #right-rail summary")].filter((r) => r.checkVisibility()).map((r) => {
  const rail = r.closest(".question-rail, .right-rail").getBoundingClientRect(), box = r.getBoundingClientRect()
  return [(r.querySelector(".ask-q, .t-h, .artefact, .count") ?? r).textContent.trim(), box.bottom > rail.top + 60 && box.top < rail.bottom ? box.top : null] }).filter(([, top]) => top !== null))
if (location.pathname.endsWith("tab.html")) return
requestAnimationFrame(look)'''
SLOW = '''() => { const load = hubWaiting.load; hubWaiting.load = async (w) => { for (let n = 0; n < 6; n++) await new Promise(requestAnimationFrame); return load(w) } }'''
ZOOM = '''new MutationObserver((_, seen) => { if (document.documentElement) { seen.disconnect(); if (window !== top) document.documentElement.style.zoom = 1.2 } }).observe(document, { childList: true })'''
context.add_init_script("(() => {" + WATCH + "})()")
if args["layout"] == "sidebar":
    context.add_init_script(ZOOM)
    page.reload()
    page.wait_for_load_state()
    page.evaluate(SLOW)
    page.evaluate("document.querySelector('iframe').style.width = '900px'")
else:
    page.reload()
settle()
def view(rail):
    if phone:
        page.tap(f"#views [data-view={rail}-rail]")
        settle()
def scroll(rail, to):
    frame().evaluate("([rail, to]) => { document.querySelector(rail).scrollTop = to }", [RAILS[rail], to])
    settle()
scrolled = lambda rail: frame().evaluate("(rail) => document.querySelector(rail).scrollTop", RAILS[rail])
def tops():
    settle()
    return frame().evaluate("TOPS()")
def head(title):
    return ask(title).locator("summary").evaluate("(s) => s.getBoundingClientRect().top")
def under():  # where the rail's own head ends
    return frame().evaluate("document.querySelector('.t-head').getBoundingClientRect().bottom")
def tap(what):
    what.tap() if phone else what.click()
def written_anew(which="later"):
    shutil.copy(args[which], args["rendered"])
    if args["layout"] == "sidebar":
        again_loaded()
    else:
        page.reload()
        settle()
    frame().evaluate("document.fonts.ready.then(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))))")
"""


def run(here: Context, steps: str, layout: str, later: Path | None = None) -> dict:
    page = here.directory / "index.html"
    first = page.with_name("first.html")
    first.write_text(page.read_text())
    return drive(page, STEPS + steps, tab=hub_tab(page, None, {}) if layout == "sidebar" else "", phone=layout == "phone", layout=layout, first=str(first), later=str(later or ""), rendered=str(page))


def asked(count: int = 40) -> Context:
    """A question a turn, the twelfth's answer long, and a thing to look at in each."""
    here = Context(FIRST)
    for n in range(1, count + 1):
        here.turn(f"message {n}", "x", f"\n## Links\n\n- [Sheet {n:02d}](show/{n}.html)", f"- [Note {n:02d}](notes/{n}.txt)")
        here.found(n, (WATER, LONG) if n == 12 else (f"What is number {n:02d}?", "It is the lamp."))
    here.render()
    return here


def with_more(here: Context) -> Path:
    """The page once a turn came with a question, and a second one was found in the turn before."""
    was = (here.directory / "index.html").read_text()
    n = here.count
    here.turn("message more", "x", f"\n## Links\n\n- [Sheet {n + 1}](show/{n + 1}.html)\n- [Note {n + 1}](notes/{n + 1}.txt)")
    here.found(n, (f"What is number {n:02d}?", "It is the lamp."), ("Who found it?", "The plumber."))
    here.found(n + 1, ("Is it raining?", "No."))
    later = here.directory / "later.html"
    later.write_text(here.render().read_text())
    (here.directory / "index.html").write_text(was)
    return later


def held(before: dict[str, float], after: dict[str, float]) -> list[str]:
    """The rows in sight both times that moved by more than the pixel a scroll is rounded to."""
    both = before.keys() & after.keys()
    assert both, "a row is in sight both times"
    return [f"{row}: {before[row]:.1f} to {after[row]:.1f}" for row in sorted(both) if abs(before[row] - after[row]) > 1]


def never_elsewhere(row: str, top: float, frames: list[dict[str, float]]) -> bool:
    """Whether every frame painted since the load has the row at its height, one it was missing from counting as none."""
    painted = [frame.get(row) for frame in frames if frame]
    return bool(painted) and all(at is not None and abs(at - top) <= 1 for at in painted)


@pytest.mark.starts_process
@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("opened", [False, True], ids=["closed rows", "a long answer"])
def test_a_reload_with_a_new_turn_and_new_questions_leaves_what_the_user_reads_in_the_question_rail_at_its_height(layout: str, opened: bool) -> None:
    here = asked()
    out = run(here, f"""
view("question")
for n in (40, 39, 38, 37):
    tap(ask(f"number {{n}}").locator("summary [data-ask-act=pin]")); settle()
page.reload() if len(page.frames) == 1 else again_loaded()
tap(frame().locator(".ask-more").first); settle()
if {opened}:
    tap(ask("water").locator("summary")); settle()
    scroll("question", scrolled("question") + head("water") + 700)
else:
    scroll("question", 170)
out["before"], out["scrolled"] = tops(), scrolled("question")
written_anew()
out["after"], out["frames"] = tops(), frame().evaluate("frames_")
written_anew("first")
scroll("question", 0)
written_anew()
out["top"] = scrolled("question")
""", layout, with_more(here))
    first = "" if opened else min((row for row in out["before"] if row.startswith("What is")), key=out["before"].get)
    row = WATER if opened else first
    assert out["scrolled"] > 100 and row in out["after"]
    assert held({row: out["before"][row]}, out["after"]) == []
    assert never_elsewhere(row, out["before"][row], out["frames"])
    assert out["top"] == 0


@pytest.mark.starts_process
@pytest.mark.parametrize("layout", LAYOUTS)
def test_a_reload_leaves_what_the_user_reads_in_the_right_rail_at_its_height(layout: str) -> None:
    here = asked()
    out = run(here, """
page.emulate_media(reduced_motion="no-preference")
view("right")
tap(frame().locator("#links-files > summary")); settle()
frame().wait_for_function("document.getAnimations().length === 0")
scroll("right", 330)
out["before"], out["scrolled"] = tops(), scrolled("right")
written_anew()
out["after"], out["frames"] = tops(), frame().evaluate("frames_")
written_anew("first")
scroll("right", 0)
written_anew()
out["top"] = scrolled("right")
""", layout, with_more(here))
    notes = {row: top for row, top in out["before"].items() if row.startswith("Note")}
    assert out["scrolled"] > 300 and notes and held(notes, out["after"]) == [] and out["top"] == 0
    row = min(notes, key=notes.get)
    assert never_elsewhere(row, notes[row], out["frames"])


@pytest.mark.starts_process
@pytest.mark.parametrize("count", [40, 3], ids=["the list's end", "a list that no longer fills the rail"])
@pytest.mark.parametrize("layout, by", [(layout, by) for layout in LAYOUTS for by in ("the head", "its key", "mark seen") if (layout, by) != ("phone", "its key")])
def test_an_answer_read_to_its_end_has_what_closes_it_in_reach_and_closes_to_the_rails_top(layout: str, count: int, by: str) -> None:
    here = Context(FIRST)
    for n in range(1, count + 1):
        here.turn(f"message {n}", "x")
        here.found(n, (WATER, LONG) if n == 1 else (f"What is number {n:02d}?", "It is the lamp."))
    here.render()
    out = run(here, f"""
view("question")
if frame().locator(".ask-more").count():
    tap(frame().locator(".ask-more").first)
tap(ask("water").locator("summary")); settle()
scroll("question", 100000)
summary = ask("water").locator("summary")
out["in reach"] = [head("water") - under(), summary.evaluate('''(s) => {{ const r = s.getBoundingClientRect(); return s.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)) }}''')]
if {by!r} == "the head":
    tap(summary)
elif {by!r} == "its key":
    page.keyboard.press("O") if len(page.frames) == 1 else summary.press("O")
else:
    tap(ask("water").locator(".ask-body [data-ask-act=pin]"))
settle()
out["closed"] = [ask("water").get_attribute("open"), head("water") - under()]
scroll("question", scrolled("question") - 60)
out["scrolled up"] = head("water") - under()
""", layout)
    assert out["in reach"] == [pytest.approx(0, abs=1), True]
    assert out["closed"] == [None, pytest.approx(0, abs=1)]
    assert out["scrolled up"] > 10, "the list scrolls on from there"


@pytest.mark.starts_process
@pytest.mark.parametrize("layout", LAYOUTS)
def test_an_answer_whose_head_is_in_sight_closes_under_it_at_the_lists_end(layout: str) -> None:
    out = run(asked(), """
view("question")
tap(frame().locator(".ask-more").first); settle()
tap(ask("number 02").locator("summary")); tap(ask("number 01").locator("summary")); settle()
scroll("question", 100000)
before = head("number 01")
out["was"] = before - under()
tap(ask("number 01").locator("summary")); settle()
out["moved"] = head("number 01") - before
""", layout)
    assert out["was"] > 100 and abs(out["moved"]) <= 1


@pytest.mark.starts_process
@pytest.mark.parametrize("layout, by", [*((layout, "press") for layout in LAYOUTS), ("desk", "key"), ("sidebar", "key")])
def test_a_question_marked_seen_or_pinned_stays_where_it_is_and_moves_nothing_until_the_page_loads_again(layout: str, by: str) -> None:
    here = asked(8)
    out = run(here, f"""
view("question")
def pressed(title):
    if {by!r} == "key":
        ask(title).locator("summary").press("s")
    else:
        tap(ask(title).locator("summary [data-ask-act=pin]"))
    return tops()
out["before"] = tops()
out["marked"] = pressed("number 04")
out["says"] = [frame().inner_text("#toast"), ask("number 04").locator("summary [data-ask-act=pin]").get_attribute("data-tip")]
out["pinned"] = [r[2] for r in shown()]
out["taken back"], out["and again"] = pressed("number 04"), pressed("number 04")
page.reload() if len(page.frames) == 1 else again_loaded()
view("question")
out["order"] = [r[0] for r in shown()]
out["seen below"] = tops()
out["pinned again"] = pressed("number 04")
out["says then"] = [frame().inner_text("#toast"), ask("number 04").locator("summary [data-ask-act=pin]").get_attribute("data-tip")]
""", layout)
    for then in ("marked", "taken back", "and again"):
        assert held(out["before"], out[then]) == [], then
    assert out["pinned"] == ["Pinned"] * 4 + ["Seen"] + ["Pinned"] * 3
    assert all("goes below" in says for says in out["says"]) and all("goes above" in says for says in out["says then"]), "as it is pressed, and on hover"
    assert out["order"][-1] == "What is number 04?" and held(out["seen below"], out["pinned again"]) == []


@pytest.mark.starts_process
def test_what_another_browser_marked_moves_no_row() -> None:
    here = asked(8)
    out = run(here, """
out["before"] = tops()
page.evaluate("(id) => { kept = { staged: {}, sent: {}, asks: { [id]: { seen: true, read: true } } } }", ask("number 05").get_attribute("data-ask"))
frame().evaluate("waitingChanged()")
frame().wait_for_function("document.querySelectorAll('.ask.seen').length === 1")
out["after"] = tops()
""", "sidebar")
    assert held(out["before"], out["after"]) == []


def answered(here: Context, *numbers: int) -> None:
    """The next turn, which took the answers to these questions."""
    here.turn("message", "x")
    record = here.directory / "turns" / f"{here.count:02d}.md"
    record.write_text(record.read_text().replace("---\ndate", "---\nanswered:\n" + "".join(f"  Q{n}: a\n" for n in numbers) + "date", 1))


@pytest.mark.starts_process
@pytest.mark.parametrize("layout", LAYOUTS)
def test_the_list_of_the_users_answers_holds_still_at_a_reload_and_closes_to_the_rails_top(layout: str) -> None:
    here = Context(FIRST)
    here.turn("one", "x", "\n## Questions\n", *(line for n in range(1, 42) for line in (f"- [Q{n}] **Buy pump {n:02d}?** it leaks", "  - (a) Yes", "  - (b) No")))
    answered(here, *range(1, 41))
    now = here.render().read_text()
    answered(here, 41)
    later = here.directory / "later.html"
    later.write_text(here.render().read_text())
    (here.directory / "index.html").write_text(now)
    out = run(here, """
view("question")
summary = frame().locator("#your-answers > summary")
tap(summary); settle()
scroll("question", 500)
out["before"] = tops()
written_anew()
out["after"], out["frames"] = tops(), frame().evaluate("frames_")
out["in reach"] = summary.evaluate("(s) => s.getBoundingClientRect().top") - under()
if args["layout"] == "desk":  # by its key, from a row far down
    for key in "Ao]]]]]]":
        page.keyboard.press(key)
    scroll("question", 100000)
    page.keyboard.press("O"); settle()
else:
    scroll("question", 100000)
    tap(summary); settle()
out["closed"] = [frame().locator("#your-answers").get_attribute("open"), summary.evaluate("(s) => s.getBoundingClientRect().top") - under()]
""", layout, later)
    rows = {row: top for row, top in out["before"].items() if row.startswith("Buy")}
    assert held(rows, out["after"]) == []
    row = min(rows, key=rows.get)
    assert never_elsewhere(row, rows[row], out["frames"])
    assert out["in reach"] == pytest.approx(0, abs=1) and out["closed"] == [None, pytest.approx(0, abs=1)]


@pytest.mark.starts_process
def test_a_rail_put_away_and_shown_again_is_where_the_user_left_it() -> None:
    out = run(asked(), """
tap(frame().locator(".ask-more").first); settle()
scroll("question", 150)
out["before"] = tops()
page.keyboard.press("q"); settle(); page.keyboard.press("q")
out["after"] = tops()
""", "desk")
    assert held({r: t for r, t in out["before"].items() if r.startswith("What")}, out["after"]) == []


@pytest.mark.starts_process
def test_a_handoff_while_the_user_reads_an_answer_leaves_it_open_at_its_height() -> None:
    here = asked(12)
    after = Context(SECOND, day=1, before=FIRST)
    after.turn("go on", "x")
    after.found(1, ("Is it raining?", "No."))
    # the hub shows both contexts' pages under what the session is called, which is what a page keeps the place by
    later = here.directory / "later.html"
    later.write_text(after.render().read_text().replace(f'data-copy="{SECOND}"', f'data-copy="{FIRST}"'))
    out = run(here, """
tap(ask("water").locator("summary")); settle()
tap(ask("water").locator("summary [data-ask-act=pin]")); settle()
tap(ask("water").locator("summary")); settle()
scroll("question", scrolled("question") + head("water") + 900)
out["before"] = tops()
written_anew()
out["after"] = tops()
""", "desk", later)
    assert WATER in out["before"] and held({WATER: out["before"][WATER]}, out["after"]) == []


@pytest.mark.starts_process
@pytest.mark.parametrize("layout", LAYOUTS)
def test_what_waits_on_the_user_holds_still_as_a_question_arrives_above_it(layout: str) -> None:
    ask = lambda n: (f"- [Q{n}] **Buy pump {n:02d}?** it leaks", "  - (a) Yes", "  - (b) No")
    here = Context(FIRST)
    here.turn("one", "x", "\n## Questions\n", *(line for n in range(1, 32) for line in ask(n)))
    answered(here, 31)
    now = here.render().read_text()
    here.turn("two", "x", "\n## Questions\n", *ask(32))
    later = here.directory / "later.html"
    later.write_text(here.render().read_text())
    (here.directory / "index.html").write_text(now)
    out = run(here, """
view("question")
scroll("question", 200)
out["before"] = tops()
written_anew()
out["after"], out["frames"] = tops(), frame().evaluate("frames_")
out["answers"] = frame().locator("#your-answers").get_attribute("open")
""", layout, later)
    row = min((r for r in out["before"] if r.startswith("Buy")), key=out["before"].get)
    assert held(out["before"], out["after"]) == [] and never_elsewhere(row, out["before"][row], out["frames"]) and out["answers"] is None


@pytest.mark.starts_process
def test_a_link_newer_ones_put_into_a_fold_is_held_with_the_fold_open_among_links_of_one_name() -> None:
    here = Context(FIRST)
    for n in range(1, 31):
        here.turn(f"message {n}", "x", f"\n## Links\n\n- [The sheet](show/{n}.html)")
    now = here.render().read_text()
    here.turn("more", "x", "\n## Links\n", *(f"- [The sheet](show/new-{n}.html)" for n in range(1, 9)))
    later = here.directory / "later.html"
    later.write_text(here.render().read_text())
    (here.directory / "index.html").write_text(now)
    out = run(here, """
page.set_viewport_size({"width": 1440, "height": 150})
page.emulate_media(reduced_motion="no-preference")
HEIGHT = "document.querySelector('#right-rail [data-artefact$=\\"/28.html\\"]').getBoundingClientRect().top"
scroll("right", 40)
out["before"] = page.evaluate(HEIGHT)
context.add_init_script("window.opaque = []; const see = () => { requestAnimationFrame(see); const f = document.querySelector('#links-older'); if (f?.open && document.readyState !== 'loading') opaque.push(getComputedStyle(f, '::details-content').opacity) }; requestAnimationFrame(see)")
written_anew()
out["after"], out["older"], out["opaque"] = page.evaluate(HEIGHT), page.locator("#links-older").get_attribute("open"), page.evaluate("[...new Set(opaque)]")
""", "desk", later)
    assert abs(out["before"] - out["after"]) <= 1 and out["older"] == "" and out["opaque"] == ["1"]


@pytest.mark.starts_process
def test_a_context_that_comes_before_the_hub_has_told_everything_leaves_what_is_staged() -> None:
    before = Context(SECOND)
    before.turn("one", "x")
    earlier = before.render()
    here = Context(FIRST, day=1, before=SECOND)
    here.turn("go on", "x", "\n## Questions\n", "- [Q1] **Buy the pump?** it leaks", "  - (a) Yes", "  - (b) No")
    here.found(1, ("Is it raining?", "No."))
    here.render()
    page = here.directory / "index.html"
    out = drive(page, """
context.route(f"**/{args['session']}/*.html", lambda route: route.fulfill(path=args["earlier"], content_type="text/html"))
frame().click(".earlier-turns")
frame().wait_for_function("joined.size === 1")
frame().evaluate("stage('Q1', { pick: 'a' })"); settle()
page.evaluate('''() => { hubWaiting.stagedOf = async (w) => { while (!w.eval("joined").size) await new Promise(requestAnimationFrame)
  for (let n = 0; n < 6; n++) await new Promise(requestAnimationFrame)
  return { ok: false, error: "no unit" } } }''')
page.evaluate("saved.at(-1).brought = []")  # so the page asks the hub for the earlier context's staging again
again_loaded()
out["batch"] = frame().evaluate("waitingBatch()")
""", tab=hub_tab(page, None), earlier=str(earlier), session=earlier.parent.name)
    assert out["batch"] == "Q1: a"
