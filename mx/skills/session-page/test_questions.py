"""What the page says of the questions the user asked to understand something. The seam is the rendered page over the
files the finder keeps; the oracle is the ticket the-session-page-keeps-his-questions-and-sorts-its-artefacts. What the
list does in a browser is test_questions_in_a_browser.py's.
Run: pytest test_questions.py"""

import re

from questions import Found, questions_of, dumped, read, with_failure
from session_checks import Context, anchors, elements, text_of

FIRST, SECOND = "11111111-0000-4000-8000-000000000000", "22222222-0000-4000-8000-000000000000"


def rows(page: str) -> dict[str, str]:
    """Each question's row on the page, by its title."""
    listed = elements(page, "asks")["asks"]
    return {text_of(re.search(r'class="ask-title">(.*?)(?: <span|</span>)', row, re.S)[1]): row for row in re.findall(r"<details class=\"ask\".*?</details>", listed, re.S)}


def test_each_question_stands_with_its_words_its_answer_and_the_turns_it_leads_to() -> None:
    here = Context(FIRST)
    here.turn("a", "The bearing is worn.")
    here.turn("b", "See `x`.")
    here.found(1, ("Why is the pump loud?", ""), ("Is the lamp on?", "It is **on**."))
    here.found(2, ("Who pays?", ""), answers={f"{FIRST}/t01.1": "The bearing is worn."})
    found = rows(here.render().read_text())
    assert list(found) == ["Who pays?", "Why is the pump loud?", "Is the lamp on?"], "the newest turn first, and within one in the order asked"
    assert "so why is the pump loud?" in text_of(found["Why is the pump loud?"]) and "The bearing is worn." in text_of(found["Why is the pump loud?"])
    assert [a["href"] for a, _ in anchors(found["Why is the pump loud?"])] == ["#t01", "#t02"]
    assert [a["href"] for a, _ in anchors(found["Is the lamp on?"])] == ["#t01"] and "<strong>on</strong>" in found["Is the lamp on?"]
    assert 'data-answered="0"' in found["Who pays?"] and 'data-answered="1"' in found["Is the lamp on?"]


def test_a_question_of_the_context_before_leads_to_that_contexts_page_and_so_do_the_links_in_its_answer() -> None:
    before = Context(FIRST)
    before.turn("a", "x")
    before.found(1, ("Why is the pump loud?", ""), ("Is the lamp on?", "It is, see [turn 1](#t01) and [the figure](show/lamp.html)."))
    here = Context(SECOND, day=1, before=FIRST)
    here.turn("go on", "The bearing is worn.")
    here.found(1, ("Who pays?", ""), answers={f"{FIRST}/t01.1": "The bearing is worn."})
    page, there = here.render().read_text(), before.directory
    found = rows(page)
    assert list(found) == ["Who pays?", "Why is the pump loud?", "Is the lamp on?"]
    assert [a["href"] for a, _ in anchors(found["Why is the pump loud?"])] == [f"{(there / 'index.html').as_uri()}#t01", "#t01"]
    assert [a["href"] for a, _ in anchors(found["Is the lamp on?"])] == [
        f"{(there / 'index.html').as_uri()}#t01", (there / "show" / "lamp.html").as_uri(), f"{(there / 'index.html').as_uri()}#t01"]
    assert FIRST[:8] in re.search(r'data-words="([^"]*)"', found["Is the lamp on?"])[1], "asked again, it says whose turn it was"


def test_only_what_an_earlier_context_answered_is_one_of_the_earlier_questions() -> None:
    before = Context(FIRST)
    before.turn("a", "x")
    before.found(1, ("Why is the pump loud?", "The bearing."), ("Who pays?", ""), ("Is the lamp on?", ""))
    here = Context(SECOND, day=1, before=FIRST)
    here.turn("go on", "It is on.")
    here.found(1, ("Is it raining?", "No."), answers={f"{FIRST}/t01.3": "It is on."})
    marked = {title: re.search(r'data-earlier="(.)"', row)[1] for title, row in rows(here.render().read_text()).items()}
    assert marked == {"Is it raining?": "0", "Why is the pump loud?": "1", "Who pays?": "0", "Is the lamp on?": "0"}


def test_the_page_says_which_turn_was_not_read_and_how_many_wait() -> None:
    here = Context(FIRST)
    for _ in range(3):
        here.turn("a", "x")
    here.found(1, ("Why is the pump loud?", ""))
    said = lambda: text_of(elements(here.render().read_text(), "asks")["asks"])
    assert "2 turns" in said()
    (here.directory / "questions.json").write_text(dumped(with_failure(read(here.directory), "t02")))
    assert "turn 02" in said() and "turns" not in said(), "the newest turn is being read as the page is written"
    here.found(2)
    assert "turn 02" not in said()


def test_a_question_asked_in_a_chat_turn_leads_to_it_and_its_icon_says_what_it_is() -> None:
    here = Context(FIRST)
    chat = here.chat("why?", "The bearing is worn.")
    here.found(chat, ("Why is the pump loud?", "The bearing is worn."))
    page = here.render().read_text()
    row, ended = rows(page)["Why is the pump loud?"], re.search(r'class="ended">([^<]+)<', elements(page, chat)[chat])[1]
    assert [a["href"] for a, _ in anchors(row)] == [f"#{chat}"]
    assert re.search(r'<span class="v-num ask-turn" role="img" aria-label="the turn of ([^"]*)" data-tip="The turn of \1\n[^"]*bearing', row)[1] == ended


def test_a_context_whose_transcript_is_gone_is_named_as_one_whose_questions_may_be_missing() -> None:
    before = Context(FIRST)
    before.turn("a", "x")
    (before.directory / "questions.json").write_text(dumped(Found({}, {}, lost=True)))
    here = Context(SECOND, day=1, before=FIRST)
    here.turn("go on", "x")
    assert FIRST[:8] in text_of(elements(here.render().read_text(), "asks")["asks"])


def test_a_page_with_no_question_holds_no_list() -> None:
    here = Context(FIRST)
    here.turn("a", "x")
    assert 'id="asks"' not in here.render().read_text()
    here.found(1)
    assert 'id="asks"' not in here.render().read_text() and questions_of([here.directory]) == ()


def test_a_question_outlives_the_record_of_its_turn() -> None:
    here = Context(FIRST)
    here.turn("a", "x")
    here.turn("b", "x")
    here.found(1, ("Why is the pump loud?", "The bearing."))
    here.found(2)
    (here.directory / "turns" / "01.md").unlink()
    assert list(rows(here.render().read_text())) == ["Why is the pump loud?"]


def test_an_answer_to_a_question_of_a_context_that_is_gone_stands_nowhere() -> None:
    here = Context(SECOND, before=FIRST)
    here.turn("go on", "The bearing is worn.")
    here.found(1, ("Who pays?", ""), answers={f"{FIRST}/t01.1": "The bearing is worn."})
    assert list(rows(here.render().read_text())) == ["Who pays?"]
