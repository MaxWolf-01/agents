"""Checks for how a retro reads max's prompting (retro-reads-how-max-prompts), each rule called with values: what the
page's part on it draws, what the prompting stage is given, what keeps a prompting finding from the report, and when a replay's
verdict lets advice through. The oracles are the ticket's decisions and sessions written by hand.
Run: make test, or pytest on this file with tyro, pyyaml and markdown-it-py[linkify].
"""

import json
import runpy
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import prompting
import replay
import retro_collect
from retro_checks import Transcript

UNTIL = datetime(2026, 12, 23, 12, tzinfo=UTC)  # a Wednesday
SID = "95b46b42-1111-2222-3333-444455556666"


# ── his messages ─────────────────────────────────────────────────────────────


def test_each_message_of_his_comes_with_what_stood_before_it_and_the_four_turns_after() -> None:
    talk = [("2026-12-20T23:59:00Z", "USER", "too old"), ("2026-12-21T09:00:00Z", "A", "x" * 800 + " Shall I?"),
            ("2026-12-21T09:01:00Z", "USER (queued while the agent worked)", "yes"), ("2026-12-21T09:02:00Z", "USER INTERRUPTED", ""),
            ("2026-12-21T09:03:00Z", "USER", "/clear"), ("2026-12-21T09:04:00Z", "USER", "Job suite ended with exit 0 after 3m: `make test`."),
            ("2026-12-21T09:05:00Z", "A", "Done. " + "y" * 400), ("2026-12-21T09:06:00Z", "USER", "good")]
    first, last = prompting.messages(SID, talk, datetime(2026, 12, 21, tzinfo=UTC))
    assert (first["at"], first["session"], first["text"]) == ("2026-12-21T09:01:00Z", SID, "yes")
    assert first["before"].endswith("x Shall I?") and len(first["before"]) == 700
    assert first["after"].splitlines() == ["USER: /clear", "USER: Job suite ended with exit 0 after 3m: `make test`.", "AGENT: Done. " + "y" * 294]
    assert (last["text"], last["after"]) == ("good", "")


PICKUP = ("Continue from /r/agent/handoffs/x.md: first run `/p/handoff/pickup.py /r/agent/handoffs/x.md`, which prints the handoff in full, "
          "retires it and links the session pages.")


def test_the_line_a_handoff_gives_him_to_paste_is_not_his_and_what_he_writes_under_it_is() -> None:
    talk = [("2026-12-21T09:00:00Z", "USER", PICKUP), ("2026-12-21T09:01:00Z", "USER", f"{PICKUP}\n\nwait what, which one?"),
            ("2026-12-21T09:02:00Z", "USER", "Continue from where you were")]
    assert [m["text"] for m in prompting.messages(SID, talk, UNTIL - prompting.READ)] == ["wait what, which one?", "Continue from where you were"]
    assert prompting.conversation(SID, "/repo", talk[:1], UNTIL - prompting.READ) == ""
    text = prompting.conversation(SID, "/repo", talk, UNTIL - prompting.READ)
    assert f"[09:00] NOT THE USER'S WORDS: {PICKUP}\n[09:01] USER: wait what, which one?\n" in text
    assert not any("pickup.py" in his for his in prompting.THEIRS.findall(text)), "no finding can quote it as his"


@pytest.mark.parametrize(("typed", "recorded", "kind"), [
    ("a", "", "as it stood"), ("(b).", "", "as it stood"), ("a, but keep the old path", "", "added to"),
    ("a better way?", "", "none"), ("wait what", "a, my call", "none"), ("A", "", "as it stood"), ("a but keep the old path", "", "added to"), ("a and b", "", "added to"), ("the first one", "a, with 8 batches", "added to"),
    ("", "a", "as it stood"), ("c", "", "none"), ("", "none of the four", "none"),
])
def test_an_answer_took_an_option_as_it_stood_took_one_and_said_more_or_took_none(typed: str, recorded: str, kind: str) -> None:
    assert prompting.took(typed, recorded, ["a", "b"]) == kind


def record(directory: Path, number: int, front: str, body: str) -> Path:
    path = directory / f"turns/{number:02d}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\ndate: 2026-12-21\n{front}---\n\n# A turn\n\n{body}")
    return path


def test_each_answered_question_with_options_is_read_from_his_line_or_else_from_the_record(tmp_path: Path) -> None:
    """Q1 is typed and Q2 dictated; Q3 is blind, its options on a page of its own, Q4 waits, the agent withdrew Q5, and a record that does not parse is passed over."""
    options = "  - (a) Yes\n  - (b) No\n"
    records = [record(tmp_path, 1, "written: 2026-12-21T09:00:00Z\n", "## Questions\n\n" + "".join(
                   f"- [Q{n}] **Question {n}?**\n{options if n != 3 else '  - Blind: show/test.html' + chr(10)}" for n in (1, 2, 3, 4, 5))),
               record(tmp_path, 2, "written: 2026-12-21T11:00:00Z\nanswered:\n  Q2: b\n  Q3: later\n  Q5: withdrawn; it was the agent's to settle\n", "Done.\n"),
               record(tmp_path, 3, "nonsense: 1\n", "Done.\n")]
    t = Transcript(None, "/repo", datetime(2026, 12, 21, 8, tzinfo=UTC)).says("Q1: b")  # before it was asked
    t.at = datetime(2026, 12, 21, 10, tzinfo=UTC)
    t.says("Q1: a, and quickly")
    assert retro_collect.answered(t.entries, records) == [
        {"at": "2026-12-21T10:01:00Z", "question": "Question 1?", "text": "a, and quickly", "typed": True, "took": "added to"},
        {"at": "2026-12-21T11:00:00Z", "question": "Question 2?", "text": "b", "typed": False, "took": "as it stood"}]
    assert retro_collect.answered(t.entries, records[2:]) == []


# ── the part of the page ─────────────────────────────────────────────────────


def one(n: int, day: str = "2026-12-21", text: str = "", **said: object) -> dict:
    """A message as the small model sorted it; a plain one where nothing else is said."""
    return {"at": f"{day}T09:{n:02d}:00Z", "session": SID, "text": text or f"message number {n}", "before": "", "after": "",
            "does": ["asks"], "level": "detail", "mood": "neutral", "steer": "none", "again": False, **said}


MONTH = [*(one(n, "2026-12-14") for n in range(19)),  # a week too thin for a bar
         one(0, text="wait what the fuck", mood="annoyed", does=["corrects", "asks"], steer="better"),
         one(1, text="why is it slow again", mood="angry", again=True, steer="better"),
         one(2, text="here is the log you wanted", does=["supplies"]), one(3, text="here is my face", does=["supplies"]),
         one(4, text="the shape should be flat", level="design", steer="same"), *(one(n) for n in range(5, 25))]
GROUPS = {"annoyed": {"groups": [{"name": "it was slow", "ids": [1], "best": 1}], "no_case": [0]},
          "supplies": {"groups": [{"name": "a face, his alone", "ids": [1], "best": 1, "fetchable": False},
                                  {"name": "a log, fetchable", "ids": [0], "best": 0, "fetchable": True}], "no_case": []},
          "again": {"groups": [{"name": "that it is slow", "ids": [0], "best": 0}], "no_case": []}}
ANSWERS = [{"at": f"2026-12-21T1{n}:00:00Z", "session": SID, "question": "Ship?", "text": f"answer {n}", "typed": False, "took": took}
           for n, took in enumerate(["none", "none", "as it stood", "added to", "as it stood"])]


def drawn() -> dict:
    again = {19: MONTH[19] | {"level": "design", "does": ["corrects"]}, 23: MONTH[23], 24: MONTH[24] | {"mood": "annoyed", "does": ["go"]}}
    return prompting.month(MONTH, ANSWERS, again, {23: {"guess": "Make it round.", "hit": "no"}}, GROUPS, unread=2)


def test_a_week_has_a_bar_per_chart_that_opens_the_messages_it_counts_unless_it_is_too_thin() -> None:
    part = drawn()
    assert (part["messages"], part["unread"], part["from"], part["to"], part["weeks"]) == (44, 2, "2026-12-14", "2026-12-21", ["2026-12-21"])
    bars = {chart["key"]: chart["bars"][0] for chart in part["small"]}
    assert {key: (bar["value"], bar["of"], len(bar["opens"])) for key, bar in bars.items()} == {
        "annoyed": (8.0, 25, 2), "swearing": (4.0, 25, 1), "pleased": (0.0, 25, 0), "words": (3, 25, 5), "off": (4.0, 25, 1), "none": (40.0, 5, 2)}
    assert bars["none"]["opens"][0] == {"at": "2026-12-21T10:00:00Z", "session": "95b46b42", "text": "answer 0", "question": "Ship?", "typed": False}
    assert prompting.month(MONTH, ANSWERS[:4], {}, {}, {})["small"][-1]["bars"] == [None], "four answers are too few"


def test_a_line_counts_its_messages_and_shows_one_both_readers_sorted_alike() -> None:
    part = drawn()
    assert {line["key"]: line["n"] for line in part["does"]}["asks"] == 42 and part["does"][0]["key"] == "asks"
    assert {line["key"]: line["n"] for line in part["steer"]} == {"better": 2, "same": 1, "worse": 0, "unclear": 0}
    assert {line["key"]: line["example"] and line["example"]["text"] for line in part["level"]} == {
        "detail": "message number 5", "design": "the shape should be flat", "intent": None}
    assert part["guessed"][0]["n"] == 1 and part["guessed"][0]["example"]["guess"] == "Make it round."
    assert part["agree"] == {"of": 3, "mood": 67, "does": 67, "steer": 100, "level": 67}


def test_a_message_that_is_no_case_is_in_no_group() -> None:
    assert [(g["name"], g["n"], g["example"]["text"]) for g in drawn()["groups"]["annoyed"]] == [("it was slow", 1, "why is it slow again")]


def section(title: str) -> str:
    return prompting.evidence(drawn()).split(f"## {title}\n")[1].split("\n## ")[0]


@pytest.mark.parametrize(("title", "holds"), [
    ("What set the user off", ["Of 3 messages sorted twice, both readers marked 1 so, and one alone 1.", "|  | all | 2026-12-14 | 2026-12-21 |", "| messages read | 44 | 19 | 25 |",
                          "| annoyed or angry | 2 | 0 | 2 |", "| it was slow | 1 | 0 | 1 |", 'it was slow:\n\n- "why is it slow again" (95b46b42, 2026-12-21)']),
    ("What the user had to bring", ["| a face, his alone | 1 | 0 | 1 |", "| a log, fetchable | 1 | 0 | 1 |", '- "here is the log you wanted" (']),
    ("What the user had to say again", ["| said before, or a rule the agent had | 1 | 0 | 1 |", 'that it is slow:\n\n- "why is it slow again" (']),
    ("What became of the user's steering", ["the same of it in 100 % of 3 messages", "| steering messages | 3 | 0 | 3 |", "| nothing changed | 1 | 0 | 1 |", '- "the shape should be flat" (']),
    ("Whether an agent could have guessed it", ["| no, something else | 1 | 0 | 1 |", '(95b46b42, 2026-12-21); an agent guessed: "Make it round."']),
    ("What the user's messages do", ["the same of it in 67 % of 3 messages", "| ask for facts, evidence or more detail | 42 | 19 | 23 |", *(f'- "{text}" (' for text in ("the shape should be flat", "message number 24", "message number 23"))]),
    ("At which level the user talks", ["the same of it in 67 % of 3 messages", "| the shape or approach | 1 | 0 | 1 |", '- "the shape should be flat" (']),
    ("The rest, by week", ["| Swearing |  | - | 4 % of 25 |", "| Took none of the options offered |  | - | 40 % of 5 |", '- "answer 1" (95b46b42, 2026-12-21), to the question "Ship?"']),
])
def test_the_later_stages_get_every_reading_with_its_weeks_its_agreement_and_cases(title: str, holds: list[str]) -> None:
    assert [one for one in holds if one not in section(title)] == [], section(title)
    assert "2 more could not be read" in prompting.evidence(drawn())


def test_a_group_shows_its_clearest_case_and_then_its_newest() -> None:
    """Conversations come one after another, so a later message can stand before an earlier one."""
    month = [one(n, f"2026-12-{day}", mood="annoyed") for n, day in enumerate((22, 24, 21, 23, 14, 15, 16))]
    [group] = prompting.month(month, [], {}, {}, {"annoyed": {"groups": [{"name": "slow", "ids": list(range(7)), "best": 4}], "no_case": []}})["groups"]["annoyed"]
    assert [q["at"][8:10] for q in group["cases"]] == ["14", "24", "23", "22", "21"]


def test_a_month_without_a_message_draws_nothing_and_says_so_to_the_later_stages() -> None:
    empty = prompting.month([], [], {}, {}, {})
    assert (empty["messages"], empty["weeks"], empty["agree"]) == (0, [], {})
    assert prompting.evidence(empty) == "# The user wrote no message in the month\n" and prompting.misquoted({prompting.CHARTS: json.dumps(empty)}.get) == []


@pytest.mark.parametrize("pasted", ["here is the log:\n[09:12] server started\n[09:13] it crashed", "my notes:\n## 2026-12-20\nit crashed"])
def test_a_quote_on_the_page_that_no_message_of_his_holds_is_named_and_a_pasted_log_is_his(pasted: str) -> None:
    month = [*MONTH, one(30, text=pasted, does=["supplies"], mood="annoyed")]
    held = prompting.conversation(SID, "/repo", [(m["at"], "USER", m["text"]) for m in month], UNTIL - prompting.READ)
    files = {prompting.CHARTS: json.dumps(prompting.month(month, ANSWERS, {}, {}, GROUPS)), f"prompting/{SID}.md": held,
             prompting.BATCHES: json.dumps([{"name": "month-01", "digests": [f"prompting/{SID}.md"]}])}
    assert prompting.misquoted(files.get) == [], "an answer read from the page's record is not looked for among his messages"
    [wrong] = set(prompting.misquoted((files | {f"prompting/{SID}.md": held.replace("here is my face", "here is my hand")}).get))
    assert wrong == 'the page quotes "here is my face", which no message of the user\'s in session 95b46b42 holds on 2026-12-21'


# ── what the stage reads ─────────────────────────────────────────────────────


def test_a_conversation_keeps_his_messages_and_the_agents_first_and_last_text_between_them() -> None:
    t = (Transcript(None, "/repo", datetime(2026, 12, 21, 9, tzinfo=UTC)).says("why?").answers("Looking.").answers("Still.")
         .calls("Bash", {"command": "ls"}, "x").answers("Because.").says("[Request interrupted by user]").says("ok"))
    t.add({"type": "assistant", "message": {"model": "m", "content": [{"type": "text", "text": "undated"}]}})
    del t.entries[-1]["timestamp"]
    d = retro_collect.digest_of(t.sid, ".claude", "", t.entries, {})
    assert d and [(who, text) for _, who, text in d.talk] == [
        ("USER", "why?"), ("A", "Looking."), ("A", "Because."), ("USER INTERRUPTED", ""), ("USER", "ok")]
    text = prompting.conversation(SID, "/repo", d.talk, UNTIL - prompting.READ)
    assert text.startswith(f"# session {SID}\nproject: /repo\n\n## 2026-12-21\n\n[09:01] USER: why?\n[09:02] A: Looking.\n")
    assert prompting.conversation(SID, "/repo", d.talk, UNTIL) == "", "nothing of his in it"
    later = prompting.conversation(SID, "/repo", d.talk, datetime(2026, 12, 21, 9, 3, tzinfo=UTC))
    assert "why?" not in later and "USER: ok" in later, "a long session's days before the month stay out"


# ── what a prompting finding has to hold ─────────────────────────────────────

CONVERSATION = ("# session x\n\n## 2026-12-20\n\n[09:00] USER: Q7: wait what\n\n## 2026-12-21\n\n"
                "[09:00] USER: What do you mean with\nwrite the step out?\n[09:01] A: Looking into it now.\n")
FINDING = """### F{n} One word after "wait what" gets you out

**Took longer**

> Q7: wait what

**Went straight**

> What do you mean with write the step out?

#### Evidence and references

- **Lens**: prompting
- **State**: live
- **Evidence**:
  - "Q7: wait what" (95b46b42, 2026-12-20)
  - "What do you mean with write the step out?" (95b46b42, 2026-12-21)
- **Replay**: R1, 0 of 5 as typed, 5 of 5 the other way
"""


def found(*entries: str, verdict: str = "changed") -> list[str]:
    files = {"report.md": "# R\n\nRun x\n\n## Findings and candidates\n\n" + "\n".join(entries),
             f"prompting/{SID}.md": CONVERSATION, prompting.REPLAYED: json.dumps({"R1": {"verdict": verdict}}),
             prompting.BATCHES: json.dumps([{"name": "month-01", "digests": [f"prompting/{SID}.md"]}])}
    return prompting.problems(files.get, "report.md")


ONE = FINDING.format(n=1)


def test_a_finding_whose_quotes_stand_in_their_sessions_and_whose_replay_changed_something_passes() -> None:
    assert found(ONE) == []
    assert found(ONE.replace("R1, 0 of 5 as typed, 5 of 5 the other way", "a reading, no reply shows whether he understood")) == []
    assert found("### F2 Slow\n\n- **Lens**: max\n- **Evidence**: \"made up\" (00000000, 2026-12-20)\n") == [], "another lens's is not its own"
    assert prompting.problems({}.get, "report.md") == []


@pytest.mark.parametrize(("change", "says"), [
    (("write the step out?\" (95b46b42", "write the step down?\" (95b46b42"), 'F1 quotes "What do you mean with write the step down?", which no message of the user\'s in session 95b46b42 holds'),
    (("(95b46b42, 2026-12-20)", "(95b46b42, 2026-12-21)"), 'F1 quotes "Q7: wait what", which no message of the user\'s in session 95b46b42 holds on 2026-12-21'),
    (("(95b46b42, 2026-12-20)", "(00000000, 2026-12-20)"), 'F1 quotes "Q7: wait what", which no message of the user\'s in session 00000000 holds'),
    (("- \"What do you mean with write the step out?\"", "- \"Looking into it now.\""), 'F1 quotes "Looking into it now.", which no message of the user\'s'),
    (("> Q7: wait what", "> Q7: wait, what"), 'F1 quotes "Q7: wait, what" above its evidence'),
    (("One word after \"wait what\"", "One word after “wdym”"), 'F1 quotes "wdym" above its evidence'),
    (("  - \"Q7: wait what\" (95b46b42, 2026-12-20)\n", ""), "F1 has fewer than two evidence lines"),
    (("R1, 0", "R2, 0"), "F1 rests on R2, whose verdict is: no result"),
    (("R1, 0", "sure, 0"), "F1's Replay names neither"),
])
def test_a_finding_that_quotes_or_rests_on_what_is_not_there_is_named(change: tuple[str, str], says: str) -> None:
    assert ONE.count(change[0]) == 1
    assert any(p.startswith(says) for p in found(ONE.replace(*change))), found(ONE.replace(*change))


def test_advice_whose_replay_changed_nothing_and_a_fifth_finding_are_held_back() -> None:
    assert found(ONE, verdict="no difference") == ["F1 rests on R1, whose verdict is: no difference"]
    assert found(*(FINDING.format(n=n) for n in range(1, 5))) == []
    assert found(*(FINDING.format(n=n) for n in range(1, 6))) == ["5 prompting findings, and a report holds 4 at most"]


# ── the replay ───────────────────────────────────────────────────────────────

CASE = {"before": "An album holds images and videos.", "typed": "get all vids", "other": "get everything", "wanted": "the images are downloaded too"}


def test_a_replay_asks_each_way_alike_and_its_judge_sees_the_reply_and_the_statement_alone() -> None:
    asked: list[tuple[str, str]] = []

    def ask(system: str, prompt: str) -> str:
        asked.append((system, prompt))
        if system == replay.JUDGE:
            return "Yes." if "IMAGES TOO" in prompt else "no"
        return "IMAGES TOO" if "everything" in prompt or "say what a limit drops" in system else "videos"

    ruled = CASE | {"other": "", "rule": "say what a limit drops"}
    got = replay.replay([CASE, ruled], ask)
    assert (got["verdict"], got["typed"], got["other"]) == ("changed", [0, 10], [10, 10])
    judged = [prompt for system, prompt in asked if system == replay.JUDGE]
    assert len(judged) == 20 and not any("get all vids" in p or "say what a limit drops" in p for p in judged)
    assert sum("get all vids" in p for s, p in asked if "standing" not in s) == 10, "the rule stands on the other side alone"


@pytest.mark.parametrize(("typed", "other", "verdict"), [
    (0, 5, "changed"), (0, 1, "no difference"), (5, 5, "no difference"), (5, 0, "no difference"), (2, 3, "no difference")])
def test_only_a_difference_beyond_chance_and_for_the_better_counts(typed: int, other: int, verdict: str) -> None:
    assert replay.verdict([n < typed for n in range(5)], [n < other for n in range(5)], 5) == verdict


@pytest.mark.parametrize(("came", "verdict"), [(2, "failed"), (3, "changed")])
def test_a_side_with_fewer_than_half_its_replies_judged_gives_no_verdict(came: int, verdict: str) -> None:
    assert replay.verdict([False] * came, [True] * 5, 5) == verdict
    assert replay.verdict([False] * 5, [True] * came, 5) == verdict


@pytest.fixture
def run(tmp_path: Path) -> Path:
    (tmp_path / "prompting").mkdir()
    (tmp_path / "prompting/replays.json").write_text(json.dumps([{"id": "R1", "cases": [CASE]}]))
    return tmp_path


def test_a_replay_that_got_no_answers_fails_and_is_run_again_and_one_with_a_verdict_is_not(
        run: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    assert replay.run_replays(run, lambda system, prompt: "") == 1
    assert replay.run_replays(run, lambda system, prompt: "NO") == 0
    capsys.readouterr()
    monkeypatch.setattr(sys, "argv", ["replay.py", str(run)])
    with pytest.raises(SystemExit) as ended:  # the real model would be asked here
        runpy.run_path(replay.__file__, run_name="__main__")
    assert ended.value.code == 0 and capsys.readouterr().out == "R1: no difference; as typed 0 of 5, the other way 0 of 5\n"


@pytest.mark.parametrize(("replays", "says"), [
    ([{"id": "R1", "cases": []}], "R1 needs an id and one to 3 cases"),
    ([{"cases": [CASE]}], "a replay needs an id"),
    ([{"id": "R1", "cases": [CASE | {"wanted": ""}]}], "a case of R1 lacks wanted"),
    ([{"id": "R1", "cases": [CASE | {"rule": "x"}]}], "a case of R1 needs either `other` or `rule`"),
])
def test_a_malformed_replay_is_refused_by_name_before_any_model_is_asked(run: Path, replays: list[dict], says: str) -> None:
    (run / "prompting/replays.json").write_text(json.dumps(replays))
    with pytest.raises(SystemExit) as refused:
        replay.run_replays(run, lambda system, prompt: pytest.fail("asked"))
    assert str(refused.value.code).startswith(says)


@pytest.mark.parametrize(("status", "answer"), [(0, "YES"), (1, "")])
def test_a_model_run_that_failed_is_no_answer(monkeypatch: pytest.MonkeyPatch, status: int, answer: str) -> None:
    ran = []
    monkeypatch.setattr(subprocess, "run", lambda command, **_: ran.append(command) or subprocess.CompletedProcess(command, status, " YES\n", "overloaded"))
    assert replay.ask_model("system", "prompt") == answer
    assert "--kind understand --because first" in " ".join(ran[0])


@pytest.mark.starts_process
@pytest.mark.full_path
def test_the_command_puts_each_side_to_the_model_and_leaves_the_verdict_in_the_run_directory(run: Path, stub: Path) -> None:
    """A stand-in `claude` answers as an agent whom the other wording gets right, and as its judge."""
    (stub / "bin/claude").write_text("""#!/usr/bin/env bash
said=$(cat)
case "$*" in
  *"You judge one reply"*) case "$said" in *IMAGES*) answer=YES;; *) answer=NO;; esac;;
  *"You are the user's coding agent"*) case "$said" in *"get everything"*) answer=IMAGES;; *) answer=videos;; esac;;
esac
echo '{"type": "result", "subtype": "success", "result": "'$answer'"}'
""")
    done = subprocess.run([replay.__file__, str(run)], capture_output=True, text=True, timeout=120)
    assert (done.returncode, done.stdout) == (0, "R1: changed; as typed 0 of 5, the other way 5 of 5\n"), done.stderr
    assert json.loads((run / "prompting/replayed.json").read_text())["R1"]["verdict"] == "changed"
