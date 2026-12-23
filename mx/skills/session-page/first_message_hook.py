#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""Async UserPromptSubmit hook: a new session's first message starts a look for who holds its subject (earlier.py).

Claude Code hands an async hook's `additionalContext` to the session at its next step, or with the next prompt where
the turn is over, so the first answer waits for nothing.

One file per session under $XDG_STATE_HOME/mx/first-message (~/.local/state/mx) says its first message is past. The
handoff skill's checkpoint.py leaves it for a session a /clear hands a continuation handoff to, whose first message
goes on with that. Why a first message started no look is one JSON line in `session_log.LOG`.
"""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def main() -> None:
    hook = json.load(sys.stdin)
    session, state = hook["session_id"], Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    past = state / "mx" / "first-message" / session
    if past.exists():
        return  # before the imports below, which cost a third of a second on every prompt
    import earlier
    import session_log
    from session_page import left_alone, message_text

    message = message_text(hook.get("prompt", ""))
    if not message or earlier.OWN.match(message):
        return
    transcript = Path(hook["transcript_path"])
    past.parent.mkdir(parents=True, exist_ok=True)
    past.touch()
    if why := ("switched off" if earlier.switched_off() else left_alone() or ("" if earlier.opens(message, transcript) else "not its first message")
               or ("a session of ~/work or /tmp" if earlier.left_out(transcript) else "") or earlier.no_look(message)):
        return session_log.log(session, look="none", why=why)
    if notice := earlier.first_message(message, session, Path(hook["cwd"])):
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": notice}}))


if __name__ == "__main__":
    main()
