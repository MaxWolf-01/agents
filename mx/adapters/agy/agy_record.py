"""What Antigravity says of a conversation for mx's record of its session."""

from collections.abc import Callable, Iterator
from pathlib import Path

from agy import home
from agy_send import open_in
from agy_sessions import title
from agy_transcript import transcript_of
from base_harness import kept_status
from transcripts import loaded

HOLDS = ("agy-running",)
REGISTRY = ".local/state/mx/agy-running/*.json"
KEPT = "Your message was not answered: Up brings it back into the input box."

runs_on = kept_status


def came_from(event, left: Callable[[], str]) -> tuple[str, str]:
    """agy says it nowhere a hook can read. A process goes from one conversation to a new one by `/clear`, which starts it
    empty, or by `/fork`, which starts it on the lines of the one before. Another it resumed holds lines of its own."""
    if not (before := left()) or before == event.session:
        return "", ""
    own, theirs = first_line(event.transcript), first_line(transcript_of(home(), before))
    if own and own == theirs:
        return "fork", before
    return ("", "") if replied(event.transcript) else ("clear", before)


def first_line(transcript: Path | None) -> dict:
    return next(lines_of(transcript), {})


def replied(transcript: Path) -> bool:
    return any(line["type"] == "PLANNER_RESPONSE" for line in lines_of(transcript))


def lines_of(transcript: Path | None) -> Iterator[dict]:
    if transcript and transcript.is_file():
        with transcript.open() as lines:
            yield from loaded(lines)


def titled(event) -> str:
    return title(event.transcript, [])
