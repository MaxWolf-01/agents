#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""Async UserPromptSubmit hook: a new session's first message starts a look for who holds its subject (earlier.py).

Claude Code hands what an async hook answers to the session at its next step, or with the next prompt where the turn is
over, so the first answer waits for nothing. Antigravity waits for every hook and hears nothing of one
started in the background, so agy's manifest does not run this one.

One file per session under $XDG_STATE_HOME/mx/first-message (~/.local/state/mx) says its first message is past. The
handoff skill's checkpoint.py leaves it for a session a /clear hands a continuation handoff to, whose first message
goes on with that. Why a first message started no look is one JSON line in `session_log.LOG`.
"""

import os
import json
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2] / "adapters")]

from base_harness import read, state  # noqa: E402


def main() -> None:
    event = read(json.load(sys.stdin))
    session, past = event.session, state() / "first-message" / event.session
    if past.exists() or event.from_session:
        return  # before the imports below, which cost a third of a second on every prompt
    import earlier
    import session_log
    from session_page import left_alone, message_text

    message = message_text(event.prompt)
    if not message or earlier.OWN.match(message):
        return
    past.parent.mkdir(parents=True, exist_ok=True)
    past.touch()
    if why := ("switched off" if os.environ.get(earlier.OFF) != "on" else left_alone() or ("" if earlier.opens(message, event.transcript) else "not its first message")
               or ("a session of ~/work or /tmp" if earlier.left_out(event.cwd) else "") or earlier.no_look(message)):
        return session_log.log(session, look="none", why=why)
    if notice := earlier.first_message(message, session, event.cwd):
        event.answer(context=notice)


if __name__ == "__main__":
    main()
