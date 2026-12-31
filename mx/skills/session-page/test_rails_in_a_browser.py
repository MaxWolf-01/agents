"""The question rail, the right rail and the scroll bar as the user drives them. The seam is the rendered page in headless
Chromium; the oracle is the ticket the-session-page-puts-each-thing-in-its-place.
Run: pytest -m full_path test_rails_in_a_browser.py"""

import pytest

from session_checks import Context
from test_questions_in_a_browser import FIRST, drive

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
@pytest.mark.parametrize("width", [1400, 2000, 2560])
def test_neither_rail_starts_with_an_empty_band(width: int) -> None:
    here = Context(FIRST)
    here.turn("one", "x", "\n## Questions\n\n- [Q1] **Buy the pump?** it leaks", "  - (a) Yes", "  - (b) No", "\n## Links\n\n- [The plan](show/plan.html)\n")
    out = drive(here.render(), f"""
page.set_viewport_size({{"width": {width}, "height": 900}})
settle()
box = lambda selector: page.locator(selector).first.bounding_box()
out["heads"] = [[box(rail), box(rail + " > [data-keys=below]"), box(first)] for rail, first in ((".question-rail", ".question-rail .newest"), (".right-rail", ".right-rail-head h2"))]
out["below"] = [box(".t-row[data-handle=Q1]")["y"], box("#artefacts li")["y"]]
out["newest"] = page.inner_text(".question-rail .newest")
""")
    for (rail, head, first), below in zip(out["heads"], out["below"], strict=True):
        assert head["y"] == rail["y"] and first["x"] - rail["x"] < 25, "what the head holds starts at the rail's left edge"
        assert below - rail["y"] - head["height"] < 20, "what the rail holds starts right under its head"
    assert out["newest"] == "01"
