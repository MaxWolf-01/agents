#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Keep the registry of running agy sessions (`agy.registry`), and what is known of each session once its process has
ended (`agy.about`), from what agy hands a hook or the status line on stdin.

agy runs no hook when a turn is cancelled, when it asks for a permission, or when a session is resumed or left by
`/clear`. The status line runs on each of those, so where it is set up it corrects what the last hook wrote.

Prints nothing. Only the standard library, since agy waits for it.
"""

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from base_harness import ADAPTERS, State, began  # noqa: E402

agy = ADAPTERS["agy"]

# What the status line calls an agent at work. `tool_use` is a permission or a question open in the terminal; a tool
# that runs is `working`.
AT_WORK: dict[str, State] = {"working": "busy", "reviewing": "busy", "tool_use": "waiting"}


def main() -> None:
    given = json.load(sys.stdin)
    pid, argv = agy.process()
    if not pid:
        return
    if "agent_state" in given:
        session, cwd = given["conversation_id"], given["cwd"]
        state = AT_WORK.get(given["agent_state"]) or resting(bool(given.get("task_count")))
    else:
        event = agy.Event(given)
        if event.subagent:
            return
        session, cwd = event.session, str(event.cwd)
        state = resting(not given["fullyIdle"]) if event.name == "Stop" else "busy"
    if not session:  # a terminal agy whose first prompt is still to come
        return
    running = agy.registry(agy.home()) / f"{pid}.json"
    if not running.exists():
        forget_the_ended(running.parent)
    write(running, {"session": session, "began": began(pid), "state": state, "updated": time.time()})
    known, interactive = agy.about(agy.home(), session), not agy.prints(argv)
    if interactive or not known.exists():
        write(known, {"cwd": cwd, "interactive": interactive})


def resting(tasks: bool) -> State:
    return "background" if tasks else "idle"


def forget_the_ended(registry: Path) -> None:
    for path in registry.glob("*.json"):
        if began(int(path.stem)) is None:
            path.unlink(missing_ok=True)


def write(path: Path, entry: dict) -> None:
    """Whole or not at all, since a reader may come at any moment."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(f".{os.getpid()}")
    partial.write_text(json.dumps(entry))
    partial.replace(path)


if __name__ == "__main__":
    main()
