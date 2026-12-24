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
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from base_harness import ADAPTERS, State, began, loaded_json, write_whole  # noqa: E402

agy = ADAPTERS["agy"]

# What the status line calls an agent at work. `tool_use` is a permission or a question open in the terminal; a tool
# that runs is `working`.
AT_WORK: dict[str, State] = {"working": "busy", "reviewing": "busy", "tool_use": "waiting"}


def main() -> None:
    given = json.load(sys.stdin)
    pid, argv = agy.process()
    if pid:
        note(given, pid, argv)


def note(given: dict, pid: int, argv: list[str]) -> None:
    """Write down what the agy running as `pid` on the command line `argv` says of its session in `given`."""
    if "agent_state" in given:
        if session := given["conversation_id"]:  # none until the first prompt
            runs(pid, argv, session, AT_WORK.get(given["agent_state"]) or resting(bool(given.get("task_count"))))
        return
    event = agy.Event(given)
    if event.subagent or (shown := agy.open_in(pid)) and event.session not in shown:
        return  # a conversation left by `/clear` still takes a turn when a command it left running ends
    runs(pid, argv, event.session, resting(not given["fullyIdle"]) if event.name == "Stop" else "busy")
    known, interactive = agy.about(agy.home(), event.session), not agy.prints(argv)
    if interactive or not known.exists():
        write_whole(known, {"cwd": str(event.cwd), "interactive": interactive})


def runs(pid: int, argv: list[str], session: str, state: State) -> None:
    running = agy.registry(agy.home()) / f"{pid}.json"
    if not running.exists():
        forget_the_ended(running.parent)
    now, same = time.time(), {"session": session, "began": began(pid), "state": state}
    before = loaded_json(running)
    changed = before["changed"] if same.items() <= before.items() else now
    write_whole(running, {**same, "interactive": not agy.prints(argv), "changed": changed, "updated": now})


def resting(tasks: bool) -> State:
    return "background" if tasks else "idle"


def forget_the_ended(registry: Path) -> None:
    for path in registry.glob("*.json"):
        if began(int(path.stem)) is None:
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
