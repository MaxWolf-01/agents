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
import shutil
from pathlib import Path
RAILS = {"question": "#open-questions", "right": "#right-rail"}
WATCH = '''window.frames_ = []; const look = () => { requestAnimationFrame(look); if (document.readyState !== "loading") frames_.push(TOPS()) }
window.TOPS = () => Object.fromEntries([...document.querySelectorAll(".ask, .t-row.past, #your-answers > summary, #right-rail li, #right-rail summary")].filter((r) => r.checkVisibility()).map((r) => {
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
def written_anew():
    shutil.copy(args["later"], args["rendered"])
    if args["layout"] == "sidebar":
        again_loaded()
    else:
        page.reload()
        settle()
    frame().evaluate("document.fonts.ready.then(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))))")
"""


def run(here: Context, steps: str, layout: str, later: Path | None = None) -> dict:
    page = here.directory / "index.html"
    return drive(page, STEPS + steps, tab=hub_tab(page, None, {}) if layout == "sidebar" else "", phone=layout == "phone", layout=layout, later=str(later or ""), rendered=str(page))


def asked(count: int = 40) -> Context:
    """A question a turn, the twelfth's answer long, and a thing to look at in each."""
    here = Context(FIRST)
    for n in range(1, count + 1):
        here.turn(f"message {n}", "x", *([f"\n## Links\n\n- [Sheet {n:02d}](show/{n}.html)"] + [f"- [Note {n:02d}](notes/{n}.txt)"]))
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


def held(before: dict[str, float], after: dict[str, float], *but: str) -> list[str]:
    """The rows in sight both times that moved by more than the pixel a scroll is rounded to."""
    both = (before.keys() & after.keys()) - {*but}
    assert both, "a row is in sight both times"
    return [f"{row}: {before[row]:.1f} to {after[row]:.1f}" for row in sorted(both) if abs(before[row] - after[row]) > 1]


@pytest.mark.starts_process
@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("opened", [False, True], ids=["closed rows", "a long answer"])
def test_a_reload_with_a_new_turn_and_new_questions_leaves_what_he_reads_in_the_question_rail_at_its_height(layout: str, opened: bool) -> None:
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
scroll("question", 0)
written_anew()
out["top"] = scrolled("question")
""", layout, with_more(here))
    first = "" if opened else min((row for row in out["before"] if row.startswith("What is")), key=out["before"].get)
    row = WATER if opened else first
    assert out["scrolled"] > 100 and row in out["after"]
    assert held({row: out["before"][row]}, out["after"]) == []
    painted = [f[row] for f in out["frames"] if f]
    assert painted and max(abs(top - out["before"][row]) for top in painted) <= 1, "never painted elsewhere first"
    assert out["top"] == 0


@pytest.mark.starts_process
@pytest.mark.parametrize("layout", LAYOUTS)
def test_a_reload_leaves_what_he_reads_in_the_right_rail_at_its_height(layout: str) -> None:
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
scroll("right", 0)
written_anew()
out["top"] = scrolled("right")
""", layout, with_more(here))
    notes = {row: top for row, top in out["before"].items() if row.startswith("Note")}
    assert out["scrolled"] > 300 and notes and held(notes, out["after"]) == [] and out["top"] == 0
    row = min(notes, key=notes.get)
    assert all(abs(f[row] - notes[row]) <= 1 for f in out["frames"] if row in f)


@pytest.mark.starts_process
@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("count", [12, 3], ids=["the list's end", "a list that no longer fills the rail"])
@pytest.mark.parametrize("by", ["the head", "its key", "mark seen"])
def test_an_answer_read_to_its_end_has_what_closes_it_in_reach_and_closes_to_the_rails_top(layout: str, count: int, by: str) -> None:
    if layout == "phone" and by == "its key":
        pytest.skip("a phone has no keys")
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
out["in reach"] = [head("water") - under(), summary.evaluate('''(s) => {{ const r = s.getBoundingClientRect(), z = 1; return s.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)) }}''')]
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
@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("by", ["press", "key"])
def test_a_question_marked_seen_or_pinned_stays_where_it_is_and_moves_nothing_until_the_page_loads_again(layout: str, by: str) -> None:
    if layout == "phone" and by == "key":
        pytest.skip("a phone has no keys")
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
out["says"] = ask("number 04").locator("summary [data-ask-act=pin]").get_attribute("data-tip")
out["pinned"] = [r[2] for r in shown()]
out["taken back"], out["and again"] = pressed("number 04"), pressed("number 04")
page.reload() if len(page.frames) == 1 else again_loaded()
view("question")
out["order"] = [r[0] for r in shown()]
out["seen below"] = tops()
out["pinned again"] = pressed("number 04")
""", layout)
    for then in ("marked", "taken back", "and again"):
        assert held(out["before"], out[then]) == [], then
    assert out["pinned"] == ["Pinned"] * 4 + ["Seen"] + ["Pinned"] * 3
    assert "stays here until the next turn" in out["says"] and "below" in out["says"]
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


def answered(count: int, later: int) -> str:
    """A page whose list of the user's answers holds `count` of them, or that and `later` more a turn further."""
    here = Context(FIRST)
    here.turn("one", "x", "\n## Questions\n", *(line for n in range(1, count + later + 1) for line in (f"- [Q{n}] **Buy pump {n:02d}?** it leaks", "  - (a) Yes", "  - (b) No")))
    for turn, some in ((2, range(1, count + 1)), (3, range(count + 1, count + later + 1))):
        if some:
            here.turn(f"message {turn}", "x")
            record = here.directory / "turns" / f"{turn:02d}.md"
            record.write_text(record.read_text().replace("---\ndate", "---\nanswered:\n" + "".join(f"  Q{n}: a\n" for n in some) + "date", 1))
    return here


@pytest.mark.starts_process
@pytest.mark.parametrize("layout", LAYOUTS)
def test_the_list_of_his_own_answers_holds_still_at_a_reload_and_closes_to_the_rails_top(layout: str, tmp_path: Path) -> None:
    here = answered(40, 0)
    here.render()
    record = here.directory / "turns" / "01.md"
    first = record.read_text()
    now = (here.directory / "index.html").read_text()
    record.write_text(first.replace("- [Q1] ", "- [Q41] **Buy pump 41?** it leaks\n  - (a) Yes\n  - (b) No\n- [Q1] ", 1))
    here.turn("message 3", "x")
    third = here.directory / "turns" / "03.md"
    third.write_text(third.read_text().replace("---\ndate", "---\nanswered:\n  Q41: a\ndate", 1))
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
scroll("question", 100000)
tap(summary); settle()
out["closed"] = [frame().locator("#your-answers").get_attribute("open"), summary.evaluate("(s) => s.getBoundingClientRect().top") - under()]
""", layout, later)
    rows = {row: top for row, top in out["before"].items() if row.startswith("Buy")}
    assert held(rows, out["after"]) == []
    row = min(rows, key=rows.get)
    assert all(abs(f[row] - rows[row]) <= 1 for f in out["frames"] if row in f)
    assert out["in reach"] == pytest.approx(0, abs=1) and out["closed"] == [None, pytest.approx(0, abs=1)]


@pytest.mark.starts_process
def test_a_rail_put_away_and_shown_again_is_where_he_left_it() -> None:
    out = run(asked(), """
tap(frame().locator(".ask-more").first); settle()
scroll("question", 150)
out["before"] = tops()
page.keyboard.press("q"); settle(); page.keyboard.press("q")
out["after"] = tops()
""", "desk")
    assert held({r: t for r, t in out["before"].items() if r.startswith("What")}, out["after"]) == []


@pytest.mark.starts_process
def test_a_handoff_while_he_reads_an_answer_leaves_it_open_at_its_height() -> None:
    here = asked(12)
    now = (here.directory / "index.html").read_text()
    after = Context(SECOND, day=1, before=FIRST)
    after.turn("go on", "x")
    after.found(1, ("Is it raining?", "No."))
    # the hub shows both contexts' pages under what the session is called, which is what a page keeps the place by
    later = here.directory / "later.html"
    later.write_text(after.render().read_text().replace(f'data-copy="{SECOND}"', f'data-copy="{FIRST}"'))
    assert now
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
