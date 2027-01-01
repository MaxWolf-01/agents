"""`claude_message.py`, the hook that sends a message for another session by `sessions tell`, on the calls Claude Code hands it."""

import io
import json
import runpy
import sys
from pathlib import Path

import pytest

import base_harness
import claude_message
from mailbox_checks import CONTEXT, SESSION, make_record

OWN = "ctx-own"
FAR = "wf99kx42rtmy7x6w"


@pytest.fixture
def refused(own_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    """Why a call to that address is refused, empty where it is not; beside this session run one mx has a record of, one it has none of, and one on another machine."""
    record = make_record(SESSION, CONTEXT)
    monkeypatch.setattr(base_harness, "every_session", lambda _: ([], [
        record | {"was": {}, "state": "idle"},
        record | {"id": FAR, "code": FAR[:4], "names": ["board"], "contexts": [{"id": "ctx-far"}], "was": {}, "state": "busy"},
        record | {"id": "ended", "code": "ende", "names": ["researcher"], "contexts": [{"id": "ctx-old"}], "was": {}, "state": "ended"}]))
    live = [base_harness.LiveSession(id, own_home / ".claude", "", pid=1, name=name, state="idle", updated=0)
            for id, name in ((OWN, "mine"), (CONTEXT, "agents-46"), ("ctx-new", "agents-47"))]
    monkeypatch.setattr(base_harness, "live_sessions", lambda: live)

    def why(to: str) -> str:
        given = {"hook_event_name": "PreToolUse", "session_id": OWN, "tool_name": "SendMessage", "tool_input": {"to": to, "message": "merged"}}
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(given)))
        runpy.run_path(claude_message.__file__, run_name="__main__")
        said = capsys.readouterr().out
        return json.loads(said)["hookSpecificOutput"]["permissionDecisionReason"] if said else ""
    return why


@pytest.mark.parametrize("to, by", [("agents-46", SESSION[:4]), ("agents-46 [3fa9c1]", SESSION[:4]), ("work", SESSION[:4]), (SESSION[:4], SESSION[:4]),
                                    ("agents-47", "agents-47"), ("board", FAR[:4]),
                                    ("uds:/run/user/1000/cc-socks/77.sock", "<its name or code>"), ("bridge:session_01AbCd", "<its name or code>")])
def test_a_message_to_another_session_is_refused_with_the_command_that_sends_it(refused, to: str, by: str) -> None:
    assert f"`sessions tell --to {by}`" in refused(to)


@pytest.mark.parametrize("to", ["researcher", "mine"])
def test_a_message_to_an_agent_of_the_sessions_own_passes(refused, to: str) -> None:
    assert refused(to) == ""
