#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""PreToolUse hook on Antigravity's `send_message` and on a shell's `agentapi send-message`: refuse a message to another
session, which goes by `sessions tell`, and let one within the session's own conversations through.

Both reach any conversation on the host by its id, load it where no process has it open, and start a turn there.
A recipient the shell would expand, as `"$id"`, is not seen.
"""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from base_harness import ADAPTERS, BY_TELL, Call, by_context, read  # noqa: E402

ID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
GAP = r"(?:\s|\\\n)+"
OPTION = r"""--(?:as-user|(?:title|model)(?:=|\s+)(?:"[^"]*"|'[^']*'|[^\s"'])+)"""
BY_SHELL = re.compile(rf"""\bagentapi["']?{GAP}send-message{GAP}(?:{OPTION}{GAP})*["']?({ID})""")


def recipients(call: Call) -> list[str]:
    return [str(call.input.get("Recipient", ""))] if call.tool == "send_message" else BY_SHELL.findall(call.command)


def another_session(to: str, own: str) -> str:
    """What `sessions tell` calls the session whose conversation, or whose subagent's or swarm worker's, `to` is, where
    that is another than `own`; empty where it is `own`, or nothing known here, as `@children` is."""
    parents = dict(ADAPTERS["agy"].summaries("parent_conversation_id"))
    while parents.get(to):
        to = parents[to]
    if to == own:
        return ""
    if record := by_context(to):
        return record["code"]
    return to if to in parents else ""


def main() -> None:
    event = read(json.load(sys.stdin))
    for to in (to for call in event.calls for to in recipients(call)):
        if other := another_session(to, event.session):
            return event.answer(refuse=BY_TELL.format(to=other))


if __name__ == "__main__":
    main()
