# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "hypothesis", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""The narrator's properties. Run: uv run test_narrator.py

The seam is `narrate`, over the worked example in `fixtures/` with notes for its next turn: the session directory and
its transcript in, the record or the narrator's questions out. The model stands in at `narrator.answer`, the one call
that reaches it; the last checks run that call against a `claude` on PATH. The oracle is
agent/tickets/a-narrator-writes-the-page-record.md, and the reader of the page (`session_page.read_turn`).
"""

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

import narrator
import session_page
from narrator import Refused, narrate
from session_checks import PEER_SENT, SESSION, SPOKEN_AFTER, appended, logged, project_of

NOTES = """---
answered:
  Q7: a
---

- second bank is `Bank` at `ledger.py:12`; suite not run

## Questions

- [Q8] whether the first bank goes
  - (a) delete it: 40 lines less
  - (b) keep it: the import still reads it

## Links

- show/banks.html: both banks side by side
"""
RECORD = """# The ledger has a second bank, and its tests have not run yet

## Questions

- [Q8] **Should the first bank go?** what the import reads
  - (a) Delete it
    - Gives: 40 lines less
  - (b) Keep it
    - Gives: the import goes on reading it

## Links

- [Both banks](show/banks.html): side by side

## Details

The second bank is `Bank` at `ledger.py:12`."""


@pytest.fixture
def notes(worked_example: Path, unrecorded: Path) -> Path:
    """The worked example with the user's next message in its transcript and this turn's notes, no record yet."""
    (worked_example / "show").mkdir()
    (worked_example / "show" / "banks.html").touch()
    path = worked_example / "notes" / "05.md"
    path.parent.mkdir()
    path.write_text(NOTES)
    return path


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[str]]:
    """Have the model give these answers, one a call, and hand back the prompts it is given."""

    def answers(*texts: str) -> list[str]:
        prompts: list[str] = []
        left = list(texts)

        def answer(system: str, prompt: str) -> str:
            prompts.append(prompt)
            return left.pop(0)

        monkeypatch.setattr(narrator, "answer", answer)
        return prompts

    return answers


def test_the_record_is_the_narrators_words_under_the_notes_own_answers(
    notes: Path, worked_example: Path, unrecorded: Path, model: Callable[..., list[str]], attended: Path,
) -> None:
    model(f"```markdown\n{RECORD}\n```\n")
    n = narrate(worked_example, unrecorded)
    turn = session_page.read_turn(n.record)
    assert (n.how, n.record) == ("written", worked_example / "turns" / "05.md")
    assert turn.headline == "The ledger has a second bank, and its tests have not run yet"
    assert turn.answered == {"Q7": "a"} and [q.tag for q in turn.questions] == ["Q8"]
    assert session_page.read_session(worked_example, unrecorded).turns[-1].messages == (SPOKEN_AFTER["message"]["content"],)
    assert logged(attended, "narrated")[-1]["text"] == RECORD, "what the narrator wrote stays, whatever the agent corrects"


def test_the_narrator_reads_the_page_and_the_notes_and_no_tool_call(
    notes: Path, worked_example: Path, unrecorded: Path, model: Callable[..., list[str]], tmp_path: Path,
) -> None:
    """max: "the entire session page … all the accumulated notes … my answers and what it got from the orchestrator".
    The transcript's calls and task notifications carry ids starting `toolu_`."""
    (notes.parent / "04.md").write_text("- an earlier turn's notes\n")
    prompts = model(RECORD)
    narrate(worked_example, appended(unrecorded, tmp_path / "t.jsonl", PEER_SENT))
    [prompt] = prompts
    for n in ("01", "02", "03", "04"):
        assert (worked_example / "turns" / f"{n}.md").read_text().strip() in prompt
    assert "an earlier turn's notes" in prompt and "i feel like we need like a leading word" in prompt
    assert '<session name="agents-d2">' in prompt
    assert (worked_example / "plan").read_text().strip() in prompt
    assert prompt.index("And the ledger's second bank?") > prompt.rindex("</record>"), "what this turn answers comes after the records"
    assert prompt.endswith(f'<notes turn="05" now="yes">\n{NOTES.strip()}\n</notes>')
    assert "toolu_" not in prompt


# ---- asking back ------------------------------------------------------------

ASKS = "ASK\n- Q8: what still imports the first bank?\n"


def test_an_unclear_note_comes_back_as_a_question_and_the_answer_in_the_notes_gets_the_record(
    notes: Path, worked_example: Path, unrecorded: Path, model: Callable[..., list[str]],
) -> None:
    model(ASKS)
    n = narrate(worked_example, unrecorded)
    assert (n.how, n.text) == ("asked", "- Q8: what still imports the first bank?")
    assert not n.record.exists()
    held = notes.read_text()
    assert held.startswith(NOTES) and held.endswith(f"{narrator.ASKED}\n\n{n.text}\n")
    notes.write_text(held + "  - `import.py`, nightly\n")
    prompts = model(RECORD)
    assert narrate(worked_example, unrecorded).how == "written"
    assert "`import.py`, nightly" in prompts[0]


def test_a_narrator_that_asks_a_second_time_is_told_to_write(
    notes: Path, worked_example: Path, unrecorded: Path, model: Callable[..., list[str]],
) -> None:
    """One round of questions a turn, so a narrator that never has enough cannot hold up the page."""
    notes.write_text(f"{NOTES}\n{narrator.ASKED}\n\n- Q8: which import?\n  - the nightly one\n")
    prompts = model(ASKS, RECORD)
    assert narrate(worked_example, unrecorded).how == "written"
    assert "<error>" in prompts[1] and notes.read_text().count(narrator.ASKED) == 1


# ---- what a record holds whatever the model wrote ----------------------------

BROKEN = {
    "a section the page has none of": (RECORD.replace("## Details", "## Summary"), "unknown section 'Summary'"),
    "a question of the notes left out": (RECORD.replace(RECORD[RECORD.index("## Questions"):RECORD.index("## Links")], ""), "Q8"),
    "a to-do the notes do not have": (RECORD.replace("## Links", "## To do\n\n- [A9] **Run the suite** it has not run\n\n## Links"), "A9"),
    "the options in another order": (RECORD.replace("(a) Delete it", "(b) Delete it").replace("(b) Keep it", "(a) Keep it"), "Q8"),
    "an artefact of the notes linked nowhere": (RECORD.replace("- [Both banks](show/banks.html): side by side", ""), "show/banks.html"),
    "a path the narrator made up": (RECORD.replace("`Bank` at", "[`Bank`](src/bank.py) at"), "src/bank.py"),
    "a pointer in words": (RECORD.replace("what the import reads", "see Details"), "see Details"),
}


@pytest.mark.parametrize("draft, said", BROKEN.values(), ids=BROKEN)
def test_a_record_that_does_not_hold_goes_back_to_the_narrator_and_never_reaches_the_page(
    draft: str, said: str, notes: Path, worked_example: Path, unrecorded: Path, model: Callable[..., list[str]],
) -> None:
    """The user's answer is read by tag and letter, so those are the notes'; a second draft that holds is the record,
    and where none does the turn has none."""
    prompts = model(draft, RECORD)
    assert narrate(worked_example, unrecorded).how == "written"
    assert said in prompts[1][prompts[1].index("<error>"):] and draft.strip() in prompts[1]
    (worked_example / "turns" / "05.md").unlink()
    model(draft, draft)
    n = narrate(worked_example, unrecorded)
    assert n.how == "failed" and said in n.why and n.text == draft.strip()
    assert not n.record.exists()


def test_notes_narrated_again_in_their_turn_replace_the_record_and_a_failure_leaves_it(
    notes: Path, worked_example: Path, unrecorded: Path, model: Callable[..., list[str]], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """How the agent corrects a record that misses the point."""
    model(RECORD)
    record = narrate(worked_example, unrecorded).record
    prompts = model(RECORD.replace("tests have not run", "tests pass"))
    narrate(worked_example, unrecorded)
    assert "tests pass" in record.read_text() and '<record turn="05">' not in prompts[0]
    held = record.read_text()

    def down(system: str, prompt: str) -> str:
        raise RuntimeError("the narrator's model exited 1: overloaded")

    monkeypatch.setattr(narrator, "answer", down)
    n = narrate(worked_example, unrecorded)
    assert (n.how, n.why) == ("failed", "the narrator's model exited 1: overloaded") and record.read_text() == held


REFUSED = {
    "no notes": (lambda n: n.unlink(), "no notes in"),
    "notes of an earlier turn, whose record stands": (lambda n: n.rename(n.with_name("04.md")), "an earlier turn's record"),
    "notes numbered under the newest record": (lambda n: n.rename(n.with_name("00.md")), "older than the newest record"),
    "a question with one option": (lambda n: n.write_text(NOTES.replace("  - (b) keep it: the import still reads it\n", "")), "Q8 needs at least two"),
    "an answer to a question nobody asked": (lambda n: n.write_text(NOTES.replace("Q7: a", "Q9: a")), "Q9 is not a question"),
    "a field the record sets itself": (lambda n: n.write_text(NOTES.replace("answered:", "date: 2026-09-23\nanswered:")), "'date'"),
}


@pytest.mark.parametrize("arrange, said", REFUSED.values(), ids=REFUSED)
def test_notes_no_record_can_come_from_are_refused_before_a_model_is_asked(
    arrange: Callable[[Path], object], said: str, notes: Path, worked_example: Path, unrecorded: Path,
) -> None:
    arrange(notes)
    before = {p: p.read_text() for p in (worked_example / "turns").iterdir()}
    with pytest.raises(Refused, match=re.escape(said)):
        narrate(worked_example, unrecorded)
    assert {p: p.read_text() for p in (worked_example / "turns").iterdir()} == before


# ---- the shapes the rules give ------------------------------------------------


def example(path: Path) -> str:
    return re.search(r"```markdown\n(.*?)```", path.read_text(), re.S).group(1)


def test_the_examples_in_the_rules_are_ones_the_readers_take(tmp_path: Path) -> None:
    """The example record uses every part a record can hold, and the example notes pass the notes' own check."""
    record = tmp_path / "07.md"
    record.write_text(narrator.framed("", example(narrator.INSTRUCTIONS)))
    turn = session_page.read_turn(record)
    assert turn.headline and turn.details and turn.links
    question, cited = turn.questions
    full, *rest = question.options
    assert rest and full.leads and full.gives and full.costs
    assert question.recap and question.links and turn.todos[0].recap and turn.todos[0].links
    assert cited.ticket and not question.ticket
    session_page.check_current_forms(record)
    assert narrator.cards_of(record.read_text())["Q8"] == narrator.Card(("a", "b"), "two-main-checkouts-synced-by-git D5")

    notes = tmp_path / "08.md"
    notes.write_text(example(narrator.HERE / "RULES.md"))
    narrator.check_notes(notes)
    assert "answered:" in narrator.settled_by(notes)
    assert narrator.cards_of(notes.read_text()) == {"Q7": narrator.Card(("a", "b"), "upload-retries D5"), "A3": narrator.Card()}
    assert narrator.links_in(notes.read_text()) == ["agent/show/upload-retries/before-after.html"]


# ---- the command, and the model behind it -------------------------------------

RESULT = {"type": "result", "subtype": "success", "is_error": False, "session_id": "sess-1", "num_turns": 1,
          "duration_ms": 4200, "duration_api_ms": 3900, "total_cost_usd": 0.0123,
          "usage": {"input_tokens": 22, "output_tokens": 70, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}
SAID = {"the record": (RECORD, 0, "# The ledger has a second bank"), "a question": (ASKS, 3, "what still imports the first bank?"),
        "nothing": (None, 1, "")}


def command(directory: Path, transcript: Path, env: dict[str, str]) -> subprocess.CompletedProcess:
    """`session-page narrate` in a process of its own, the transcript where the session's account keeps it."""
    projects = session_page.account() / "projects" / "-ledger"
    projects.mkdir(parents=True)
    shutil.copy(transcript, projects / f"{SESSION}.jsonl")
    return subprocess.run([sys.executable, session_page.__file__, "narrate"], cwd=project_of(directory), capture_output=True, text=True,
                          timeout=200, env=os.environ | {"CLAUDE_CODE_SESSION_ID": SESSION} | env)


@pytest.mark.parametrize("answered, status, said", SAID.values(), ids=SAID)
def test_the_command_prints_the_record_or_the_questions_and_its_status_tells_which(
    answered: str | None, status: int, said: str, notes: Path, worked_example: Path, unrecorded: Path, tmp_path: Path,
) -> None:
    """Through model-runs, to a `claude` that streams the answer: one line in the run log under the narrator's site."""
    where = tmp_path / "model"
    where.mkdir()
    (where / "answer.json").write_text(json.dumps(RESULT | {"result": answered}))
    (where / "claude").write_text(f"#!/usr/bin/env bash\ncat > /dev/null\n{'cat ' + str(where / 'answer.json') if answered else 'echo overloaded; exit 1'}\n")
    (where / "claude").chmod(0o755)
    done = command(worked_example, unrecorded, {
        "PATH": f"{where}{os.pathsep}{os.environ['PATH']}", "MODEL_RUNS_LOG": str(where / "runs.jsonl"), "HOME": str(tmp_path),
        "XDG_STATE_HOME": str(where / "state")})
    assert done.returncode == status, done.stderr
    assert said in done.stdout
    assert (worked_example / "turns" / "05.md").exists() == (status == 0)
    [run] = [json.loads(line) for line in (where / "runs.jsonl").read_text().splitlines()]
    assert run["site"] == "narrator"
    if status == 1:
        assert "overloaded" in done.stderr and str(narrator.INSTRUCTIONS) in done.stdout, "it says how to write the record by hand"


LOGIN_CONFIG = os.environ.get("CLAUDE_CONFIG_DIR")
"""The Claude config dir this run started under, read before any fixture replaces it."""


@pytest.mark.full_path
def test_the_real_narrator_writes_a_record_that_holds(
    notes: Path, worked_example: Path, unrecorded: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """Costs one or two model calls."""
    if shutil.which("claude") is None:
        pytest.skip("no claude on PATH")
    monkeypatch.undo()  # the fixtures' stand-in for the model, and their config directory, which holds no login
    if LOGIN_CONFIG is None:
        monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setenv("MODEL_RUNS_LOG", str(tmp_path / "runs.jsonl"))
    monkeypatch.setattr(narrator.session_log, "LOG", tmp_path / "log.jsonl")
    n = narrate(worked_example, unrecorded)
    assert n.how in ("written", "asked"), n.why


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
