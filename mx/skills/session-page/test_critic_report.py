# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "hypothesis", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""What `critic-report` counts. Run: uv run test_critic_report.py

The seam is `compared`: a log, a session's records and its transcript in, the report out, the model that reads an answer
in free words standing in at `model_call.answer`. The oracle is agent/tickets/a-critic-reads-each-question-first.md.
"""

import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

import critic_report
import model_call
import session_log
from critic_report import compared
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
def reader(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The model that reads an answer, by READS, and the answers it was given."""
    given: list[str] = []

    def answer(system: str, prompt: str, **call: object) -> str:
        given.append(prompt.rpartition("His answer:\n")[2])
        assert "What about Q" in prompt and "(b) The other way." in prompt
        assert call["site"] in model_call.MODELS
        return f'So: {{"kind": "scope", "picked": "{READS[given[-1]]}", "adds": []}}'

    monkeypatch.setattr(model_call, "answer", answer)
    return given


def test_answers_are_counted_on_the_side_the_coin_put_their_question(session: Path, reader: list[str]) -> None:
    for question, critic, entry in (
        ("Q1", "ran", {"said": ["x"]}), ("Q2", "ran", {"said": ["x"], "tried": {"critic": "with"}}), ("Q3", "failed", {"why": "overloaded"}),
        ("Q4", "not run", {"tried": {"critic": "without"}}), ("Q5", "not run", {"why": "coin"}), ("Q7", "not run", {"why": "coin"}),
        ("Q9", "not run", {"why": "coin"}), ("Q8", "not run", {"why": "permission"}), ("Q6", "ran", {"said": ["x"]}),
        ("Q77", "ran", {"said": ["x"]}),
    ):
        tossed(question, critic, session, **entry)
    tossed("Q77", "weighed", session, account="mine to decide", now="")
    tossed("Q1", "weighed", session, account="it stands", now="- [Q1] …")
    report = compared()
    assert report["with"] == {"answered": 3, "none_taken": 1, "share": pytest.approx(1 / 3)}
    assert report["without"] == {"answered": 3, "none_taken": 2, "share": pytest.approx(2 / 3)}
    assert report["difference"] == pytest.approx(-1 / 3) and report["interval"] == pytest.approx((-1.088, 0.421), abs=0.001)
    assert {q["question"]: (q["critic"], q["picked"]) for q in report["questions"]} == {
        "Q1": (True, "a"), "Q2": (True, "other"), "Q3": (True, "b"), "Q4": (False, "other"), "Q5": (False, "other"), "Q7": (False, "b")}
    assert [report[k] for k in ("critic_failed", "withdrawn", "asked_again", "unanswered", "unread")] == [1, 1, 1, 1, 0]
    assert sorted(reader) == ["a better way has to exist", "neither, yes", "wait what"], "an answer that names its option needs no model"


def test_a_day_counts_the_questions_tossed_from_then_on(session: Path) -> None:
    """A critic that changed on a day is read apart from the one before it. Q9 supersedes Q5."""
    for question, critic in (("Q1", "ran"), ("Q5", "not run"), ("Q3", "not run"), ("Q9", "not run")):
        tossed(question, critic, session, **({"said": ["x"]} if critic == "ran" else {"why": "coin"}))
    lines = [json.loads(line) for line in session_log.LOG.read_text().splitlines()]
    days = ["2026-12-30T10:00:00+00:00", "2026-12-30T23:59:59+00:00", "2026-12-31T00:00:00+00:00", "2026-12-31T10:00:00+00:00"]
    session_log.LOG.write_text("".join(json.dumps(line | {"ts": ts}) + "\n" for line, ts in zip(lines, days, strict=True)))
    assert [compared(since)["with"]["answered"] for since in (None, date(2026, 12, 30), date(2026, 12, 31))] == [1, 1, 0]
    after = compared(date(2026, 12, 31))
    assert (after["without"]["answered"], after["asked_again"]) == (1, 1), "one that replaces a question of before is no new one"


def test_what_this_machine_cannot_read_is_counted_and_left_out(session: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tossed("Q2", "ran", session, said=["x"])
    session_log.log("gone", critic="ran", question="Q1", notes=str(session.parent / "gone" / "notes" / "01.md"), said=["x"])
    for reply in ("no JSON", '{"picked": "z"}'):
        monkeypatch.setattr(model_call, "answer", lambda system, prompt, reply=reply, **call: reply)
        assert (compared()["unread"], compared()["with"]["answered"]) == (2, 0)
    monkeypatch.setattr(model_call, "answer", lambda system, prompt, **call: '{"picked": "other"}')
    assert compared()["unread"] == 1
    (session / "turns" / "01.md").write_text("no frontmatter\n")
    assert compared()["unread"] == 2


def test_the_command_prints_the_two_shares_for_a_person_and_the_whole_report_as_json(
    session: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    def printed(*flags: str) -> str:
        monkeypatch.setattr(sys, "argv", ["critic-report", *flags])
        critic_report.main()
        return capsys.readouterr().out

    assert "0 unanswered" in printed(), "an empty log is a report too"
    tossed("Q2", "ran", session, said=["x"])
    tossed("Q1", "not run", session, why="coin")
    out = printed()
    assert "with a critic" in out and "100%" in out and "difference +100 points" in out
    report = json.loads(printed("--json"))
    assert report["with"] == {"answered": 1, "none_taken": 1, "share": 1.0} and report["without"]["share"] == 0.0
    assert json.loads(printed("--json", "--since", "2099-01-01"))["without"]["answered"] == 0
    with pytest.raises(SystemExit):
        printed("--since", "yesterday")
    assert report["questions"][0] == {"session": DRAWN, "question": "Q2", "critic": True, "typed": "a better way has to exist", "picked": "other"}


@pytest.mark.starts_process
def test_the_command_is_on_path() -> None:
    """Session tools reach it as `critic-report`."""
    command = Path(critic_report.__file__).parents[2] / "bin" / "critic-report"
    assert "Does the critic help?" in subprocess.run([command, "--help"], capture_output=True, text=True, timeout=120, check=True).stdout


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
