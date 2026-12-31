"""The question rail, the right rail and the scroll bar as the user drives them. The seam is the rendered page in headless
Chromium; the oracle is the ticket the-session-page-puts-each-thing-in-its-place.
Run: pytest -m full_path test_rails_in_a_browser.py"""

from datetime import timedelta

import pytest

import found_threads
from page_probe import FIRST, MARK, SECOND, drive
from session_checks import Context

pytestmark = pytest.mark.full_path


@pytest.mark.starts_process
@pytest.mark.parametrize("phone", [False, True])
def test_a_ticket_on_a_card_takes_no_row_and_is_opened_by_its_key_and_by_a_press(phone: bool) -> None:
    here = Context(FIRST)
    here.turn("one", "x", "\n## Questions\n\n- [Q1] **Buy the pump?** it leaks", "  - [The pump](agent/tickets/pump.md): what was measured",
              "  - [The drawing](show/pump.html): both sizes", "  - [The hose](agent/tickets/hose.md)", "  - (a) Yes", "  - (b) No")
    out = drive(here.render(), """
page.evaluate("document.addEventListener('click', (e) => { const a = e.target.closest('a'); if (a) { e.preventDefault(); went.push(a.href.split('/').pop()) } }, true); window.went = []")
if phone:
    page.tap("#views [data-view=question-rail]")
press(".t-row[data-handle=Q1] .t-h")
card = page.locator("#card-dialog .card:not([hidden])")
out["rows"] = [r.inner_text().split("\\n") for r in card.locator(".links li").all()]
title = card.locator("h3").bounding_box()
out["beside"] = [title["y"] <= b["y"] and b["y"] + b["height"] <= title["y"] + title["height"] + 1 for b in [i.bounding_box() for i in card.locator(".tk").all()]]
page.evaluate("went.length = 0")
for key in "1234":
    page.keyboard.press(key)
out["keys"] = page.evaluate("went.splice(0)")
for icon in card.locator(".tk").all():
    icon.tap() if phone else icon.click()
out["pressed"] = page.evaluate("went.splice(0)")
if not phone:
    card.locator(".tk").first.hover()
    page.wait_for_selector(".tip.on")
    out["says"] = page.inner_text(".tip.on")
""", phone=phone)
    assert len(out["rows"]) == 1 and "The drawing" in " ".join(out["rows"][0]) and out["beside"] == [True, True]
    assert out["keys"] == ["pump.html", "pump.md", "hose.md"] and out["pressed"] == ["pump.md", "hose.md"]
    assert phone or all(words in out["says"] for words in ("The pump", "what was measured", "2"))


@pytest.mark.starts_process
@pytest.mark.parametrize("plan, first, title", [("doing Fit the pump\n", "#steps-now", "steps"), ("", "#artefacts li", "to look at")], ids=["steps", "no steps"])
@pytest.mark.parametrize("width", [1400, 2000, 2560])
def test_neither_rail_starts_with_an_empty_band(width: int, plan: str, first: str, title: str) -> None:
    here = Context(FIRST)
    here.turn("one", "x", "\n## Questions\n\n- [Q1] **Buy the pump?** it leaks", "  - (a) Yes", "  - (b) No", "\n## Links\n\n- [The plan](show/plan.html)\n")
    (here.directory / "plan").write_text(plan)
    out = drive(here.render(), f"""
page.set_viewport_size({{"width": {width}, "height": 900}})
settle()
box = lambda selector: page.locator(selector).first.bounding_box()
out["heads"] = [[box(rail), box(rail + " > [data-keys=below]"), box(first)] for rail, first in ((".question-rail", ".question-rail .newest"), (".right-rail", ".right-rail-head h2"))]
out["below"] = [box(".t-row[data-handle=Q1]")["y"], box("{first}")["y"]]
out["titles"] = [h.inner_text() for h in page.locator(".right-rail h2").all() if h.is_visible()]
out["newest"] = page.inner_text(".question-rail .newest")
""")
    for (rail, head, first), below in zip(out["heads"], out["below"], strict=True):
        assert head["y"] == rail["y"] and first["x"] - rail["x"] < 25, "what the head holds starts at the rail's left edge"
        assert below - rail["y"] < 70, "a row of buttons and its air, then what the rail holds"
    assert out["newest"] == "01" and out["titles"] == list(dict.fromkeys([title, "to look at"])), "each part is named once"


@pytest.mark.starts_process
@pytest.mark.parametrize("width", [390, 1000], ids=["a phone", "a narrow pane"])
def test_a_narrow_pane_has_what_a_turn_carries_in_one_row_and_its_words_under_it_from_edge_to_edge(width: int) -> None:
    here = Context(FIRST)
    here.turn("one", "A line of the turn.\n")
    here.turn("two", "A line of the turn.\n")
    here.chat("three", "A reply.")
    out = drive(here.render(), f"""
page.set_viewport_size({{"width": {width}, "height": 844}})
settle()
page.evaluate("document.getElementById('t01').open = false; document.getElementById('t02').open = true")
box = lambda selector: page.locator(selector).first.bounding_box()
out["turns"] = [[box(turn + " " + part) for part in parts] for turn, *parts in (
    ("#t01", ".when", ".turn-acts", ".num", ".hl"), ("#t02", ".when", ".turn-acts", ".num", ".hl", ".turn-body .details"), (".chat", ".when", ".turn-acts", ".reply"))]
out["edge"] = [box(".turns")["x"], box(".turns")["x"] + box(".turns")["width"]]
""", phone=width == 390)
    left, right = out["edge"]
    middle = lambda box: box["y"] + box["height"] / 2
    for turn, row in zip(out["turns"], (3, 3, 2), strict=True):
        when, *carried = turn[:row]
        assert when["x"] == left and all(abs(middle(part) - middle(when)) < 5 for part in carried), "one row"
        for words in turn[row:]:
            assert words["y"] >= when["y"] + when["height"] - 1 and (words["x"], words["x"] + words["width"]) == pytest.approx((left, right), abs=1)


@pytest.mark.starts_process
def test_a_tap_on_a_mark_says_what_it_is_until_the_next_press() -> None:
    here = Context(FIRST)
    here.turn("one", *["A line of the turn.\n"] * 40, "\n## Questions\n", *asks("Q1", "Buy the pump?"))
    here.turn("two", *["A line of the turn.\n"] * 40)
    out = drive(here.render(), MARK + """
x, y = mark(1)
page.touchscreen.tap(x - 8, y + 12); settle(); out["tapped"] = CARD()
out["at"] = page.evaluate("document.querySelector('.blk.cur').id")
page.touchscreen.tap(120, 300); out["next"] = CARD()
""", phone=True)
    assert "Q1, open" in out["tapped"] and "Buy the pump?" in out["tapped"]
    assert out["at"] == "t01" and out["next"] is None


def asks(tag: str, words: str) -> list[str]:
    return [f"- [{tag}] **{words}** it leaks", "  - (a) Yes", "  - (b) No"]


@pytest.mark.starts_process
def test_the_scroll_bar_marks_what_waits_what_was_answered_and_what_landed_each_by_a_shape_of_its_own() -> None:
    """Q1 is answered by turn 03's record and Q2 waits, both of turn 01; Q3 of turn 02 waits. A step landed in turn 02,
    one after the newest turn ended, and one before the first."""
    here = Context(FIRST)
    here.turn("one", *["A line of the turn.\n"] * 40, "\n## Questions\n", *asks("Q1", "Buy the pump?"), *asks("Q2", "Paint it?"))
    here.turn("two", *["A line of the turn.\n"] * 40, "\n## Questions\n", *asks("Q3", "Sell the hose?"))
    landed = here.ended
    here.turn("three", *["A line of the turn.\n"] * 40)
    record = here.directory / "turns" / "03.md"
    record.write_text(record.read_text().replace("---\ndate", "---\nanswered:\n  Q1: b, no room\ndate", 1))
    at = lambda moment: f"{moment.astimezone():%Y-%m-%d %H:%M}"
    (here.directory / "plan").write_text(f"done Dug the well | landed {at(landed)}\ndone Laid the pipe | landed {at(landed + timedelta(days=3))}\n"
                                         f"done Bought a spade | landed {at(landed - timedelta(days=3))}\ndoing Fit the pump\n")
    out = drive(here.render(), MARK + """
SEEN = '''() => { const at = Object.fromEntries([...document.querySelectorAll("#scroll-bar .tick")].map((t) => [t.style.top, t.getAttribute("href").slice(1)]))
  return [...document.querySelectorAll("#scroll-bar .mk")].map((m) => [at[m.style.top], m.dataset.kind, [m.dataset.kind === "landed" ? "check" : "diamond", getComputedStyle(m).fill === getComputedStyle(m).stroke ? "filled" : "hollow"].join()]).sort() }'''
out["marks"] = page.evaluate(SEEN)
page.mouse.move(*mark(1)); out["one"] = CARD()
page.mouse.move(*mark(2)); out["two"] = CARD()
out["heard"] = page.get_attribute("#scroll-bar [href='#t01']", "aria-label")
page.mouse.move(10, 10)
page.keyboard.press("]"); page.keyboard.press("a"); page.keyboard.press("]"); page.keyboard.press("a"); page.evaluate("window.waitingSent(window.waitingBatch())")
settle()
out["sent"] = page.evaluate(SEEN)
page.mouse.move(*mark(2)); out["answered"] = CARD()
""")
    assert [mark[:2] for mark in out["marks"]] == [["t01", "landed"], ["t01", "open"], ["t02", "landed"], ["t02", "open"], ["t03", "landed"]]
    assert all(words in out["one"] for words in ("Q2, open", "Paint it?", "Q1, answered: b · No, no room", "Buy the pump?", "Landed", "Bought a spade"))
    assert "Dug the well" in out["two"] and "Laid" not in out["two"] and "Q2, open: Paint it?" in out["heard"]
    assert [mark[:2] for mark in out["sent"]] == [["t01", "answered"], ["t01", "landed"], ["t02", "answered"], ["t02", "landed"], ["t03", "landed"]]
    assert len({mark[2] for mark in out["marks"] + out["sent"]}) == 3, "each kind has a shape no other has"
    assert "Q3, answered: a · Yes" in out["answered"]


@pytest.mark.starts_process
def test_what_a_handoff_found_is_marked_until_he_has_opened_it_once() -> None:
    before = Context(SECOND)
    before.turn("one", "x")
    before.render()
    found_threads.write(before.directory, [found_threads.Thread("A bell", "ring it", "", "an aside")])
    here = Context(FIRST, day=1, before=SECOND)
    here.turn("go on", "x")
    out = drive(here.render(), """
fresh = lambda: (settle(), page.locator("#threads [role=img]").is_visible())[1]
out["met"] = [fresh(), page.is_visible(".t-thread")]
page.reload(); out["again"] = fresh()
press("#threads > summary"); out["opened"] = [fresh(), page.is_visible(".t-thread")]
press("#threads > summary"); out["shut"] = fresh()
page.reload(); out["later"] = fresh()
""")
    assert out == {"met": [True, False], "again": True, "opened": [False, True], "shut": False, "later": False}


@pytest.mark.starts_process
def test_a_steps_words_are_cut_until_it_is_pressed() -> None:
    here = Context(FIRST)
    here.turn("one", "x")
    (here.directory / "plan").write_text("doing " + "Lay the pipe from the well to the house " * 6 + "\n")
    out = drive(here.render(), """
HEIGHT = "document.querySelector('.s-doing').offsetHeight"
was = page.evaluate(HEIGHT)
press(".s-doing .s-words"); whole = page.evaluate(HEIGHT)
press(".s-doing .s-words"); out["cut"] = [was < whole, page.evaluate(HEIGHT) == was]
""")
    assert out["cut"] == [True, True]
