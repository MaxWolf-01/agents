# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "tyro", "hypothesis", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""The session renderer's properties. Run: uv run test_session_page.py

The seam is the page as the values `render_session` formats (`session_page.view`): a session
directory (`session.md`, `turns/NN.md`) and the session's transcript in, the turns, questions and
artefacts the page shows out. What only the HTML carries, the anchors the page's links jump to, the
attribute the hub finds an artefact by, the prose a record's markdown renders to, is read off the
page, by checks that say they pin the format. The oracle is agent/tickets/session-page.md, its
Properties and its Decisions on the turn record's shape, over two kinds of input: sessions drawn
by `sessions()`, whose open questions come from the draw rather than from any reading of the
records, and the worked example in `fixtures/`, which is the prototype's sample with a trimmed
copy of that session's transcript.

A drawn session's transcript carries one prompt per turn in the shape the real one carries a
prompt. What the checks ask of a message is that it reaches one turn and that the noise Claude Code
writes as the user reaches none, never which turn a given prompt belongs to, which
test_reading.py checks.
"""

import base64
import html
import json
import os
import re
import shutil
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

import base_harness
import found_threads
import questions
import session_page
from found_threads import Thread
from session_checks import (
    ACCOUNT_VARIABLE, DRAWN, SESSION, SPOKEN_AFTER, TURN_ANCHOR, anchors, answered_rows, appended, elements, record, rows_of, sections_of, sessions, text_of, turns_on, view_of, write_tickets,
)
from session_page import (
    AGENT_REPO, ARTEFACT, COLUMN, FORKED_FROM, LOG, PAGE, PREVIOUS, QUESTIONS, SESSIONS, Turn, View, account, account_name, block,
    chat_path, RecordError, chat_record, inline, note_account, pages_directory, read_session, render_session, said, write_page, writes,
)

NOW = datetime(2026, 9, 23, 2, 30)  # the clock the page is rendered against, so two renders compare


def waiting(page: View) -> list[str]:
    """The questions the top shows, by the handle it shows each by, once per time it shows one."""
    return [q.handle for _, q in page.waiting]


def waiting_and_cards(page: str) -> str:
    """What waits on the user, as the page draws it: the question rail and the dialog of their cards."""
    return elements(page, QUESTIONS)[QUESTIONS] + elements(page, "card-dialog")["card-dialog"]


# ---- sessions to render -----------------------------------------------------


def write_transcript(path: Path, messages: list[str]) -> Path:
    """A transcript holding the user's prompts and, half an hour after each, the Write call of the
    record that answered it. A prompt carries what the real one's prompts carry: what tells a
    prompt from the images, task notifications and other sessions' hand-backs Claude Code also
    writes as user entries."""
    lines, parent = [], None
    for number, text in enumerate(messages, start=1):
        uuid = f"{number:08d}-0000-0000-0000-000000000000"
        lines.append(json.dumps({
            "parentUuid": parent, "isSidechain": False, "promptId": f"prompt-{number}", "type": "user",
            "message": {"role": "user", "content": text}, "uuid": uuid,
            "timestamp": f"2026-09-23T0{number}:00:00.000Z", "sessionId": DRAWN,
        }))
        call = {"type": "tool_use", "name": "Write", "input": {"file_path": f"{path.parent}/{DRAWN}/turns/{number:02d}.md"}}
        lines.append(json.dumps({
            "type": "assistant", "message": {"role": "assistant", "content": [call]},
            "timestamp": f"2026-09-23T0{number}:30:00.000Z", "sessionId": DRAWN,
        }))
        parent = uuid
    path.write_text("\n".join(lines) + "\n")
    return path


@pytest.fixture(scope="session")
def scratch(tmp_path_factory: pytest.TempPathFactory) -> Callable[[], Path]:
    """A fresh directory per drawn session: one example's records must not be read as another's."""
    return lambda: tmp_path_factory.mktemp("session")


def prompts(count: int) -> list[str]:
    """What the user said, one prompt per turn of a drawn session."""
    return [f"What I asked in turn {number}." for number in range(1, count + 1)]


def write_session(directory: Path, turns: list[dict]) -> tuple[Path, Path]:
    """A drawn session on disk: its directory, and the transcript whose prompts its turns
    answered, one per turn; and where a turn puts a ticket's question to the user, the ticket, in
    the tracker of the project the directory sits in."""
    (directory / "turns").mkdir(parents=True, exist_ok=True)
    if any(turn.get("cites") for turn in turns):
        write_tickets(directory.parents[len(SESSIONS.parts)], turns)
    (directory / "session.md").write_text(
        f"---\nsession: {DRAWN}\nrepo: {directory.parent}\n---\n\n"
        "# A session with questions\n"
    )
    for number, turn in enumerate(turns, start=1):
        (directory / "turns" / f"{number:02d}.md").write_text(record(number, turn))
    transcript = write_transcript(directory.parent / "transcript.jsonl", prompts(len(turns)))
    return directory, transcript


# ---- properties -------------------------------------------------------------


def test_the_page_is_read_by_the_values_its_module_names() -> None:
    """The page's side of the contract, pinned outside the module that states it: renaming one of
    these renames what the checks below and every later reader match on."""
    assert (PAGE, QUESTIONS) == ("index.html", "open-questions")


def test_the_hub_finds_an_artefact_by_its_attribute_and_the_column_by_its_id() -> None:
    """The page's side of the hub's contract: dotfiles' `minimize-and-restore` marks a link by
    this attribute and finds the column by this id, so a rename fails here before it reaches the hub."""
    assert (ARTEFACT, COLUMN) == ("data-artefact", "artefacts")


def test_a_mark_the_hub_puts_before_a_links_artefact_stands_in_the_same_cell(worked_example: Path, transcript: Path) -> None:
    """The hub puts its mark right before an artefact's link: as a child of the row beside the icon and the turn, a mark
    would take a place of its own there and push the link."""
    page = render_session(worked_example, transcript, now=NOW)
    listed = elements(page, "artefacts")["artefacts"]
    assert len(re.findall(r'<span class="name"><a class="artefact"', listed)) == len(marked(listed)) > 0



def test_every_link_within_the_page_lands_on_one_part_of_it(worked_example: Path, transcript: Path) -> None:
    """The ids the checks find a turn and a question by are the ones the page's own links jump to,
    and each names one part: an anchor that breaks, or a part shown twice, fails here."""
    page = render_session(worked_example, transcript, now=NOW)
    markup = re.sub(r"<script>.*?</script>", "", page, flags=re.S)  # whose templates hold no link
    ids = re.findall(r'\bid="([^"]+)"', markup)
    assert [i for i in set(ids) if ids.count(i) > 1] == []
    assert sorted({target for target in re.findall(r'href="#([^"]+)"', markup)} - set(ids)) == []


@settings(deadline=None)  # an example writes a session directory and renders it twice
@given(drawn=sessions())
def test_the_top_holds_the_open_questions_each_once(
    drawn: tuple[list[dict], set[str]], scratch: Callable[[], Path]
) -> None:
    """session-page#P1, over sessions whose questions meet every fate in turn: the open ones are
    what the top holds, each once, and the page's top block holds nothing a turn settled."""
    turns, open_tags = drawn
    session = write_session(scratch() / SESSIONS / DRAWN, turns)
    top = waiting(view_of(*session))
    assert set(top) == open_tags
    assert len(top) == len(open_tags)
    block = text_of(elements(render_session(*session, now=NOW), QUESTIONS).get(QUESTIONS, ""))
    assert [n for n in range(1, len(turns) + 1) if f"What turn {n} settled." in block] == []


def test_the_top_of_the_worked_example_holds_the_one_question_still_open(
    worked_example: Path, transcript: Path
) -> None:
    """session-page#P1, on the prototype's four records: turn 3 answers Q1 to Q3, turn 4 answers
    Q4 and Q6 and replaces Q5 with the Q7 it asks."""
    assert waiting(view_of(worked_example, transcript)) == ["Q7"]


def test_a_blind_question_waits_at_the_top_with_its_test_and_no_pick_and_answered_draws_no_options(tmp_path: Path) -> None:
    """A blind question is one the user answers on its test page, which holds the options and the
    agent's pick: the top shows it with a link to that page, and no option or pick of its own. Once
    answered, its turn shows the answer under it and still no options."""
    directory = tmp_path / "agent" / "sessions" / DRAWN
    (directory / "turns").mkdir(parents=True)
    (directory / "turns" / "01.md").write_text(
        "---\ndate: 2026-10-13\n---\n\n# Round 1\n\n## Questions\n\n"
        "- [Q1] **How does a refusal read?** five refusals, written both ways\n"
        "  - Blind: agent/show/refusals/blind-q1.html\n"
    )
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text("")
    assert waiting(view_of(directory, transcript)) == ["Q1"]
    top = waiting_and_cards(render_session(directory, transcript, now=NOW))
    assert f'href="{(tmp_path / "agent/show/refusals/blind-q1.html").as_uri()}"' in top
    assert "my pick" not in text_of(top)

    (directory / "turns" / "02.md").write_text("---\ndate: 2026-10-14\nanswered:\n  Q1: the second way reads kinder\n---\n\n# Answered\n")
    answered = elements(render_session(directory, transcript, now=NOW), "q1")["q1"]
    assert "the second way reads kinder" in text_of(answered)
    assert 'class="opts"' not in answered


# A ticket as the tracker holds one, with a question open, a question ruled, a property, a worker's
# assumption and a detail entry of its closing comment: each a tag a session's page can name it by.
TICKET = """---
status: review
---

# Two main checkouts synced by git

## Brief

Both checkouts of the agent repo stay in step through git alone.

## Properties

- P1 A ticket file is written in one checkout only.

## Acceptance criteria

- [ ] It holds.

## Questions

- [D5] **Sync on every commit, or on a timer?** A timer batches; a commit hook is immediate.
- [D7] **Keep the old remote?** Nothing reads it any more.

## Comments

- [D6] **Friction** the suite took four minutes.
- A3 `mx/sync.py:12`: one remote per checkout.
"""
TWO_MAIN = "two-main-checkouts-synced-by-git"


def ticket_session(root: Path, questions: str, details: str = "The round.") -> tuple[Path, Path]:
    """A session at `root` whose one turn puts `questions` to the user, beside a tracker holding
    TICKET."""
    (root / "agent" / "tickets").mkdir(parents=True)
    (root / "agent" / "tickets" / f"{TWO_MAIN}.md").write_text(TICKET)
    directory, transcript = write_session(root / SESSIONS / DRAWN, [{"asks": [], "answered": {}, "superseded": {}}])
    (directory / "turns" / "01.md").write_text(
        f"---\ndate: 2026-10-23\n---\n\n# Round 1\n\n## Questions\n\n{questions}\n\n## Details\n\n{details}\n")
    return directory, transcript


def test_a_turn_shows_its_lines_and_keeps_its_details_and_notes_behind_one_click(tmp_path: Path) -> None:
    """a-narrator-writes-the-page-record, max: "i just dont wanna read that much most of the time". What the record leaves
    out of the notes is still on the page, and a record with no lines, as every older one, shows its Details."""
    directory, transcript = write_session(tmp_path / SESSIONS / DRAWN, [{"asks": [], "answered": {}, "superseded": {}}])
    record, notes = directory / "turns" / "01.md", directory / "notes" / "01.md"
    record.write_text("---\ndate: 2026-10-23\n---\n\n# It broke\n\n- The disk is full.\n\n## Details\n\nHow a disk fills.\n")
    notes.parent.mkdir()
    notes.write_text("---\nanswered: {}\n---\n\n- df says 100 %\n")

    def shown() -> tuple[str, str]:
        head, _, rest = sections_of(render_session(directory, transcript, now=NOW))["01"].partition('<details class="said more"')
        return text_of(head), text_of(rest)

    head, folded = shown()
    assert "The disk is full." in head and "How a disk fills." not in head
    assert "How a disk fills." in folded and "df says 100 %" in folded and "answered" not in folded
    record.write_text(record.read_text().replace("- The disk is full.\n\n", ""))
    head, folded = shown()
    assert "How a disk fills." in head and "df says 100 %" in folded
    notes.unlink()
    assert shown()[1] == ""


@pytest.mark.starts_process
def test_a_ticket_question_put_to_the_user_waits_at_the_top_until_its_ticket_records_the_ruling(tmp_path: Path) -> None:
    """ticket-questions-at-the-top-of-the-session-page, its criterion: the question waits among the
    session's own, by the handle `<ticket> D5`, a link to its ticket with the question as its hover
    preview and its words as the ticket has them; once the ticket records the ruling it leaves the
    top, and its turn shows the ruling. A ticket done with it unruled, or that no longer holds it,
    lets it go the same way."""
    directory, transcript = ticket_session(tmp_path, f"- [Q1] **One page or two?**\n  - (a) One. *my pick*\n  - (b) Two.\n- [{TWO_MAIN} D5]")
    assert waiting(view_of(directory, transcript)) == ["Q1", f"{TWO_MAIN} D5"]
    top = waiting_and_cards(render_session(directory, transcript, now=NOW))
    assert "Sync on every commit, or on a timer?" in text_of(top) and "A timer batches" in text_of(top)
    links = [attrs for attrs, text in anchors(top) if text == f"{TWO_MAIN} D5"]
    assert len(links) == 3, "the handle links from its row, from the hidden one it takes once answered and from its card"
    assert answered_rows(top) == []
    for link in links:
        assert link["href"] == (tmp_path / "agent" / "tickets" / f"{TWO_MAIN}.md").as_uri()
        assert link["title"].startswith(f"{TWO_MAIN} D5 · Sync on every commit, or on a timer?")

    ticket = tmp_path / "agent" / "tickets" / f"{TWO_MAIN}.md"
    ticket.write_text(TICKET.replace("immediate.\n", "immediate.\n  - Ruled 2026-10-24: on every commit.\n"))
    assert waiting(view_of(directory, transcript)) == ["Q1"]
    turn = text_of(sections_of(render_session(directory, transcript, now=NOW))["01"])
    assert "on every commit." in turn and "ruled 2026-10-24" in turn
    row = lambda: [text_of(r) for r in answered_rows(render_session(directory, transcript, now=NOW))]
    marks = json.loads(html.unescape(re.search(r'data-marks="([^"]*)"', render_session(directory, transcript, now=NOW))[1]))
    assert [(m["item"], m["kind"], m.get("answer")) for m in marks] == [("Q1", "open", None), (f"{TWO_MAIN} D5", "answered", "on every commit.")]
    assert row() == [f"D5 {TWO_MAIN} D5 Sync on every commit, or on a timer? on every commit."]

    ticket.write_text(TICKET.replace("status: review", "status: done"))
    assert waiting(view_of(directory, transcript)) == ["Q1"]
    assert row() == [], "it went with no answer"
    assert "unruled" in text_of(sections_of(render_session(directory, transcript, now=NOW))["01"])

    ticket.unlink()
    assert waiting(view_of(directory, transcript)) == ["Q1"]
    assert row() == []
    assert "no longer a question of its ticket" in text_of(sections_of(render_session(directory, transcript, now=NOW))["01"])


ASKED_FOR_THE_TICKET = f"""- [Q2] **Sync on every commit?** The checkouts drift in between.
  - Ticket: {TWO_MAIN} D5
  - (a) On every commit
    - Leads to: a hook in both checkouts
    - Gives: never out of step
  - (b) On a timer
    - Leads to: a unit on each host
    - Costs: an hour out of step
  - Recap: what drifted last week
    - the board
    - two tickets

    Both hosts fell a day behind.
  - [The drift, drawn](agent/show/drift.html): which files"""


def test_a_question_put_for_a_ticket_is_a_session_question_until_its_ticket_records_the_ruling(tmp_path: Path) -> None:
    """what-waits-on-you-rethought: everything put to the user is a session Qn, a ticket's question
    with its ticket handle beside it, a link with the ticket's question as its preview. The card
    carries what it leans on, the recap and the artefact, and each option what it leads to, gives
    and costs. It clears with an answer line like any Qn, or once the ticket records the ruling,
    which its turn then shows under the Qn's own tag."""
    directory, transcript = ticket_session(tmp_path, ASKED_FOR_THE_TICKET)
    assert waiting(view_of(directory, transcript)) == ["Q2"]
    card = elements(render_session(directory, transcript, now=NOW), "q2")["q2"]
    links = [attrs for attrs, text in anchors(card) if text == f"{TWO_MAIN} D5"]
    assert len(links) == 1 and links[0]["title"].startswith(f"{TWO_MAIN} D5 · Sync on every commit, or on a timer?")
    assert "<li>the board</li>" in card and "what drifted last week" in text_of(card)
    assert "<p>Both hosts fell a day behind.</p>" in card, "a recap's paragraph after a blank line is a paragraph of its own"
    assert any(text == "The drift, drawn" for _, text in anchors(card))
    rows = [[text_of(cell) for cell in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row)] for row in re.findall(r"<tr.*?</tr>", card)]
    assert rows == [["", "option", "leads to", "gives", "costs"],
                    ["a", "On every commit", "a hook in both checkouts", "never out of step", ""],
                    ["b", "On a timer", "a unit on each host", "", "an hour out of step"]]

    ticket = tmp_path / "agent" / "tickets" / f"{TWO_MAIN}.md"
    ticket.write_text(TICKET.replace("immediate.\n", "immediate.\n  - Ruled 2026-10-24: on every commit.\n"))
    assert waiting(view_of(directory, transcript)) == []
    turn = sections_of(render_session(directory, transcript, now=NOW))["01"]
    assert 'href="#q2"' in turn and "ruled 2026-10-24" in text_of(turn)

    ticket.write_text(TICKET)
    write_transcript(transcript, ["Sync the checkouts", "Q2: b"])
    assert waiting(view_of(directory, transcript)) == []


@pytest.mark.parametrize("since", ["retired", "dropped the question"])
def test_a_question_put_for_a_ticket_that_no_longer_holds_it_shows_its_handle_alone(tmp_path: Path, since: str) -> None:
    """A ticket's question is ruled, and its ticket retired, long after the record that asked it
    (`check_ticket_questions`). A Qn put for a ticket that retired it, or holds the question no
    longer, waits no more (`Question.ruled`), and the page still renders it, its handle plain text
    with no link to a question the ticket holds no longer."""
    directory, transcript = ticket_session(tmp_path, ASKED_FOR_THE_TICKET)
    ticket = tmp_path / "agent" / "tickets" / f"{TWO_MAIN}.md"
    if since == "retired":
        ticket.unlink()
    else:
        ticket.write_text(TICKET.replace("- [D5] **Sync on every commit, or on a timer?** A timer batches; a commit hook is immediate.\n", ""))
    assert waiting(view_of(directory, transcript)) == []
    card = elements(render_session(directory, transcript, now=NOW), "q2")["q2"]
    assert f"{TWO_MAIN} D5" in text_of(card)
    assert [text for _, text in anchors(card) if TWO_MAIN in text] == [], "a handle the ticket holds no longer links nowhere"


@pytest.mark.starts_process
def test_a_qualified_tag_in_a_records_prose_links_what_it_names(tmp_path: Path) -> None:
    """`fewer-workflow-concepts`' tag rule: a ticket's question, detail entry, property and
    assumption, a retro entry, and another session's question, named in prose by their qualified
    tag, the ticket's slug as code or not, each link to their home with what they name as the hover
    preview. A tag of a ticket that holds no such tag is struck through, linking nowhere
    (`tags-linked-on-board-and-review-pages`). Words that only look like one, a tag inside a link of
    its own, and a question of a session whose id prefix two sessions share, stay text. Pins the
    format: the links are in the record's prose. Another session's question is found where its page
    is, under the account while it runs (session-records-outside-the-checkout), and a prefix two
    sessions share stays text across the two places."""
    other = pages_directory(account(), "8e0f1c22-0000-0000-0000-000000000000")
    (other / "turns").mkdir(parents=True)
    (other / PAGE).write_text("")
    (other / "turns" / "01.md").write_text(record(1, {"asks": ["Q3"], "answered": {}, "superseded": {}}))
    (other / "turns" / "02.md").write_text(record(2, {"asks": [], "answered": {"Q3": "a"}, "superseded": {}}))
    for twin in (tmp_path / SESSIONS / "5a1b2c3d-0000-0000-0000-000000000000",
                 pages_directory(account(), "5a1b2c3d-1111-1111-1111-111111111111")):
        (twin / "turns").mkdir(parents=True)
        (twin / PAGE).write_text("")
        (twin / "turns" / "01.md").write_text(record(1, {"asks": ["Q1"], "answered": {}, "superseded": {}}))
    unreadable = pages_directory(account(), "7c0d0e0f-0000-0000-0000-000000000000")
    (unreadable / "turns").mkdir(parents=True)
    (unreadable / PAGE).write_text("")
    (unreadable / "turns" / "01.md").write_text("no frontmatter\n")
    directory, transcript = ticket_session(tmp_path, f"- [{TWO_MAIN} D7]", details=(
        f"{TWO_MAIN} D5 holds; `{TWO_MAIN}` D6 slowed it; it keeps {TWO_MAIN}#P1 and {TWO_MAIN} A3, as retro F2 asked; "
        f"`{TWO_MAIN} D7` waits; "
        f"8e0f1c22 Q3 asked the same, and 5a1b2c3d Q1 could be either session's. Step 2 P3, {TWO_MAIN} D9 and [{TWO_MAIN} D5](#t01) stay as they are; "
        "so do 8e0f1c22 Q9, which that session never asked, and 7c0d0e0f Q1, whose session's records do not read."))
    (tmp_path / "agent" / "retro").mkdir()
    (tmp_path / "agent" / "retro" / "report.md").write_text("# Workflow retro: agents\n\n## Findings\n\n### F2 Builds add machinery\n")
    (tmp_path / "agent" / "retro" / "report.html").write_text('<h3 id="f2">F2</h3>')
    details = sections_of(render_session(directory, transcript, now=NOW))["01"]
    linked = {text: (attrs["href"], attrs["title"]) for attrs, text in anchors(details) if attrs.get("class") == "qualified"}
    ticket = (tmp_path / "agent" / "tickets" / f"{TWO_MAIN}.md").as_uri()
    assert {text: href for text, (href, _) in linked.items()} == {
        f"{TWO_MAIN} D5": ticket, f"{TWO_MAIN} D6": ticket, f"{TWO_MAIN}#P1": ticket, f"{TWO_MAIN} A3": ticket,
        f"{TWO_MAIN} D7": ticket, "retro F2": f"{(tmp_path / 'agent' / 'retro' / 'report.html').as_uri()}#f2",
        "8e0f1c22 Q3": f"{(other / PAGE).as_uri()}#q3",
    }
    assert {text: title.split(" · ", 1)[1] for text, (_, title) in linked.items()} == {
        f"{TWO_MAIN} D5": "Sync on every commit, or on a timer? A timer batches; a commit hook is immediate.",
        f"{TWO_MAIN} D6": "Friction the suite took four minutes.",
        f"{TWO_MAIN}#P1": "A ticket file is written in one checkout only.",
        f"{TWO_MAIN} A3": "one remote per checkout.",
        f"{TWO_MAIN} D7": "Keep the old remote? Nothing reads it any more.",
        "retro F2": "Builds add machinery",
        "8e0f1c22 Q3": "What about Q3? · answered a",
    }
    assert details.count('class="qualified"') == len(linked), "a tag inside a link of its own was linked again"
    (gone,) = re.findall(rf"<s [^>]*>{TWO_MAIN} D9</s>", details)
    assert 'class="qualified gone"' in gone and f'title="{TWO_MAIN} D9 · no longer in its ticket"' in gone


def test_a_ticket_question_put_to_the_user_again_waits_under_the_turn_that_put_it_last(tmp_path: Path) -> None:
    """A close-out puts a child's call to the user that a tick already put: the question waits once,
    asked in the later turn, which the user is reading."""
    directory, transcript = ticket_session(tmp_path, f"- [{TWO_MAIN} D5]")
    (directory / "turns" / "02.md").write_text(
        f"---\ndate: 2026-10-24\n---\n\n# Close-out\n\n## Questions\n\n- [{TWO_MAIN} D5]\n\n## Details\n\nStill yours.\n")
    assert [(t.key, q.handle) for t, q in view_of(directory, transcript).waiting] == [("02", f"{TWO_MAIN} D5")]


def test_the_turns_run_newest_first_with_only_the_newest_open(worked_example: Path, transcript: Path) -> None:
    """The Decisions' layout: the turns newest first, the newest open and the older ones
    collapsed."""
    rows = view_of(worked_example, transcript).rows
    assert [row.key for row in rows] == ["04", "03", "02", "01"]
    assert [row.key for row in rows if row.open] == ["04"]


@pytest.mark.parametrize(("reply", "line"), [
    ("**First, about today, not about code:** it went well.\n\nMore.", "First, about today, not about code: it went well."),
    ("**What holds now,\nand since when:** all of it.", "What holds now,"),
    ("- `make check` is *green*\n- so are the tests", "make check is green"),
    ("2 * 3 * 4 is 24", "2 * 3 * 4 is 24"),
    ("```\n**kept** as code\n```\n\nThe rest.", "**kept** as code"),
    ("---", ""),
])
def test_a_chat_turn_is_named_on_the_scroll_bar_by_its_first_words_without_markdown(worked_example: Path, transcript: Path, reply: str, line: str) -> None:
    at = datetime(2026, 9, 23, 2, 0, tzinfo=UTC)
    chat = chat_path(worked_example / "turns", at)
    chat.write_text(chat_record(reply, at))
    assert dict(ticks_of(render_session(worked_example, transcript, now=NOW)))[chat.stem].endswith(line)


@pytest.mark.parametrize(("zone", "days"), [("America/Los_Angeles", "2026-09-22 – 2026-09-23"), ("Asia/Tokyo", "2026-09-23")])
def test_the_page_shows_each_turns_date_the_count_and_span_and_where_no_message_of_yours_is(
    worked_example: Path, transcript: Path, tmp_path: Path, clock_in: Callable[[str], None], zone: str, days: str
) -> None:
    """session-page-turns-decluttered, read off the page as text: each turn's date, the number of
    turns and the dates they span, each turn on the scroll bar, and the line that stands in for the user's messages on record 3, whose write the
    transcript lacks, and on a chat turn after the newest record with nothing said before it; on no
    other turn. The turns the transcript has ran from 21:00 to 02:00 UTC, within one day in each zone;
    record 3 is dated the 23rd."""
    clock_in(zone)
    unwritten = tmp_path / "t.jsonl"
    unwritten.write_text("".join(line for line in transcript.read_text().splitlines(keepends=True) if "/turns/03.md" not in line))
    at = datetime(2026, 9, 23, 2, 0, tzinfo=UTC)
    chat = chat_path(worked_example / "turns", at)
    chat.write_text(chat_record("Still building.", at))
    page = view_of(worked_example, unwritten)
    rendered = render_session(worked_example, unwritten, now=NOW)
    turns = turns_on(rendered)
    anchor = {row.key: f"t{row.key}" if isinstance(row.turn, Turn) else row.key for row in page.rows}
    text = {key: turns[a] for key, a in anchor.items()}
    assert {key: "no message of yours" in t for key, t in text.items()} == {
        chat.stem: True, "04": False, "03": True, "02": False, "01": False}
    shown = {key: re.search(r'class="when">([^<]+)<.*?class="ended">([^<]+)<', elements(rendered, a)[a]).groups() for key, a in anchor.items()}
    assert shown == {row.key: (row.when[11:] or "09-23", row.when) for row in page.rows}, "each turn shows its time, its date on its card"
    numbers = {key: re.findall(r'class="num v-num"[^>]*>(\d+)<', elements(rendered, a)[a]) for key, a in anchor.items()}
    assert numbers == {chat.stem: [], "04": ["04"], "03": ["03"], "02": ["02"], "01": ["01"]}
    meta = elements(rendered, "meta")["meta"]
    assert text_of(meta).startswith(f"5 {days} 02:30 "), "the first and the last day, or the only one"
    tips = re.findall(r'data-tip="([^"]+)"', meta)
    assert len(tips) == 5 and f"{NOW:%Y-%m-%d %H:%M}" in tips[2], "each value and button says what it is on hover"
    ticks = ticks_of(rendered)
    assert [turn for turn, _ in ticks] == [anchor[row.key] for row in page.rows], "a mark for each turn, a chat turn too, in their order"
    assert dict(ticks)["t01"].endswith("01 Round 1, as text: two axes, and a page per session") and dict(ticks)[chat.stem].endswith("Still building.")
    # when each turn ended, to the second, which the hub reads; none for record 3, whose write the transcript lacks
    ended = dict(re.findall(r'id="(t\d+|chat-[^"]+)"[^>]*?data-at="([^"]+)"', rendered))
    assert sorted(ended) == sorted(f"t{row.key}" if isinstance(row.turn, Turn) else row.key for row in page.rows if row.key != "03")
    assert all(datetime.fromisoformat(at) == row.turn.written for row in page.rows
               for at in [ended.get(f"t{row.key}" if isinstance(row.turn, Turn) else row.key)] if at)


@settings(deadline=None)
@given(drawn=sessions(), which=st.integers(min_value=0))
def test_a_turns_record_is_the_only_source_of_its_section(
    drawn: tuple[list[dict], set[str]], which: int, scratch: Callable[[], Path]
) -> None:
    """session-page#P2: rewriting one record's headline and details changes that turn and leaves
    every other one as it was."""
    turns, _ = drawn
    number = which % len(turns) + 1
    directory, transcript = write_session(scratch() / SESSIONS / DRAWN, turns)
    before_page = view_of(directory, transcript)
    (directory / "turns" / f"{number:02d}.md").write_text(
        record(number, turns[number - 1], headline="Rewritten", details="Rewritten too.")
    )
    after_page = view_of(directory, transcript)
    before, after = rows_of(before_page), rows_of(after_page)
    key = f"{number:02d}"
    assert after[key] != before[key]
    assert {n: s for n, s in after.items() if n != key} == {n: s for n, s in before.items() if n != key}
    assert set(waiting(after_page)) == set(waiting(before_page)), "a headline answers nothing"


def test_the_page_regenerates_from_the_records_and_the_transcript_alone(
    worked_example: Path, transcript: Path, stale_page: str, tmp_path: Path
) -> None:
    """session-page#P2: the records, the agent repo they name and the transcript, carried on their
    own to a directory of the same name anywhere else, give back the page the session's own
    directory did, whatever else was lying beside them there: a record's paths are read from the
    agent repo the directory names, not from where it sits."""
    (worked_example / PAGE).write_text(stale_page)
    (worked_example / "turns" / "notes.txt").write_text("a scratch file, which is not a record")
    page = render_session(worked_example, transcript, now=NOW)

    elsewhere = tmp_path / "elsewhere" / "deeper" / worked_example.name
    (elsewhere / "turns").mkdir(parents=True)
    for name in ("session.md", "plan", AGENT_REPO):
        shutil.copy(worked_example / name, elsewhere)
    for source in sorted((worked_example / "turns").glob("[0-9][0-9].md")):
        shutil.copy(source, elsewhere / "turns")
    again = render_session(elsewhere, Path(shutil.copy(transcript, tmp_path)), now=NOW)
    assert again == page


FORKED = "7c1d4f0e-2b6a-4e19-9a53-0d8e6f2c4b71"  # the session the worked example forks, which ran on another host
FORK_RECORD = {"host": "pc", "session": FORKED, "point": "t03", "pulled": "2026-10-23T09:12:00Z",
               "at": "2026-10-23T09:14:00Z", "on": "xmg19"}  # forked-from.json as the hub writes it, less `page`
BEFORE = "46944b2a-c996-4889-b308-48c1d884a675"  # the session the worked example continues
AFTER = "b3e0a9d2-5f17-4c8e-9e21-6a4d0c7f8e13"  # a session that continues the worked example


def test_the_lines_under_the_title_link_the_sessions_after_and_forked_and_the_turns_end_on_the_one_before(
    worked_example: Path, transcript: Path, tmp_path: Path, clock_in: Callable[[str], None],
) -> None:
    """pages-link-across-handoffs and session-page-shows-its-fork: under its title, the page names
    each session that continues it, and the session it forks with that session's
    host, each by its title where it has one, linked to that session's page; the forked one's is
    the copy the forking host keeps, so the page opened from disk carries it. The context before is no page of its own to
    go to: its turns follow this one's."""
    before, after = worked_example.parent / BEFORE, worked_example.parent / AFTER
    before.mkdir()
    (before / "session.md").write_text("# Plan the ledger import\n")
    (before / PAGE).write_text("<html></html>")
    after.mkdir()
    (after / "previous").write_text(worked_example.name + "\n")
    (worked_example / "previous").write_text(BEFORE + "\n")
    copy = tmp_path / "copies" / "pc" / FORKED
    copy.mkdir(parents=True)
    (copy / "session.md").write_text("# Grill the saved views\n")
    (copy / PAGE).write_text("<html></html>")
    (worked_example / FORKED_FROM).write_text(json.dumps(FORK_RECORD | {"page": str(copy)}))
    clock_in("Europe/Berlin")  # two hours ahead of the record's UTC in October
    (before / "turns").mkdir()
    for day, name in (("2026-09-20", "01"), ("2026-09-21", "02")):
        (before / "turns" / f"{name}.md").write_text(f"---\ndate: {day}\n---\n\n# Turn {name}\n")
    (worked_example / "handoff.md").write_text("# Go on\n")
    page = render_session(worked_example, transcript, now=NOW)
    [end] = re.findall(r'<div class="context-end".*?</div>', page)
    assert text_of(end) == "fresh context handoff before it: Plan the ledger import 2 earlier turns 2026-09-20 – 2026-09-21"
    assert re.findall(r'href="([^"]+)"', end) == [(worked_example / "handoff.md").as_uri(), (before / PAGE).as_uri()]
    line = elements(page, "handoffs")["handoffs"]
    assert text_of(line) == "b3e0a9d2 Grill the saved views"
    assert re.findall(r'href="([^"]+)"', line) == [(after / PAGE).as_uri(), (copy / PAGE).as_uri()]
    assert [html.unescape(t).split("\n") for t in re.findall(r'data-tip="([^"]+)"', line)] == [
        ["A session that continues this one", "It picked up a handoff this one wrote.", AFTER],
        ["Forks a session of pc", "This one started from its transcript as pulled 2026-10-23 11:12.", FORKED],
    ], "what a word said beside each link is its icon's tooltip, with the session's id"


def test_a_fork_whose_copy_is_not_on_this_host_links_where_the_forking_host_keeps_it(
    worked_example: Path, transcript: Path, tmp_path: Path,
) -> None:
    """session-page-shows-its-fork: the record travels with the fork's directory, so a host without
    the copy still renders the line, by the forked session's id, linked to its page in the copy."""
    copy = tmp_path / "elsewhere" / FORKED
    record = {key: value for key, value in FORK_RECORD.items() if key != "pulled"}
    (worked_example / FORKED_FROM).write_text(json.dumps(record | {"page": str(copy)}))
    line = elements(render_session(worked_example, transcript, now=NOW), "handoffs")["handoffs"]
    assert text_of(line) == "session 7c1d4f0e"
    assert html.unescape(re.search(r'data-tip="([^"]+)"', line).group(1)).split("\n")[1] == "This one started from its transcript.", \
        "a record that does not say when it was pulled still renders"
    assert re.findall(r'href="([^"]+)"', line) == [(copy / PAGE).as_uri()]


BAD_FORK_RECORDS = {
    "not JSON": "{",
    "no page": json.dumps(FORK_RECORD),
    "a relative page": json.dumps(FORK_RECORD | {"page": f"copies/pc/{FORKED}"}),
}


@pytest.mark.parametrize("record", BAD_FORK_RECORDS.values(), ids=BAD_FORK_RECORDS)
def test_a_fork_record_the_page_cannot_read_leaves_the_page_without_its_line(
    worked_example: Path, transcript: Path, record: str,
) -> None:
    """`forked-from.json` is another program's file: one the page cannot link from renders the page
    all the same, without the line."""
    (worked_example / FORKED_FROM).write_text(record)
    assert "handoffs" not in elements(render_session(worked_example, transcript, now=NOW), "handoffs")


@settings(deadline=None)
@given(drawn=sessions(), which=st.integers(min_value=0))
def test_a_message_reaches_one_turn_and_no_other(
    drawn: tuple[list[dict], set[str]], which: int, scratch: Callable[[], Path]
) -> None:
    """session-page#P2: the transcript is the page's other source, and one prompt belongs to one
    turn. Which turn is not this check's business."""
    turns, _ = drawn
    directory, transcript = write_session(scratch() / SESSIONS / DRAWN, turns)
    before = rows_of(view_of(directory, transcript))
    said = prompts(len(turns))
    said[which % len(said)] = "What I asked instead."
    write_transcript(transcript, said)
    after = rows_of(view_of(directory, transcript))
    moved = [number for number in before if after[number] != before[number]]
    assert moved != [], "the transcript went unread"
    assert len(moved) == 1


def test_a_code_span_naming_a_file_on_this_machine_opens_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A path a record writes as code is a link the user clicks rather than text they copy: from
    the repo root, absolute or under `~`, with a `:line` dropped. A path that is not there, a
    `~name` that names no user, a bare word, a command, a name too long for the filesystem, and code
    already inside a link stay code.
    Pins the format: the links are in the record's prose, which reaches the page as markup."""
    root, home = tmp_path / "repo", tmp_path / "home"
    (root / "mx").mkdir(parents=True)
    (root / "mx" / "tool.py").write_text("")
    home.mkdir()
    (home / "notes.md").write_text("")
    elsewhere = tmp_path / "review.html"
    elsewhere.write_text("")
    monkeypatch.setenv("HOME", str(home))
    directory, transcript = write_session(root / "agent" / "sessions" / DRAWN, [{"asks": [], "answered": {}, "superseded": {}}])
    (directory / "turns" / "01.md").write_text(
        "---\ndate: 2026-09-21\n---\n\n# Paths\n\n## Links\n\n- [The `mx/tool.py` listing](mx/tool.py): the code\n\n"
        f"## Details\n\nSee `mx/tool.py:12`, `{elsewhere}`, `~/notes.md`, `mx`, `mx/gone.py`, `~ubuntu.26.04~resolute`, `claude -p mx/tool.py`, "
        f"`mx/{'x' * 300}.py` "
        "and [`mx/tool.py`](mx/tool.py).\n"
    )
    section = sections_of(render_session(directory, transcript, now=NOW))["01"]
    linked = re.findall(r'<a class="path" href="([^"]+)"[^>]*><code>([^<]*)</code></a>', section)
    assert linked == [
        ((root / "mx" / "tool.py").as_uri(), "mx/tool.py:12"),
        (elsewhere.as_uri(), str(elsewhere)),
        ((home / "notes.md").as_uri(), "~/notes.md"),
    ]
    assert section.count('class="path"') == 3, "a code span inside a link of its own was linked again"


def test_a_bare_url_and_a_file_url_are_links() -> None:
    """A URL a reply writes bare is a link, and so is a markdown link to a `file:` URL, such as a
    chat reply's PDF in `~/Downloads`. A file name that only looks like a domain stays text, a
    `javascript:` link stays text, and text shown inside a link of its own gets no link."""
    rendered = block("See https://example.com/a, [the PDF](file:///tmp/x.pdf), page.py and [no](javascript:alert(1)).")
    assert re.findall(r'<a href="([^"]+)"', rendered) == ["https://example.com/a", "file:///tmp/x.pdf"]
    assert "<a" not in inline("Stage at https://example.com/a", paths=False)


def test_text_between_double_tildes_renders_struck_through() -> None:
    """A grilling round shows the sentences its answers dropped from a ticket's brief struck through,
    beside the ones that replaced them; a lone tilde stays a tilde."""
    rendered = block("The goal is ~~one note per repo~~ one note per feature, ~5 lines long.")
    assert re.findall(r"<s>(.*?)</s>", rendered) == ["one note per repo"]
    assert "~5 lines" in rendered


def test_a_session_record_that_still_has_a_brief_renders_without_it(tmp_path: Path) -> None:
    """A session.md written while the page still carried a brief renders as it is, its title on the page and its
    brief nowhere the reader sees, so committed sessions need no rewrite."""
    directory, transcript = write_session(tmp_path / DRAWN, [{"asks": [], "answered": {}, "superseded": {}}])
    described = directory / "session.md"
    described.write_text(described.read_text() + "\n## Brief\n\nWhat the session was about, in a few sentences.\n")
    page = text_of(re.sub(r"<script\b.*?</script>", "", render_session(directory, transcript, now=NOW), flags=re.S))
    assert "A session with questions" in page
    assert "What the session was about" not in page


def test_a_code_block_sits_in_a_box_with_its_copy_button() -> None:
    """A fenced and an indented code block each render in a box holding the block and the button
    page.js copies it with, the code as it was; a code span gets no button. Pins the format: the
    box and the button are what page.js and page.css find the code by."""
    rendered = block("Run `ls` or:\n\n```sh\nmake test\n```\n\n    uv run x.py\n")
    boxes = re.findall(r'<div class="code">(<pre>.*?</pre>)\s*<button class="copy-code"', rendered, re.S)
    assert boxes == ['<pre><code class="language-sh">make test\n</code></pre>', "<pre><code>uv run x.py\n</code></pre>"]
    assert rendered.count('class="copy-code"') == 2


def test_each_turn_copies_as_its_record_and_the_session_as_one_conversation(worked_example: Path, transcript: Path) -> None:
    """Each turn's block, a chat turn's too, holds the button that copies it, and the page carries what it copies:
    every record as written, under the block's id, and the whole session as one conversation, oldest turn first, each
    message the user said before the turn that answered it and each record's body under its agent's label. Without
    metadata it carries no time, token count or frontmatter; with it, the session's id, each turn's time and tokens,
    and the frontmatter a record holds besides its date. A record quoting `</script>`, or a comment's opening before a
    `<script>`, stays inside the data. Pins the format: page.js reads the data by its script's id and a turn's text by
    its block's."""
    at = datetime.now(UTC)
    chat = chat_path(worked_example / "turns", at)
    reply = "A reply quoting `<!--<script>` and `</script>`, which must not end the page's data."
    chat.write_text(chat_record(reply, at))
    page = render_session(worked_example, transcript, now=NOW)
    data = json.loads(re.search(r'<script type="application/json" id="sources">(.*?)</script>', page, re.S)[1])
    records = sorted((worked_example / "turns").glob("[0-9][0-9].md"))
    turns = {**{f"t{p.stem}": p.read_text() for p in records}, chat.stem: chat.read_text()}
    assert {k: v for k, v in data.items() if not k.startswith("session")} == turns
    blocks = elements(page, TURN_ANCHOR)
    assert set(blocks) == set(turns) and all('class="copy-turn"' in b for b in blocks.values())

    bodies = {f"t{p.stem}": p.read_text().split("---\n", 2)[2].strip() for p in records}
    answered_by = {m: next(k for k, b in blocks.items() if m in b) for m in SAID}  # the turn the page shows each message in
    for whole in data["session"], data["session-meta"]:
        assert whole.startswith("# ") and whole.endswith(reply + "\n")
        agent = {k: whole.index(b) for k, b in bodies.items()}
        assert list(agent.values()) == sorted(agent.values())
        for m, turn in answered_by.items():
            before = [a for k, a in agent.items() if k < turn]
            assert max(before, default=-1) < whole.index(m) < agent[turn], f"{m[:30]!r} is not between turn {turn}'s body and the one before"
        assert whole.count("**Agent** · turn") == len(records)
    plain, meta = data["session"], data["session-meta"]
    assert re.search(r"^\*\*Agent\*\*$", plain, re.M) and re.search(r"^\*\*Agent\*\* · \d{4}-", meta, re.M), "a chat turn has no number and no other name"
    assert not re.search(r"\d\d:\d\d|tokens:|```yaml|session [0-9a-f-]{36}", plain)
    first = meta.index("**User**")
    assert SESSION in meta and "tokens:" in meta and re.match(r" · \d{4}-\d{2}-\d{2} \d{2}:\d{2}", meta[first + len("**User**"):])
    fronts = [p.read_text().split("---\n", 2)[1] for p in records]
    assert meta.count("```yaml") == sum(any(not line.startswith("date:") for line in f.splitlines()) for f in fronts)


# What the user said in each of the worked example's four turns, the last of them queued mid-turn,
# and what Claude Code wrote as the user around them: images, task notifications and another
# session's hand-back, which are nobody's message.
SAID = (
    "which is i guess the same job the term leading word is doing right now",
    "this is slightly meta now but can you create an artifact",
    "okay so i like the grid you showed",
    "but yeah no html being written by the main session at any step makes sense",
    "okay okay i like it. so i definitely like the y for copy the resume command",
)
NOT_SAID = ("[Image: original 1400x3400", "Another Claude session sent a message", "task-notification")


def test_the_page_carries_what_the_user_said_and_none_of_what_claude_code_said_for_them(
    worked_example: Path, transcript: Path
) -> None:
    """session-page#P2, on the session's own transcript: the user's messages are read from it
    whole, the ones queued mid-turn included, and the entries Claude Code writes as user turns are
    not the user's."""
    page = render_session(worked_example, transcript, now=NOW)
    assert [said for said in SAID if said not in page] == []
    assert [noise for noise in NOT_SAID if noise in page] == []


# ---- the right rail's links --------------------------------------------------


def to_look_at(page: str) -> dict[str, list[tuple[str, str]]]:
    """What the right rail lists, each link's turn and text in their order: what shows at once under "", what a fold holds under its head's words."""
    column = elements(page, COLUMN)[COLUMN]
    rows = lambda part: re.findall(r'<li\b.*?class="artefact"[^>]*>(.*?)</a>.*?class="v-num turn-ref" href="#t(\d+)"', part, re.S)
    parts = {text_of(head): inside for head, inside in re.findall(r"<summary.*?>(.*?)</summary>(.*?)</details>", column, re.S)}
    listed = {"": re.sub(r"<details.*?</details>", "", column, flags=re.S), **parts}
    return {name: [(turn, text_of(text)) for text, turn in rows(part)] for name, part in listed.items()}


def ticks_of(page: str) -> list[tuple[str, str]]:
    """The scroll bar's marks: the turn each stands for and its words."""
    return [(turn, text_of(words)) for turn, words in re.findall(r'<a class="tick" href="#([^"]+)"[^>]*>(.*?)</a>', page, re.S)]


def marked(page: str) -> set[str]:
    """The paths the page's links carry for the hub, which finds an artefact by that attribute."""
    return {html.unescape(target) for target in re.findall(rf'\b{ARTEFACT}="([^"]*)"', page)}


def chips_of(page: str) -> dict[str, list[str]]:
    """Pins the format: the paths each turn's summary line carries for the hub, by the two digits
    of its record. The summary line is what shows of a collapsed turn."""
    return {key: [html.unescape(target) for target in re.findall(
                rf'\b{ARTEFACT}="([^"]*)"', re.search(r"<summary.*?</summary>", section, re.S).group())]
            for key, section in sections_of(page).items()}


def with_links(record_text: str, items: list[str]) -> str:
    """A record with `items` added under its `## Links`, the section opened where it has none."""
    added = "".join(f"{item}\n" for item in items)
    if "\n## Links\n" in record_text:
        return record_text.replace("\n## Links\n\n", f"\n## Links\n\n{added}", 1)
    return record_text.replace("\n## Details\n", f"\n## Links\n\n{added}\n## Details\n", 1)


# The worked example's turns, newest first, with the text and path its records give each artefact.
LISTED = [
    ("04", [("How the pages fit together", "agent/show/session-page/round-3/pages.html"),
            ("The spec page", "agent/show/session-page/round-3/spec.html")]),
    ("03", [("Round 2 as a hand-built session page", "agent/show/session-page/round-2/index.html")]),
    ("02", [("The grid, the session page sketch and Q1 to Q3", "agent/show/session-page/round-1/index.html")]),
    ("01", []),
]
# Links a turn record may carry to ticket files, here and in another repo, which are no artefact.
TICKET_LINKS = [
    "- [The ticket this round grills](agent/tickets/session-page.md): its Decisions",
    "- [The hub's ticket](/home/max/.dotfiles/agent/tickets/one-hub-tab.md#decisions): what it decided",
]


def test_the_column_lists_what_a_real_sessions_turns_link_the_newest_first_and_a_ticket_apart(
    worked_example: Path, transcript: Path, tmp_path: Path
) -> None:
    """session-pages-feed-the-hub#P2, on a real session's records: every artefact, each carrying the path it resolves to on
    this machine; a ticket file the newest turn links is listed apart, carries no attribute the hub marks by, and takes no key."""
    root = tmp_path  # the worked example's project, which its `agent-repo` names
    listed = [(key, [(text, str(root / path)) for text, path in items]) for key, items in LISTED]
    pages = [(key, text) for key, items in listed for text, path in items]
    assert to_look_at(render_session(worked_example, transcript, now=NOW)) == {"": pages}
    newest = worked_example / "turns" / "04.md"
    newest.write_text(with_links(newest.read_text(), TICKET_LINKS))
    assert [link.key for link in rows_of(view_of(worked_example, transcript))["04"].links] == [None, None, 1, 2]
    rendered = render_session(worked_example, transcript, now=NOW)
    assert to_look_at(rendered) == {"": pages, "2 tickets The ticket this round grills, The hub's ticket": [("04", "The ticket this round grills"), ("04", "The hub's ticket")]}
    assert marked(rendered) == {target for _, items in listed for _, target in items}
    assert chips_of(rendered) == {key: [target for _, target in items] for key, items in listed}, "a collapsed turn's summary line"


def test_pages_pictures_and_outside_pages_show_and_files_and_tickets_are_folded_under_their_names(worked_example: Path, transcript: Path) -> None:
    """A page two turns link is listed once, as the newer one names it. Each row's icon says what it is, on hover and to a
    screen reader; an outside page names its host."""
    record = lambda n: worked_example / "turns" / f"{n:02d}.md"
    record(1).write_text(with_links(record(1).read_text(), ["- [The plan, first](show/plan.html)", "- [Notes](agent/research/flow.md)"]))
    record(4).write_text(with_links(record(4).read_text(), [*TICKET_LINKS, "- [The plan](show/plan.html#two)", "- [The sheet](https://www.example.org/a/review.html)", "- [A photo](show/a.png)"]))
    page = render_session(worked_example, transcript, now=NOW)
    listed = to_look_at(page)
    assert listed[""][:3] == [("04", "The plan"), ("04", "The sheet"), ("04", "A photo")] and "The plan, first" not in str(listed)
    assert list(listed)[1:] == ["1 file Notes", "2 tickets The ticket this round grills, The hub's ticket"]
    column = elements(page, COLUMN)[COLUMN]
    kinds = {text_of(text): {kind, says} for kind, says, text in
             re.findall(r'<li[^>]*><span class="t-type" role="img" aria-label="([^"]+)" data-tip="([^"]+)">.*?class="artefact"[^>]*>(.*?)</a>', column, re.S)}
    assert {name: kinds[name] for name in ("The plan", "A photo", "The sheet", "Notes", "The hub's ticket")} == {
        "The plan": {"Page"}, "A photo": {"Image"}, "The sheet": {"Outside page"}, "Notes": {"Markdown"}, "The hub's ticket": {"Ticket"}}
    assert "example.org" in text_of(column)


@pytest.mark.parametrize("links, shown, rest", [
    ([20], 20, None), ([3, 3, 3], 6, "3 more turn 01"), ([3, 5, 1], 8, "1 more turn 01"), ([1, 2, 9, 1], 3, "10 more turns 01 to 02"), ([5, 4, 1], 5, "5 more turns 01 to 02")],
    ids=["one turn is shown whole", "six come closer to seven than nine", "eight than three", "three than twelve", "five as close as nine"])
def test_the_newest_turns_show_whole_up_to_about_seven_artefacts_and_none_is_lost(links: list[int], shown: int, rest: str | None, scratch: Callable[[], Path]) -> None:
    """`links`: how many artefacts each turn links, the newest turn first."""
    directory, transcript = write_session(scratch(), [{"asks": [], "answered": {}, "superseded": {}} for _ in links])
    every = []
    for n, count in zip(range(len(links), 0, -1), links, strict=True):
        record = directory / "turns" / f"{n:02d}.md"
        record.write_text(with_links(record.read_text(), [f"- [Page {n}.{i}](show/{n}-{i}.html)" for i in range(count)]))
        every += [(f"{n:02d}", f"Page {n}.{i}") for i in range(count)]
    assert to_look_at(render_session(directory, transcript, now=NOW)) == {"": every[:shown]} | ({rest: every[shown:]} if rest else {})


# What a drawn turn links, and the path the hub finds each by from the repo root `root` and the
# home `home`; None for a ticket file, which the hub marks nowhere. Near misses of a ticket file
# sit beside them.
POOL: dict[str, Callable[[Path, Path], str | None]] = {
    "agent/show/csv-import/figure.html": lambda root, home: f"{root}/agent/show/csv-import/figure.html",
    "agent/show/csv-import/figure.html#step-2": lambda root, home: f"{root}/agent/show/csv-import/figure.html",
    "agent/tickets/csv-import.html": lambda root, home: f"{root}/agent/tickets/csv-import.html",
    "agent/show/csv-import/ticket.md": lambda root, home: f"{root}/agent/show/csv-import/ticket.md",
    "agent/research/tickets.md": lambda root, home: f"{root}/agent/research/tickets.md",
    "agent/tickets/csv-import/notes.html": lambda root, home: f"{root}/agent/tickets/csv-import/notes.html",
    "~/Downloads/show/ledger/page.html": lambda root, home: f"{home}/Downloads/show/ledger/page.html",
    "/srv/other/agent/show/hub/page.html": lambda root, home: "/srv/other/agent/show/hub/page.html",
    "https://example.com/rfc.html": lambda root, home: "https://example.com/rfc.html",
    "agent/tickets/csv-import.md": lambda root, home: None,
    "agent/tickets/csv-import.md#d4": lambda root, home: None,
    "/srv/other/agent/tickets/one-hub-tab.md": lambda root, home: None,
    "~/.dotfiles/agent/tickets/one-hub-tab.md": lambda root, home: None,
}


def register(registry: Path, pid: int, session: str, name: str, updated: int) -> None:
    """An entry in Claude Code's session registry, in the shape a running process writes it, `pid` one that runs."""
    (registry / f"{pid}.json").write_text(json.dumps(
        {"pid": pid, "sessionId": session, "name": name, "nameSource": "derived", "updatedAt": updated}))


def test_the_session_id_copies_whole_from_the_meta_line(worked_example: Path, transcript: Path) -> None:
    """session-page-copies-the-session-id: the meta line shows the id's first eight characters on
    a button that copies the full id."""
    button = elements(render_session(worked_example, transcript, now=NOW), "session-id")["session-id"]
    assert f'data-copy="{SESSION}"' in button and button.endswith(f">{SESSION[:8]}</button>")


SPAWNER = "b52e7d10-9a3c-4f68-8e17-3c9b2a5d4e81"


@pytest.mark.parametrize("origin, named", [("", SESSION), (f'{{"base": "claude", "pid": 7, "session": "{SPAWNER}"}}', SPAWNER), (SPAWNER, SPAWNER),
                                           ('{"base": "pi", "pid": 7, "session": ""}', SESSION)],
                         ids=["in a session", "in a subagent", "in a subagent an older mx started", "in a subagent of a session with no id"])
def test_a_page_made_here_names_the_session_its_reader_resumes_and_the_command_that_does(
    origin: str, named: str, registry: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)
    monkeypatch.setenv("MX_ORIGIN_SESSION", origin)
    monkeypatch.setattr(sys, "argv", ["session-page", "--resume"])
    session_page.main()
    assert capsys.readouterr().out == f"{named}\nclaude --resume {named}\n"


# Each is a session directory, the account whatever started the session exported ($CLAUDE_ACCOUNT),
# and the account the bar names for it.
ACCOUNTS = {
    "the personal account": ("home/u/.claude/session-pages/s", "", "personal"),
    "another account": ("home/u/.claude-helferline/session-pages/s", "", "helferline"),
    "an agent repo's sessions": ("srv/project/agent/sessions/s", "", ""),
    "a directory named like the pages under no account": ("srv/copies/session-pages/s", "", ""),
    "the personal profile switched to another account": ("home/u/.claude/session-pages/s", "helferline", "helferline"),
    "another profile on the personal account's token": ("home/u/.claude-helferline/session-pages/s", "personal", "personal"),
}


@pytest.mark.parametrize("directory, exported, named", ACCOUNTS.values(), ids=ACCOUNTS)
def test_the_bar_names_the_account_a_session_runs_on(
    directory: str, exported: str, named: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The account whatever started the session exported where it did, since a profile can run on
    another account's token, else the one the session's directory sits under."""
    (held := tmp_path / directory).mkdir(parents=True)
    if exported:
        monkeypatch.setenv(ACCOUNT_VARIABLE, exported)
    note_account(held)
    assert account_name(held) == named


def test_a_session_resumed_on_its_own_login_names_its_profiles_account_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = pages_directory(tmp_path / ".claude", SESSION)
    held.mkdir(parents=True)
    monkeypatch.setenv(ACCOUNT_VARIABLE, "helferline")
    note_account(held)
    monkeypatch.delenv(ACCOUNT_VARIABLE)
    note_account(held)
    assert account_name(held) == "personal"


def test_the_bar_names_the_account(
    worked_example: Path, transcript: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bar names the account the session runs on, so a glance says which one it is; a
    directory under no account shows none. Rendered from another session, as a handoff's pickup
    renders the session it picked up, it names the account the session ran on, not that one's."""
    assert "session-account" not in elements(render_session(worked_example, transcript, now=NOW), "session-account")
    moved = pages_directory(tmp_path / ".claude", SESSION)
    shutil.copytree(worked_example, moved)
    monkeypatch.setenv(ACCOUNT_VARIABLE, "helferline")
    note_account(moved)
    monkeypatch.setenv(ACCOUNT_VARIABLE, "personal")
    shown = elements(render_session(moved, transcript, now=NOW), "session-account")["session-account"]
    assert text_of(shown) == "helferline"


def test_the_short_name_shows_in_the_bar_where_the_registry_has_the_session(
    worked_example: Path, transcript: Path, registry: Path
) -> None:
    """session-page-copies-the-session-id: no entry for the session, no name; an entry for another
    session, or one half written, names nothing; of two entries for this session, the one updated
    last names it, in the bar."""
    name = lambda: view_of(worked_example, transcript).session.name
    assert name() == ""
    register(registry, 1, "11111111-2222-3333-4444-555555555555", "agents-12", updated=3)
    (registry / "102.json").write_text('{"sessionId": ')
    assert name() == ""
    register(registry, os.getppid(), SESSION, "agents-9", updated=1)
    register(registry, os.getpid(), SESSION, "agents-10", updated=2)
    assert name() == "agents-10"
    shown = elements(render_session(worked_example, transcript, now=NOW), "session-name")
    assert text_of(shown["session-name"]) == "agents-10", "the page shows the name the view holds"


def test_the_bar_shows_what_mx_calls_the_session_and_its_contexts_id_until_it_has_a_record(
    worked_example: Path, transcript: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "own-state"))
    shown = lambda: text_of(elements(render_session(worked_example, transcript, now=NOW), "session-id")["session-id"])
    assert shown() == SESSION[:8]
    base_harness.save(base_harness.DEFAULTS | {"id": "k7m4xffffffffff2", "code": "k7m4", "contexts": [{"id": SESSION, "harness": "claude", "since": 0, "why": "new"}]})
    assert shown() == "k7m4"



@settings(deadline=None)
@given(linked=st.lists(st.lists(st.sampled_from(sorted(POOL)), max_size=4, unique=True), min_size=1, max_size=5))
def test_the_column_lists_each_artefact_once_and_marks_no_ticket_file_for_the_hub(
    linked: list[list[str]], scratch: Callable[[], Path], tmp_path_factory: pytest.TempPathFactory
) -> None:
    """session-pages-feed-the-hub#P2, over sessions whose turns link artefacts, ticket files and
    paths that only look like one: each artefact is listed once, the newest turn's first, and a ticket file among the tickets."""
    home = tmp_path_factory.mktemp("home")
    turns = [{"asks": [], "answered": {}, "superseded": {}} for _ in linked]
    root = scratch()  # the project, whose agent repo the session's directory under its account names
    directory, transcript = write_session(root / "claude-config" / "session-pages" / DRAWN, turns)
    (directory / AGENT_REPO).write_text(f"{root / 'agent'}\n")
    for number, paths in enumerate(linked, start=1):
        record_path = directory / "turns" / f"{number:02d}.md"
        record_path.write_text(with_links(record_path.read_text(), [f"- [Link {i}]({p}): why" for i, p in enumerate(paths)]))
    newest_first = [p for paths in reversed(linked) for p in paths]
    targets = list(dict.fromkeys(target for p in newest_first if (target := POOL[p](root, home)) is not None))
    tickets = {p.partition("#")[0] for p in newest_first if POOL[p](root, home) is None}
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("HOME", str(home))
        page, rendered = view_of(directory, transcript), render_session(directory, transcript, now=NOW)
    assert [l.shown.artefact for l in page.links if l.group != "tickets"] == targets
    assert len([l for l in page.links if l.group == "tickets"]) == len(tickets)
    assert marked(rendered) == set(targets), "a ticket file carries the attribute the hub marks by"


def test_the_page_carries_no_tool_call_and_its_log_beside_it_carries_each(worked_example: Path, transcript: Path, tmp_path: Path) -> None:
    """show-a-turns-tool-calls-on-demand: the page's size does not grow with its tool calls. Its
    one control for them names the log file beside it, which holds each call's request and its
    result whole, under the id of the turn's block on the page."""
    output = "the whole of a large read " * 2000
    call = {"type": "tool_use", "id": "b1", "name": "Bash", "input": {"command": "cat docs/very-distinct-name.md", "description": "Read the distinct doc"}}
    result = {"type": "tool_result", "tool_use_id": "b1", "content": output}
    worked = tmp_path / "t.jsonl"
    worked.write_text(transcript.read_text()
                      + json.dumps({"type": "assistant", "timestamp": "2026-09-23T01:25:00Z", "message": {"content": [call]}}) + "\n"
                      + json.dumps({"type": "user", "timestamp": "2026-09-23T01:25:01Z", "message": {"content": [result]}}) + "\n")
    write_page(read_session(worked_example, worked), NOW)
    page = (worked_example / PAGE).read_text()
    assert "very-distinct-name" not in page and "large read" not in page
    [control] = re.findall(r'<button[^>]*id="now"[^>]*>', page)
    assert f'data-src="{LOG}?' in control
    script = (worked_example / LOG).read_text()
    assert script.startswith("window.toolCalls = ")
    log = json.loads(script.removeprefix("window.toolCalls = "))
    bash = [s for s in log["t04"] if s["tool"] == "Bash"]
    assert [(s["subject"], s["input"]["command"], s["output"]) for s in bash] == [("Read the distinct doc", "cat docs/very-distinct-name.md", output)]
    assert set(log) == {"t01", "t02", "t03", "t04"}


def test_an_image_a_call_brought_back_is_one_file_beside_the_page(worked_example: Path, transcript: Path, tmp_path: Path) -> None:
    """Neither the page nor its log grows by an image a tool result holds: the log names its file, one however often it was
    read."""
    def image(data: bytes) -> dict:
        return {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(data).decode()}}

    results = [[{"type": "text", "text": "the shot"}, image(b"a picture" * 99)], [image(b"a picture" * 99)]]
    worked = tmp_path / "t.jsonl"
    worked.write_text(transcript.read_text() + "".join(
        json.dumps({"type": "assistant", "timestamp": f"2026-09-23T01:25:0{n}Z", "message": {"content": [
            {"type": "tool_use", "id": f"r{n}", "name": "Read", "input": {"file_path": "/repo/shot.png"}}]}}) + "\n"
        + json.dumps({"type": "user", "timestamp": f"2026-09-23T01:25:0{n}Z", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"r{n}", "content": content}]}}) + "\n" for n, content in enumerate(results)))
    for _ in range(2):  # a later turn's render finds the file there
        write_page(read_session(worked_example, worked), NOW)
    script = (worked_example / LOG).read_text()
    reads = [s for s in json.loads(script.removeprefix("window.toolCalls = "))["t04"] if s["tool"] == "Read"]
    [name] = reads[0]["images"]
    assert [(s["output"], s["images"]) for s in reads] == [("the shot\n[image]", [name]), ("[image]", [name])]
    assert [path.read_bytes() for path in (worked_example / name).parent.iterdir()] == [b"a picture" * 99]
    data = results[1][0]["source"]["data"]
    assert data not in script and data not in (worked_example / PAGE).read_text()


# ---- what waits on the user beside the questions: to-dos --------------------------------------
# The oracle is agent/tickets/work-through-what-waits-one-item-at-a-time.md: its P1 (a to-do stays at
# the top until a later record clears it), its decision that to-dos live in the turn record, and the
# floor its D3 sets, among it a question's options as a table of what each gives and costs.

TODO_TURNS = (
    "---\ndate: 2026-10-29\n---\n\n# Unity's lint baseline cleared\n\n"
    "## Questions\n\n- [Q1] **Force-push devops #4 and #5 now?** nobody has reviewed them\n"
    "  - (a) Push now *my pick*\n    - Gives: #4 and #5 carry the rule today\n    - Costs: their old SHAs stop resolving\n"
    "  - (b) Wait for the first review\n    - Gives: a reviewer sees one history\n"
    "  - Why: nobody has built on the old SHAs\n\n"
    "## To do\n\n- [A1] **Review devops #3** at `4d7a3b8`\n\n- [A2] **Post the first #coding message** once\n  FeedbackFlow#62 is merged\n\n"
    "## Links\n\n- [The six PR texts](agent/show/lint/texts.html): Q1 leans on them\n",
    "---\ndate: 2026-10-29\nanswered:\n  A1: done\nsuperseded:\n  A2: A3\n---\n\n# devops #3 reviewed; the #coding message changed\n\n"
    "## To do\n\n- [A3] **Post one #coding message** for both changes\n  - Recap: what it says\n    - the rule\n"
    "    - its one exception\n\n    Both PRs linked.\n\n"
    "## Links\n\n- [devops#2](https://github.com/HELFERLINE/devops/issues/2): the collection issue\n"
    "- [The six PR texts, reworded](agent/show/lint/texts.html): linked again,\n  now for both changes\n",
)


def todo_session(root: Path, transcript_turns: bool) -> tuple[Path, Path]:
    """A session of TODO_TURNS' two records; with `transcript_turns`, a transcript with a prompt
    before each, else one where the user said nothing."""
    directory, transcript = write_session(root / SESSIONS / DRAWN, [{"asks": [], "answered": {}, "superseded": {}}] * 2)
    for n, text in enumerate(TODO_TURNS, start=1):
        (directory / "turns" / f"{n:02d}.md").write_text(text)
    if not transcript_turns:
        transcript.write_text("")
    return directory, transcript


def test_a_question_and_a_to_do_say_on_their_cards_what_an_answer_unblocks(tmp_path: Path) -> None:
    """hypervisor-ranks-what-waits-on-max: the session that asks says which work an answer sets going and how much of it."""
    directory, transcript = todo_session(tmp_path, transcript_turns=True)
    (directory / "turns" / "03.md").write_text(
        "---\ndate: 2026-10-30\n---\n\n# The notice waits\n\n"
        "## Questions\n\n- [Q2] **Tell the user on the third failure?**\n  - (a) A notice\n  - (b) The log\n"
        "  - Unblocks: the `notice` and its test,\n    about 30 minutes\n  - Recap: 4 of 210 failed\n\n"
        "## To do\n\n- [A4] **Rotate the storage key**\n  - Unblocks: the deploy, 10 minutes\n")
    page = render_session(directory, transcript, now=NOW)
    question, todo = elements(page, "q2")["q2"], elements(page, "a4")["a4"]
    assert "unblocks the notice and its test, about 30 minutes 4 of 210 failed" in text_of(question)
    assert "<code>notice</code>" in question
    assert "unblocks the deploy, 10 minutes" in text_of(todo)
    assert "unblocks" not in text_of(elements(page, "a3")["a3"]), "one that does not say has no line for it"


def test_a_write_call_that_names_no_path_writes_no_file() -> None:
    """A call the model sent without its `file_path`, which Claude Code refused, sits in the transcript beside the ones that ran."""
    calls = [{"type": "tool_use", "name": "Write", "input": {"content": "x"}},
             {"type": "tool_use", "name": "Edit", "input": {"file_path": "/s/turns/01.md"}}]
    entries = [{"type": "assistant", "timestamp": "2026-09-23T01:30:00.000Z", "message": {"content": calls}}]
    assert [str(path) for _, path in writes(entries)] == ["/s/turns/01.md"]



def test_a_prompt_with_no_time_is_none_the_page_can_place() -> None:
    entries = [{"type": "user", "message": {"role": "user", "content": "placed"}, "timestamp": "2026-09-23T01:00:00.000Z"},
               {"type": "user", "message": {"role": "user", "content": "unplaced"}}]
    assert [text for _, text in said(entries)] == ["placed"]


def test_a_to_do_waits_at_the_top_until_a_later_record_clears_it(tmp_path: Path) -> None:
    """P1: A1, answered done, and A2, superseded by A3, leave what waits; A3 waits there, with the
    question beside it, and the turn that listed the two shows how each left."""
    directory, transcript = todo_session(tmp_path, transcript_turns=True)
    v = view_of(directory, transcript)
    assert [d.handle for _, d in v.todos] == ["A3"] and waiting(v) == ["Q1"]
    page = render_session(directory, transcript, now=NOW)
    top = text_of(elements(page, QUESTIONS)[QUESTIONS].split('<details class="past-list"')[0])
    assert "Q1 Force-push devops #4 and #5 now?" in top and "A3 Post one #coding message" in top
    card = elements(page, "a3")["a3"]
    assert "<li>the rule</li>" in card and "<p>Both PRs linked.</p>" in card, "a to-do's recap is markdown, its paragraphs kept"
    assert "linked again, now for both changes" in text_of(sections_of(page)["02"]), "an indented line continues a link's note"
    assert "Review devops #3" not in top and "Post the first #coding message" not in top
    listed = text_of(sections_of(page)["01"])
    assert "Review devops #3 to do · done · cleared in turn 02" in listed and "replaced by A3 in turn 02" in listed


def test_what_was_answered_is_listed_newest_first_with_its_answer_and_its_whole_card(tmp_path: Path) -> None:
    """answered-questions-stay-browsable: each item that waits no longer has a row under what waits, folded with
    their count, the one asked last first, with its tag, its headline and its answer: an option's words and the note,
    the user's own words, or the item that replaced it, a link there. Its card is the one it was asked with, every
    option, its recap and its links, the option picked marked. One still waiting shows no row among them."""
    ask = lambda tag, more="": (f"- [{tag}] **What about {tag}?** its detail\n  - (a) One way\n    - Gives: speed\n    - Costs: care\n"
                                f"  - (b) Another way\n{more}")
    directory, transcript = write_session(tmp_path / SESSIONS / DRAWN, [{"asks": [], "answered": {}, "superseded": {}}] * 2)
    leans = "  - Recap: what it leans on\n  - [The drawing](agent/show/q1.html): both ways\n"
    (directory / "turns" / "01.md").write_text("---\ndate: 2026-10-23\n---\n\n# Asked\n\n## Questions\n\n" + ask("Q1", leans) + ask("Q2") + ask("Q3")
                                               + "\n## To do\n\n- [A1] **Send it** to them\n")
    (directory / "turns" / "02.md").write_text(
        "---\ndate: 2026-10-23\nanswered:\n  Q1: b, but later\n  A1: sent on Monday\nsuperseded:\n  Q2: Q4\n---\n\n# Again\n\n## Questions\n\n" + ask("Q4") + ask("Q5"))
    write_transcript(transcript, ["Go", "And on", "Q3: neither, wait\nQ5: a"])
    page = render_session(directory, transcript, now=NOW)
    tasks = elements(page, QUESTIONS)[QUESTIONS]
    listed = tasks[tasks.index('<details class="past-list"'):]
    assert not re.search(r"\sopen\b", listed[:listed.index(">")]) and re.findall(r"\d+", text_of(listed[:listed.index("</summary>")])) == ["4"]
    rows = answered_rows(page)
    said = [("Q5", "What about Q5?", "a"), ("Q3", "What about Q3?", "neither, wait"), ("Q1", "What about Q1?", "b", "but later"), ("A1", "Send it", "sent on Monday")]
    for row, parts in zip(rows, said, strict=True):
        assert re.search(".*".join(map(re.escape, parts)), text_of(row)), (parts, text_of(row))
    turns = [(re.search(r'href="(#t\d+)"|data-tip="(\w+)', group).group(1, 2), [text_of(row).split()[0] for row in answered_rows(group)])
             for group in listed.split('<div class="ans-turn">')[1:]]
    assert turns == [((None, "Sent"), ["Q5", "Q3"]), (("#t02", None), ["Q1", "A1"])], "no record has taken the last message yet"
    card = elements(page, "q1")["q1"]
    assert all(words in text_of(card) for words in ("One way speed care", "Another way", "what it leans on", "The drawing", "b · Another way, but later"))
    assert re.findall(r'<tr data-option="(\w)" class="chosen">', card) == ["b"]
    assert "past" not in elements(page, "q4")["q4"].split(">")[0], "a card still waiting takes an answer"


def test_a_line_of_the_users_message_in_the_pages_form_settles_its_item(tmp_path: Path) -> None:
    """An answer the user sends settles its item as it lands, whether or not a record follows: the
    record of turn 01 asks Q1 and lists A1 and A2; a message before it settles nothing, the one
    after it settles Q1 and A1 with its own words, and a line quoted or mid-sentence settles nothing.
    A later record that also answers Q1 is read, its words winning."""
    directory, transcript = todo_session(tmp_path, transcript_turns=True)
    (directory / "turns" / "02.md").unlink()
    write_transcript(transcript, ["Q1: b, before it was asked", "Q1: a, push them\nA1: done\n> A2: done\nand A2: done too"])
    v = view_of(directory, transcript)
    assert waiting(v) == [] and [d.handle for _, d in v.todos] == ["A2"]
    listed = text_of(sections_of(render_session(directory, transcript, now=NOW))["01"])
    assert "answered in your message" in listed and "push them" in listed and "done · cleared in your message" in listed

    (directory / "turns" / "02.md").write_text("---\ndate: 2026-10-29\nanswered:\n  Q1: b, on second thought\n---\n\n# Pushed\n")
    assert "on second thought" in text_of(sections_of(render_session(directory, transcript, now=NOW))["01"])


def test_a_wait_what_line_leaves_its_item_waiting(tmp_path: Path) -> None:
    """session-page-wait-what-key#P2: `wait what` on a question or a to-do, a note after it or not, and typed
    in capitals too, says the item missed the user, so it waits for the agent to say it again; the same message's other lines settle theirs."""
    directory, transcript = todo_session(tmp_path, transcript_turns=True)
    write_transcript(transcript, ["Lint the repo", "Reword the message",
                                  "Q1: wait what, the options read the same\nA3: Wait what"])
    v = view_of(directory, transcript)
    assert waiting(v) == ["Q1"] and [d.handle for _, d in v.todos] == ["A3"]


def test_a_question_leaves_the_top_once_the_plan_step_naming_it_is_done(tmp_path: Path) -> None:
    """what-waits-on-you-rethought, max's Q3: a question settled by what happened, a merge on his
    review comment, leaves once the plan step naming it goes done, with no answer line. While the
    step is open it waits, its row drawn once, with the step it holds up; the turn that asked shows
    what settled it."""
    directory, transcript = todo_session(tmp_path, transcript_turns=True)
    (directory / "plan").write_text("doing Force-push devops | waits Q1\n  next Post the message | waits A3\n")
    v = view_of(directory, transcript)
    assert waiting(v) == ["Q1"] and [d.handle for _, d in v.todos] == ["A3"]
    tasks = elements(render_session(directory, transcript, now=NOW), QUESTIONS)[QUESTIONS]
    assert tasks.count('class="t-row" data-handle="Q1"') == 1 and text_of(row_of(tasks, "Q1")).endswith("Force-push devops")

    (directory / "plan").write_text("# the plan\ndone Force-pushed #4 and #5 | settles Q1\n  done Posted it | waits A3\n")
    v = view_of(directory, transcript)
    assert waiting(v) == [] and v.todos == ()
    page = render_session(directory, transcript, now=NOW)
    assert "Force-pushed #4 and #5" in text_of(sections_of(page)["01"])
    assert "Posted it" in text_of(sections_of(page)["02"])
    assert any(re.search("^Q1 .*Force-pushed #4 and #5$", text_of(r)) for r in answered_rows(page))


def test_a_bare_tag_of_the_sessions_own_links_its_item_with_a_preview(tmp_path: Path) -> None:
    """what-waits-on-you-rethought: every tag on the page is a link with a hover preview, the
    session's own Q1 and A3 too: to the item on the page, its headline and whether it waits as the
    preview. A tag the session never asked, and one inside code, stay text."""
    directory, transcript = todo_session(tmp_path, transcript_turns=True)
    (directory / "turns" / "03.md").write_text(
        "---\ndate: 2026-10-30\n---\n\n# Waiting\n\n## Details\n\nQ1 still waits, A3 too; Q9 is no tag here, nor `Q1`.\n")
    found = anchors(sections_of(render_session(directory, transcript, now=NOW))["03"])
    assert [text for _, text in found].count("Q1") == 1, "a tag in code stays text"
    links = {text: attrs for attrs, text in found}
    assert links["Q1"]["href"] == "#q1" and links["Q1"]["title"] == "Q1 · Force-push devops #4 and #5 now? · waiting"
    assert links["A3"]["href"] == "#a3" and links["A3"]["title"].startswith("A3 · Post one #coding message")
    assert "Q9" not in links


def test_every_icon_in_the_rails_says_what_it_is_in_the_styled_tooltip(tmp_path: Path) -> None:
    """what-waits-on-you-rethought: an icon in either rail carries the page's own tooltip, never
    the browser's; the icon of the artefact a plan step names says its type."""
    directory, transcript = todo_session(tmp_path, transcript_turns=True)
    (directory / "plan").write_text("doing Lint | job a subagent | see agent/show/lint/texts.html\nnext Post | waits A3\n")
    rails = elements(render_session(directory, transcript, now=NOW), f"{QUESTIONS}|right-rail")
    listed = rails[QUESTIONS] + rails["right-rail"]
    icons = re.findall(r"<(?:button|a|span)\b[^>]*>\s*(?:<span class=\"spin\">)?<svg", listed)
    assert icons and all("data-tip=" in i for i in icons), [i for i in icons if "data-tip=" not in i]
    assert "title=" not in "".join(icons)
    assert re.search(r'data-artefact="[^"]*texts.html" data-tip="Page\n', listed), "an html artefact's icon says it is a page"


def row_of(rail: str, handle: str) -> str:
    """The row of an item that waits, up to the next one's."""
    return re.search(rf'<div class="t-row" data-handle="{handle}".*?</div>', rail, re.S)[0]


def steps_of(page: str) -> dict[str, tuple[list[str], list[str]]]:
    """The right rail's groups of steps: the words of those each shows and of those behind its "more"."""
    words = lambda part: [text_of(w) for w in re.findall(r'<span class="s-words">(.*?)</span>', part, re.S)]
    groups = elements(page, "steps-(now|planned)")
    return {name.removeprefix("steps-"): tuple(words(part) for part in (group.partition("<details")[2].partition("<details")[::2])) for name, group in groups.items()}


def test_what_waits_and_what_he_asked_stand_apart_from_the_agents_steps(tmp_path: Path) -> None:
    """Top to bottom, the question rail holds what waits, an item no step names first and each other with the step it holds up,
    and last his answers; the steps are in the right rail, those under way or run by something apart from those to come. A step
    whose going done will answer an item (`settles`) is not held up by it."""
    directory, transcript = todo_session(tmp_path, transcript_turns=True)
    (directory / "plan").write_text("next Post the message\ndoing Rebase the stack | settles Q1\nwait Ask about it | waits A3\nwait Call them | waits A1\nnext Measure | job the nightly timer\ndone Gone\n")
    asked = {"at": NOW.isoformat(), "asked": [{"title": "Who pays?", "words": "so who pays?", "answer": ""}], "answered": []}
    (directory / questions.QUESTIONS_FOUND).write_text(questions.dumped(questions.with_turn(questions.read(directory), "t01", asked)))
    page = render_session(directory, transcript, now=NOW)
    rail = elements(page, QUESTIONS)[QUESTIONS]
    order = [rail.index(mark) for mark in ('class="t-row" data-handle="Q1"', 'class="t-row" data-handle="A3"', "what you asked", "your answers")]
    assert order == sorted(order), order
    assert text_of(row_of(rail, "A3")).endswith("Ask about it") and "Rebase the stack" not in rail and "Post the message" not in rail
    assert steps_of(page) == {"now": (["Rebase the stack", "Measure"], []), "planned": (["Post the message", "Ask about it", "Call them"], [])}
    assert re.findall(r'data-tip="(Waits on you|To come|Under way)', elements(page, "steps-planned")["steps-planned"]) == ["To come", "Waits on you", "To come"], "A1 is answered"


def test_five_steps_of_a_group_show_in_the_plans_order_and_the_rest_one_press_away(tmp_path: Path) -> None:
    directory, transcript = todo_session(tmp_path, transcript_turns=True)
    (directory / "plan").write_text("doing Zero\n  next One\nnext Two\nnext Three\nnext Four\ndoing Half\nnext Five\nnext Six\nnext Seven\n")
    page = render_session(directory, transcript, now=NOW)
    assert steps_of(page) == {"now": (["Zero", "Half"], []), "planned": (["One", "Two", "Three", "Four", "Five"], ["Six", "Seven"])}
    assert text_of(re.search(r"<summary.*?</summary>", elements(page, "steps-planned-more")["steps-planned-more"], re.S)[0]) == "2 more"
    opened = lambda page: {name for name, group in elements(page, "steps-(now|planned)").items() if " open>" in group[:group.index(">") + 1]}
    assert opened(page) == {"steps-now"}
    (directory / "plan").write_text("next One\n")
    assert "steps-planned" in opened(render_session(directory, transcript, now=NOW)), "the only steps there are show"


def test_the_threads_found_at_a_handoff_say_how_many_became_tickets_then_which_and_why_not(tmp_path: Path) -> None:
    before, _ = write_session(tmp_path / SESSIONS / "11111111-0000-4000-8000-000000000000", [{"asks": [], "answered": {}, "superseded": {}}])
    (before / PAGE).write_text("")
    directory, transcript = write_session(tmp_path / SESSIONS / DRAWN, [{"asks": [], "answered": {}, "superseded": {}}])
    (directory / PREVIOUS).write_text(before.name)
    ticket = tmp_path / "agent" / "tickets" / "the-lamp.md"
    ticket.parent.mkdir(parents=True, exist_ok=True)
    ticket.write_text("---\nstatus: open\n---\n")
    lamp, bell = Thread("A lamp", "it needs a lamp", str(ticket), "priority 3: he said it twice"), Thread("A bell", "ring it", "", "an aside")
    shown = lambda *found: (found_threads.write(before, list(found)), elements(render_session(directory, transcript, now=NOW), "threads").get("threads", ""))[1]
    says = lambda threads: text_of(threads[:threads.index("</summary>")])
    both = shown(bell, lamp)
    assert says(both) == "2 threads found at the handoff, 1 became a ticket" and " open" not in both[:both.index(">")]
    order = [both.index(words) for words in (f'href="{ticket.as_uri()}"', "it needs a lamp", "priority 3: he said it twice", "no ticket, and why", "A bell", "ring it", "an aside")]
    assert order == sorted(order), order
    assert says(shown(bell)) == "1 thread found at the handoff, none became a ticket" and says(shown(lamp, lamp)) == "2 threads found at the handoff, 2 became tickets"
    assert shown() == ""


@pytest.mark.parametrize("plan, says", [
    ("doing Lint | job a subagent\n", "Lint"),
    ("doing Lint the `repo` | job a subagent\nnext Measure | job the nightly timer\n", "Lint the repo and 1 more"),
    ("doing Lint\ndone Old | job a subagent\n", ""),
])
def test_between_turns_the_now_line_says_what_runs_in_the_background_alone(tmp_path: Path, plan: str, says: str) -> None:
    directory, transcript = todo_session(tmp_path, transcript_turns=True)
    (directory / "plan").write_text(plan)
    page = render_session(directory, transcript, now=NOW)
    assert text_of(elements(page, "now")["now"]) == says and "now" in elements(elements(page, "steps-now")["steps-now"], "now"), "it is the first of the steps under way"


def test_what_landed_stands_in_neither_rail_and_is_marked_at_the_turn_it_landed_in(tmp_path: Path) -> None:
    """A time inside a turn is that turn's; a date alone is that day's end; one after the last turn is the newest's, which may be under way.
    A done step that landed nothing is nowhere. Turn 01 ended at 01:36Z and turn 02 ten minutes after it."""
    directory, transcript = todo_session(tmp_path, transcript_turns=True)
    first, second = (t.written.astimezone() for t in read_session(directory, transcript).turns)
    (directory / "plan").write_text(f"done Read the hook\ndone Merge the fix | landed {first - timedelta(minutes=1):%Y-%m-%d %H:%M}\n"
                                    f"doing Lint\n  done Release mx | landed {first + timedelta(minutes=1):%Y-%m-%d %H:%M}\ndone Move it | landed {second:%Y-%m-%d}\n")
    page = render_session(directory, transcript, now=NOW)
    rails = "".join(elements(page, f"{QUESTIONS}|right-rail").values())
    assert not re.search("Merge the fix|Release mx|Move it|Read the hook", rails)
    landed = {turn: [m["words"] for m in json.loads(html.unescape(marks)) if m["kind"] == "landed"] for turn, marks in re.findall(r'<a class="tick" href="#(t\d+)"[^>]*data-marks="([^"]*)"', page)}
    assert landed == {"t02": ["Release mx", "Move it"], "t01": ["Merge the fix"]} and "Read the hook" not in page


def test_a_question_lays_out_its_options_as_what_each_gives_and_costs(tmp_path: Path) -> None:
    """The floor D3 sets: each option a row, its gives and costs in columns of their own; an option
    that names no cost leaves its cell empty. The agent's pick is marked on its option, with why right
    under the table (a-question-holds-only-what-decides-it D1)."""
    directory, transcript = todo_session(tmp_path, transcript_turns=True)
    card = elements(render_session(directory, transcript, now=NOW), "q1")["q1"]
    rows = [[text_of(cell) for cell in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row)] for row in re.findall(r"<tr.*?</tr>", card)]
    assert rows == [["", "option", "gives", "costs"],
                    ["a", "Push now my pick", "#4 and #5 carry the rule today", "their old SHAs stop resolving"],
                    ["b", "Wait for the first review", "a reviewer sees one history", ""]]
    assert "I would take a: nobody has built on the old SHAs" in text_of(card[card.index("</table>"):])


def test_a_question_without_a_pick_says_why_it_has_none(tmp_path: Path) -> None:
    directory, transcript = todo_session(tmp_path, transcript_turns=True)
    record = directory / "turns" / "01.md"
    record.write_text(record.read_text().replace(" *my pick*", ""))
    card = text_of(elements(render_session(directory, transcript, now=NOW), "q1")["q1"])
    assert "No pick: nobody has built on the old SHAs" in card and "my pick" not in card


def test_the_tasks_list_no_artefact_a_turn_linked(tmp_path: Path) -> None:
    """the-page-says-now-and-next-and-loses-the-look-list."""
    directory, transcript = todo_session(tmp_path, transcript_turns=True)
    page = render_session(directory, transcript, now=NOW)
    tasks, column = elements(page, QUESTIONS)[QUESTIONS], elements(page, "artefacts")["artefacts"]
    assert "The six PR texts" not in tasks and "data-artefact" not in tasks
    assert "The six PR texts, reworded" in text_of(column) and "devops#2" in text_of(column)


def test_an_older_record_that_retired_an_artefact_still_reads(tmp_path: Path) -> None:
    """Records written while the page kept a list to look at name an artefact's path under `superseded:`, to why it
    is moot: the turn still says so. A path no earlier turn linked is refused at its line."""
    directory, transcript = todo_session(tmp_path, transcript_turns=True)
    (directory / "turns" / "03.md").write_text(
        "---\ndate: 2026-10-30\nsuperseded:\n  agent/show/lint/texts.html: you reviewed the texts on GitHub\n---\n\n# Pushed\n")
    page = render_session(directory, transcript, now=NOW)
    assert "texts.html retired: you reviewed the texts on GitHub" in text_of(sections_of(page)["03"])
    (directory / "turns" / "04.md").write_text("---\ndate: 2026-11-01\nsuperseded:\n  agent/show/lint/nope.html: moot\n---\n\n# Typo\n")
    with pytest.raises(RecordError, match="nope.html is no artefact an earlier turn linked") as refused:
        view_of(directory, transcript)
    assert str(refused.value).startswith(f"{directory / 'turns' / '04.md'}:4: ")


def test_a_to_do_superseded_by_a_question_is_refused_as_a_to_do_supersedes_only_a_to_do(tmp_path: Path) -> None:
    """A1 is listed in turn 01 and Q1 asked there, so only the rule that a to-do's replacement is a to-do
    refuses turn 02's `A1: Q1`."""
    directory, transcript = todo_session(tmp_path, transcript_turns=False)
    (directory / "turns" / "02.md").write_text("---\ndate: 2026-10-29\nsuperseded:\n  A1: Q1\n---\n\n# Round 2\n")
    with pytest.raises(RecordError, match="superseded: A1 names 'Q1', not a to-do's tag like A2"):
        view_of(directory, transcript)


def test_a_relative_link_read_outside_a_render_stays_as_written() -> None:
    """The hub reads a chat turn's first line as its status line through `inline`, with no page being
    rendered and so no repo root: a relative link there once raised, and the hub's read with it."""
    assert 'href="agent/show/x/report.md"' in inline("Waiting on [the worker](agent/show/x/report.md)", paths=False)


@pytest.mark.parametrize("separator", ["\u2028", "\u2029", "\u0085"])
def test_a_message_that_holds_a_line_separator_of_unicodes_is_read(worked_example: Path, transcript: Path, tmp_path: Path, separator: str) -> None:
    """Text pasted from a web page or a document carries them. JSON leaves each as it is, inside the transcript's one line."""
    said_here = json.dumps(SPOKEN_AFTER | {"message": {"role": "user", "content": f"Pasted{separator}text\nQ7: a"}}, ensure_ascii=False)
    longer = tmp_path / "separated.jsonl"
    longer.write_text(transcript.read_text() + said_here + "\n")
    assert read_session(worked_example, longer).settled["Q7"].value == "a"


def test_a_transcript_that_holds_half_an_emoji_renders(worked_example: Path, transcript: Path, tmp_path: Path) -> None:
    """A tool's output cut by its length in JavaScript can end between the two halves of one, which the transcript keeps as
    an escape of the first."""
    cut = json.loads(json.dumps("the suite passed \U0001f389").replace("\\udf89", ""))
    call = {"type": "assistant", "timestamp": "2026-09-23T01:36:00.000Z",
            "message": {"content": [{"type": "tool_use", "id": "cut", "name": "Bash", "input": {"command": "make test"}}]}}
    result = {"type": "user", "timestamp": "2026-09-23T01:36:01.000Z",
              "message": {"content": [{"type": "tool_result", "tool_use_id": "cut", "content": cut}]}}
    longer = appended(transcript, tmp_path / "cut.jsonl", call, result)
    record_5 = worked_example / "turns" / "05.md"
    record_5.write_text("---\ndate: 2026-09-23\nwritten: 2026-09-23T01:37:00+00:00\n---\n\n# Round 4\n")
    write_page(read_session(worked_example, longer), NOW)
    assert "the suite passed \ufffd" in (worked_example / LOG).read_text()


def test_a_render_cut_short_leaves_the_page_that_stood(worked_example: Path, transcript: Path, full_disk: Callable[[], None]) -> None:
    """A disk that fills, or a hook ended at its limit, as the page is written."""
    session = read_session(worked_example, transcript)
    write_page(session, NOW)
    stood = {name: (worked_example / name).read_text() for name in (PAGE, LOG)}
    full_disk()
    with pytest.raises(OSError):
        write_page(session, NOW + timedelta(hours=1))
    assert {name: (worked_example / name).read_text() for name in stood} == stood


AGY = Path(__file__).resolve().parents[2] / "adapters" / "agy" / "fixtures" / "transcript.jsonl"
JOB_ENDED = "Job Lint-API ended with exit 0 after 2 min: `make`. `job log Lint-API` shows its output."


@pytest.mark.parametrize("sent, sender, icon, label, text", [
    (None, "background task", "A background task", "**Background task**", "Command exited with code 0."),
    (JOB_ENDED, "job Lint-API", "A job", "**Job Lint-API**", JOB_ENDED),
], ids=["a finished task", "a job's end"])
def test_a_turn_antigravity_started_shows_the_message_that_started_it(tmp_path: Path, sent: str | None, sender: str, icon: str, label: str, text: str) -> None:
    """The recorded conversation's last turn was started by the message agy gave it as a background task finished, or
    by `sent` in its place. That turn shows it under its sender, not as the user's; the one before shows the user's prompt."""
    lines = [json.loads(line) for line in AGY.read_text().splitlines()]
    woken = max(i for i, line in enumerate(lines) if line["type"] == "SYSTEM_MESSAGE")
    if sent:
        head, tail = lines[woken]["content"].split(" content=")[0], "\n</SYSTEM_MESSAGE>"
        lines[woken]["content"] = f"{head} content={sent}{tail}"
    transcript = tmp_path / "transcript_full.jsonl"
    transcript.write_text("".join(json.dumps(line) + "\n" for line in lines))
    directory = tmp_path / "agent" / "sessions" / DRAWN
    (directory / "turns").mkdir(parents=True)
    for line in (lines[woken - 1], lines[-1]):
        at = datetime.fromisoformat(line["created_at"]) + timedelta(milliseconds=500)
        chat_path(directory / "turns", at).write_text(chat_record("ok", at))
    last, before = view_of(directory, transcript).rows
    assert before.turn.messages[-1].startswith("Run the shell command") and not before.turn.sent
    assert not last.turn.messages and [s.name for s in last.turn.sent] == [sender]
    page = render_session(directory, transcript, now=NOW)
    drawn = elements(page, TURN_ANCHOR)[last.key]
    shown = text_of(drawn)
    assert f'aria-label="{icon}"' in drawn and text in shown
    assert not any(wrong in shown for wrong in ("SYSTEM_MESSAGE", "priority=", "another session", "no message of yours"))
    assert label in json.loads(re.search(r'<script type="application/json" id="sources">(.*?)</script>', page, re.S)[1])["session"]


PEER = 'Another Claude session sent a message:\n<cross-session-message from-name="lead">\n{}\n</cross-session-message>'
JOB = "Job {} ended with exit 0 after 2 min: `make`."


def chatted(tmp_path: Path, *turns: tuple[str | None, str]) -> tuple[Path, Path]:
    """A session of chat turns a minute apart: what started each, where the transcript has it, and its reply."""
    directory, transcript = tmp_path / "agent" / "sessions" / DRAWN, tmp_path / "t.jsonl"
    (directory / "turns").mkdir(parents=True)
    lines = []
    for n, (said_first, reply) in enumerate(turns):
        at = datetime(2026, 10, 5, 9, n, tzinfo=UTC)
        if said_first:
            lines.append({"type": "user", "timestamp": at.isoformat(), "message": {"role": "user", "content": said_first}})
        chat_path(directory / "turns", at + timedelta(seconds=30)).write_text(chat_record(reply, at + timedelta(seconds=30)))
    transcript.write_text("".join(json.dumps(line) + "\n" for line in lines))
    return directory, transcript


class Marks(HTMLParser):
    """The text under each `span` of a fragment, with the classes of the spans it stands in."""

    def __init__(self, fragment: str):
        super().__init__()
        self.within, self.spans = [], []
        self.feed(fragment)

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag == "span":
            self.within.append([dict(attrs).get("class", ""), ""])
            self.spans.append((self.within[-1], [cls for cls, _ in self.within]))

    def handle_endtag(self, tag: str) -> None:
        if tag == "span":
            self.within.pop()

    def handle_data(self, data: str) -> None:
        for span in self.within:
            span[1] += data


def runs_on(page: str) -> list[tuple[int, list[str], list[tuple[str, int, bool]], str]]:
    """Each run of the feed: how many turns its row counts, their replies, what started them (its name, how often, whether it
    failed) in the row's order, and all the run holds as text."""
    def row(run: str) -> tuple[int, list[str], list[tuple[str, int, bool]], str]:
        spans = Marks(run.split("</summary>")[0]).spans
        text = {name: words for (cls, words), _ in spans for name in cls.split()}
        times = lambda words: int((re.search(r"×(\d+)", words) or [0, 1])[1])
        causes = [(words.split()[0], times(words), "failed" in around) for (cls, words), around in spans if cls == "cause"]
        return int(re.search(r"\d+", text["who"])[0]), text["preview"].split(", "), causes, text_of(run)
    return [row(run) for run in elements(page, r"run-chat-\w+").values()]


def test_automatic_chat_turns_in_a_row_are_one_row_that_says_their_replies_and_what_started_them(tmp_path: Path) -> None:
    page = render_session(*chatted(tmp_path, ("Build it.", "Building it now."), (JOB.format("lint"), "ok"), (PEER.format("merged"), "Still building."), (JOB.format("types"), "ok"), (JOB.format("lint"), "ok")), now=NOW)
    [(count, replies, causes, held)] = runs_on(page)
    assert (count, replies, causes) == (4, ["ok", "Still building"], [("lint", 2, False), ("types", 1, False), ("lead", 1, False)])
    assert all(message in held for message in ("Job lint ended with exit 0", "Job types ended with exit 0", "merged")), "each message is in there"
    assert "Build it." not in held and "Build it." in text_of(page)


@pytest.mark.parametrize("started, reply", [
    ("And now?", "ok"), (JOB.format("build"), "The build is through; I have started the landing."), (JOB.format("build"), "Land it?"), (JOB.format("build"), "ok\n\n- one"),
], ids=["the user typed", "a sentence to read", "a question", "more than a line"])
def test_a_chat_turn_that_holds_something_for_the_user_stays_in_the_feed_and_ends_the_run(tmp_path: Path, started: str, reply: str) -> None:
    quiet = (JOB.format("lint"), "ok")
    runs = runs_on(render_session(*chatted(tmp_path, quiet, quiet, quiet, (started, reply), quiet, quiet), now=NOW))
    assert [count for count, *_ in runs] == [2, 3]


def test_what_failed_is_named_first_in_a_runs_row(tmp_path: Path) -> None:
    failed = JOB.replace("exit 0", "exit 2")
    lost = "Job {} lost its runner: it was killed."
    page = render_session(*chatted(tmp_path, (lost.format("bench"), "ok"), (failed.format("lint"), "ok"), (JOB.format("lint"), "ok")), now=NOW)
    [(_, _, causes, _)] = runs_on(page)
    assert causes == [("lint", 1, True), ("bench", 1, True), ("lint", 1, False)]


def test_a_reply_to_nothing_the_transcript_names_is_automatic(tmp_path: Path) -> None:
    """Claude Code starts a turn when its own background task ends, and the user typed nothing for it."""
    [(count, replies, causes, _)] = runs_on(render_session(*chatted(tmp_path, ("Go.", "Going."), (None, "ok"), (None, "ok")), now=NOW))
    assert (count, replies, causes) == (2, ["ok"], [])


def test_an_automatic_chat_turn_alone_is_its_own_row(tmp_path: Path) -> None:
    assert runs_on(render_session(*chatted(tmp_path, ("Go.", "Going."), (JOB.format("lint"), "ok")), now=NOW)) == []


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))


def test_a_ticket_an_item_leans_on_is_an_icon_after_its_headline_and_no_row_of_its_links(tmp_path: Path) -> None:
    directory, transcript = todo_session(tmp_path, transcript_turns=True)
    (directory / "turns" / "03.md").write_text(
        "---\ndate: 2026-10-30\n---\n\n# Asked\n\n## Questions\n\n- [Q2] **Tell the user?**\n  - (a) Yes\n  - (b) No\n"
        "  - [The notice](agent/tickets/notice.md): what it is for\n  - [The drawing](agent/show/q2.html): both ways\n")
    card = elements(render_session(directory, transcript, now=NOW), "q2")["q2"]
    icon = re.search(r'<a class="tk"[^>]*>', card)[0]
    assert "agent/tickets/notice.md" in icon and "what it is for" in icon and 'aria-label="Ticket: The notice"' in icon
    assert [text for _, text in anchors(card[card.index('class="links"'):])] == ["The drawing"]


def test_what_landed_before_the_context_began_is_marked_at_none_of_its_turns(tmp_path: Path) -> None:
    before, _ = write_session(tmp_path / SESSIONS / "11111111-0000-4000-8000-000000000000", [{"asks": [], "answered": {}, "superseded": {}}])
    directory, transcript = todo_session(tmp_path, transcript_turns=True)
    (before / PAGE).write_text("")
    (directory / PREVIOUS).write_text(before.name)
    (directory / "plan").write_text("done Dug the well | landed 2001-01-01\ndone Laid the pipe | landed 2099-01-01\n")
    page = html.unescape(render_session(directory, transcript, now=NOW))
    assert '"words": "Laid the pipe"' in page and "Dug the well" not in page
