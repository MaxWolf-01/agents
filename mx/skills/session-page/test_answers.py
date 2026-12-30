# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "hypothesis", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""What became of the questions of a trial. Run: uv run pytest test_answers.py from the repo's root.

The seam is `joined`, as `answers` calls it: a log, a session's records and its transcript in, each question's answer out, the model that reads an answer
in free words standing in at `model_call.answer`. The oracle is agent/tickets/a-critic-reads-each-question-first.md.
"""

import json
from pathlib import Path

import pytest

import model_call
import readings
import session_log
from answers import NOT_READ, Answer, answers, joined
from session_checks import DRAWN, record
from session_page import pages_directory

ASKED_AT, ANSWERED_AT = "2026-12-24T10:00:00+00:00", "2026-12-24T11:00:00Z"
TURN = {"asks": [], "answered": {}, "superseded": {}}


def tossed(question: str, critic: str, directory: Path, **entry: object) -> None:
    session_log.log(DRAWN, critic=critic, question=question, notes=str(directory / "notes" / "01.md"), **entry)


@pytest.fixture
def session(registry: Path) -> Path:
    """One session that asked Q1 to Q9, options (a) and (b) each, and the user's one message in answer to them."""
    directory = pages_directory(registry.parent, DRAWN)
    (directory / "turns").mkdir(parents=True)
    turns = {1: TURN | {"asks": [f"Q{n}" for n in range(1, 9)]}, 2: TURN | {"asks": ["Q9"], "superseded": {"Q5": "Q9"}, "answered": {"Q7": "b"}}}
    for number, turn in turns.items():
        text = record(number, turn).replace("---\n", f"---\nwritten: {ASKED_AT}\n", 1)
        (directory / "turns" / f"{number:02d}.md").write_text(text)
    answers = "Q1: a\nQ2: a better way has to exist\nQ3: b, but smaller\nQ4: neither, yes\nQ5: wait what\nQ9: a"
    transcript = registry.parent / "projects" / "-x" / f"{DRAWN}.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text(json.dumps({"type": "user", "timestamp": ANSWERED_AT, "message": {"role": "user", "content": answers}}) + "\n")
    return directory


READS = {"a better way has to exist": "other", "neither, yes": "other", "wait what": "other"}


@pytest.fixture(autouse=True)
def reader(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    """The model that reads an answer, by READS, and the answers it was given."""
    given: list[str] = []

    def answer(system: str, prompt: str, **call: object) -> str:
        given.append(prompt.rpartition("His answer:\n")[2])
        assert "What about Q" in prompt and "(b) The other way." in prompt
        assert call["site"] in model_call.MODELS
        return f'So: {{"kind": "scope", "picked": "{READS[given[-1]]}", "adds": []}}'

    monkeypatch.setattr(model_call, "answer", answer)
    monkeypatch.setattr(readings, "READINGS", tmp_path / "logs" / "readings.jsonl")
    return given


def test_answers_are_counted_on_the_side_the_coin_put_their_question(session: Path, reader: list[str]) -> None:
    for question, critic, entry in (
        ("Q1", "ran", {"said": ["x"]}), ("Q2", "ran", {"said": ["x"], "tried": {"critic": "with"}}), ("Q3", "failed", {"why": "overloaded"}),
        ("Q4", "not run", {"tried": {"critic": "without"}}), ("Q5", "not run", {"why": "coin"}), ("Q7", "not run", {"why": "coin"}),
        ("Q9", "not run", {"why": "coin"}), ("Q8", "not run", {"why": "permission"}), ("Q6", "ran", {"said": ["x"]}),
        ("Q77", "ran", {"said": ["x"]}), ("Q78", "not run", {"why": "no trial"}),
    ):
        tossed(question, critic, session, **entry)
    tossed("Q77", "weighed", session, account="mine to decide", now="")
    tossed("Q1", "weighed", session, account="it stands", now="- [Q1] …")
    found = {a.question: (a.side, a.picked, a.why, a.failed) for a in joined("critic", read=True)}
    assert found == {
        "Q1": ("with", "a", "", False), "Q2": ("with", "other", "", False), "Q3": ("with", "b", "", True), "Q4": ("without", "other", "", False),
        "Q5": ("without", "other", "", False), "Q6": ("with", "", "not answered", False), "Q7": ("without", "b", "", False),
        "Q9": ("without", "", "asked again in place of one counted", False), "Q77": ("with", "", "taken out by the session after its critic", False)}
    assert sorted(reader) == ["a better way has to exist", "neither, yes", "wait what"], "an answer that names its option needs no model"
    with readings.READINGS.open("a") as kept:
        kept.write('{"key": "cut short')
    joined("critic", read=True)
    assert len(reader) == 3, "an answer is read once"
    assert answers("another") == [], "and a trial that tossed for nothing starts no process"


def test_an_answer_no_model_has_read_waits_for_one(session: Path, reader: list[str]) -> None:
    tossed("Q1", "ran", session, said=["x"])
    tossed("Q4", "ran", session, said=["x"])
    assert [(a.picked, a.why) for a in joined("critic")] == [("a", ""), ("", NOT_READ)] and reader == []
    assert [a.picked for a in joined("critic", read=True)] == ["a", "other"] == [a.picked for a in joined("critic")]


def test_what_this_machine_cannot_read_says_so(session: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def whys() -> list[str]:
        return [a.why for a in joined("critic", read=True)]

    tossed("Q2", "ran", session, said=["x"])
    session_log.log("gone", critic="ran", question="Q1", notes=str(session.parent / "gone" / "notes" / "01.md"), said=["x"])
    absent = "no transcript or record of it here"
    for reply in ("no JSON", '{"picked": "z"}'):
        monkeypatch.setattr(model_call, "answer", lambda system, prompt, reply=reply, **call: reply)
        assert whys() == ["no reading of the answer from the model", absent]
    monkeypatch.setattr(model_call, "answer", lambda system, prompt, **call: '{"picked": "other"}')
    assert joined("critic", read=True)[0] == Answer(DRAWN, "Q2", "with", "other")
    (session / "turns" / "01.md").write_text("no frontmatter\n")
    assert whys() == [absent, absent]
