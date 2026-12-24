#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Async hook: the tool calls of the turn under way, written beside the session's page as they
happen (`LIVE`), which the page polls while it is in view. The page itself is rendered only as a
turn ends, and its log (`session_page.LOG`) holds only turns that ended.

It runs on these events (`base_harness.Kind`), each handing it its JSON on stdin:

- A prompt starts the turn, holding what was said and no calls, where none is under way.
  One that finds a turn arrived before the Stop hook ended it: a message sent mid-turn, a
  background agent reporting back, or the prompt after a turn the user interrupted, which fires no
  Stop. Each continues the turn under way, which the next render pairs with the same record, so
  its calls stay; what was said is added, and the line that says what the agent is doing goes, since
  it was written without it.
- A call is added, with no result yet, and has that line written anew (now_line.py), in a process of
  its own, where the last was asked for NOW_LINE_EVERY_S ago or longer.
- Either brings what the agent said since the last one, read from the end of the transcript, where a
  text stands by the time its message's calls are done.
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
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2] / "adapters")]

from base_harness import Call, Event, home, read as event_of, said_since  # noqa: E402
from steps import Step, images_of, keep_images, result_text, shown  # noqa: E402

# Beside the page, as a script setting `window.liveCalls` to an object, or to null with no turn under
# way: `prompt`, the first line of what started the turn; `heard`, all that was said to it, each
# {"at", "text", "user"}, `user` false where another session or a subagent said it; `steps`, a list of
# `steps.shown` by when each began, each with its call's id, or one of its own for a text; and `now`,
# {"line", "asked"}, once now_line.py wrote it.
LIVE = "live-calls.js"
PREFIX = "window.liveCalls = "
HEARD = 2000  # the characters kept of each message, since the page loads the file again and again
NOW_LINE_EVERY_S = 60
NOW_LINE_ASKED = "now-line-asked"  # in the session's directory, an empty file touched as a now line is asked for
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
        asks = event.kind == "call" and now_line_due(directory, time.time())
    if asks:
        ask_now_line(directory)


def now_line_due(directory: Path, now: float) -> bool:
    """Whether a now line is to be asked for as of `now`, which then counts as asked."""
    live, asked = read(directory / LIVE), directory / NOW_LINE_ASKED
    if not live or not live.get("heard") or (asked.exists() and now - asked.stat().st_mtime < NOW_LINE_EVERY_S):
        return False
    asked.touch()
    os.utime(asked, (now, now))
    return True


def ask_now_line(directory: Path) -> None:
    subprocess.Popen([sys.executable, str(Path(__file__).with_name("now_line.py")), str(directory)],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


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
        said = {"at": now.isoformat(), "text": event.prompt[:HEARD], "user": not event.from_session}
        live = live or {"prompt": first_line(event.prompt), "steps": []}
        return write(path, {k: v for k, v in live.items() if k != "now"} | {"heard": [*live.get("heard", []), said]})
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
    # what the last look found, else the turn's start: what the agent said before that was another turn's
    since = [s["at"] for s in live["steps"] if s["kind"] == "said"] or [h["at"] for h in live.get("heard", [])[:1]]
    if since:
        live["steps"] += [shown(Step(at, "", output=text, said=True)) | {"id": f"said {at.isoformat()}"}
                          for at, text in said_since(event.transcript, datetime.fromisoformat(since[-1]))]
        live["steps"].sort(key=lambda s: datetime.fromisoformat(s["at"]))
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
