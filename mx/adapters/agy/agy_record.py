"""What Antigravity says of a conversation for mx's record of its session."""

from collections.abc import Callable

import agy_hook
from agy_send import open_in
from agy_sessions import title
from base_harness import kept_status, printing_on
from transcripts import loaded

HOLDS = ("agy-running",)
REGISTRY = ".local/state/mx/agy-running/*.json"
KEPT = "Up brings your message back into the input box, and its images stay in the conversation."


def runs_on(event) -> dict:
    return printing_on(agy_hook, event.hook["modelName"]) if agy_hook.print_mode() else kept_status(event)


def came_from(event, left: Callable[[], str]) -> tuple[str, str]:
    """agy says it nowhere a hook can read. A process goes from one conversation to a new one by `/clear`, whose steps
    count from 0, or by `/fork`, whose steps count on from the one before. One it resumed holds an answer already."""
    if not (before := left()) or before == event.session:
        return "", ""
    lines = list(loaded(event.transcript.read_bytes().splitlines()))
    if any(line["type"] == "PLANNER_RESPONSE" for line in lines):
        return "", ""
    return "fork" if lines and lines[0]["step_index"] else "clear", before


def titled(event) -> str:
    return title(event.transcript, [])
