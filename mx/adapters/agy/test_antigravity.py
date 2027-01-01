"""Antigravity's half of the adapter: its transcript read as entries, its events as a hook reads and answers them, and
which base harness a process finds itself in. The transcripts are agy's own (`fixtures/README.md`), and what is
expected of them was read off the conversation. Run: pytest test_antigravity.py"""

import fcntl
import json
import os
import re
import runpy
import shlex
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest
from hypothesis import given, strategies as st

import base_harness
import agy_also
import agy_when
from base_harness import context_tokens, read, read_transcript
from session_page import said, turn_starts
from steps import spent_of, steps_of, summary
from transcripts import MAIL_CAME

HERE = Path(__file__).resolve().parent
ADAPTERS = HERE.parent
MX = ADAPTERS.parent
TRANSCRIPT, COMPACTED, PARALLEL, SUBAGENT = (HERE / "fixtures" / f"{name}.jsonl" for name in ("transcript", "compacted", "parallel", "subagent"))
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
    steps = [s for s in steps_of(read_transcript(TRANSCRIPT)) if not s.said]
    assert [(*summary(s), s.failed) for s in steps] == [
        ("wrote", "/tmp/agy/ws/e.txt", False), ("edited", "/tmp/agy/ws/e.txt", False), ("ran", "Create asked.txt", True),
        ("ran", "Sleep and echo woke", False), ("ran", "Sleep and echo woke", False)]
    assert steps[0].output == "Created file.\n\nHOOK SAYS: the second word must be PEAR"
    assert steps[1].input == {"file_path": "/tmp/agy/ws/e.txt", "old_string": "beta", "new_string": "PEAR"}
    assert steps[2].output == "Step was canceled"
    assert steps[4].output.startswith("Duration: 12s\nCommand exited with code 0.\n\nCommand output:\nwoke"), "what the background task printed"
    assert [round((s.done - s.at).total_seconds()) for s in steps] == [1, 1, 1, 2, 15]


def test_the_users_messages_are_what_they_typed_and_a_finished_background_task_starts_a_turn_of_its_own() -> None:
    entries = read_transcript(TRANSCRIPT)
    messages = [m for _, m in said(entries)]
    assert messages[:3] == ["Reply with just the word fig, no tools.",
                            "Create e.txt containing: alpha beta. Then, with the edit_file tool, replace beta by gamma.",
                            "Run the shell command: touch asked.txt"]
    assert len(messages) == 4 and len(turn_starts(entries)) == 5
    assert [m for _, m in said(read_transcript(COMPACTED))][1:] == [
        "Also say the word kiwi at the end.", "/probe:hello world", "Is there a session password in your context? If so say it."]
    assert len(turn_starts(read_transcript(SUBAGENT))) == 2, "the subagent's answer wakes the session"


def test_a_task_that_finishes_while_the_turn_runs_starts_none(tmp_path: Path) -> None:
    """The finished task's line, moved up between the call and its result."""
    lines = TRANSCRIPT.read_text().splitlines()
    held = tmp_path / "t.jsonl"
    held.write_text("\n".join(lines[:8] + [lines[23]] + lines[8:12]))
    assert len(turn_starts(read_transcript(held))) == 2


def test_calls_made_at_once_each_get_their_own_result() -> None:
    steps = steps_of(read_transcript(PARALLEL))
    assert [(summary(s)[0], summary(s)[1].rsplit("/", 1)[-1], s.output.splitlines()[-1][:10], s.failed) for s in steps] == [
        ("read", "a.txt", "1: one", False), ("read", "b.txt", "1: two", False), ("read", "nothere.txt", "Encountere", True)]
    assert [summary(s)[0] for s in steps_of(read_transcript(SUBAGENT)) if not s.said] == ["subagent"]


def test_no_two_lines_of_one_second_fall_on_the_same_moment() -> None:
    """A record is its turn's where it was written after the prompt, which agy can date to the same second. A finished
    task's line is both a call's result and what starts a turn, which share its moment."""
    entries = read_transcript(TRANSCRIPT)
    starts = {e["timestamp"] for e in entries if "peers" in e}
    times = [datetime.fromisoformat(e["timestamp"]) for e in entries if all(s.said for s in steps_of([e])) and ("peers" in e or e["timestamp"] not in starts)]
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


def test_the_line_mx_types_to_wake_a_session_is_not_the_users(tmp_path: Path) -> None:
    held = tmp_path / "t.jsonl"
    held.write_text(json.dumps({"step_index": 0, "source": "USER_EXPLICIT", "status": "DONE", "created_at": "2026-12-18T08:59:09Z", "type": "USER_INPUT", "content": f"<USER_REQUEST>\n{MAIL_CAME}\n</USER_REQUEST>"}) + "\n")
    assert [peer["name"] for entry in read_transcript(held) for peer in entry["peers"]] == ["mx"]


def test_a_line_agy_is_still_writing_is_passed_over(tmp_path: Path) -> None:
    held = cut(tmp_path, 3)
    with held.open("a") as f:
        f.write('{"step_index": 3, "type": "PLANNER_RESP')
    assert context_tokens(held) == 10100
    assert read(payload("PostInvocation", held)).reply == "fig"
    assert len(read_transcript(held)) == 2


def test_a_reply_agy_counted_no_tokens_for_leaves_the_context_at_the_one_before(tmp_path: Path) -> None:
    held = cut(tmp_path, 3)
    with held.open("a") as f:
        f.write(json.dumps({"step_index": 3, "source": "MODEL", "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-18T08:59:09Z"}) + "\n")
    assert context_tokens(held) == 10100


def test_a_session_with_no_transcript_yet_has_no_context_to_count(tmp_path: Path) -> None:
    assert context_tokens(tmp_path / "none.jsonl") is None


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


def test_a_turn_stays_sent_back_while_tasks_finish_and_the_next_one_is_not(tmp_path: Path) -> None:
    """The finished task's line, once during the turn that was sent back and once as what starts the next."""
    lines = TRANSCRIPT.read_text().splitlines()
    for order, again in (([*lines[:4], lines[7], lines[23], lines[8], lines[4]], True), ([*lines[:5], lines[23], lines[24]], False)):
        (tmp_path / "t").write_text("\n".join(order))
        assert read(payload("PostInvocation", tmp_path / "t")).again is again


def test_a_turn_is_told_from_the_one_sent_back_before_it_whatever_its_prompt_holds(tmp_path: Path) -> None:
    """U+0085 ends a line to `str.splitlines` and not to JSON, and agy may be halfway through a letter as the hook reads."""
    lines = TRANSCRIPT.read_text().splitlines()
    asked = json.dumps(json.loads(lines[0]) | {"content": "one\x85two"}, ensure_ascii=False)
    (tmp_path / "t").write_bytes("\n".join([*lines[:5], asked, lines[4], '{"content": "ü']).encode()[:-1])
    assert read(payload("PostInvocation", tmp_path / "t")).again is False


def test_a_turn_whose_start_the_transcript_does_not_hold_was_never_sent_back(tmp_path: Path) -> None:
    (tmp_path / "t").write_text(TRANSCRIPT.read_text().splitlines(keepends=True)[2])
    assert read(payload("PostInvocation", tmp_path / "t")).again is False


def test_a_compaction_is_seen_until_the_model_is_called_again(tmp_path: Path) -> None:
    seen = [read(payload("PreInvocation", cut(tmp_path, n, COMPACTED), invocationNum=0)).why for n in (12, 13, 14, 15, 16)]
    assert seen == [None, None, "compact", "compact", None]


def test_a_subagents_event_is_the_sessions_own_with_the_subagent_named(tmp_path: Path) -> None:
    for named in (SESSION, "sub-1"):  # both stand on a reply that ends a turn
        (tmp_path / named).mkdir()
        cut(tmp_path / named, 3)
    event = read(payload("PostInvocation", tmp_path / "sub-1" / "transcript_full.jsonl", conversationId="sub-1"))
    assert (event.session, event.subagent, event.kind) == (SESSION, "sub-1", "")
    assert event.transcript == tmp_path / SESSION / "transcript_full.jsonl"


CALL = {"id": "call_1", "name": "write_file", "args": {"Path": "/w/a.md", "Content": "a"}}


@given(st.text(), st.text(), st.text())
def test_an_answer_to_a_call_that_has_not_run_says_a_refusal_alone(context: str, shown: str, refuse: str) -> None:
    """agy reads anything a PreToolUse hook prints as its decision on the call's permission."""
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()) as out:
        read(payload("PreToolUse", toolCall=CALL)).answer(context, shown, refuse)
    assert (json.loads(out.getvalue()) if refuse else out.getvalue()) == ({"decision": "deny", "reason": refuse} if refuse else "")


def test_what_a_hook_says_after_a_call_comes_under_the_calls_own_result(capsys: pytest.CaptureFixture) -> None:
    event = read(payload("PostToolUse", toolCall=CALL, result="Created file.", error=""))
    event.answer(context="the record does not parse")
    assert json.loads(capsys.readouterr().out) == {"overwriteResult": "Created file.\n\nthe record does not parse"}
    event.answer()
    assert capsys.readouterr().out == ""


# ---- which base harness a process is in -------------------------------------


AGY = {"ANTIGRAVITY_CONVERSATION_ID": "agy-1"}
CLAUDE = {"CLAUDE_CODE_SESSION_ID": "claude-1", "CLAUDE_PID": "3"}


@pytest.fixture
def within(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[dict], None]:
    """Put the check in the sessions whose variables it is given, and in no other."""
    return lambda env: [monkeypatch.setenv(name, value) for name, value in env.items()]


@pytest.mark.parametrize("env, session", [
    ({}, ""), (CLAUDE, "claude-1"), (AGY, "agy-1"), (AGY | CLAUDE, "claude-1"), (AGY | {"ANTIGRAVITY_SOURCE_METADATA": '{"rootConversationId": "root-1"}'}, "root-1"),
], ids=["neither", "claude", "agy", "both, and neither found above", "a subagent of agy's"])
def test_a_command_knows_its_session(within: Callable[[dict], None], env: dict, session: str) -> None:
    within(env)
    assert base_harness.session_id() == session


SHELL, CLAUDE_ABOVE, AGY_ABOVE = (9, ["bash", "-c", "agy"]), (3, ["node", "cli.js"]), (4, ["/usr/bin/agy"])


@pytest.mark.parametrize("above, harness", [
    ([SHELL, AGY_ABOVE, SHELL, CLAUDE_ABOVE], "agy"), ([SHELL, CLAUDE_ABOVE, SHELL, AGY_ABOVE], "claude"), ([SHELL], None), ([(4, [])], None),
], ids=["agy started in a claude session", "claude started in an agy session", "neither found above", "a process with no command line"])
def test_the_session_is_the_base_harness_nearest_above(within: Callable[[dict], None], above: list, harness: str | None) -> None:
    within(AGY | CLAUDE)
    found = base_harness.nearest([base_harness.ADAPTERS["claude"], base_harness.ADAPTERS["agy"]], above)
    assert (found and found.name) == harness


def test_a_process_that_has_ended_has_none_above_it() -> None:
    assert list(base_harness.parents(int(Path("/proc/sys/kernel/pid_max").read_text()) + 1)) == []


def test_a_command_run_for_another_has_that_ones_processes_above_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """As `job` runs `session-message address` in a pane, for a caller that may have ended by then."""
    monkeypatch.setenv("MX_ABOVE", f"{2**22 + 1} {os.getpid()}")  # the first past the highest pid Linux gives
    assert [pid for pid, _ in base_harness.above()] == [os.getpid()]
    assert os.getpid() not in [*base_harness.parents(os.getpid())]


@pytest.mark.parametrize("args, printed", [(["-p", "hi"], True), (["--print=hi"], True), (["--prompt", "hi"], True),
                                           (["--input-format", "stream-json", "--output-format", "stream-json"], True),
                                           ([], False), (["--prompt-interactive", "hi"], False)])
def test_a_print_mode_run_is_told_by_agys_own_command_line(args: list[str], printed: bool) -> None:
    assert base_harness.ADAPTERS["agy"].prints(["agy", *args]) == printed


@pytest.mark.starts_process
def test_a_command_agy_runs_finds_the_agy_above_it(own_home: Path) -> None:
    """Started by a shell that a process called agy started, itself started in a Claude Code session."""
    asks = f"{sys.executable} -c 'import base_harness; print(base_harness.session_id(), base_harness.print_mode())'; :"
    done = subprocess.run(["bash", "-c", 'exec -a agy bash -c "$0" "$@"', f"bash -c {shlex.quote(asks)}; :", "-p", "hi"], capture_output=True,
                          text=True, check=True, env=os.environ | AGY | CLAUDE | {"CLAUDE_PID": str(os.getpid()), "PYTHONPATH": str(ADAPTERS)})
    assert done.stdout.strip() == "agy-1 True"


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("name, argument", [("prüfung-der-sätze.sh", b"x"), ("check.sh", b"caf\xe9")],
                         ids=["a name the kernel cuts inside a letter", "a word in Latin-1"])
def test_a_process_above_whose_name_or_words_are_no_utf8_hides_none(tmp_path: Path, name: str, argument: bytes) -> None:
    """The kernel keeps 15 bytes of a process's name."""
    asks = "import os, base_harness; print(base_harness.began(os.getppid()), [pid for pid, _ in base_harness.above()])"
    script = tmp_path / name
    script.write_text(f"#!/bin/sh\n{sys.executable} -c {shlex.quote(asks)}; :\n")
    script.chmod(0o755)
    done = subprocess.run([os.fsencode(script), argument], capture_output=True, text=True, env=os.environ | {"PYTHONPATH": str(ADAPTERS)})
    assert done.stderr == "" and f" {os.getpid()}," in done.stdout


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


@pytest.mark.starts_process
@pytest.mark.parametrize("event", ["PreToolUse", "PostToolUse"])
def test_the_live_hook_decides_nothing_and_returns_before_its_work_is_done(tmp_path: Path, agy: dict, event: str) -> None:
    """agy waits for a hook, and reads what one prints before a call as its decision on the call's permission. The
    check holds the lock the hook's work needs, so a command that waited for its work would run into the deadline."""
    page = tmp_path / "state" / "mx" / "session-pages" / SESSION
    page.mkdir(parents=True)
    (page / "live-calls.js").write_text('window.liveCalls = {"prompt": "go", "steps": []}\n')
    command = registered(event)[-1]
    done, held = os.pipe()  # reads as ended once the last process holding the other end has
    lock = os.open(page, os.O_RDONLY)
    fcntl.flock(lock, fcntl.LOCK_EX)
    given = json.dumps(payload(event, toolCall=CALL, result="r" * 200_000, error=""))  # more than a pipe holds
    ran = subprocess.run(["sh", "-c", command], cwd=MX, env=agy, input=given, text=True, capture_output=True, pass_fds=(held,), check=True, timeout=120)
    assert (ran.stdout, ran.stderr) == ("", "")
    assert '"steps": []' in (page / "live-calls.js").read_text()
    os.close(lock)
    os.close(held)
    os.read(done, 1)
    os.close(done)
    assert '"subject": "/w/a.md"' in (page / "live-calls.js").read_text()


def test_agy_runs_each_hook_on_the_events_it_is_for() -> None:
    """The oracle is what a Claude Code session gets at the same moments (`mx/hooks/hooks.json`)."""
    runs = [(event, entry.get("matcher"), [w.rsplit("/", 1)[-1] for w in h["command"].split() if w.startswith("./") or w in ("turn-end", "context-new", "checkpoint", "start", "started", "ended")])
            for named in json.loads((MX / "hooks.json").read_text()).values() for event, entries in named.items()
            for entry in entries for h in entry.get("hooks", [entry])]
    assert sorted(runs, key=str) == sorted([
        ("PreInvocation", None, ["agy_registry.py"]),
        ("Stop", None, ["agy_registry.py"]),
        ("SessionStart", None, ["agy_when.py", "context-new", "start_hook.py"]),
        ("SessionStart", None, ["agy_when.py", "context-new", "checkpoint.py", "started"]),
        ("PreInvocation", None, ["agy_when.py", "context-new", "start_hook.py"]),
        ("SessionStart", None, ["agy_when.py", "context-new", "checkpoint.py", "start"]),
        ("PreInvocation", None, ["agy_when.py", "context-new", "checkpoint.py", "start"]),
        ("PreInvocation", None, ["checkpoint.py", "checkpoint"]),
        ("PreInvocation", None, ["agy_live.sh"]),
        ("PreToolUse", "send_message|run_command", ["agy_message.sh"]),
        ("PreToolUse", "*", ["agy_live.sh"]),
        ("PostToolUse", "write_file|edit_file", ["write_hook.py"]),
        ("PostToolUse", "*", ["agy_live.sh"]),
        ("PostInvocation", None, ["agy_when.py", "turn-end", "stop_hook.py"]),
        ("SessionStart", None, ["record_hook.py"]),
        ("PreInvocation", None, ["room_hook.sh"]),
        ("PreInvocation", None, ["record_hook.py"]),
        ("PostInvocation", None, ["record_hook.py"]),
        ("Stop", None, ["end_hook.py"]),
        ("Stop", None, ["checkpoint.py", "ended"]),
    ], key=str)
    for command in (c for event, *_ in runs for c in registered(event)):
        assert all(os.access(MX / word, os.X_OK) for word in command.split() if word.startswith("./"))


# The hooks one base harness's manifest runs and the other's does not, each with why.
ONLY = {
    "claude": {
        "live_hook.py": "agy waits for a hook, so `agy_live.sh` starts it",
        "answer_hook.py": "under agy an answered item is among the answered once its turn ends",
        "self_matching_pkill.py": "agy waits for a hook, and this one starts Python before every shell command",
        "plugin_updates.py": "agy gives a plugin no data directory to keep the version a session had in",
        "claude_message.py": "`agy_message.sh` is its counterpart",
        "claude_mail.sh": "agy checks mail between steps in `PreInvocation` via `record_hook.py` already",
    },
    "agy": {
        "agy_live.sh": "starts `live_hook.py`",
        "agy_message.sh": "`claude_message.py` is its counterpart",
        "agy_registry.py": "agy lists its running sessions nowhere",
        "agy_when.py": "agy has no event of its own for a compaction or a turn's end",
    },
}


def test_a_hook_runs_under_both_base_harnesses_or_says_why_not() -> None:
    claude, agy = (set(re.findall(r"/([\w-]+\.(?:py|sh))\b", (MX / manifest).read_text())) for manifest in ("hooks/hooks.json", "hooks.json"))
    assert (claude - agy, agy - claude) == (ONLY["claude"].keys(), ONLY["agy"].keys())


@pytest.mark.starts_process
def test_a_later_agy_given_an_earlier_ones_pid_is_another_process(tmp_path: Path, agy: dict) -> None:
    """agy leaves the record of its last session behind, and the kernel gives a pid again."""
    [ended] = [c for c in registered("Stop") if "checkpoint.py" in c]
    subprocess.run(["sh", "-c", f"{ended}; :"], cwd=MX, env=agy, input=json.dumps(payload("Stop")), text=True, check=True)
    [record] = (tmp_path / "state" / "mx" / "clear").iterdir()
    pid, began = record.name.split("-")
    assert (int(pid), record.read_text()) == (os.getpid(), SESSION)
    assert int(began) == int(Path("/proc/self/stat").read_text().rpartition(")")[2].split()[19])


@pytest.mark.parametrize("when, event, transcript, lines, runs", [
    ("turn-end", "PostInvocation", TRANSCRIPT, 3, True), ("turn-end", "PostInvocation", TRANSCRIPT, 8, False),
    ("context-new", "SessionStart", TRANSCRIPT, 1, True), ("context-new", "PreInvocation", COMPACTED, 15, True),
    ("context-new", "PreInvocation", TRANSCRIPT, 7, False),
])
def test_a_hook_runs_where_the_event_is_the_one_it_is_for(tmp_path: Path, when: str, event: str, transcript: Path, lines: int, runs: bool) -> None:
    assert agy_when.WHEN[when](read(payload(event, cut(tmp_path, lines, transcript), invocationNum=0))) == runs


def test_a_subagents_start_is_not_the_sessions() -> None:
    assert not agy_when.WHEN["context-new"](read(payload("SessionStart", conversationId="sub-1")))


@pytest.mark.starts_process
def test_the_hook_that_runs_is_given_the_event_and_its_status_is_passed_on(tmp_path: Path) -> None:
    given = json.dumps(payload("SessionStart"))
    done = subprocess.run([agy_when.__file__, "context-new", "sh", "-c", f"cat > {tmp_path / 'given'}; exit 3"], input=given, text=True)
    assert (done.returncode, (tmp_path / "given").read_text()) == (3, given)


def test_a_hook_is_not_run_on_an_event_that_is_not_its_own(tmp_path: Path, in_process: Callable[..., subprocess.CompletedProcess]) -> None:
    in_process(agy_when.main, "context-new", "touch", str(tmp_path / "ran"), stdin=json.dumps(payload("SessionStart", conversationId="sub-1")))
    assert not (tmp_path / "ran").exists()


def test_a_file_of_the_users_is_given_whole_to_the_model(tmp_path: Path, in_process: Callable[..., subprocess.CompletedProcess]) -> None:
    (file := tmp_path / "private.md").write_text("the lamp is Ada's\n")
    said = in_process(lambda: runpy.run_path(agy_also.__file__, run_name="__main__"), str(file), stdin=json.dumps(payload("SessionStart")))
    [step] = json.loads(said.stdout)["injectSteps"]
    assert step["systemMessage"]["systemMessage"].endswith("\n\nthe lamp is Ada's\n")
