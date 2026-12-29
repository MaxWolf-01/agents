"""What Claude Code says of a session for mx's record of it."""

from collections.abc import Callable
from itertools import pairwise

import claude_hook
from base_harness import above, kept_status, printing_on
from claude import homes
from claude_hook import is_it
from claude_sessions import registry_entries
from claude_show import reading

HOLDS = ("--fork-session",)
REGISTRY = ".claude*/sessions/*.json"
KEPT = "Your message is back in the input box: ctrl+s sets it aside for a `/resume`, which brings it back with its images."


def runs_on(event) -> dict:
    """In print mode the end of a turn says it, and no event before."""
    hook = event.hook
    return printing_on(claude_hook, hook.get("model") or "", (hook.get("effort") or {}).get("level") or "") if claude_hook.print_mode() else kept_status(event)


def came_from(event, left: Callable[[], str]) -> tuple[str, str]:
    """It says a `/clear` and a `/branch` as it starts the new session, and which one it left only by the process that ran
    both. A `--fork-session` names the other on its command line, where the user did not pick it from a list."""
    if event.why in ("clear", "fork"):
        return event.why, left()
    argv = next((argv for pid, argv in above() if is_it(pid, argv)), [])
    if "--fork-session" not in argv or left():
        return "", ""
    return "fork", next((after for flag, after in pairwise(argv) if flag in ("--resume", "-r") and not after.startswith("-")), "")


def open_in(pid: int) -> list[str]:
    """The session its registry says the process has open."""
    return [str(entry["sessionId"]) for home in homes() for entry in registry_entries(home) if int(entry["pid"]) == pid]


def titled(event) -> str:
    return said.title if (said := reading(event.transcript)) else ""
