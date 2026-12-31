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
