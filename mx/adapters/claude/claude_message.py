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
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from base_harness import by_context, every_session, live_sessions, meant, read  # noqa: E402

HOLDS = ("SendMessage",)
REASON = ("Sessions message each other by mx: `sessions tell --to {to}`, with the message on stdin. It reaches a session on any base harness "
          "and machine, and starts a turn there only with `--wake`. `sessions list --plain` shows who runs here.")
REF = re.compile(r" \[\w+\]$")


def another_session(to: str, own: str) -> str:
    """What `sessions tell` calls the session that `to` names, where that is another than the context `own`; empty for a subagent."""
    if to.startswith(("uds:", "bridge:")):  # an address of one here, and of one on another machine
        return "<its name or code>"
    name = REF.sub("", to)
    _, records = every_session(time.time())
    others = [record for record in records if record["state"] != "ended" and own not in (context["id"] for context in record["contexts"])]
    if found := meant(name, others):
        return found[0]["code"]
    here = next((session for session in live_sessions() if session.id != own and name in (session.name, session.id)), None)
    return (by_context(here.id) or {"code": name})["code"] if here else ""


def main() -> None:
    event = read(json.load(sys.stdin))
    for call in event.calls:
        if to := another_session(str(call.input.get("to", "")), event.session):
            event.answer(refuse=REASON.format(to=to))


if __name__ == "__main__":
    main()
