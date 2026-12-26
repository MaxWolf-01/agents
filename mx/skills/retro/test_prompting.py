"""Checks for how a retro reads max's prompting (retro-reads-how-max-prompts), each rule called with values: what its two
charts count, what the prompting stage is given, what keeps a prompting finding from the report, and when a replay's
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


# ── the charts ───────────────────────────────────────────────────────────────


def test_a_week_counts_his_messages_and_holds_those_in_which_something_was_off() -> None:
    talk = [("2026-12-20T23:59:00Z", "MAX", "Q7: Wait, what"), ("2026-12-21T00:01:00Z", "MAX", "build it"),
            ("2026-12-21T09:00:00Z", "A", "wait what do you mean, I asked"), ("2026-12-21T09:01:00Z", "MAX (queued while the agent worked)", "tldr?"),
            ("2026-12-21T09:02:00Z", "MAX INTERRUPTED", ""), ("2026-12-21T09:03:00Z", "MAX", "/clear"),
            ("2026-12-21T09:04:00Z", "MAX", "Job suite ended with exit 0 after 3m: `make test`."), ("2026-12-22T09:00:00Z", "MAX", "wait for what he says")]
    weeks = prompting.charts([(SID, talk)], [], UNTIL)["weeks"]
    assert [(w["week"], w["said"], [m["text"] for m in w["off"]]) for w in weeks] == [
        ("2026-12-14", 1, ["Q7: Wait, what"]), ("2026-12-21", 3, ["tldr?"])]
    assert weeks[1]["off"] == [{"at": "2026-12-21T09:01:00Z", "session": "95b46b42", "text": "tldr?"}]


PICKUP = ("Continue from /r/agent/handoffs/x.md: first run `/p/handoff/pickup.py /r/agent/handoffs/x.md`, which prints the handoff in full, "
          "retires it and links the session pages.")


def test_the_line_a_handoff_gives_him_to_paste_is_not_his_and_what_he_writes_under_it_is() -> None:
    talk = [("2026-12-21T09:00:00Z", "MAX", PICKUP), ("2026-12-21T09:01:00Z", "MAX", f"{PICKUP}\n\nwait what, which one?"),
            ("2026-12-21T09:02:00Z", "MAX", "Continue from where you were")]
    [week] = prompting.charts([(SID, talk)], [], UNTIL)["weeks"]
    assert (week["said"], [m["text"] for m in week["off"]]) == (2, ["wait what, which one?"])
    assert prompting.conversation(SID, "/repo", talk[:1], UNTIL - prompting.READ) == ""
    text = prompting.conversation(SID, "/repo", talk, UNTIL - prompting.READ)
    assert f"[09:00] NOT HIS WORDS: {PICKUP}\n[09:01] MAX: wait what, which one?\n" in text
    assert not any("pickup.py" in his for his in prompting.HIS.findall(text)), "no finding can quote it as his"


def test_the_charts_reach_twelve_weeks_back_and_no_further_than_the_period() -> None:
    days = ("2026-09-27", "2026-09-28", "2026-12-24")
    talk = [(f"{day}T09:00:00Z", "MAX", "wait what " + "x" * 700) for day in days]
    answers = [(SID, {"at": f"{day}T09:00:00Z", "question": "Ship?", "text": "a", "took": "as it stood"}) for day in days]
    [week] = prompting.charts([(SID, talk)], answers, UNTIL)["weeks"]
    assert (week["week"], week["said"], len(week["answers"]["as it stood"])) == ("2026-09-28", 1, 1)
    assert week["off"][0]["text"].endswith("xx […]") and len(week["off"][0]["text"]) < 700
    assert prompting.charted_from(UNTIL) == datetime(2026, 9, 28, tzinfo=UTC)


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
        {"at": "2026-12-21T10:01:00Z", "question": "Question 1?", "text": "a, and quickly", "took": "added to"},
        {"at": "2026-12-21T11:00:00Z", "question": "Question 2?", "text": "b", "took": "as it stood"}]
    assert retro_collect.answered(t.entries, records[2:]) == []
    week = prompting.charts([], [(SID, a) for a in retro_collect.answered(t.entries, records)], UNTIL)["weeks"][0]
    assert {kind: [a["text"] for a in held] for kind, held in week["answers"].items()} == {
        "as it stood": ["b"], "added to": ["a, and quickly"], "none": []}


# ── what the stage reads ─────────────────────────────────────────────────────


def test_a_conversation_keeps_his_messages_and_the_agents_first_and_last_text_between_them() -> None:
    t = (Transcript(None, "/repo", datetime(2026, 12, 21, 9, tzinfo=UTC)).says("why?").answers("Looking.").answers("Still.")
         .calls("Bash", {"command": "ls"}, "x").answers("Because.").says("[Request interrupted by user]").says("ok"))
    t.add({"type": "assistant", "message": {"model": "m", "content": [{"type": "text", "text": "undated"}]}})
    del t.entries[-1]["timestamp"]
    d = retro_collect.digest_of(t.sid, ".claude", "", t.entries, {})
    assert d and [(who, text) for _, who, text in d.talk] == [
        ("MAX", "why?"), ("A", "Looking."), ("A", "Because."), ("MAX INTERRUPTED", ""), ("MAX", "ok")]
    text = prompting.conversation(SID, "/repo", d.talk, UNTIL - prompting.READ)
    assert text.startswith(f"# session {SID}\nproject: /repo\n\n## 2026-12-21\n\n[09:01] MAX: why?\n[09:02] A: Looking.\n")
    assert prompting.conversation(SID, "/repo", d.talk, UNTIL) == "", "nothing of his in it"
    later = prompting.conversation(SID, "/repo", d.talk, datetime(2026, 12, 21, 9, 3, tzinfo=UTC))
    assert "why?" not in later and "MAX: ok" in later, "a long session's days before the month stay out"


# ── what a prompting finding has to hold ─────────────────────────────────────

CONVERSATION = ("# session x\n\n## 2026-12-20\n\n[09:00] MAX: Q7: wait what\n\n## 2026-12-21\n\n"
                "[09:00] MAX: What do you mean with\nwrite the step out?\n[09:01] A: Looking into it now.\n")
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
    (("write the step out?\" (95b46b42", "write the step down?\" (95b46b42"), 'F1 quotes "What do you mean with write the step down?", which no message of his in session 95b46b42 holds'),
    (("(95b46b42, 2026-12-20)", "(95b46b42, 2026-12-21)"), 'F1 quotes "Q7: wait what", which no message of his in session 95b46b42 holds on 2026-12-21'),
    (("(95b46b42, 2026-12-20)", "(00000000, 2026-12-20)"), 'F1 quotes "Q7: wait what", which no message of his in session 00000000 holds'),
    (("- \"What do you mean with write the step out?\"", "- \"Looking into it now.\""), 'F1 quotes "Looking into it now.", which no message of his'),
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
    monkeypatch.setattr(subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, status, " YES\n", "overloaded"))
    assert replay.ask_model("system", "prompt") == answer


@pytest.mark.starts_process
@pytest.mark.full_path
def test_the_command_puts_each_side_to_the_model_and_leaves_the_verdict_in_the_run_directory(run: Path, stub: Path) -> None:
    """A stand-in `claude` answers as an agent whom the other wording gets right, and as its judge."""
    (stub / "bin/claude").write_text("""#!/usr/bin/env bash
said=$(cat)
case "$*" in
  *"You judge one reply"*) case "$said" in *IMAGES*) answer=YES;; *) answer=NO;; esac;;
  *"You are max's coding agent"*) case "$said" in *"get everything"*) answer=IMAGES;; *) answer=videos;; esac;;
esac
echo '{"type": "result", "subtype": "success", "result": "'$answer'"}'
""")
    done = subprocess.run([replay.__file__, str(run)], capture_output=True, text=True, timeout=60)
    assert (done.returncode, done.stdout) == (0, "R1: changed; as typed 0 of 5, the other way 5 of 5\n"), done.stderr
    assert json.loads((run / "prompting/replayed.json").read_text())["R1"]["verdict"] == "changed"
