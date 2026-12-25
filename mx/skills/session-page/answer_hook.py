#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""Async hook: a prompt that answers an item of the session's page renders the page
at once, so the item is among the answered ones while the turn that takes the answer still runs.

It reads the hook JSON on stdin. The transcript may not hold the prompt yet, so the page is read as
though it ended on it. A prompt with no answer line (`session_page.ANSWER_LINE`), one another session
sent, a session with no page, and records that do not parse, which the Stop hook sends back, leave the page as it is.
Each render is one JSON line in `session_log.LOG`, beside the other hooks'.
"""

import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2] / "adapters")]

from base_harness import home, read  # noqa: E402
from transcripts import user_entry  # noqa: E402


def main() -> None:
    event = read(json.load(sys.stdin))
    if event.from_session or not re.search(r"^[QA]\d+:", event.prompt, re.M):
        return  # before the imports below, which cost a third of a second on every prompt
    import session_log
    from live_hook import locked
    from session_dir import left_alone, pages_directory
    from session_page import PAGE, RecordError, read_session, said, write_page

    directory = pages_directory(home(), event.session)
    prompt = user_entry(datetime.now(UTC).isoformat(), event.prompt)
    if left_alone() or not (directory / PAGE).is_file() or not said([prompt]):
        return
    with locked(directory):
        try:
            write_page(read_session(directory, event.transcript, pending=(prompt,)), datetime.now())
        except RecordError as e:
            session_log.log(event.session, answer="page left as it was", why=str(e))
            return
    session_log.log(event.session, answer="page rendered")


if __name__ == "__main__":
    main()
