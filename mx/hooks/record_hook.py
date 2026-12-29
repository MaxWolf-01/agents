#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Keep mx's record of the session a hook's event happens in (`operation_record.py`), from its first prompt on.

It reads the hook's JSON on stdin: a prompt, a turn's end, and a start that follows a `/clear`, a fork, a compaction or a
resume. A session is told its id where that is new to its context. The user who opens a session that is open in another
window is told so at once, and a prompt in a process that does not go on with the session is refused.

Whatever fails here, the session goes on without its record, and the user is told once. A file `off` beside the records
stops all of it.
Only the standard library, since every prompt waits for it.
"""

import json
import os
import sys
import tempfile
import time
from contextlib import suppress
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "adapters"))

from base_harness import compacted, harness_process, off, prompted, read, resumed, turn_ended, went_over, within  # noqa: E402

DEADLINE = 4  # seconds a prompt waits for the record, as for a lock whose holder hangs
TOLD = ("mx knows this session as {code}, the start of its id {id}. It keeps the id through every handoff, /clear, compaction, rename, "
        "move and resume, and the user may name the session by either. `sessions records {code}` prints its record.")


def main(deadline: float = DEADLINE) -> None:
    event = read(json.load(sys.stdin))
    try:
        with within(deadline):
            said = kept(event)
    except Exception as why:  # whatever it is, it must not keep the user from their work
        said = {"shown": f"mx keeps no record of this session for now, and it goes on without: {type(why).__name__}: {why}"} if first_time(event.session) else {}
    if said:
        event.answer(**said)


def kept(event) -> dict[str, str]:
    """Keep the record by an event, and say what to answer it."""
    adapter, pid = harness_process()
    if event.subagent or not pid or off():
        return {}
    if event.kind != "session start" and (shown := adapter.open_in(pid)) and event.session not in shown:
        return {}  # a conversation the process left still takes a turn when a command it left running ends
    now, told, called, session = time.time(), "", "", None
    if event.kind == "prompt":
        done = prompted(adapter, event, pid, now)
        called = done.record["code"]
        if done.refused:
            return {"refuse": done.refused, "called": called}
        told, session = done.told, done.record if done.new else None
    elif event.kind == "turn end":
        turn_ended(adapter, event, pid, now)
    elif event.why == "resume":
        record, shown = resumed(adapter, event, pid, now)
        return {"shown": shown, "called": record["code"] if record else ""}
    elif event.why in ("clear", "fork"):
        session = went_over(adapter, event, pid, now)
    if event.why == "compact":  # after the prompt, which agy sends as the same event and which may be refused
        session = compacted(adapter, event, pid, now) or session
    known = TOLD.format(**session) if session else ""
    return {"context": " ".join(filter(None, (told, known))), "shown": told, "called": called}


def first_time(session: str) -> bool:
    """Whether the user has not been told of this session, noted away from the records, which may be what fails."""
    said = Path(tempfile.gettempdir()) / f"mx-no-record-{os.getuid()}-{session}"
    if said.exists():
        return False
    with suppress(OSError):
        said.touch()
    return True


if __name__ == "__main__":
    main()
