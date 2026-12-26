"""What Antigravity says of a conversation for mx's record of its session."""

from collections.abc import Callable, Iterator
from pathlib import Path

from agy_send import open_in
from agy_sessions import title
from base_harness import kept_status
from transcripts import loaded

HOLDS = ("agy-running",)
REGISTRY = ".local/state/mx/agy-running/*.json"
KEPT = "Your message was not answered: Up brings it back into the input box."

runs_on = kept_status


def came_from(event, left: Callable[[], str]) -> tuple[str, str]:
    """agy says it nowhere a hook can read. A process goes from one conversation to a new one by `/clear`, whose steps
    count from 0, or by `/fork`, whose steps count on from the one before. One it resumed holds an answer already."""
    if not (before := left()) or before == event.session:
        return "", ""
    lines = list(lines_of(event.transcript))
    if any(line["type"] == "PLANNER_RESPONSE" for line in lines):
        return "", ""
    return "fork" if lines and lines[0]["step_index"] else "clear", before


def lines_of(transcript: Path) -> Iterator[dict]:
    if transcript.is_file():
        with transcript.open() as lines:
            yield from loaded(lines)


def titled(event) -> str:
    return title(event.transcript, [])
