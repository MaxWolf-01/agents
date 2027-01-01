"""`agy_message.py`, the hook that sends a message for another session by `sessions tell`, on the calls agy hands it. What agy
keeps of its conversations has the columns agy 1.6.2 gives it. Run: pytest test_agy_message.py"""

import io
import json
import runpy
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

import pytest

import agy_message
from mailbox_checks import SESSION, make_record

MX = Path(__file__).resolve().parents[2]
OWN, SUBAGENT, ITS_OWN, RECORDED, THEIR_SUBAGENT, UNRECORDED, NEW = (f"{n}f1e7b43-8ed1-4d56-874b-909cc6086ff8" for n in range(7))


def call(tool: str, by: str = OWN, **given: str) -> str:
    return json.dumps({"hookEventName": "PreToolUse", "conversationId": by, "rootConversationId": OWN, "cwd": "/w", "transcriptPath": "/t",
                       "toolCall": {"id": "call_1", "name": tool, "args": given}})


@pytest.fixture
def refused(own_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    """Why a call is refused, empty where it is not."""
    (at := own_home / ".gemini/antigravity-cli").mkdir(parents=True)
    with closing(sqlite3.connect(at / "conversation_summaries.db")) as kept, kept:
        kept.execute("CREATE TABLE conversation_summaries (conversation_id text, parent_conversation_id text NOT NULL DEFAULT '')")
        kept.executemany("INSERT INTO conversation_summaries VALUES (?, ?)", [
            (OWN, ""), (SUBAGENT, OWN), (ITS_OWN, SUBAGENT), (RECORDED, ""), (THEIR_SUBAGENT, RECORDED), (UNRECORDED, "")])
    make_record(SESSION, RECORDED)

    def why(tool: str, **given: str) -> str:
        monkeypatch.setattr("sys.stdin", io.StringIO(call(tool, **given)))
        runpy.run_path(agy_message.__file__, run_name="__main__")
        said = capsys.readouterr().out
        return json.loads(said)["reason"] if said and json.loads(said)["decision"] == "deny" else said
    return why


@pytest.mark.parametrize("to, by", [(RECORDED, SESSION[:4]), (THEIR_SUBAGENT, SESSION[:4]), (UNRECORDED, UNRECORDED)])
def test_a_message_to_another_session_is_refused_with_the_command_that_sends_it(refused, to: str, by: str) -> None:
    assert f"`sessions tell --to {by}`" in refused("send_message", Recipient=to, Message="merged")


@pytest.mark.parametrize("to", [OWN, SUBAGENT, ITS_OWN, NEW, "@children"])
def test_a_message_within_the_session_passes(refused, to: str) -> None:
    """NEW is a subagent agy has not listed yet."""
    assert refused("send_message", Recipient=to, Message="go on") == ""
    assert refused("send_message", by=SUBAGENT, Recipient=to, Message="done") == ""
    assert refused("run_command", CommandLine=f'agentapi send-message "{to}" "read what {RECORDED} merged"') == ""


@pytest.mark.parametrize("command", [
    'agentapi send-message "{to}" merged', "cd /w && agy agentapi send-message --title='it is done' {to} 'merged it'",
    'agentapi send-message --as-user --model pro --title="from {own}" \\\n  {to} x',
    '"$ANTIGRAVITY_AGENTAPI_EXE" agentapi send-message {own} x; ~/bin/agentapi send-message {to} x'])
def test_a_shell_that_messages_another_session_is_refused(refused, command: str) -> None:
    assert f"`sessions tell --to {SESSION[:4]}`" in refused("run_command", CommandLine=command.format(to=RECORDED, own=OWN))


@pytest.mark.parametrize("command", ["agy --conversation {to}", "agentapi get-conversation-metadata {to}", "sessions tell --to {to} < /w/a.md",
                                     "grep -rn 'agentapi send-message' /w; sessions tell --to {to} < /w/a.md", 'agentapi send-message "$sub" x; agy --conversation {to}'])
def test_any_other_command_that_names_a_session_passes(refused, command: str) -> None:
    assert refused("run_command", CommandLine=command.format(to=RECORDED)) == ""


@pytest.mark.full_path
@pytest.mark.starts_process
@pytest.mark.parametrize("given, by", [
    (call("send_message", Recipient=RECORDED, Message="merged"), SESSION[:4]),
    (call("run_command", CommandLine=f'agentapi send-message "{RECORDED}" merged'), SESSION[:4]), (call("run_command", CommandLine="ls"), "")])
def test_the_command_agy_runs_before_a_call_refuses_it_or_says_nothing(refused, given: str, by: str) -> None:
    entries = [entry for named in json.loads((MX / "hooks.json").read_text()).values() for entry in named.get("PreToolUse", [])]
    [command] = [hook["command"] for entry in entries if entry["matcher"] != "*" for hook in entry["hooks"]]
    said = subprocess.run(["sh", "-c", command], cwd=MX, input=given, capture_output=True, text=True, check=True).stdout
    assert f"`sessions tell --to {by}`" in json.loads(said)["reason"] if by else said == ""
