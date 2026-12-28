"""Checks for the retro's collect stage, at the seam "The collect script's output"
(retro-semi-automated): which sessions it digests, what each digest keeps, and which commits, tickets,
merges and repos count for the period.
Run: make test, or pytest on this file with hypothesis, pyyaml and markdown-it-py[linkify].

Each rule is called with values: a session's transcript entries, git's rows, a repo held in memory. What
a home's files, the digest cache and git hand those rules is held by a few checks on a scratch directory.
The transcripts are synthetic, in the shape Claude Code writes, and the oracle is their own
content: max's messages appear verbatim, tool output does not, and only commits after the
period's start are collected. The older sample's draw is held as a property of any set of digests.
"""

import json
import multiprocessing.forkserver
import multiprocessing.resource_tracker
import os
import random
import re
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

import retro_collect
from history import InMemory
from retro_checks import SINCE, Transcript, git, ticket
from retro_collect import Digest, Worked

UNTIL = datetime(2026, 10, 12, tzinfo=UTC)
TEMPORARY = retro_collect.TEMPORARY  # as a run has it; conftest.py empties it for the checks
DAY = timedelta(days=1)


@pytest.fixture(scope="module", autouse=True)
def process_pool_helpers() -> None:
    """The forkserver and resource tracker a process pool starts, which stay for the life of the process that
    started them, here this one: started before the checks, so none of them reads as a check's leftover."""
    multiprocessing.forkserver.ensure_running()
    multiprocessing.resource_tracker.ensure_running()


def collect(tmp_path: Path, since: datetime = SINCE, until: datetime = UNTIL, **given: list[Path]) -> Path:
    """What a collect writes of the sessions one home holds."""
    run = tmp_path / "data" / "runs" / "1"
    retro_collect.collect_sessions(since, until, run, tmp_path / "data" / "cache", given.pop("homes", [tmp_path / ".claude"]), [], sample_seed=0, **given)
    return run


def session(cwd: str = "/home/u/repos/agents", start: datetime = SINCE + DAY) -> Transcript:
    return Transcript(None, cwd, start)


def digest(t: Transcript, records: dict[str, str] | None = None) -> Digest:
    found = retro_collect.digest_of(t.sid, ".claude", "", t.entries, records or {})
    assert found
    return found


def everything(run: Path) -> str:
    return "\n".join(p.read_text() for p in sorted(run.rglob("*")) if p.is_file())


@pytest.fixture
def projects(tmp_path: Path) -> Path:
    return tmp_path / ".claude" / "projects"


def test_a_digest_keeps_maxs_messages_verbatim_and_no_tool_output() -> None:
    message = "why did the suite take 20 min?\n\n- `make test` ran *everything*\n- again & again <sigh>"
    long_error = "Traceback (most recent call last):\n" + "  frame\n" * 900 + "AssertionError: boom"
    pasted = "line of a log\n" * 400
    written = "a paragraph of the file\n" * 600
    t = (session()
         .says(message)
         .answers("I'll check the suite's timings first.")
         .calls("Bash", {"command": "make test", "description": "run the suite"}, "TOOL-OUTPUT-MARKER 1109 s")
         .calls("Write", {"file_path": "/home/u/repos/agents/big.md", "content": written}, "File created")
         .calls("Bash", {"command": "pytest -x"}, long_error, error=True)
         .calls("Bash", {"command": "rm x"}, "rm: cannot remove 'x': Permission denied", error=True)
         .calls("Bash", {"command": "rm -rf build"}, "Permission to use Bash has been denied.", error=True, denial="user-rejected")
         .calls("mcp__browser__screenshot", {}, [{"type": "text", "text": "the page did not load"}, {"type": "image"}], error=True)
         .says(f"look at this <pasted_content id=\"1\">{pasted}</pasted_content> please")
         .says('and this <pasted_content id="2">a short traceback</pasted_content> too'))

    digested = digest(t).text

    assert f"USER: {message}" in digested
    assert "I'll check the suite's timings first." in digested
    assert '"command": "make test", "description": "run the suite"' in digested
    assert long_error in digested
    assert json.dumps(written) in digested
    assert "! DENIED Bash" in digested and "Permission to use Bash has been denied." in digested
    assert "! ERROR Bash: rm: cannot remove 'x': Permission denied" in digested
    assert "look at this line of a log" in digested and "chars clipped" in digested and pasted.strip() not in digested
    assert "USER: and this a short traceback too" in digested
    assert "! ERROR mcp__browser__screenshot: the page did not load" in digested
    assert "TOOL-OUTPUT-MARKER" not in digested


def test_a_digest_marks_the_calls_the_auto_mode_classifier_allowed_and_names_the_ones_it_blocked(
        tmp_path: Path, projects: Path) -> None:
    """Read from a home, whose adapter tells a classifier's decision and another session's message."""
    # The permissionDecision shapes Claude Code 2.1.305 writes on a tool result's entry.
    by_classifier = {"decision": "accept", "source": "config", "reasonType": "classifier"}
    by_rule = {"decision": "accept", "source": "config", "reasonType": "rule"}
    blocked = "Permission for this action was denied by the Claude Code auto mode classifier. Reason: [Git Destructive]."
    t = (Transcript(projects, "/home/u/repos/agents", SINCE + timedelta(days=1)).says("clean up the branch")
         .calls("Bash", {"command": "git reset --hard origin/main"}, "HEAD is now at 1a2b3c", decision=by_classifier)
         .calls("Read", {"file_path": "/home/u/repos/agents/README.md"}, "readme", decision=by_rule)
         .calls("Bash", {"command": "git push --force"}, blocked, error=True, denial="automode-blocked",
                decision={"decision": "reject", "source": "config", "reasonType": "classifier"})
         .says("no, that threw away my edits"))

    digest = (collect(tmp_path) / "sessions" / f"{t.sid}.md").read_text()

    assert '→ Bash [classifier allowed] {"command": "git reset --hard origin/main"}' in digest
    assert '→ Read {"file_path": "/home/u/repos/agents/README.md"}' in digest
    assert '→ Bash {"command": "git push --force"}' in digest
    assert f"! DENIED Bash (automode-blocked): {blocked}" in digest
    assert digest.count("[classifier allowed]") == 1


def test_a_digest_marks_what_max_did_to_a_turn_and_what_the_harness_did_to_it(tmp_path: Path, projects: Path) -> None:
    t = Transcript(projects, "/home/u/repos/agents", SINCE + timedelta(days=1)).says("hello").answers("Hi.")
    t.says("build the parser")
    before_it = t.entries[-1]["parentUuid"]
    t.answers("Building the lexer first.").says("parse dates too", parent=before_it)
    t.says("[Request interrupted by user]")
    t.add({"type": "attachment", "attachment": {"type": "queued_command", "prompt": "and the docs", "commandMode": "prompt"}})
    t.add({"type": "attachment", "attachment": {"type": "hook_additional_context", "content": ["run make check first"]}})
    t.add({"type": "system", "subtype": "stop_hook_summary", "preventedContinuation": True, "stopReason": "tests fail"})
    t.add({"type": "system", "subtype": "api_error", "error": "overloaded"})
    t.add({"type": "system", "subtype": "compact_boundary"})
    t.add({"type": "system", "subtype": "turn_duration", "durationMs": 252_000})
    # Another session's message, in the shape Claude Code 2.1.331 writes it: a meta line with an origin.
    t.add({"type": "user", "isMeta": True, "origin": {"kind": "peer", "name": "hypervisor"},
           "message": {"role": "user", "content": "Another Claude session sent a message:\n"
                                                  "<cross-session-message from-name=\"hypervisor\">PEER-MARKER</cross-session-message>"}})

    peer = '<cross-session-message from-name="hypervisor">PEER-MARKER</cross-session-message>'
    t.add({"type": "attachment", "attachment": {"type": "queued_command", "prompt": peer, "commandMode": "prompt"}})
    t.says("<bash-input>ls SHELL-MARKER</bash-input>")
    t.says("what does this mean: <cross-session-message>QUOTED</cross-session-message>")

    digest = (collect(tmp_path) / "sessions" / f"{t.sid}.md").read_text()

    assert "USER: build the parser" in digest
    assert "USER: what does this mean: <cross-session-message>QUOTED" in digest
    assert "USER REWOUND and re-sent (the agent's turn after the first send was abandoned): parse dates too" in digest
    for marker in ("USER INTERRUPTED", "USER (queued while the agent worked): and the docs", "! HOOK → agent: run make check first",
                   "! STOP HOOK blocked: tests fail", '! API ERROR "overloaded"', "(context compacted)", "(turn took 4m12s)"):
        assert marker in digest, marker
    assert "PEER-MARKER" not in digest, "another session's message is no message of max's"
    assert "SHELL-MARKER" not in digest, "a command max ran in the terminal himself is no message"
    assert "5 messages of the user's" in digest, "hello, build the parser, parse dates too, and the docs, the quoted one"


def test_another_sessions_message_is_none_of_maxs_wherever_an_adapter_says_it_came_from_one() -> None:
    t = session().says("go on").add({"type": "user", "peers": [{"name": "", "text": "PEER-MARKER"}],
                                     "message": {"role": "user", "content": "PEER-MARKER"}})
    assert "PEER-MARKER" not in digest(t).text and digest(t).messages == 1


def test_a_command_claude_code_runs_itself_is_no_message_of_maxs() -> None:
    """A local command (/reload-plugins, as the hub types it into a pane) reaches no model; a slash command
    that prompts the model is one of max's messages. Both as Claude Code 2.1.302 writes them."""
    command = lambda name, args: (f"<command-name>{name}</command-name>\n<command-message>{name[1:]}</command-message>\n"
                                  f"<command-args>{args}</command-args>")
    t = session().says("fix the header").says(command("/reload-plugins", ""))
    t.add({"type": "system", "subtype": "local_command", "content": "<local-command-stdout>Reloaded: 2 plugins</local-command-stdout>"})
    t.says(command("/mx:show", "the grid"))

    digested = digest(t).text

    assert "reload-plugins" not in digested
    assert "USER: /mx:show the grid" in digested
    assert "2 messages of the user's" in digested, "fix the header, /mx:show the grid"


def test_a_digest_draws_no_line_for_what_claude_code_writes_beside_the_conversation() -> None:
    """The entry shapes Claude Code 2.1.3xx writes that are no turn of the conversation: bookkeeping lines
    with no cwd, version or time, an assistant line with no time, a synthetic assistant message, thinking, a stop hook that let the turn end,
    and attachments the digest has no use for."""
    t = session().says("build the parser")
    t.add({"type": "queue-operation", "operation": "enqueue", "cwd": None, "version": None})
    t.add({"type": "api-request-blob", "timestamp": None, "cwd": None, "version": None,
           "message": {"role": "user", "content": [{"type": "text", "text": "BLOB-MARKER"}]}})
    t.add({"type": "assistant", "message": {"model": "claude-opus-5-5", "role": "assistant",
                                            "content": [{"type": "thinking", "thinking": "THINKING-MARKER"}]}})
    t.add({"type": "assistant", "message": {"model": "<synthetic>", "role": "assistant", "content": []}})
    t.add({"type": "system", "subtype": "stop_hook_summary", "preventedContinuation": False, "hookErrors": []})
    t.add({"type": "attachment", "attachment": {"type": "skill_listing", "content": "SKILLS-MARKER"}})
    t.add({"type": "assistant", "timestamp": None, "message": {"model": "claude-opus-5-5", "role": "assistant", "content": [
        {"type": "tool_use", "id": "toolu_untimed", "name": "Read", "input": {"file_path": "/home/u/repos/untimed/a.py"}}]}})
    t.answers("Done.")

    digested = digest(t).text

    assert "models: claude-opus-5-5\n" in digested and "claude code: 2.1.300\n" in digested
    assert [line for line in digested.splitlines() if line.startswith("[")] == \
        [f"[{(SINCE + timedelta(days=1, minutes=1)):%H:%M}] USER: build the parser", f"[{(SINCE + timedelta(days=1, minutes=9)):%H:%M}] A: Done."]
    assert "MARKER" not in digested
    assert '→ Read {"file_path": "/home/u/repos/untimed/a.py"}' in digested, "a call with no time is listed, untimed"


def prompted(run: Path) -> list[dict]:
    """The messages of his a run is to read."""
    return [json.loads(line) for line in (run / "prompting/messages.jsonl").read_text().splitlines()]


def test_the_period_holds_its_interactive_sessions_alone(tmp_path: Path, projects: Path) -> None:
    mine = Transcript(projects, "/home/u/repos/agents", SINCE + timedelta(days=2)).says("ship it")
    worker = Transcript(projects, "/home/u/repos/agents", SINCE + timedelta(days=2), entrypoint="sdk-cli").says("WORKER")
    before = Transcript(projects, "/home/u/repos/agents", SINCE - timedelta(days=1)).says("last week")
    older = Transcript(projects, "/home/u/repos/agents", UNTIL - timedelta(weeks=4)).says("a month ago")
    untimed = projects / "-home-u-repos-agents" / "0badc0de-untimed.jsonl"  # a session that never got a timed entry
    untimed.write_text('{"type":"ai-title","aiTitle":"UNTIMED"}\n')

    run = collect(tmp_path)

    assert {p.stem for p in (run / "sessions").glob("*.md")} == {mine.sid}
    assert "USER: a month ago" in (run / "sample" / f"{older.sid}.md").read_text()
    rows = [json.loads(line) for line in (run / "sessions.jsonl").read_text().splitlines()]
    assert {(r["id"], r["set"]) for r in rows} == {(mine.sid, "sessions"), (older.sid, "sample")}
    assert "UNTIMED" not in everything(run)
    assert not any(s in everything(run) for s in ("WORKER", worker.sid))
    assert not any(before.sid in p.read_text() for p in run.rglob("*") if p.is_file() and p.parent.name != "prompting")
    assert {p.stem for p in (run / "prompting").glob("*.md")} == {mine.sid, before.sid, older.sid}, "the month's conversations, the period's or not"
    assert {m["text"] for m in prompted(run)} == {"ship it", "last week", "a month ago"}


def test_a_session_that_ran_in_a_temporary_directory_is_in_no_part_of_a_run(
        tmp_path: Path, projects: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """max's own run of 2026-12-26 counted about 400 messages of such sessions, which tests had started, as his."""
    monkeypatch.setattr(retro_collect, "TEMPORARY", TEMPORARY)
    mine = Transcript(projects, "/home/u/tmp/agents", SINCE + DAY).says("ship it")
    for cwd in ("/var/tmp/pytest-of-max/pytest-3/x", "/tmp/pytest-of-max/pytest-1", "/var/tmp/no-such-repro", str(tmp_path / "gone")):
        Transcript(projects, cwd, SINCE + DAY).says("Run exactly these Bash commands, one per response")
    run = collect(tmp_path)
    assert [json.loads(row)["id"] for row in (run / "sessions.jsonl").read_text().splitlines()] == [mine.sid]
    assert "Run exactly these" not in everything(run)


def test_an_unprompted_project_or_home_stays_out_of_how_max_prompts_and_in_the_rest_of_the_run(tmp_path: Path, projects: Path) -> None:
    homes = [tmp_path / ".claude", tmp_path / ".claude-work"]
    wordless = Transcript(projects, "/home/u/repos/agents", SINCE + DAY).says("/clear")
    mine, near, inside, profile = (
        Transcript(where, cwd, SINCE + DAY).says(f"wait what {words}") for where, cwd, words in (
            (projects, "/home/u/repos/agents", "mine"), (projects, "/home/u/workshop", "near"),
            (projects, "/home/u/work/helferline/app", "INSIDE"), (homes[1] / "projects", "/home/u/repos/agents", "PROFILE")))
    run = collect(tmp_path, homes=homes, unprompted=[Path("/home/u/work"), homes[1]])
    assert {p.stem for p in (run / "prompting").glob("*.md")} == {mine.sid, near.sid}
    assert {m["text"] for m in prompted(run)} == {"wait what mine", "wait what near"}
    assert {p.stem for p in (run / "sessions").glob("*.md")} == {mine.sid, near.sid, inside.sid, profile.sid, wordless.sid}


def test_a_run_holds_his_answers_of_the_month_alone(tmp_path: Path, projects: Path) -> None:
    asked = UNTIL - timedelta(days=40)
    t = Transcript(projects, "/home/u/repos/agents", asked).says("ask me")
    t.at = asked + 2 * DAY
    t.says("Q1: a")
    t.at = SINCE + DAY
    t.says("Q2: b")
    turns = tmp_path / ".claude/session-pages" / t.sid / "turns"
    turns.mkdir(parents=True)
    (turns / "01.md").write_text(f"---\ndate: {asked.date()}\nwritten: {asked:%Y-%m-%dT%H:%M:%SZ}\n---\n\n# A turn\n\n## Questions\n\n" + "".join(
        f"- [Q{n}] **Question {n}?**\n  - (a) Yes\n  - (b) No\n" for n in (1, 2)))
    [answer] = json.loads((collect(tmp_path) / "prompting/answers.json").read_text())
    assert (answer["session"], answer["question"], answer["text"]) == (t.sid, "Question 2?", "b")


def test_a_run_takes_over_what_the_last_one_that_read_his_messages_kept(tmp_path: Path, projects: Path) -> None:
    Transcript(projects, "/home/u/repos/agents", SINCE + DAY).says("ship it")
    run = collect(tmp_path)
    assert not (run / "prompting/readings.jsonl").exists()
    for name, kept in (("2026-01-01T000000Z", "older"), ("2026-01-02T000000Z", "newer")):
        (run.parent / name / "prompting").mkdir(parents=True)
        (run.parent / name / "prompting/readings.jsonl").write_text(kept)
    assert (collect(tmp_path) / "prompting/readings.jsonl").read_text() == "newer"


def test_a_session_that_started_before_the_period_holds_only_the_periods_days() -> None:
    t = session(start=SINCE - 3 * DAY).says("before")
    t.at = SINCE - DAY
    t.says("the day before\n## 2026-10-06\nlooks like a day")
    t.at = SINCE + timedelta(hours=1)
    t.says("after")

    digested = digest(t).since(SINCE)

    assert digested.startswith(f"# session {t.sid}")
    assert "left out: 2026-10-02 to 2026-10-04" in digested
    assert "USER: after" in digested
    assert "USER: before" not in digested and "the day before" not in digested


def test_a_message_before_the_times_step_back_over_midnight_stays_in_the_period() -> None:
    """Entries written together carry the times they began at, so one can follow a later one."""
    t = session(start=SINCE - DAY).says("the day before")
    t.at = SINCE + timedelta(minutes=1)
    t.says("just after midnight")
    t.at = SINCE - timedelta(minutes=5)
    t.says("just before midnight")
    t.at = SINCE + timedelta(minutes=9)
    t.says("later on")

    digested = digest(t).since(SINCE)

    assert "USER: just after midnight" in digested and "USER: later on" in digested and "USER: the day before" not in digested


def marked(tmp_path: Path, t: Transcript) -> None:
    """Mark the session's cached digest, so a digest read from the cache is told from one made anew."""
    cached = tmp_path / "data" / "cache" / f".claude-{t.sid}.json"
    entry = json.loads(cached.read_text())
    entry["digest"]["text"] += "CACHED-MARKER\n"
    cached.write_text(json.dumps(entry))


def test_the_cache_keeps_a_sessions_earlier_days_for_a_run_with_an_earlier_start(tmp_path: Path, projects: Path) -> None:
    t = Transcript(projects, "/home/u/repos/agents", SINCE - 3 * DAY).says("before")
    t.at = SINCE + timedelta(hours=1)
    t.says("after")
    assert "USER: before" not in (collect(tmp_path) / "sessions" / f"{t.sid}.md").read_text()
    marked(tmp_path, t)

    digest = (collect(tmp_path, since=SINCE - 4 * DAY) / "sessions" / f"{t.sid}.md").read_text()

    assert "USER: before" in digest and "USER: after" in digest and "CACHED-MARKER" in digest


def test_the_versions_are_those_that_ran_in_the_period_alone() -> None:
    t = session(start=datetime(2026, 8, 15, tzinfo=UTC))
    t.says("in august")  # on 2.1.300, the version the session runs in the period too
    t.add({"type": "assistant", "message": {"model": "claude-fable-5", "role": "assistant",
                                            "content": [{"type": "text", "text": "August."}]}, "version": "2.1.233"})
    t.answers("Still August.")  # on claude-opus-5-5, the model it runs in the period too
    t.at = SINCE + timedelta(days=1)
    t.says("back in october").answers("October.")

    versions = retro_collect.versions_record(SINCE, UNTIL, [digest(t)], [])

    assert "2.1.300: first seen 2026-10-06, last seen 2026-10-06, in 1 sessions" in versions
    assert "claude-opus-5-5: first seen 2026-10-06, last seen 2026-10-06, in 1 sessions" in versions
    assert "2.1.233" not in versions and "claude-fable-5" not in versions


def test_a_session_whose_period_entries_draw_no_line_keeps_none_of_its_earlier_days() -> None:
    t = session(start=SINCE - DAY).says("late on sunday")
    t.at = SINCE - timedelta(minutes=2)
    t.calls("Bash", {"command": "make test"}, "passed")  # the result lands after midnight, and draws no line

    digested = digest(t).since(SINCE)

    assert digested.startswith(f"# session {t.sid}") and "left out: 2026-10-04 to 2026-10-04" in digested
    assert "late on sunday" not in digested and "make test" not in digested


def test_a_digested_session_is_read_from_the_cache_until_its_transcript_changes(tmp_path: Path, projects: Path) -> None:
    t = Transcript(projects, "/home/u/repos/agents", SINCE + timedelta(days=1)).says("first")
    collect(tmp_path)
    marked(tmp_path, t)

    assert "CACHED-MARKER" in (collect(tmp_path) / "sessions" / f"{t.sid}.md").read_text()

    t.says("second")
    again = (collect(tmp_path) / "sessions" / f"{t.sid}.md").read_text()
    assert "USER: second" in again and "CACHED-MARKER" not in again


@pytest.mark.starts_process
@pytest.mark.parametrize("found", ["in the agent repo of a repo given", "in the agent repo of the project it worked in"])
def test_a_digest_carries_the_session_pages_turn_records(tmp_path: Path, projects: Path, found: str) -> None:
    repo, given = tmp_path / "agents", found == "in the agent repo of a repo given"
    InMemory().write(repo)
    if not given:
        (repo / "agent" / "tickets").mkdir(parents=True)
    t = Transcript(projects, str(tmp_path / "gone-worktree" if given else repo), SINCE + DAY).says("grill me")
    turns = repo / "agent" / "sessions" / t.sid / "turns"
    turns.mkdir(parents=True)
    (turns / "01.md").write_text("---\ndate: 2026-10-06\n---\n\n# Round 1: TURN-RECORD-MARKER\n")

    [digested] = retro_collect.interactive_digests([projects.parent], tmp_path / "cache", [repo] if given else [], SINCE)

    assert "## Session page: turns/01.md\n" in digested.text and "# Round 1: TURN-RECORD-MARKER" in digested.text


def test_a_digest_carries_a_running_sessions_turn_records_from_under_its_account(tmp_path: Path, projects: Path) -> None:
    """A session that still runs keeps its records under the account whose `projects/` holds its
    transcript, outside every checkout, and those are the ones its digest carries."""
    t = Transcript(projects, str(tmp_path / "gone-worktree"), SINCE + timedelta(days=1)).says("grill me")
    turns = tmp_path / ".claude" / "session-pages" / t.sid / "turns"
    turns.mkdir(parents=True)
    (turns / "01.md").write_text("---\ndate: 2026-10-06\n---\n\n# Round 1: RUNNING-RECORD-MARKER\n")

    digest = (collect(tmp_path) / "sessions" / f"{t.sid}.md").read_text()

    assert "# Round 1: RUNNING-RECORD-MARKER" in digest


def test_the_older_sample_draws_from_two_to_eight_weeks_back_and_only_sessions_with_maxs_messages() -> None:
    def started(back: timedelta, name: str) -> Digest:
        return digest(session(start=UNTIL - back).says(name))

    inside = [started(timedelta(weeks=w, hours=3), "old") for w in (2, 4, 7)]
    silent = digest(session(start=UNTIL - timedelta(weeks=3)).answers("nobody spoke"))
    too_old, too_new = started(timedelta(weeks=9), "ancient"), started(timedelta(days=10), "recent")
    this_week, after_it = started(3 * DAY, "now"), started(-DAY, "too late")
    ongoing = session(start=UNTIL - timedelta(weeks=3)).says("a month's work")
    ongoing.at = SINCE + DAY
    still_on = digest(ongoing.says("go on"))

    period, older = retro_collect.chosen([*inside, silent, too_old, too_new, this_week, after_it, still_on], SINCE, UNTIL, None)

    assert period == [this_week, still_on] and older == [*inside, silent]
    drawn = retro_collect.weighted_sample(older, retro_collect.SAMPLE_SIZE, random.Random(0))
    assert {d.sid for d in drawn} == {d.sid for d in inside}


def digests_with(messages: list[int]) -> list[Digest]:
    return [Digest(sid=str(i), profile=".claude", cwd="/", start=SINCE, end=SINCE, interactive=True,
                   messages=n, text="x") for i, n in enumerate(messages)]


@given(st.lists(st.integers(0, 30), max_size=40), st.integers(0, 25), st.integers())
def test_the_older_sample_draws_up_to_its_size_of_distinct_sessions_each_with_a_message_of_maxs(
        messages: list[int], k: int, seed: int) -> None:
    drawn = retro_collect.weighted_sample(digests_with(messages), k, random.Random(seed))

    assert len(drawn) == min(k, sum(n > 0 for n in messages))
    assert len({d.sid for d in drawn}) == len(drawn) and all(d.messages > 0 for d in drawn)


def test_the_older_sample_favours_a_session_with_more_of_maxs_messages() -> None:
    talkative, quiet = digests_with([10, 1])
    wins = sum(retro_collect.weighted_sample([talkative, quiet], 1, random.Random(seed)) == [talkative] for seed in range(2000))

    assert wins > 1600  # 10 to 1 odds draw it about 1818 times in 2000


def repo_of(at: Path, commits: list[tuple[str, dict[str, str], datetime]], branch: str = "main") -> Path:
    """A real repo whose one branch took these commits in order: subject, files, time."""
    repo, tip = InMemory(branch), ()
    for subject, files, when in commits:
        tip = (repo.commit(subject, *tip, files=files, at=int(when.timestamp())),)
    repo.tips[f"refs/heads/{branch}"] = tip[0]
    if branch == "main":
        repo.tips["refs/heads/worker"] = repo.commit("ON-A-BRANCH", *tip, files={"wip.py": "1"}, at=int(SINCE.timestamp()) + 60)
    return repo.write(at)


@pytest.mark.starts_process
def test_git_holds_only_the_periods_commits_and_its_tickets(tmp_path: Path) -> None:
    hour = timedelta(hours=1)
    repo = repo_of(tmp_path / "proj", [
        ("BEFORE-THE-PERIOD", {"a.py": "1", "old.py": "1"}, SINCE - hour),
        ("AFTER-THE-PERIOD\n\nWhy: the suite was slow.", {"a.py": "2"}, SINCE + hour),
        ('Revert "AFTER-THE-PERIOD"\n\nThis reverts commit abc.', {"a.py": "1"}, SINCE + 2 * hour),
        ("DATED-BEFORE-IT", {"a.py": "3"}, SINCE - hour),  # another host's clock, a rebase
        ("PAST-THE-PERIOD", {"late.py": "1"}, UNTIL + hour)])
    repo_of(repo / "agent", [
        ("file old", {"tickets/old.md": ticket("open")}, SINCE - DAY),
        ("file fast-suite", {"tickets/fast-suite.md": ticket("proposed")}, SINCE + hour),
        ("import fast-suite report", {"tickets/fast-suite.md": ticket("review"), "show/fast-suite/report.md": "FRICTION: no uv\n"},
         SINCE + 2 * hour)], branch="tracker")

    record = retro_collect.git_record(repo, SINCE, UNTIL)

    assert "AFTER-THE-PERIOD" in record and "  Why: the suite was slow." in record and "ON-A-BRANCH" in record
    assert not any(other in record for other in ("BEFORE-THE-PERIOD", "DATED-BEFORE-IT", "PAST-THE-PERIOD", "file old"))
    assert "## Reverts (1)" in record
    assert "- fast-suite (" in record.split("### Filed (1)")[1].split("###")[0]
    assert "### Status changes (1)" in record and "proposed → review" in record
    assert "### show/fast-suite/report.md (" in record and "FRICTION: no uv" in record
    retro_collect.git(repo, "read-tree", "HEAD")  # the index names the files a repo tracks
    retro_collect.collect_touched(SINCE, UNTIL, tmp_path / "run", [repo])
    assert re.findall(r"^- .*$", (tmp_path / "run/touched.md").read_text(), re.M) == ["- 2 a.py"]


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_file_of_any_name_is_collected(tmp_path: Path) -> None:
    hour = timedelta(hours=1)
    repo = repo_of(tmp_path / "proj", [("a file", {"größe tabelle.py": "1"}, SINCE + hour)])
    agent = repo_of(repo / "agent", [("reports", {
        "show/two words/report.md": "FRICTION: a space\n", "show/größe/report.md": "FRICTION: an umlaut\n",
        "tickets/größe.md": ticket("proposed")}, SINCE + hour)])

    record = retro_collect.git_record(repo, SINCE, UNTIL)
    retro_collect.git(repo, "read-tree", "HEAD")
    retro_collect.collect_touched(SINCE, UNTIL, tmp_path / "run", [repo])
    retro_collect.collect_tickets(tmp_path / "run", agent)

    assert "### show/two words/report.md (" in record and "FRICTION: a space" in record
    assert "- größe (" in record
    assert "### show/größe/report.md (" in record and "FRICTION: an umlaut" in record
    assert "- 1 größe tabelle.py\n" in (tmp_path / "run/touched.md").read_text()
    assert (tmp_path / "run/proposed/größe.md").exists()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_ticket_and_a_report_that_are_not_utf_8_are_collected(tmp_path: Path) -> None:
    repo = repo_of(tmp_path / "proj", [("a file", {"a.py": "1"}, SINCE - DAY)])
    agent = repo_of(repo / "agent", [("a commit", {"notes.md": ""}, SINCE - DAY)])
    git(agent, "reset", "-q", "--hard", "main")
    for path, text in (("tickets/one.md", ticket("proposed")), ("show/one/report.md", "FRICTION: ")):
        (agent / path).parent.mkdir(parents=True)
        (agent / path).write_bytes(text.encode() + b"a caf\xe9\n")
    git(agent, "add", "-A")
    git(agent, "commit", "-q", "-m", "latin-1")

    record = retro_collect.git_record(repo, SINCE)
    retro_collect.collect_tickets(tmp_path / "run", agent)

    assert "- one (" in record and "FRICTION: a caf\N{REPLACEMENT CHARACTER}" in record
    assert "a caf\N{REPLACEMENT CHARACTER}" in (tmp_path / "run/proposed/one.md").read_text()


def a_commit(subject: str, when: datetime = SINCE + DAY, sha: str = "0123456789abcdef") -> dict:
    return dict(sha=sha, date=when.isoformat(), author="max", subject=subject, body="")


def test_a_ticket_is_filed_changed_by_its_status_alone_or_deleted_by_what_its_diff_says() -> None:
    def diff(slug: str, *lines: str, mode: str = "index 1..2") -> str:
        ends = ("/dev/null" if mode.startswith("new") else f"a/tickets/{slug}.md", "/dev/null" if mode.startswith("deleted") else f"b/tickets/{slug}.md")
        return "\n".join([f"diff --git a/tickets/{slug}.md b/tickets/{slug}.md", mode, f"--- {ends[0]}", f"+++ {ends[1]}", "@@ -1 +1 @@", *lines, ""])

    record = retro_collect.tickets_and_reports(Path("/proj/agent"), [
        (a_commit("file two"), diff("new", "+status: proposed", mode="new file mode 100644") + diff("bare", "+a note", mode="new file mode 100644")),
        (a_commit("name its repo"), diff("same", "-repos: [a]", "+repos: [b]")),
        (a_commit("trim a space"), diff("same", "-status: open ", "+status: open")),
        (a_commit("rule on it"), diff("moved", "-status: proposed", "+status: open")),
        (a_commit("drop old"), diff("old", "-status: open", mode="deleted file mode 100644")),
    ], [(a_commit("import its report"), "show/moved/report.md", "\nFRICTION: no uv\n")])

    at = (SINCE + DAY).isoformat()
    assert record.split("In `/proj/agent`.\n\n")[1] == (
        f"### Filed (2)\n\n- new ({at}, file two): proposed\n- bare ({at}, file two): ?\n\n"
        f"### Status changes (1)\n\n- moved ({at}, rule on it): proposed → open\n\n"
        f"### Deleted (1)\n\n- old ({at}, drop old): was open\n\n"
        f"## Worker reports (1)\n\n### show/moved/report.md ({at}, import its report)\n\nFRICTION: no uv")


def test_todo_holds_each_repos_todo_files_as_they_stand_and_no_other_file(tmp_path: Path) -> None:
    repos = [tmp_path / "proj", tmp_path / "other" / "proj"]
    for r in repos:
        r.mkdir(parents=True)
    (repos[0] / "TODO").write_text("IDEA: debloat before review\n")
    (repos[0] / "todos.md").write_text("SECOND\n")
    for other in ("TODO-old", "notes.md", "TODOS.bak.txt"):
        (repos[0] / other).write_text("NOT A TODO\n")
    (repos[0] / "todo.d").mkdir()
    (repos[1] / "Todo.txt").write_text("OF THE SECOND PROJ\n")

    todo = tmp_path / "run" / "todo"
    retro_collect.collect_todos(todo.parent, repos)

    assert (todo / "proj" / "TODO").read_text() == "IDEA: debloat before review\n"
    assert sorted(p.name for p in (todo / "proj").iterdir()) == ["TODO", "todos.md"]
    assert (todo / "proj-2" / "Todo.txt").read_text() == "OF THE SECOND PROJ\n"

    (repos[0] / "todos.md").unlink()
    retro_collect.collect_todos(todo.parent, repos)
    assert sorted(p.name for p in (todo / "proj").iterdir()) == ["TODO"]


@pytest.fixture
def permissions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[], Path]:
    """Collects the permissions of one home, with a `claude` on PATH whose `auto-mode config` prints the
    profile it was run under, or with $CLAUDE_FAILS set fails, so that no test runs the real one."""
    bin = tmp_path / "bin"
    bin.mkdir()
    (bin / "claude").write_text('#!/usr/bin/env bash\n[ -n "${CLAUDE_FAILS:-}" ] && { echo "not logged in" >&2; exit 1; }\n'
                                'echo "{\\"profile\\": \\"$CLAUDE_CONFIG_DIR\\", \\"args\\": \\"$*\\"}"\n')
    (bin / "claude").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin}:{os.environ['PATH']}")
    run = tmp_path / "run"
    run.mkdir()

    def collected() -> Path:
        retro_collect.collect_permissions(run, [tmp_path / ".claude"])
        return run / "permissions" / "claude"
    return collected


@pytest.mark.starts_process
def test_permissions_hold_each_profiles_rules_and_its_auto_mode_config(projects: Path, permissions: Callable[[], Path]) -> None:
    profile = projects.parent
    profile.mkdir(parents=True)
    settings = {"permissions": {"allow": ["Bash(make check)"], "deny": ["AskUserQuestion"]},
                "autoMode": {"allow": ["Pushing to my own branches"]}, "theme": "dark"}
    (profile / "settings.json").write_text(json.dumps(settings))
    broken = '{"permissions": {"allow": ["Bash(ls)"]'  # a settings file a hand edit left cut off
    (profile / "settings.local.json").write_text(broken)

    collected = permissions()

    rules = json.loads((collected / "rules.json").read_text())
    assert rules["settings.json"] == {"permissions": settings["permissions"], "autoMode": settings["autoMode"]}
    assert "line 1" in json.dumps(rules["settings.local.json"]), "the file that could not be read is named, with where it broke"
    assert set(rules) == {"settings.json", "settings.local.json"}
    assert json.loads((collected / "auto-mode.json").read_text()) == {"profile": str(profile), "args": "auto-mode config"}


@pytest.mark.starts_process
@pytest.mark.parametrize("why", ["claude fails", "claude cannot be started"])
def test_an_auto_mode_config_that_could_not_be_read_says_why(
        tmp_path: Path, projects: Path, monkeypatch: pytest.MonkeyPatch, permissions: Callable[[], Path], why: str) -> None:
    projects.mkdir(parents=True)
    assert (permissions() / "auto-mode.json").exists(), "an earlier collect into the same run"
    if why == "claude fails":
        monkeypatch.setenv("CLAUDE_FAILS", "1")
    else:
        (tmp_path / "no-claude").mkdir()
        monkeypatch.setenv("PATH", str(tmp_path / "no-claude"))

    collected = permissions()

    assert not (collected / "auto-mode.json").exists()
    assert ("not logged in" if why == "claude fails" else "No such file") in (collected / "auto-mode.failed").read_text()


def test_the_ticket_lists_name_the_agent_repos_commit_and_the_tickets_proposed_and_in_flight_at_it() -> None:
    texts = {"board-link": ticket("open") + "\nIt moved from status: proposed to open.\n", "fast-board": ticket("review"),
             "hook-noise": ticket("proposed"), "old-board": ticket("done"), "slow-suite": ticket("proposed")}

    lists = retro_collect.ticket_lists(Path("/proj/agent"), "0123abc", texts)

    assert "`/proj/agent` at 0123abc" in lists["proposed.md"] and "`/proj/agent` at 0123abc" in lists["in-flight.md"]
    assert re.findall(r"^- (.+)$", lists["proposed.md"], re.M) == ["hook-noise", "slow-suite"]
    assert re.findall(r"^- (.+)$", lists["in-flight.md"], re.M) == ["board-link: open", "fast-board: review"]
    assert {path: text for path, text in lists.items() if "/" in path} == {
        "proposed/hook-noise.md": texts["hook-noise"], "proposed/slow-suite.md": texts["slow-suite"],
        "in-flight/board-link.md": texts["board-link"], "in-flight/fast-board.md": texts["fast-board"]}


@pytest.mark.starts_process
def test_an_agent_repo_whose_commit_git_cannot_read_fails_the_collect_rather_than_listing_no_tickets(tmp_path: Path) -> None:
    agent = InMemory().write(tmp_path / "agent")
    (agent / ".git" / "HEAD").write_text(f"{'1' * 40}\n")  # a commit the repo lost

    with pytest.raises(subprocess.CalledProcessError, match="grep"):
        retro_collect.collect_tickets(tmp_path, agent)

    assert not (tmp_path / "proposed.md").exists()


def test_touched_names_per_repo_the_files_the_periods_commits_touched_that_it_still_tracks_most_touched_first() -> None:
    touched = retro_collect.touched(SINCE, UNTIL, {
        Path("/proj"): (["b.py", "z.py", "gone.py", "z.py", "a.py", "gone.py"], ["a.py", "b.py", "z.py", "untouched.py"]),
        Path("/kb"): (["note.md"], ["note.md"])})

    sections = touched.split("\n## ")[1:]
    assert [(head.splitlines()[0], re.findall(r"^- (.+)$", head, re.M)) for head in sections] == [
        ("/proj", ["2 z.py", "1 a.py", "1 b.py"]), ("/kb", ["1 note.md"])]


# ── where a session worked ───────────────────────────────────────────────────

HOME = "/home/u"


def worked(*roots: str, repos: tuple[str, ...] = (), left_out: tuple[str, ...] = (), standing: tuple[str, ...] = ()) -> Worked:
    """What counts for repos with these worktrees, on a host whose ~/api-link leads to ~/api."""
    def real(path: str) -> Path:
        return Path(re.sub("^~", HOME, path).replace(f"{HOME}/api-link", f"{HOME}/api"))
    return Worked(tuple(map(Path, roots)), tuple(map(Path, repos or roots)), tuple(map(Path, left_out)), real,
                  lambda path: str(path) in standing)


def test_a_repo_retro_reads_the_sessions_that_worked_in_its_repos_their_removed_sibling_worktrees_included() -> None:
    """Helferline's tracker plans a repo outside its project root: a session works on it from the
    project root, from a worktree under the root, or from a worktree beside the repo that dispatch
    removed before the run."""
    project, api, live = f"{HOME}/helferline", f"{HOME}/api", f"{HOME}/dispatch/api-review"
    where = worked(project, api, live, repos=(project, api), standing=(f"{HOME}/api-old",))  # another project that shares the prefix

    def calling(tool: str, inputs: dict, cwd: str = HOME) -> Transcript:
        return session(cwd).says("go on").calls(tool, inputs, "ok")

    counts = [calling("Edit", {"file_path": f"{project}/.worktrees/login/x.py"}, project),
              calling("Edit", {"file_path": f"{project}/.worktrees/login/y.py"}),
              calling("Edit", {"file_path": f"{live}/login.py", "old_string": "a"}),
              calling("Write", {"file_path": f"{HOME}/api-login/login.py", "content": "b"}),
              calling("Bash", {"command": "make -C ~/api-link test"}),
              calling("Bash", {"command": f"bash <<'EOF'\n{api}/.venv/bin/pytest -q\nEOF"})]
    before = session(HOME, SINCE - 2 * DAY).says("go on").calls("Read", {"file_path": f"{api}/README.md"}, "1")
    before.at = SINCE + DAY
    counts_not = [session(HOME).says(f"compare it with {api}/login.py").answers(f"I'll read {api}/login.py."),
                  calling("Bash", {"command": f"ls {HOME}/api-old/ && cat {api}2/x"}),
                  before.says("now something else").calls("Read", {"file_path": "/etc/hosts"}, "localhost")]
    older_in_api, older_elsewhere = (session(cwd, UNTIL - timedelta(weeks=4)).says("go on") for cwd in (api, f"{HOME}/elsewhere"))

    period, older = retro_collect.chosen([digest(t) for t in (*counts, *counts_not, older_in_api, older_elsewhere)], SINCE, UNTIL, where)

    assert [d.sid for d in period] == [t.sid for t in counts]
    assert [d.sid for d in older] == [older_in_api.sid]


def test_a_repo_retro_reads_a_path_field_whole_and_a_command_word_by_word() -> None:
    """Two repos, `api` and `api notes`, so a path cut at its space names the wrong one. A relative
    path says nothing of where it leads."""
    api, notes = worked(f"{HOME}/api"), worked(f"{HOME}/api notes")

    def calls(tool: str, inputs: dict) -> Digest:
        return digest(session(HOME).says("go on").calls(tool, inputs, "ok"))

    in_notes = [calls("Edit", {"file_path": f"{HOME}/api notes/a.md", "old_string": "a", "new_string": "b"}),
                calls("mcp__files__read", {"paths": ["~/api notes/a.md"]}),
                calls("mcp__shell__run", {"command": "ls", "cwd": f"{HOME}/api notes"})]
    in_api = [calls("Bash", {"command": f"/bin/ls {HOME}/api"})]
    in_neither = [calls("Grep", {"pattern": "a", "path": "a.md", "head_limit": 5})]

    def read(where: Worked) -> list[Digest]:
        return [d for d in (*in_notes, *in_api, *in_neither) if where.by(d, SINCE, UNTIL)]

    assert read(notes) == in_notes
    assert read(api) == in_api


def test_a_path_in_a_repo_the_retro_leaves_out_counts_for_none_also_inside_one_it_reads() -> None:
    inside, around = f"{HOME}/dotfiles/secrets", f"{HOME}/kb"
    assert not worked(f"{HOME}/dotfiles", left_out=(inside,)).holds(f"{inside}/keys.age")
    assert worked(f"{HOME}/dotfiles", left_out=(inside,)).holds(f"{HOME}/dotfiles/bin/backup")
    assert worked(f"{around}/quartz", left_out=(around,)).holds(f"{around}/quartz/a.ts"), "the innermost repo decides"
    assert not worked(f"{around}/quartz", left_out=(around,)).holds(f"{around}/note.md")


def test_a_path_is_taken_from_the_home_and_where_its_symlinks_lead(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "api").mkdir()
    (tmp_path / "api-link").symlink_to(tmp_path / "api")
    assert retro_collect.real_path("~/api-link/login.py") == (tmp_path / "api/login.py").resolve()


# ── the repos a tracker plans, and the merges their trunks took ──────────────


def test_a_repo_retro_leaves_out_a_listed_repo_its_own_tracker_reads_or_its_table_leaves_out() -> None:
    """The dotfiles' list names jarvis, whose own tracker's retro reads it, and the knowledge base max
    writes himself, which `retro = false` leaves out."""
    quartz, jarvis, kb = Path("/quartz"), Path("/jarvis"), Path("/kb")
    plan = retro_collect.plan({quartz: {"integration": "v4"}, jarvis: {"retro": True}, kb: {"retro": False}}, {jarvis})
    assert plan == ([quartz], [jarvis, kb], {quartz: "v4"})


def merge(repo: InMemory, when: datetime, trunk: str = "refs/heads/main", catch_up: bool = False) -> None:
    """A branch of two commits merged into `trunk` with a merge commit at `when`; with `catch_up` it
    first merges in a commit landed on the trunk after it branched."""
    at, base = int(when.timestamp()), [repo.tips[trunk]] if trunk in repo.tips else [repo.commit("start")]
    branch = repo.commit("step 2", repo.commit(f"step 1 of {len(repo.graph)}", *base, at=at), at=at)
    if catch_up:
        base = [repo.commit("the trunk moves on", *base, at=at)]
        branch = repo.commit("Merge main into the branch", branch, *base, at=at)
    repo.tips[trunk] = repo.commit("Merge branch", *base, branch, at=at)


def test_the_merges_counted_are_those_each_trunk_took_since_the_period_began_and_a_branchs_commits_count_for_none() -> None:
    repo = InMemory(top=Path("/repo"))
    merge(repo, SINCE - timedelta(seconds=1))
    merge(repo, SINCE, catch_up=True)
    merge(repo, SINCE + DAY)
    repo.tips["refs/heads/main"] = repo.commit("a commit on the trunk itself", repo.tips["refs/heads/main"], at=int((SINCE + DAY).timestamp()))
    repo.tips["refs/heads/draft"] = repo.tips["refs/heads/main"]
    merge(repo, SINCE + DAY, "refs/heads/draft")

    assert retro_collect.merges_into_trunk(repo, None, SINCE) == 2
    assert retro_collect.merges_into_trunk(repo, "draft", SINCE) == 3, "the trunk its table names"


def test_a_merge_at_origin_alone_counts_and_one_at_both_counts_once() -> None:
    """A pull request's merge is at origin until max pulls."""
    repo = InMemory()
    merge(repo, SINCE + DAY)
    repo.tips["refs/remotes/origin/main"] = repo.tips["refs/heads/main"]
    merge(repo, SINCE + 2 * DAY, "refs/remotes/origin/main")
    assert retro_collect.merges_into_trunk(repo, None, SINCE) == 2


@pytest.mark.parametrize("trunk", [None, "v4"])
def test_a_repo_with_no_trunk_is_refused_by_name(trunk: str | None) -> None:
    repo = InMemory("work", top=Path("/dotfiles"))
    merge(repo, SINCE + DAY, "refs/heads/work")
    with pytest.raises(SystemExit, match="^/dotfiles has no trunk to count merges on"):
        retro_collect.merges_into_trunk(repo, trunk, SINCE)


@pytest.mark.starts_process
def test_a_merge_that_landed_at_origin_alone_counts_and_origin_head_names_the_trunk(tmp_path: Path) -> None:
    """A trunk that is neither main nor master is the one origin/HEAD names, read from a real repo."""
    repo = InMemory("trunk")
    merge(repo, SINCE + DAY, "refs/heads/trunk")
    repo.tips["refs/remotes/origin/trunk"] = repo.tips["refs/heads/trunk"]
    merge(repo, SINCE + DAY, "refs/remotes/origin/trunk")
    at = repo.write(tmp_path / "dotfiles")
    (at / ".git/refs/remotes/origin").mkdir(parents=True, exist_ok=True)
    (at / ".git/refs/remotes/origin/HEAD").write_text("ref: refs/remotes/origin/trunk\n")

    assert retro_collect.merges([at], SINCE, {}) == 2


def test_the_newest_commit_since_the_period_began_is_on_any_branch_of_any_repo() -> None:
    late = a_commit("on a branch", SINCE + 2 * DAY, "fedcba9876543210")
    repos = {Path("/quartz"): [a_commit("dark mode")], Path("/dotfiles"): [late, a_commit("retry once", SINCE + timedelta(hours=1))],
             Path("/secrets"): []}
    assert retro_collect.newest(repos) == f"a commit at {retro_collect.stamp(SINCE + 2 * DAY)} in /dotfiles (fedcba9)"
    assert retro_collect.newest({Path("/secrets"): []}) == ""


@given(st.lists(st.sampled_from(["a", ".a", "a-2", "a-2-2", "a-3", "b"]), max_size=8))
def test_every_repo_has_a_name_of_its_own_in_the_run_directory(directories: list[str]) -> None:
    names = retro_collect.repo_names([Path(f"/repos/{i}/{d}") for i, d in enumerate(directories)])
    assert len(set(names)) == len(names) == len(directories)
    assert not any(name.startswith(".") for name in names)
