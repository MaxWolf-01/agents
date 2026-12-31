#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""PreToolUse hook on SendMessage: refuse a message to another session, which goes by `sessions tell`, and let one to a
subagent of the session's own through.

Claude Code's own messages reach no session of another base harness, wake the one they reach, and cross machines through Anthropic.
"""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from base_harness import by_context, live_sessions, read  # noqa: E402

HOLDS = ("SendMessage",)
REASON = ("Sessions message each other by mx: `sessions tell --to {to}`, with the message on stdin. It reaches a session on any base harness "
          "and machine, and starts a turn there only with `--wake`. `sessions list --plain` shows who runs here.")
REF = re.compile(r" \[\w+\]$")


def another_session(to: str, own: str) -> str:
    """What `sessions tell` calls the session that `to` names, where that is another than the context `own`; empty for a subagent."""
    if to.startswith("uds:"):  # the address in a message that came
        return "<its name or code>"
    name = REF.sub("", to)
    for session in live_sessions():
        record = by_context(session.id) or {"code": "", "names": []}
        if session.id != own and name in (session.name, session.id, record["code"], *record["names"]):
            return record["code"] or name
    return ""


def main() -> None:
    event = read(json.load(sys.stdin))
    for call in event.calls:
        if to := another_session(str(call.input.get("to", "")), event.session):
            event.answer(refuse=REASON.format(to=to))


if __name__ == "__main__":
    main()
