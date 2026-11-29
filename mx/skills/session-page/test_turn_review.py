# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "hypothesis", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""What the turn review reads its rules and the record's shape from. Run: uv run test_turn_review.py

The seam is `turn_review`'s readers of the catalogue and the session page's rules (RULES.md), whose
output the reviewer's system prompt is built from. The oracles are the catalogue's own published
selection command and the renderer's reader of a turn record.
"""

import re
import subprocess
from pathlib import Path

import pytest

import session_page
import turn_review
from session_checks import CATALOGUE_FIXTURE, RULES_FIXTURE

# ---- the catalogue's chat rules ---------------------------------------------

SELECTED = """- `3` `both` **A rule.** Its first line.
  Before: "indented continuation". After: "rides with its rule".

- `13` `chat` **A rule for replies.** Kept."""


def test_the_rules_selected_are_the_ones_the_catalogue_documents() -> None:
    """The oracle is the awk command CATALOGUE.md's header publishes as its format contract, run
    on the real catalogue: a catalogue whose bullets stop matching fails here rather than turning
    every record clean."""
    catalogue = turn_review.CATALOGUE
    program = re.search(r"awk '(.+?)' CATALOGUE\.md", catalogue.read_text()).group(1)
    awk = subprocess.run(["awk", program, catalogue], capture_output=True, text=True, check=True)
    assert turn_review.chat_rules(catalogue.read_text()) == awk.stdout.rstrip("\n")


def test_selected_rule_blocks_come_whole() -> None:
    assert turn_review.chat_rules(CATALOGUE_FIXTURE) == SELECTED


def test_the_shape_runs_to_the_next_heading_past_the_example_records_own() -> None:
    shape = turn_review.record_shape(RULES_FIXTURE)
    assert shape.startswith("The shape's prose.") and shape.endswith("- A rule about the record.")
    assert "# A headline inside the example" in shape and "## Details" in shape
    assert "Prose before" not in shape and "After the shape" not in shape


def test_the_turn_record_the_rules_give_the_agent_parses(tmp_path: Path) -> None:
    """The oracle is the renderer's own reader: the example record the agent is shown is a record
    it accepts, and it uses every part a record can hold, so the rules and the parser cannot drift
    apart unnoticed."""
    shape = turn_review.record_shape(turn_review.RULES.read_text())
    example = re.search(r"```markdown\n(.*?)```", shape, re.S).group(1)
    record = tmp_path / "07.md"
    record.write_text(example)
    turn = session_page.read_turn(record)
    assert turn.headline and turn.details and turn.links and turn.answered and turn.superseded
    question, cited = turn.questions
    full, *rest = question.options
    assert rest and full.leads and full.gives and full.costs, "the example's first option shows all three parts an option takes"
    assert question.recap and question.links and turn.todos[0].recap and turn.todos[0].links
    assert cited.ticket and not question.ticket, "a ticket's question put to the user as a session Qn"
    session_page.check_current_forms(record)


# ---- which findings go back -------------------------------------------------

PLAN_TEXT = "doing Ship the rail\nnext  The WhatsApp notes\n"


def test_a_plan_finding_goes_back_beside_the_prose_ones_and_an_invented_quote_never_does() -> None:
    """The reviewer's answer is the input; the oracle is what each finding quotes. Three prose findings and one on the
    plan all go back, a fourth prose finding and a second plan finding do not, and a quote found nowhere is dropped."""
    record = "# Shipped the rail\n\nThe rail is live."
    prose = [{"rule": "28", "quote": "The rail is live.", "note": str(n)} for n in range(4)]
    on_plan = [{"rule": "plan", "quote": "doing Ship the rail", "note": "the record says it shipped"},
               {"rule": "`plan`", "quote": "Shipped the rail", "note": "a second"}]
    invented = [{"rule": "plan", "quote": "doing Something else", "note": ""}, {"rule": "13", "quote": "not there", "note": ""}]
    kept = turn_review.keep(invented + prose + on_plan, [record], PLAN_TEXT)
    assert kept == prose[:3] + on_plan[:1]
    assert turn_review.keep(on_plan, [record], "") == [], "no plan, no finding on it"


# ---- what the user sees: the cards, read alone ---------------------------------


def test_each_card_is_its_item_and_every_line_under_it_as_the_renderer_reads_the_record(tmp_path: Path) -> None:
    """The oracle is the renderer's reader, on the example record the rules give the agent: the cards are its questions
    and to-dos, in order, and each holds the lines its card shows, its recap and links included, and nothing of the
    sections around it."""
    shape = turn_review.record_shape(turn_review.RULES.read_text())
    example = re.search(r"```markdown\n(.*?)```", shape, re.S).group(1)
    example = example.replace("- [What the artifact shows](agent/show/<slug>/figure.html): why to open it",
                              "- [What the artifact shows](agent/show/<slug>/figure.html): why to open it\n  a note indented under the link")
    example += "\n- [Q9] not a card: a Details line\n  indented under it\n"
    assert "indented under the link" in example
    record = tmp_path / "07.md"
    record.write_text(example)
    turn = session_page.read_turn(record)
    cards = turn_review.cards_of(example)
    assert [tag for tag, _ in cards] == [q.tag for q in turn.questions] + [d.tag for d in turn.todos]
    (q7, first), (q8, second), (a3, todo) = cards
    assert first.startswith("- [Q7]") and "- Recap:" in first and "(agent/show/<slug>/options.html)" in first
    assert "Ticket: two-main-checkouts-synced-by-git D5" in second and "[Q7]" not in second
    assert "- Recap:" in todo and "## Links" not in todo and "figure.html" not in todo and "indented under" not in todo


def test_a_card_finding_goes_back_only_quoting_its_own_card_and_once_and_a_render_finding_once() -> None:
    """The reviewer's answer is the input; the oracle is which card each quote sits in. A finding filed under Q1 that
    quotes Q2's card is the reviewer's invention, a card's second finding and the record's second are dropped."""
    record = ("# Landed the rail\n\nThe rail now shows each session's host.\n\n## Questions\n\n"
              "- [Q1] **Release now?** the rail change\n  - (a) Yes\n  - (b) Later\n"
              "- [Q2] **Keep the dot?** on the rail\n  - (a) Keep\n  - (b) Drop\n")
    q1 = {"check": "card", "tag": "Q1", "quote": "**Release now?**", "note": "say what is released"}
    answer = [
        {"check": "card", "tag": "Q2", "quote": "  ", "note": "quotes nothing"},
        {"check": "card", "tag": "Q1", "quote": "**Keep the dot?**", "note": "quotes Q2"},
        q1,
        {"check": "card", "tag": "Q1", "quote": "(a) Yes", "note": "a second on Q1"},
        {"check": "show", "tag": "record", "quote": "The rail now shows each session's host.", "note": "link it"},
        {"check": "show", "tag": "record", "quote": "Landed the rail", "note": "a second"},
        {"check": "card", "tag": "Q9", "quote": "Release", "note": "no such card"},
        {"check": "card", "tag": "Q2", "quote": "**Keep the dot?**", "note": "say what the dot is"},
    ]
    assert turn_review.keep_seen(answer, record) == [
        {"rule": "card", "quote": "**Release now?**", "note": "Q1: say what is released"},
        {"rule": "show", "quote": "The rail now shows each session's host.", "note": "link it"},
        {"rule": "card", "quote": "**Keep the dot?**", "note": "Q2: say what the dot is"},
    ]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
