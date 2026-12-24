#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Async hook: the tool calls of the turn under way, written beside the session's page as they
happen (`LIVE`), which the page's log polls while it is open. The page itself is rendered only as a
turn ends, and its log (`session_page.LOG`) holds only turns that ended.

It runs on these events (`base_harness.Kind`), each handing it its JSON on stdin:

- A prompt starts the turn, holding the prompt and no calls, where none is under way.
  One that finds a turn arrived before the Stop hook ended it: a message sent mid-turn, a
  background agent reporting back, or the prompt after a turn the user interrupted, which fires no
  Stop. Each continues the turn under way, which the next render pairs with the same record, so
  its calls stay.
- A call is added, with no result yet.
- Calls done get their results, the text the model reads and the images it sees, which are files
  beside the page (`steps.IMAGES`), and a failed one is marked so.

The Stop hook empties the file (`no_turn`) once the page holds the turn, and leaves it there: the
log polls it, and a browser logs an error for each load of a missing script. Events after it find no
turn and leave it so: only a prompt starts one. Two calls of one batch run their hooks at once, so
each rewrite holds a lock on the session's directory, and a result that comes before its call's
own event adds the call itself.

It leaves alone a subagent's calls, and a session with no directory: one whose first turn has not
ended yet, or one nobody reads the page of (`session_page.left_alone`), which never gets one.
"""

import fcntl
import json
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2] / "adapters")]

from base_harness import Call, Event, home, read as event_of  # noqa: E402
from steps import Step, images_of, keep_images, result_text, shown  # noqa: E402

# Beside the page, as a script setting `window.liveCalls` to {"prompt", "steps"}, or to null with no
# turn under way; `steps` is a list of `steps.shown`, each with its call's id.
LIVE = "live-calls.js"
PREFIX = "window.liveCalls = "
PAGES = "session-pages"  # session_page.PAGES, which this does not import: it costs a third of a second


def main() -> None:
    event = event_of(json.load(sys.stdin))
    if event.subagent:
        return
    directory = home() / PAGES / event.session
    if not directory.is_dir():
        return
    with locked(directory):
        update(directory / LIVE, event, datetime.now(UTC))


def no_turn(directory: Path) -> None:
    """Have the live file of the session's `directory` say that no turn is under way."""
    with locked(directory):
        write(directory / LIVE, None)


@contextmanager
def locked(directory: Path) -> Iterator[None]:
    lock = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield
    finally:
        os.close(lock)


def update(path: Path, event: Event, now: datetime) -> None:
    """Apply the event to the live file at `path`, as of `now`."""
    live = read(path)
    if event.kind == "prompt":
        return None if live else write(path, {"prompt": first_line(event.prompt), "steps": []})
    if live is None or event.kind not in ("call", "calls done"):
        return
    steps = {s["id"]: s for s in live["steps"]}

    def step_of(call: Call) -> dict:
        """The step of the call the event names, added where its own event has not come yet."""
        if call.id not in steps:
            steps[call.id] = shown(Step(now, call.tool, call.input)) | {"id": call.id}
            live["steps"].append(steps[call.id])
        return steps[call.id]

    for call in event.calls:
        step = step_of(call)
        if call.failed:
            step.update(failed=True, done=step["done"] or now.isoformat(), output=step["output"] or result_text(call.output))
        elif event.kind == "calls done":
            images = images_of(call.output)
            keep_images(images, path.parent)
            step.update(output=result_text(call.output), images=[image.path for image in images], done=now.isoformat())
    write(path, live)


def first_line(text: str) -> str:
    return next((line.strip() for line in text.splitlines() if line.strip()), "")


def read(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text().removeprefix(PREFIX))
    except (FileNotFoundError, ValueError):
        return None


def write(path: Path, live: dict | None) -> None:
    """Replace the file whole, so the page never loads one half written."""
    part = path.with_suffix(".part")
    part.write_text(f"{PREFIX}{json.dumps(live, ensure_ascii=False)}\n")
    part.replace(path)


if __name__ == "__main__":
    main()
