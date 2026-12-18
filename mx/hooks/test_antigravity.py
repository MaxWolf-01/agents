"""Antigravity's half of the adapter: its transcript read as entries, its events as a hook reads and answers them, and
which base harness a process finds itself in. The transcripts are agy's own (`fixtures/README.md`), and what is
expected of them was read off the conversation. Run: pytest test_antigravity.py"""

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest
from hypothesis import given, strategies as st

import base_harness
from base_harness import read
from session_page import said, turn_starts
from steps import spent_of, steps_of, summary
from transcripts import context_tokens, read_transcript

HERE = Path(__file__).resolve().parent
MX = HERE.parent
TRANSCRIPT, COMPACTED = HERE / "fixtures" / "agy-transcript.jsonl", HERE / "fixtures" / "agy-compacted.jsonl"
SESSION = "9982879e-1e35-4a70-87f9-2d4e94a4eacb"


def payload(event: str, transcript: Path = TRANSCRIPT, **fields: object) -> dict:
    """What agy hands a hook on an event of the session's own."""
    return {"hookEventName": event, "conversationId": SESSION, "rootConversationId": SESSION, "cwd": "/tmp/agy/ws",
            "transcriptPath": str(transcript), "lastUserInput": "Create e.txt", **fields}


def cut(tmp_path: Path, upto: int, transcript: Path = TRANSCRIPT) -> Path:
    """The transcript as it stood once it held `upto` lines."""
    held = tmp_path / "transcript_full.jsonl"
    held.write_text("".join(transcript.read_text().splitlines(keepends=True)[:upto]))
    return held


# ---- the transcript ---------------------------------------------------------


def test_the_steps_of_an_agy_session_are_its_calls_each_with_its_own_result() -> None:
    steps = steps_of(read_transcript(TRANSCRIPT))
    assert [(*summary(s), s.failed) for s in steps] == [
        ("wrote", "/tmp/agy/ws/e.txt", False), ("edited", "/tmp/agy/ws/e.txt", False), ("ran", "Create asked.txt", True),
        ("ran", "Sleep and echo woke", False), ("ran", "Sleep and echo woke", False)]
    assert steps[0].output == "Created file.\n\nHOOK SAYS: the second word must be PEAR"
    assert steps[1].input == {"file_path": "/tmp/agy/ws/e.txt", "old_string": "beta", "new_string": "PEAR"}
    assert steps[2].output == "Step was canceled"
    assert steps[4].output.startswith("Tool is running as a background task")
    assert [round((s.done - s.at).total_seconds()) for s in steps] == [1, 1, 1, 2, 0]


def test_the_users_messages_are_what_they_typed_and_a_finished_background_task_starts_a_turn_of_its_own() -> None:
    entries = read_transcript(TRANSCRIPT)
    messages = [m for _, m in said(entries)]
    assert messages[:3] == ["Reply with just the word fig, no tools.",
                            "Create e.txt containing: alpha beta. Then, with the edit_file tool, replace beta by gamma.",
                            "Run the shell command: touch asked.txt"]
    assert len(messages) == 4 and len(turn_starts(entries)) == 5
    assert [m for _, m in said(read_transcript(COMPACTED))][1:3] == ["Also say the word kiwi at the end.", "/probe:hello world"]


def test_no_two_lines_of_one_second_fall_on_the_same_moment() -> None:
    """A record is its turn's where it was written after the prompt, which agy can date to the same second."""
    times = [datetime.fromisoformat(e["timestamp"]) for e in read_transcript(TRANSCRIPT) if not steps_of([e])]
    assert times == sorted(set(times))


def test_results_go_to_one_replys_calls_in_order_and_lines_short_of_a_field_are_read_all_the_same(tmp_path: Path) -> None:
    line = {"step_index": 0, "source": "MODEL", "status": "DONE", "created_at": "2026-12-18T08:59:09Z"}
    held = tmp_path / "t.jsonl"
    held.write_text("".join(json.dumps({**line, **more}) + "\n" for more in (
        {"type": "USER_INPUT", "content": "bare"}, {"type": "GENERIC", "content": "nobody's"},
        {"type": "PLANNER_RESPONSE", "thinking": "hm", "tool_calls": [{"name": "manage_task", "args": {"Action": "list"}}, {"name": "send_message"}]},
        {"type": "GENERIC", "content": "no header"}, {"type": "GENERIC", "content": "the second call's"})))
    assert [m for _, m in said(read_transcript(held))] == ["bare"]
    assert [(s.tool, s.output) for s in steps_of(read_transcript(held))] == [
        ("", "hm"), ("manage_task", "no header"), ("send_message", "the second call's")]


def test_a_line_agy_is_still_writing_is_passed_over(tmp_path: Path) -> None:
    held = cut(tmp_path, 3)
    with held.open("a") as f:
        f.write('{"step_index": 3, "type": "PLANNER_RESP')
    assert context_tokens(held) == 10100
    assert read(payload("PostInvocation", held)).reply == "fig"
    assert len(read_transcript(held)) == 2


def test_the_tokens_are_each_requests_own_and_the_context_is_the_last_ones_prompt() -> None:
    spent = spent_of(read_transcript(TRANSCRIPT))
    assert sum(s.output_tokens for s in spent) == 27 + 31 + 121 + 238 + 131 + 81 + 104 + 76 + 15 + 30
    assert context_tokens(TRANSCRIPT) == 2341 + 9538


# ---- events -----------------------------------------------------------------


@pytest.mark.parametrize("lines, kind, reply, again", [
    (3, "turn end", "fig", False), (5, "turn end", "QUINCE", True), (8, "", "", False), (25, "turn end", "The background command finished and printed `woke`.", False),
], ids=["a reply", "a reply after a send-back", "a reply that calls a tool", "a reply to a finished task"])
def test_a_turn_ends_on_the_reply_that_calls_no_tool(tmp_path: Path, lines: int, kind: str, reply: str, again: bool) -> None:
    event = read(payload("PostInvocation", cut(tmp_path, lines)))
    assert (event.kind, event.reply, event.again) == (kind, reply, again)


def test_a_turn_whose_start_the_transcript_does_not_hold_was_never_sent_back(tmp_path: Path) -> None:
    (tmp_path / "t").write_text(TRANSCRIPT.read_text().splitlines(keepends=True)[2])
    assert read(payload("PostInvocation", tmp_path / "t")).again is False


def test_a_compaction_is_seen_until_the_model_is_called_again(tmp_path: Path) -> None:
    seen = [read(payload("PreInvocation", cut(tmp_path, n, COMPACTED), invocationNum=0)).why for n in (12, 13, 14, 15, 16)]
    assert seen == [None, None, "compact", "compact", None]


def test_a_subagents_event_is_the_sessions_own_with_the_subagent_named() -> None:
    event = read(payload("PostInvocation", Path("/brain/sub-1/transcript_full.jsonl"), conversationId="sub-1"))
    assert (event.session, event.subagent, event.kind) == (SESSION, "sub-1", "")
    assert event.transcript == Path(f"/brain/{SESSION}/transcript_full.jsonl")


CALL = {"id": "call_1", "name": "write_file", "args": {"Path": "/w/a.md", "Content": "a"}}


@given(st.text(), st.text(), st.text())
def test_no_answer_to_a_call_that_has_not_run_says_anything(context: str, shown: str, refuse: str) -> None:
    """agy reads anything a PreToolUse hook prints as its decision on the call's permission."""
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()) as out:
        read(payload("PreToolUse", toolCall=CALL)).answer(context, shown, refuse)
    assert out.getvalue() == ""


def test_what_a_hook_says_after_a_call_comes_under_the_calls_own_result(capsys: pytest.CaptureFixture) -> None:
    event = read(payload("PostToolUse", toolCall=CALL, result="Created file.", error=""))
    event.answer(context="the record does not parse")
    assert json.loads(capsys.readouterr().out) == {"overwriteResult": "Created file.\n\nthe record does not parse"}
    event.answer()
    assert capsys.readouterr().out == ""


# ---- which base harness a process is in -------------------------------------


def under(argv0: str, *args: str, ask: str, **env: str) -> str:
    """What a process asks `base_harness`, started by a shell that a process called `argv0` started."""
    inner = f"{sys.executable} -c 'import base_harness; print(base_harness.{ask})'; :"
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY"))}
    return subprocess.run(["bash", "-c", 'n=$1; shift; (exec -a "$n" bash -c "$0" "$@"); :', f"bash -c {json.dumps(inner)}; :", argv0, *args],
                          capture_output=True, text=True, check=True, env={**clean, "PYTHONPATH": str(HERE), **env}).stdout.strip()


AGY = {"ANTIGRAVITY_CONVERSATION_ID": "agy-1"}
CLAUDE = {"CLAUDE_CODE_SESSION_ID": "claude-1"}


@pytest.mark.parametrize("argv0, env, session", [
    ("bash", {}, ""), ("bash", CLAUDE, "claude-1"), ("agy", AGY, "agy-1"), ("/usr/bin/agy", AGY | CLAUDE, "agy-1"), ("bash", AGY | CLAUDE, "claude-1"),
    ("agy", AGY | {"ANTIGRAVITY_SOURCE_METADATA": '{"rootConversationId": "root-1"}'}, "root-1"),
], ids=["neither", "claude", "agy", "agy started in a claude session", "neither found above", "a subagent of agy's"])
def test_the_session_is_the_base_harness_nearest_above(argv0: str, env: dict, session: str) -> None:
    assert under(argv0, ask="session_id()", **env) == session


def test_a_claude_started_in_an_agy_session_is_claude(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in (AGY | CLAUDE | {"CLAUDE_PID": str(os.getppid())}).items():
        monkeypatch.setenv(name, value)
    assert base_harness.session_id() == "claude-1"


@pytest.mark.parametrize("args, printed", [(["-p", "hi"], "True"), (["--print=hi"], "True"), (["--prompt", "hi"], "True"),
                                           ([], "False"), (["--prompt-interactive", "hi"], "False")])
def test_a_print_mode_run_is_told_by_agys_own_command_line(args: list[str], printed: str) -> None:
    assert under("agy", *args, ask="print_mode()", **AGY) == printed


def test_a_process_that_ended_hides_what_started_it(monkeypatch: pytest.MonkeyPatch) -> None:
    ended = subprocess.Popen(["true"])
    ended.wait()
    monkeypatch.setattr(os, "getppid", lambda: ended.pid)
    assert list(base_harness.above()) == []


# ---- what agy runs ----------------------------------------------------------


def registered(event: str) -> list[str]:
    """Every command mx has agy run on the event."""
    groups = [entry for named in json.loads((MX / "hooks.json").read_text()).values() for entry in named.get(event, [])]
    return [h["command"] for g in groups for h in g.get("hooks", [g])]


@pytest.fixture
def agy(tmp_path: Path) -> dict:
    """The environment of a hook of an agy started from a Claude Code session."""
    clean = {k: v for k, v in os.environ.items() if k not in ("DISPATCH_WORKLOG", "CLAUDE_CODE_SESSION_ATTENDED")}
    return {**clean, **CLAUDE, "ANTIGRAVITY_CONVERSATION_ID": SESSION, "XDG_STATE_HOME": str(tmp_path / "state")}


def test_no_hook_decides_a_calls_permission_and_the_live_one_works_on_after_it_returned(tmp_path: Path, agy: dict) -> None:
    """agy waits for a hook, so the live one returns at once and a child of it writes the file."""
    page = tmp_path / "state" / "mx" / "session-pages" / SESSION
    page.mkdir(parents=True)
    (page / "live-calls.js").write_text('window.liveCalls = {"prompt": "go", "steps": []}\n')
    commands = registered("PreToolUse")
    assert commands
    for command in commands:
        done, held = os.pipe()  # reads as ended once the last process holding the other end has
        ran = subprocess.run(["sh", "-c", command], cwd=MX, env=agy, input=json.dumps(payload("PreToolUse", toolCall=CALL)),
                             text=True, capture_output=True, pass_fds=(held,), check=True)
        os.close(held)
        assert (ran.stdout, ran.stderr) == ("", "")
        os.read(done, 1)
        os.close(done)
    assert '"subject": "/w/a.md"' in (page / "live-calls.js").read_text()


def test_every_command_agy_runs_is_there_and_leaves_the_claude_session_that_started_agy_behind() -> None:
    events = {event for named in json.loads((MX / "hooks.json").read_text()).values() for event in named}
    for command in (c for event in events for c in registered(event)):
        words = [word.strip("'") for word in command.split()]
        assert words[:3] == ["env", "-u", "CLAUDE_CODE_SESSION_ID"]
        assert all(os.access(MX / word, os.X_OK) for word in words if word.startswith("./"))


@pytest.mark.parametrize("when, event, transcript, lines, runs", [
    ("turn-end", "PostInvocation", TRANSCRIPT, 3, True), ("turn-end", "PostInvocation", TRANSCRIPT, 8, False),
    ("context-new", "SessionStart", TRANSCRIPT, 1, True), ("context-new", "PreInvocation", COMPACTED, 15, True),
    ("context-new", "PreInvocation", TRANSCRIPT, 7, False),
])
def test_a_hook_runs_where_the_event_is_the_one_it_is_for(
    tmp_path: Path, agy: dict, when: str, event: str, transcript: Path, lines: int, runs: bool) -> None:
    given = json.dumps(payload(event, cut(tmp_path, lines, transcript), invocationNum=0))
    done = subprocess.run([str(HERE / "agy_when.py"), when, "cat"], input=given, env=agy, capture_output=True, text=True, check=True)
    assert done.stdout == (given if runs else "")
