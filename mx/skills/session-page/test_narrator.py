# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "hypothesis", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""The narrator's properties. Run: uv run test_narrator.py (`-m full_path` for the one that spends a model call)

The seams are `narrate` and the coin, `critic.tossed`. `narrate` is entered over the worked example in `fixtures/` with notes for its next turn: the session directory and
its transcript in, the record or the narrator's questions out. The model stands in at `model_call.answer`, the one call
that reaches it; the last checks run that call against a `claude` or an `agy` on PATH. The oracle is
agent/tickets/a-narrator-writes-the-page-record.md, and the reader of the page (`session_page.read_turn`).
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from cold_stamp import marked
import critic
import forked
import model_call
import narrator
import session_log
from trial import Toss, Trial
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
  - Kind: permission
  - Matters: little, both banks load
  - (a) delete it: 40 lines less *my pick*
  - (b) keep it: the import still reads it
  - Why: 40 lines cost more than one changed import
  - Ticket: ledger-banks D5
  - unblocks: the ledger-banks build, about an hour

## Links

- show/banks.html: both banks side by side
"""
WHY = "  - Why: 40 lines cost more than one changed import\n"
RECORD = """# The ledger has a second bank, and its tests have not run yet

## Questions

- [Q8] **Should the first bank go?** little, both banks load what the import **reads**
  - (a) Delete it *my pick*
    - Gives: 40 lines less
  - (b) Keep it
    - Gives: the import goes on reading it
  - Why: one import is cheaper to change than 40 lines are to keep
  - Ticket: ledger-banks D5
  - Unblocks: the build of the banks, about an hour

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
    (worked_example / "show" / "banks.html").write_text(marked("<p>Two banks</p>", "read"))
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

        def answer(system: str, prompt: str, **call: object) -> str:
            prompts.append(prompt)
            return left.pop(0)

        monkeypatch.setattr(model_call, "answer", answer)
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

DOWN = {"exits": RuntimeError("the narrator's model exited 1: overloaded"), "is gone": OSError("no model-runs")}
ASKS = "ASK\n- Q8: what still imports the first bank?\n"


def test_an_unclear_note_comes_back_as_a_question_and_the_answer_in_the_notes_gets_the_record(
    notes: Path, worked_example: Path, unrecorded: Path, model: Callable[..., list[str]],
) -> None:
    model(ASKS)
    n = narrate(worked_example, unrecorded)
    assert (n.how, n.text) == ("asked", f"{narrator.ASKED}\n\n- Q8: what still imports the first bank?")
    assert not n.record.exists()
    held = notes.read_text()
    assert held.startswith(NOTES) and held.endswith(f"\n\n{n.text}\n")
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


# ---- the critic ---------------------------------------------------------------

DESIGN = NOTES.replace("Kind: permission", "Kind: design").replace(
    "  - Ticket", "  - show/banks.html: both, drawn\n  - show/banks.png: the first, as a picture\n  - show/ledger.md: what the ledger holds\n  - Ticket")
MISSING = "- Merge the banks into one\n  file.\n- Do not ask: nothing imports it.\n- Three.\n- Four.\n- Five.\n- Six.\n- drop (b): you said\n  the import goes."
WEIGHED = "took the merge as (a); (b) keep it went, since nothing imports it"


def coin(gets: Callable[[str], bool]) -> Callable[[str, str, Path], Toss]:
    """The critic's coin, as it falls for a question by its tag."""
    return lambda session, tag, where: Toss(gets(tag), {"critic": "with" if gets(tag) else "without"})


@pytest.fixture
def models(monkeypatch: pytest.MonkeyPatch) -> Callable[..., dict[str, list[str]]]:
    """Have the narrator and the critic each give one answer to every call, an exception raised, and hand back the
    prompts each is given. The coin gives every question a critic, none, or the one tagged `tossed`; at None no trial runs."""

    def answers(narrates: str | Exception = RECORD, criticises: str | Exception = MISSING, tossed: bool | str | None = True) -> dict[str, list[str]]:
        prompts: dict[str, list[str]] = {"narrator": [], "critic": []}

        def answer(system: str, prompt: str, *, site: str, **call: object) -> str:
            prompts[site].append(prompt)
            said = {"narrator": narrates, "critic": criticises}[site]
            if isinstance(said, Exception):
                raise said
            return said

        monkeypatch.setattr(model_call, "answer", answer)
        monkeypatch.setattr(critic, "tossed", (lambda *asked: Toss(False)) if tossed is None else coin(lambda tag: tossed in (True, tag)))
        return prompts

    return answers


def criticism(log: Path) -> list[dict]:
    return logged(log, "critic")


def test_a_critic_reads_the_question_its_artefacts_and_the_users_words_and_the_session_weighs_what_it_names(
    notes: Path, worked_example: Path, unrecorded: Path, models: Callable[..., dict[str, list[str]]], attended: Path,
) -> None:
    notes.write_text(DESIGN)
    (worked_example / "show" / "ledger.md").write_text("Every entry since <2024>.\n")
    (worked_example / "show" / "banks.png").write_bytes(b"\x89PNG\xff")
    (worked_example / "show" / "banks.html").write_text(marked("<style>p {}</style><p>Two banks, one ledger</p>", "read"))
    prompts = models()
    n = narrate(worked_example, unrecorded)
    [seen] = prompts["critic"]
    assert "whether the first bank goes" in seen and "(b) keep it: the import still reads it" in seen
    assert "Two banks, one ledger" in seen and "since <2024>" in seen and "p {}" not in seen and "PNG" not in seen
    assert SPOKEN_AFTER["message"]["content"] in seen and "i feel like we need like a leading word" in seen, "what the user said, in every turn"
    assert "suite not run" not in seen and "<record" not in seen, "nothing else of the notes or the session"
    assert n.how == "asked" and not n.record.exists()
    held = notes.read_text()
    assert held.startswith(DESIGN) and "  - drop (b): you said the import goes.\n  - Merge the banks into one file.\n  - Do not ask: nothing imports it.\n" in held
    [ran] = criticism(attended)
    assert (ran["critic"], ran["question"], len(ran["said"]), ran["tried"]) == ("ran", "Q8", 6, {"critic": "with"}) and "(b) keep it" in ran["asked"]

    with pytest.raises(Refused, match="Q8 has nothing after `Weighed:`"):
        narrate(worked_example, unrecorded)
    notes.write_text(held.replace("- Weighed:", "- Weighed: it stands"))
    with pytest.raises(Refused, match=r"does not say what became of \(b\), which the critic would take out"):
        narrate(worked_example, unrecorded)
    weighed = held.replace("- Weighed:", f"- Weighed: {WEIGHED}")
    notes.write_text(weighed.replace("  - show/banks.html", "  - (c) merge them: one file\n  - show/banks.html"))
    with pytest.raises(Refused, match="Q8 has 3 options and had 2"):
        narrate(worked_example, unrecorded)
    notes.write_text(weighed.replace("(a) delete it: 40 lines less", "(a) merge them: one file"))
    assert narrate(worked_example, unrecorded).how == "written"
    assert len(prompts["critic"]) == 1, "a question gets one critic"
    settled = criticism(attended)[-1]
    assert (settled["critic"], settled["account"]) == ("weighed", WEIGHED) and "(a) merge them" in settled["now"]


def test_a_long_session_leaves_the_critic_the_newest_messages_each_from_its_start(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    monkeypatch.setattr(model_call, "answer", lambda system, prompt, **call: seen.append(prompt) or "- Neither.")
    monkeypatch.setattr(critic, "MESSAGE_CHARS", 30)
    monkeypatch.setattr(critic, "SAID_CHARS", 70)
    critic.read("which?", {}, ["the oldest need", "it must run offline, see " + "log " * 50, "and on one machine alone"])
    assert "it must run offline" in seen[0] and "and on one machine alone" in seen[0]
    assert "the oldest need" not in seen[0] and "log log log" not in seen[0]


def test_a_question_the_session_then_decides_itself_leaves_the_card_and_stays_in_the_log(
    notes: Path, worked_example: Path, unrecorded: Path, models: Callable[..., dict[str, list[str]]], attended: Path,
) -> None:
    notes.write_text(DESIGN)
    models("# The first bank is gone\n\n## Links\n\n- [Both banks](show/banks.html): side by side")
    narrate(worked_example, unrecorded)
    text = notes.read_text().replace("- Weighed:", "- Weighed: mine to decide, nothing imports it")
    notes.write_text(text[:text.index("## Questions")] + text[text.index("## Links"):])
    assert narrate(worked_example, unrecorded).how == "written"
    assert criticism(attended)[-1]["now"] == ""


REPLACING = DESIGN.replace("answered:\n  Q7: a", "superseded:\n  Q7: Q8")
UNCRITICISED = {
    "a permission": (NOTES, True, "permission"),
    "a fact only the user has": (NOTES.replace("Kind: permission", "Kind: fact"), True, "fact"),
    "a blind question": (NOTES.replace("  - Kind: permission\n  - Matters: little, both banks load\n  - (a) delete it: 40 lines less *my pick*\n  - (b) keep it: the import still reads it\n  - Why: 40 lines cost more than one changed import\n",
                                       "  - Blind: show/banks.html\n"), True, "blind"),
    "a design question the coin leaves out": (DESIGN, False, "coin"),
    "a design question under no trial": (DESIGN, None, "no trial"),
    "one that supersedes a question a critic read": (REPLACING, True, "criticised before"),
    "one that supersedes a question the coin left out": (REPLACING, "Q8", "coin"),
}


@pytest.mark.parametrize("asks, tossed, why", UNCRITICISED.values(), ids=UNCRITICISED)
def test_a_question_that_gets_no_critic_is_narrated_at_once_and_the_log_says_why(
    asks: str, tossed: bool | str | None, why: str, notes: Path, worked_example: Path, unrecorded: Path,
    models: Callable[..., dict[str, list[str]]], attended: Path,
) -> None:
    if why == "criticised before":
        session_log.log(SESSION, critic="ran", question="Q7", said=["Neither."])
    notes.write_text(asks)
    blind = RECORD[:RECORD.index("  - (a)")] + "  - Blind: show/banks.html\n" + RECORD[RECORD.index("  - Ticket"):]
    prompts = models(blind if why == "blind" else RECORD, tossed=tossed)
    assert narrate(worked_example, unrecorded).how == "written" and prompts["critic"] == []
    assert [(e["critic"], e["question"], e["why"]) for e in criticism(attended)[-1:]] == [("not run", "Q8", why)]
    assert criticism(attended)[-1].get("tried") == ({"critic": "without"} if why == "coin" else None), "only what the coin decided is on a side"


@pytest.mark.parametrize("failure", [*DOWN.values(), "I have no answers."], ids=[*DOWN, "names none"])
def test_a_critic_that_fails_leaves_the_turn_to_the_narrator(
    failure: Exception | str, notes: Path, worked_example: Path, unrecorded: Path, models: Callable[..., dict[str, list[str]]], attended: Path,
) -> None:
    notes.write_text(DESIGN)
    prompts = models(criticises=failure)
    assert narrate(worked_example, unrecorded).how == "written" and notes.read_text() == DESIGN
    [entry] = criticism(attended)
    assert entry["critic"] == "failed" and entry["why"] and entry["tried"] == {"critic": "with"}
    narrate(worked_example, unrecorded)
    assert len(prompts["critic"]) == 1, "a question already on the page is past its critic"


@pytest.mark.parametrize("narrates, both", [(ASKS, True), (DOWN["exits"], False)], ids=["asks", "fails"])
def test_the_critic_and_the_narrator_come_back_in_one_round(
    narrates: str | Exception, both: bool, notes: Path, worked_example: Path, unrecorded: Path, models: Callable[..., dict[str, list[str]]],
) -> None:
    notes.write_text(DESIGN)
    models(narrates)
    n = narrate(worked_example, unrecorded)
    assert n.how == "asked" and critic.HEADING in n.text and (narrator.ASKED in n.text) == both
    notes.write_text(notes.read_text().replace("- Weighed:", f"- Weighed: {WEIGHED}"))
    prompts = models()
    assert narrate(worked_example, unrecorded).how == "written" and prompts["critic"] == []


def test_a_design_question_added_in_the_second_round_gets_no_critic_and_its_line_in_the_log(
    notes: Path, worked_example: Path, unrecorded: Path, models: Callable[..., dict[str, list[str]]], attended: Path,
) -> None:
    notes.write_text(DESIGN)
    models(ASKS, tossed=False)
    assert narrate(worked_example, unrecorded).how == "asked"
    notes.write_text(notes.read_text().replace("## Links", "- [Q9] where the bank lives\n  - Kind: design\n  - Matters: yes, it is read each night\n  - (a) a file\n  - (b) a table\n  - Why: no pick, both are read once\n\n## Links", 1))
    prompts = models()
    narrate(worked_example, unrecorded)
    assert prompts["critic"] == []
    assert [(e["question"], e["why"]) for e in criticism(attended)] == [("Q8", "coin"), ("Q9", "added after the round")]


def test_a_turn_takes_at_most_20_seconds_more_for_its_critic(
    notes: Path, worked_example: Path, unrecorded: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The critic and the narrator's first call run at once, each ended within 20 seconds, so a narrator cut off there
    writes the record in the time it would have taken alone."""
    notes.write_text(DESIGN)
    monkeypatch.setattr(critic, "tossed", coin(lambda tag: True))
    together = threading.Barrier(2, timeout=120)
    limits: list[tuple[str, int]] = []
    reasons: list[str] = []

    def answer(system: str, prompt: str, *, site: str, timeout_s: int, because: str = "first", **call: object) -> str:
        limits.append((site, timeout_s + model_call.GRACE_S))
        reasons.append(because)
        if len(limits) <= 2:
            together.wait()
            raise RuntimeError(f"ran past {timeout_s}s")
        return RECORD

    monkeypatch.setattr(model_call, "answer", answer)
    assert narrate(worked_example, unrecorded).how == "written"
    assert sorted(limits[:2]) == [("critic", 20), ("narrator", 20)]
    [(site, limit)] = limits[2:]
    assert site == "narrator" and limit > 20
    assert reasons == ["first", "first", "cut-off"]


def test_a_draft_asked_for_again_says_that_the_one_before_it_failed_its_check(
    notes: Path, worked_example: Path, unrecorded: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    reasons: list[str] = []

    def answer(system: str, prompt: str, *, because: str = "first", **call: object) -> str:
        reasons.append(because)
        return RECORD if len(reasons) == 2 else RECORD.replace("## Details", "## Summary")

    monkeypatch.setattr(model_call, "answer", answer)
    assert narrate(worked_example, unrecorded).how == "written" and reasons == ["first", "checks"]


def test_a_question_keeps_the_side_the_critics_first_coin_put_it_on(tries: Callable[..., Trial], tmp_path: Path) -> None:
    """That coin was heads, a critic, where the first byte of the hash of `<session> <tag>` is even."""
    asked = [("session", f"Q{q}") for q in range(50)]
    assert not any(critic.tossed(*one, tmp_path).value for one in asked), "no trial runs"
    tries("critic", on="question", outcome="none-taken", salt="", options={"with": {"share": 0.5, "value": True}})
    assert [critic.tossed(*one, tmp_path).value for one in asked] == [hashlib.sha256(" ".join(one).encode()).digest()[0] % 2 == 0 for one in asked]


# ---- what a record holds whatever the model wrote ----------------------------

BROKEN = {
    "a section the page has none of": (RECORD.replace("## Details", "## Summary"), "unknown section 'Summary'"),
    "a question of the notes left out": (RECORD.replace(RECORD[RECORD.index("## Questions"):RECORD.index("## Links")], ""), "Q8"),
    "a to-do the notes do not have": (RECORD.replace("## Links", "## To do\n\n- [A9] **Run the suite** it has not run\n\n## Links"), "A9"),
    "the options in another order": (RECORD.replace("(a) Delete it", "(b) Delete it").replace("(b) Keep it", "(a) Keep it"), "Q8"),
    "a question cut off from its ticket": (RECORD.replace("  - Ticket: ledger-banks D5\n", ""), "ledger-banks D5"),
    "the agent's pick on the other option": (RECORD.replace(" *my pick*", "").replace("(b) Keep it", "(b) Keep it *my pick*"), "Q8"),
    "why it is the agent's pick left out": (RECORD.replace("  - Why: one import is cheaper to change than 40 lines are to keep\n", ""), "would take its pick on Q8"),
    "what an answer unblocks left out": (RECORD.replace("  - Unblocks: the build of the banks, about an hour\n", ""), "what Q8 unblocks"),
    "an artefact of the notes linked in its card alone": (RECORD.replace("- [Both banks](show/banks.html): side by side", "").replace(
        "  - Ticket", "  - [Both banks](show/banks.html): side by side\n  - Ticket"), "show/banks.html"),
    "whether the choice matters left out": (RECORD.replace(" little, both banks load what the import **reads**", ""), "whether the choice matters"),
    "a path the narrator made up": (RECORD.replace("`Bank` at", "[`Bank`](src/bank.py) at"), "src/bank.py"),
    "a pointer in words": (RECORD.replace("what the import **reads**", "see Details"), "see Details"),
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

    def down(system: str, prompt: str, **call: object) -> str:
        raise failure

    monkeypatch.setattr(model_call, "answer", down)
    n = narrate(worked_example, unrecorded)
    assert (n.how, n.why) == ("failed", str(failure)) and record.read_text() == held
    assert logged(attended, "narrated")[-1]["why"] == str(failure)


REFUSED = {
    "no notes": (lambda n: n.unlink(), "no notes in"),
    "notes of an earlier turn, whose record stands": (lambda n: n.rename(n.with_name("04.md")), "an earlier turn's record"),
    "a question with one option": (lambda n: n.write_text(NOTES.replace("  - (b) keep it: the import still reads it\n", "")), "Q8 needs at least two"),
    "an answer to a question nobody asked": (lambda n: n.write_text(NOTES.replace("Q7: a", "Q9: a")), "Q9 is not a question"),
    "a tag an earlier turn used": (lambda n: n.write_text(NOTES.replace("[Q8]", "[Q1]")), "Q1 was already asked"),
    "a question that says not whether it matters": (lambda n: n.write_text(NOTES.replace("  - Matters: little, both banks load\n", "")), "Q8 needs a `  - Matters: "),
    "a question of no kind": (lambda n: n.write_text(NOTES.replace("  - Kind: permission\n", "")), "Q8 needs a `  - Kind: <kind>` line"),
    "a permission with a pick and no reason": (lambda n: n.write_text(NOTES.replace(WHY, "")), "Q8 needs a `  - Why: "),
    "a design question that says neither a pick nor why it has none": (
        lambda n: n.write_text(DESIGN.replace(WHY, "").replace(" *my pick*", "")), "Q8 needs a `  - Why: "),
    "a question with two picks": (lambda n: n.write_text(NOTES.replace("still reads it\n", "still reads it *my pick*\n")), "Q8 marks 2 options"),
    "a file that does not exist": (lambda n: (n.parent.parent / "show" / "banks.html").unlink(), "does not exist"),
    "a page changed since its cold read": (
        lambda n: (page := n.parent.parent / "show" / "banks.html").write_text(page.read_text() + "<p>More</p>"), "cold as it stands. Run `cold-read"),
    "a question leaning on a page nobody read cold": (
        lambda n: ((n.parent.parent / "show" / "q.html").write_text("<p>Q</p>"), n.write_text(NOTES.replace("  - Kind: permission\n", "  - Kind: permission\n  - show/q.html: both\n"))),
        "q.html cold as it stands"),
    "a link to a file that holds a secret": (
        lambda n: ((n.parent.parent / "show" / ".env").touch(), n.write_text(NOTES.replace("show/banks.html", "show/.env"))), "holds a secret"),
    "a question leaning on a file that holds a secret": (
        lambda n: ((n.parent.parent / "show" / ".env").touch(), n.write_text(NOTES.replace("  - Kind: permission\n", "  - Kind: permission\n  - show/.env: the keys\n"))), "holds a secret"),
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
    assert question.why and [o.pick for o in question.options] == [True, False]
    assert question.ticket and question.recap and question.links and turn.todos[0].recap and turn.todos[0].links
    session_page.check_current_forms(record)

    notes = tmp_path / "08.md"
    notes.write_text(example(narrator.HERE / "RULES.md"))
    turn = narrator.turn_from(notes, tmp_path)
    asked = narrator.cards_of(notes.read_text())["Q7"]
    assert asked.kind == "design" and asked.matters and asked.why and asked.picks == ("a",)
    assert [(q.tag, q.ticket) for q in turn.questions] == [("Q7", "upload-retries D5")] and [t.tag for t in turn.todos] == ["A3"]
    assert set(turn.answered) == {"Q3", "Q4", "A2"} and turn.superseded == {"Q5": "Q7"}
    assert [link.path for link in turn.links] == ["agent/show/upload-retries/before-after.html"]


# ---- the command, and the model behind it -------------------------------------

ANSWER = model_call.answer  # the real one, which the autouse stub replaces
RESULT = {"type": "result", "subtype": "success", "is_error": False, "session_id": "sess-1", "num_turns": 1,
          "duration_ms": 4200, "duration_api_ms": 3900, "total_cost_usd": 0.0123,
          "usage": {"input_tokens": 22, "output_tokens": 70, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}


@pytest.fixture
def command(worked_example: Path, unrecorded: Path, monkeypatch: pytest.MonkeyPatch, in_process: Callable[..., subprocess.CompletedProcess]) -> Callable[[], tuple[int, str, str]]:
    """`session-page narrate` in the session, its transcript where its account keeps it: the exit status, and what it
    printed on stdout and on stderr."""
    transcript = session_page.account() / "projects" / "-ledger" / f"{SESSION}.jsonl"
    transcript.parent.mkdir(parents=True)
    shutil.copy(unrecorded, transcript)
    monkeypatch.chdir(project_of(worked_example))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)

    def run() -> tuple[int, str, str]:
        done = in_process(session_page.main, "narrate")
        return done.returncode, done.stdout, done.stderr

    return run


SAID = {"the record": (RECORD, 0, "# The ledger has a second bank"), "a question": (ASKS, 3, "what still imports the first bank?"),
        "a record that does not hold": ("# Q8 is left out", 1, "The narrator's last draft:\n\n# Q8 is left out")}


@pytest.mark.parametrize("answered, status, said", SAID.values(), ids=SAID)
def test_the_command_prints_the_record_or_the_questions_and_its_status_tells_which(
    answered: str, status: int, said: str, notes: Path, worked_example: Path, model: Callable[..., list[str]], command: Callable,
) -> None:
    model(answered, answered)
    code, out, err = command()
    assert (code, said in out) == (status, True), err
    assert (worked_example / "turns" / "05.md").exists() == (status == 0)
    if status == 1:
        assert "Q8" in err
        assert str(narrator.INSTRUCTIONS) in out, "it says how to write the record by hand"


@pytest.mark.starts_process
def test_the_command_says_why_no_model_wrote_the_record(
    notes: Path, worked_example: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: Callable,
) -> None:
    """Through model-runs, to a `claude` that fails: the call is a line in the run log under the narrator's site."""
    where = tmp_path / "model"
    where.mkdir()
    (where / "claude").write_text(f"#!/usr/bin/env bash\nprintf '%s\\0' \"$@\" > {where}/argv\ncat > {where}/stdin\necho overloaded; exit 1\n")
    (where / "claude").chmod(0o755)
    monkeypatch.setattr(model_call, "answer", ANSWER)
    for name, value in {"PATH": f"{where}{os.pathsep}{os.environ['PATH']}", "HOME": str(tmp_path), "MODEL_RUNS_LOG": str(where / "runs.jsonl"),
                        "XDG_STATE_HOME": str(where / "state")}.items():
        monkeypatch.setenv(name, value)
    code, out, err = command()
    assert (code, "overloaded" in err, str(narrator.INSTRUCTIONS) in out) == (1, True, True)
    assert not (worked_example / "turns" / "05.md").exists()
    logged = [json.loads(line) for line in (where / "runs.jsonl").read_text().splitlines()]
    assert {(line["site"], line["kind"], line["because"]) for line in logged} == {("narrator", "pass-on", "first")}
    assert f"{NOTES.strip()}\n</notes>" in (where / "stdin").read_text()
    argv = (where / "argv").read_text().split("\0")
    assert narrator.INSTRUCTIONS.read_text() in argv and argv[argv.index("--effort") + 1] == "low"


# What each program a model runs on is, and what it prints of an answer.
PRINTS = {
    "claude-opus-5-6": ("claude", [RESULT | {"result": RECORD}]),
    "gemini-4-neon": ("agy", [{"event": "init", "conversation_id": "c-1", "init": {"model": "gemini-4-neon"}},
                              {"event": "result", "result": {"conversation_id": "c-1", "status": "SUCCESS", "response": RECORD}}]),
}


@pytest.mark.starts_process
@pytest.mark.parametrize("model_named, program, events", [(m, *p) for m, p in PRINTS.items()], ids=PRINTS)
def test_a_sites_model_is_the_one_line_that_names_it(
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
    monkeypatch.setattr(model_call, "MODELS", {"critic": model_named})
    assert ANSWER("You narrate.", "the page", site="critic", effort="medium", timeout_s=60, because="checks").strip() == RECORD
    logged = json.loads((where / "runs.jsonl").read_text())
    assert (logged["kind"], logged["because"]) == ("check", "checks")
    argv = (where / "argv").read_text().split("\0")
    assert argv[argv.index("--model") + 1] == model_named and argv[argv.index("--effort") + 1] == "medium"
    assert "the page" in (where / "stdin").read_text()
    assert program != "claude" or (where / "cache").read_text() == "1", "the cache is written at the five-minute rate"


def test_the_command_says_what_to_do_with_a_critics_answers(notes: Path, models: Callable[..., dict[str, list[str]]], command: Callable) -> None:
    notes.write_text(DESIGN)
    asked = models(criticises="- Merge them.")
    code, out, err = command()
    assert code == 3, err
    assert "- Merge them." in out and critic.TO_WEIGH in out
    assert asked.keys() == {"narrator", "critic"}


@pytest.mark.starts_process
def test_a_model_run_that_never_ends_is_cut_off_and_its_reason_leaves_the_prompt_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The reason reaches the session and its log."""
    monkeypatch.undo()  # the stand-in for the model
    hangs = tmp_path / "model-runs"
    hangs.write_text("#!/usr/bin/env bash\nexec sleep 60\n")
    hangs.chmod(0o755)
    monkeypatch.setattr(model_call, "MODEL_RUNS", hangs)
    monkeypatch.setattr(model_call, "GRACE_S", 0)
    with pytest.raises(model_call.FAILED, match="^the critic's model was not ended within 0s$"):
        model_call.answer("You are the critic.", "Which bank?", site="critic", effort="low", timeout_s=0)


def test_the_command_says_so_where_the_session_has_no_transcript(command: Callable) -> None:
    shutil.rmtree(session_page.account() / "projects")
    code, _, err = command()
    assert code == 1 and f"no transcript of {SESSION}" in err


@pytest.mark.starts_process
@pytest.mark.usefixtures("command")
def test_the_command_names_an_earlier_record_that_does_not_parse(notes: Path, worked_example: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """In a process of its own, where the command's module is `__main__` and the error it catches is `session_page`'s."""
    broken = worked_example / "turns" / "02.md"
    broken.write_text("no frontmatter\n")
    monkeypatch.chdir(Path(session_page.__file__).parents[3])  # coverage takes the `source` of a fork from where it was forked
    done = forked.run([session_page.__file__, "narrate"], cwd=project_of(worked_example), timeout=120)
    assert done.returncode == 1 and str(broken) in done.stderr and "Traceback" not in done.stderr


LOGIN_CONFIG = os.environ.get("CLAUDE_CONFIG_DIR")
"""The Claude config dir this run started under, read before any fixture replaces it."""


@pytest.mark.starts_process
@pytest.mark.full_path
def test_the_real_critic_comes_back_and_the_real_narrator_then_writes_a_record_that_holds(
    notes: Path, worked_example: Path, unrecorded: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """Costs three or four model calls."""
    if shutil.which("claude") is None:
        pytest.skip("no claude on PATH")
    monkeypatch.undo()  # the fixtures' stand-in for the model, and their config directory, which holds no login
    if LOGIN_CONFIG is None:
        monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("MODEL_RUNS_LOG", str(tmp_path / "runs.jsonl"))
    monkeypatch.setattr(narrator.session_log, "LOG", tmp_path / "log.jsonl")
    monkeypatch.setattr(critic, "tossed", coin(lambda tag: True))
    monkeypatch.setattr(critic, "TIMEOUT_S", 120)  # on a busy machine Claude alone can take the 15 s to start
    (worked_example / "show" / "ledger.md").write_text("Two banks: one keeps the entries, one keeps the totals.\n")
    (worked_example / "show" / "banks.html").write_text(marked("<p>Two banks, one ledger</p>", "read"))
    (worked_example / "show" / "banks.png").write_bytes(b"\x89PNG")
    notes.write_text(DESIGN)
    n = narrate(worked_example, unrecorded)
    assert n.how == "asked" and critic.HEADING in n.text, n.why
    notes.write_text(notes.read_text().replace("- Weighed:", "- Weighed: (a) and (b) both stand, the user's to pick from"))
    n = narrate(worked_example, unrecorded)
    assert n.how == "written", n.why


def test_a_log_with_a_line_cut_short_keeps_no_record_from_being_written(
    notes: Path, worked_example: Path, unrecorded: Path, model: Callable[..., list[str]], attended: Path,
) -> None:
    """The log is every session's, so one line a full disk cut would stop each of them."""
    attended.write_text('{"ts": "2026-12-26T10:00:00+00:00", "session_id": "another", "ver')
    session_log.log("another", verb="render")
    session_log.log("another", verb="allow")
    model(RECORD)
    assert narrate(worked_example, unrecorded).how == "written"
    assert [entry.get("verb") for entry in session_log.entries()][:2] == ["render", "allow"]


@pytest.mark.parametrize("words", ["keep both ---", "|-\n    this\n    ---\n    or that"])
def test_an_answer_that_holds_three_dashes_reaches_the_record_whole(
    notes: Path, worked_example: Path, unrecorded: Path, model: Callable[..., list[str]], words: str,
) -> None:
    notes.write_text(NOTES.replace("Q7: a", f"Q7: {words}", 1))
    model(RECORD, RECORD)
    n = narrate(worked_example, unrecorded)
    assert n.how == "written", n.why
    assert session_page.read_turn(n.record).answered["Q7"] == ("keep both ---" if words[0] == "k" else "this\n---\nor that")


def test_a_disk_that_fills_as_the_narrator_asks_leaves_the_notes(
    notes: Path, worked_example: Path, unrecorded: Path, model: Callable[..., list[str]], full_disk: Callable[[], None],
) -> None:
    model(ASKS)
    stood = notes.read_text()
    full_disk()
    with pytest.raises(OSError):
        narrate(worked_example, unrecorded)
    assert notes.read_text() == stood



if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", "-m", "not full_path", *sys.argv[1:]]))
