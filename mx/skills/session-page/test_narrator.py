# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "hypothesis", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""The narrator's properties. Run: uv run test_narrator.py (`-m full_path` for the one that spends a model call)

The seam is `narrate`, over the worked example in `fixtures/` with notes for its next turn: the session directory and
its transcript in, the record or the narrator's questions out. The model stands in at `narrator.answer`, the one call
that reaches it; the last checks run that call against a `claude` or an `agy` on PATH. The oracle is
agent/tickets/a-narrator-writes-the-page-record.md, and the reader of the page (`session_page.read_turn`).
"""

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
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
  - Ticket: ledger-banks D5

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
  - Ticket: ledger-banks D5

## Links

- [Both banks](show/banks.html): side by side

## Details

The second bank is `Bank` at `ledger.py:12`. [Turn 04](#t04) had [the spec](agent/show/session-page/round-3/spec.html)."""
SUPERSEDING = NOTES.replace("answered:\n  Q7: a", "superseded:\n  Q7: Q8\n  agent/show/session-page/round-3/spec.html: built")


@pytest.fixture
def notes(worked_example: Path, unrecorded: Path) -> Path:
    """The worked example with the user's next message in its transcript and this turn's notes, no record yet."""
    ticket = project_of(worked_example) / "agent" / "tickets" / "ledger-banks.md"
    ticket.parent.mkdir(parents=True, exist_ok=True)
    ticket.write_text("---\nstatus: review\n---\n\n# Ledger banks\n\n## Questions\n\n- [D5] **Does the first bank go?** It is read.\n")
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
    at = datetime(2026, 9, 23, 1, 0, tzinfo=UTC)
    session_page.chat_path(worked_example / "turns", at).write_text(session_page.chat_record("Yes, keep the grid.", at))
    prompts = model(RECORD)
    narrate(worked_example, appended(unrecorded, tmp_path / "t.jsonl", PEER_SENT))
    [prompt] = prompts
    for n in ("01", "02", "03", "04"):
        assert (worked_example / "turns" / f"{n}.md").read_text().strip() in prompt
    assert "an earlier turn's notes" in prompt and prompt.count("i feel like we need like a leading word") == 1
    assert "<reply>\nYes, keep the grid.\n</reply>" in prompt
    assert '<session name="agents-d2">' in prompt
    assert (worked_example / "plan").read_text().strip() in prompt
    assert prompt.index("And the ledger's second bank?") > prompt.rindex("</record>"), "what this turn answers comes after the records"
    assert prompt.endswith(f'<notes turn="05" now="yes">\n{NOTES.strip()}\n</notes>')
    assert "toolu_" not in prompt


def test_a_turns_new_question_supersedes_an_earlier_one(
    notes: Path, worked_example: Path, unrecorded: Path, model: Callable[..., list[str]],
) -> None:
    notes.write_text(SUPERSEDING)
    model(RECORD)
    turn = session_page.read_turn(narrate(worked_example, unrecorded).record)
    assert turn.superseded == {"Q7": "Q8"} and list(turn.retired) == ["agent/show/session-page/round-3/spec.html"]


def test_a_turn_that_settles_nothing_puts_a_blind_question_in_a_session_with_no_plan(
    notes: Path, worked_example: Path, unrecorded: Path, model: Callable[..., list[str]],
) -> None:
    (worked_example / "plan").unlink()
    notes.write_text("- both banks are drawn\n\n## Questions\n\n- [Q8] which bank reads better\n  - Blind: show/banks.html\n")
    model("# Which bank reads better?\n\n## Questions\n\n- [Q8] **Which bank reads better?** the ledger's look\n  - Blind: show/banks.html\n")
    assert narrate(worked_example, unrecorded).how == "written"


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
    "a question cut off from its ticket": (RECORD.replace("  - Ticket: ledger-banks D5\n", ""), "ledger-banks D5"),
    "an artefact of the notes linked in its card alone": (RECORD.replace("- [Both banks](show/banks.html): side by side", "").replace(
        "  - Ticket", "  - [Both banks](show/banks.html): side by side\n  - Ticket"), "show/banks.html"),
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


DOWN = {"exits": RuntimeError("the narrator's model exited 1: overloaded"), "hangs": subprocess.TimeoutExpired("model-runs", 100)}


@pytest.mark.parametrize("failure", DOWN.values(), ids=DOWN)
def test_notes_narrated_again_in_their_turn_replace_the_record_and_a_failure_leaves_it(
    failure: Exception, notes: Path, worked_example: Path, unrecorded: Path, model: Callable[..., list[str]], monkeypatch: pytest.MonkeyPatch,
    attended: Path,
) -> None:
    """How the agent corrects a record that misses the point."""
    model(RECORD)
    record = narrate(worked_example, unrecorded).record
    prompts = model(RECORD.replace("tests have not run", "tests pass"))
    narrate(worked_example, unrecorded)
    assert "tests pass" in record.read_text() and '<record turn="05">' not in prompts[0]
    held = record.read_text()
    model("# Q8 is left out", "# Q8 is left out")
    assert narrate(worked_example, unrecorded).how == "failed" and record.read_text() == held

    def down(system: str, prompt: str) -> str:
        raise failure

    monkeypatch.setattr(narrator, "answer", down)
    n = narrate(worked_example, unrecorded)
    assert (n.how, n.why) == ("failed", str(failure)) and record.read_text() == held
    assert logged(attended, "narrated")[-1]["why"] == str(failure)


REFUSED = {
    "no notes": (lambda n: n.unlink(), "no notes in"),
    "notes of an earlier turn, whose record stands": (lambda n: n.rename(n.with_name("04.md")), "an earlier turn's record"),
    "a question with one option": (lambda n: n.write_text(NOTES.replace("  - (b) keep it: the import still reads it\n", "")), "Q8 needs at least two"),
    "an answer to a question nobody asked": (lambda n: n.write_text(NOTES.replace("Q7: a", "Q9: a")), "Q9 is not a question"),
    "a tag an earlier turn used": (lambda n: n.write_text(NOTES.replace("[Q8]", "[Q1]")), "Q1 was already asked"),
    "a file that does not exist": (lambda n: (n.parent.parent / "show" / "banks.html").unlink(), "does not exist"),
    "a question its ticket does not ask": (lambda n: n.write_text(NOTES.replace("banks D5", "banks D6")), "asks no question D6"),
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
    assert turn.headline and turn.lead and turn.details and turn.links
    (question,) = turn.questions
    full, *rest = question.options
    assert rest and full.leads and full.gives and full.costs
    assert question.ticket and question.recap and question.links and turn.todos[0].recap and turn.todos[0].links
    session_page.check_current_forms(record)

    notes = tmp_path / "08.md"
    notes.write_text(example(narrator.HERE / "RULES.md"))
    turn = narrator.turn_from(notes, tmp_path)
    assert [(q.tag, q.ticket) for q in turn.questions] == [("Q7", "upload-retries D5")] and [t.tag for t in turn.todos] == ["A3"]
    assert set(turn.answered) == {"Q3", "Q4", "A2"} and turn.superseded == {"Q5": "Q7"} and len(turn.retired) == 1
    assert [link.path for link in turn.links] == ["agent/show/upload-retries/before-after.html"]


# ---- the command, and the model behind it -------------------------------------

RESULT = {"type": "result", "subtype": "success", "is_error": False, "session_id": "sess-1", "num_turns": 1,
          "duration_ms": 4200, "duration_api_ms": 3900, "total_cost_usd": 0.0123,
          "usage": {"input_tokens": 22, "output_tokens": 70, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}
SAID = {"the record": (RECORD, 0, "# The ledger has a second bank"), "a question": (ASKS, 3, "what still imports the first bank?"),
        "a record that does not hold": ("# Q8 is left out", 1, "The narrator's last draft:\n\n# Q8 is left out"), "nothing": (None, 1, "")}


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
    """Through model-runs, to a `claude` that streams the answer: each call a line in the run log under the narrator's site."""
    where = tmp_path / "model"
    where.mkdir()
    (where / "answer.json").write_text(json.dumps(RESULT | {"result": answered}))
    (where / "claude").write_text(f"#!/usr/bin/env bash\nprintf '%s\\0' \"$@\" > {where}/argv\ncat > {where}/stdin\n{'cat ' + str(where / 'answer.json') if answered else 'echo overloaded; exit 1'}\n")
    (where / "claude").chmod(0o755)
    done = command(worked_example, unrecorded, {
        "PATH": f"{where}{os.pathsep}{os.environ['PATH']}", "MODEL_RUNS_LOG": str(where / "runs.jsonl"), "HOME": str(tmp_path),
        "XDG_STATE_HOME": str(where / "state")})
    assert done.returncode == status, done.stderr
    assert said in done.stdout
    assert (worked_example / "turns" / "05.md").exists() == (status == 0)
    assert {json.loads(line)["site"] for line in (where / "runs.jsonl").read_text().splitlines()} == {"narrator"}
    assert f"{NOTES.strip()}\n</notes>" in (where / "stdin").read_text()
    assert narrator.INSTRUCTIONS.read_text() in (where / "argv").read_text().split("\0")
    if status == 1:
        assert ("overloaded" if answered is None else "Q8") in done.stderr
        assert str(narrator.INSTRUCTIONS) in done.stdout, "it says how to write the record by hand"


ANSWER = narrator.answer  # the real one, which the autouse stub replaces
# What each program a model runs on is, and what it prints of an answer.
PRINTS = {
    "claude-opus-5-6": ("claude", [RESULT | {"result": RECORD}]),
    "gemini-4-neon": ("agy", [{"event": "init", "conversation_id": "c-1", "init": {"model": "gemini-4-neon"}},
                              {"event": "result", "result": {"conversation_id": "c-1", "status": "SUCCESS", "response": RECORD}}]),
}


@pytest.mark.parametrize("model_named, program, events", [(m, *p) for m, p in PRINTS.items()], ids=PRINTS)
def test_the_narrators_model_is_the_one_line_that_names_it(
    model_named: str, program: str, events: list[dict], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    where = tmp_path / "model"
    where.mkdir()
    (where / "events").write_text("".join(json.dumps(e) + "\n" for e in events))
    (where / program).write_text(f"#!/usr/bin/env bash\nprintf '%s\\0' \"$@\" > {where}/argv\nprintf %s \"${{FORCE_PROMPT_CACHING_5M:-}}\" > {where}/cache\ncat > {where}/stdin\ncat {where}/events\n")
    (where / program).chmod(0o755)
    for name, value in {"PATH": f"{where}{os.pathsep}{os.environ['PATH']}", "HOME": str(tmp_path), "MODEL_RUNS_LOG": str(where / "runs.jsonl"),
                        "XDG_STATE_HOME": str(where / "state")}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(narrator, "MODEL", model_named)
    assert ANSWER("You narrate.", "the page").strip() == RECORD
    argv = (where / "argv").read_text().split("\0")
    assert argv[argv.index("--model") + 1] == model_named and argv[argv.index("--effort") + 1] == narrator.EFFORT
    assert "the page" in (where / "stdin").read_text()
    assert program != "claude" or (where / "cache").read_text() == "1", "the cache is written at the five-minute rate"


def test_the_command_says_so_where_the_session_has_no_transcript(worked_example: Path) -> None:
    done = subprocess.run([sys.executable, session_page.__file__, "narrate"], cwd=project_of(worked_example), capture_output=True, text=True,
                          timeout=60, env=os.environ | {"CLAUDE_CODE_SESSION_ID": SESSION})
    assert done.returncode == 1 and f"no transcript of {SESSION}" in done.stderr


def test_the_command_names_an_earlier_record_that_does_not_parse(notes: Path, worked_example: Path, unrecorded: Path) -> None:
    broken = worked_example / "turns" / "02.md"
    broken.write_text("no frontmatter\n")
    done = command(worked_example, unrecorded, {})
    assert done.returncode == 1 and str(broken) in done.stderr and "Traceback" not in done.stderr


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
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", "-m", "not full_path", *sys.argv[1:]]))
