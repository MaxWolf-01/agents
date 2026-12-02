#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""SessionStart hook: a session whose page someone reads starts with the session page's rules.

It reads the SessionStart hook JSON on stdin and answers with RULES.md as context for the session.
hooks.json runs it where the context lacks them: a new session, a `/clear` and a compaction. A resumed
or forked session continues a transcript that already carries the context its start was given.
It answers nothing for a session nobody reads the page of (`session_page.left_alone`), nor for one
the session page does not serve: no directory yet, and outside a project with an agent repo. A
subagent starts no session, so it never reads them.

The decision is one JSON line in `turn_review.LOG`, beside the other hooks'.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import turn_review  # noqa: E402
from session_page import left_alone, session_directory  # noqa: E402

RULES = Path(__file__).resolve().parent / "RULES.md"


def context(cwd: Path, session: str) -> tuple[str, str]:
    """The session's starting context, empty where it gets none, and why, for the log."""
    if unread := left_alone():
        return "", unread
    if session_directory(cwd, session) is None:
        return "", "no project with an agent repo"
    return RULES.read_text(), "rules given"


def main() -> None:
    hook = json.load(sys.stdin)
    given, why = context(Path(hook["cwd"]), hook["session_id"])
    turn_review.log(hook["session_id"], start=hook.get("source"), why=why)
    if given:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": given}}))


if __name__ == "__main__":
    main()
