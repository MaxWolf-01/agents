"""Read a session's transcript as entries of the common shape (`transcripts.py`), and find it."""

from collections.abc import Iterable, Iterator
from datetime import datetime
from itertools import chain
from pathlib import Path

from base_harness import claimed, holding
from transcripts import from_the_end, lines_between, loaded, parsed

ADAPTER_DEFINES = ("owns_line", "entries", "usage", "MARKS", "transcript_of", "homes", "LINE_BY_LINE")
# LINE_BY_LINE says whether each line gives its entries alone, so that a transcript that grew can be read on from where it ended.
# MARKS are the sizes, in tokens, at which a context is asked to judge whether to hand off, is asked again, and is due.


def read_transcript(transcript: Path) -> list[dict]:
    """The transcript's entries, in the common shape."""
    lines = parsed(transcript.read_text(errors="replace").split("\n"))  # no splitlines, which breaks a line at a U+2028 in its text too
    return list(claimed("transcript", lambda adapter: bool(lines) and adapter.owns_line(lines[0])).entries(lines, transcript))


def entries_from_the_start(transcript: Path) -> Iterator[dict]:
    """The same, for a caller that takes the first few: a long transcript is not read whole where its adapter reads it
    line by line."""
    with transcript.open(errors="replace") as text:
        lines = loaded(text)
        first = next(lines, {})
        yield from claimed("transcript", lambda adapter: adapter.owns_line(first)).entries(chain([first], lines), transcript)


def reads_on(transcript: Path) -> bool:
    """Whether `entries_between` may start past the transcript's start."""
    return adapter_of_transcript(transcript).LINE_BY_LINE


def entries_between(transcript: Path, start: int, end: int) -> Iterable[dict]:
    """The entries of the lines from one byte of the transcript to another, each the start of a line."""
    return adapter_of_transcript(transcript).entries(loaded(lines_between(transcript, start, end)), transcript)


def adapter_of_transcript(transcript: Path) -> object:
    with transcript.open(errors="replace") as text:
        first = next(loaded(text), {})
    return claimed("transcript", lambda adapter: adapter.owns_line(first))


def context_tokens(transcript: Path) -> int | None:
    """What the last request sent as its prompt, everything read from and written to the cache included; None where
    the transcript holds no request."""
    for line in from_the_end(transcript):
        if usage := claimed("transcript", lambda adapter: adapter.owns_line(line)).usage(line):
            return sum(usage.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    return None


def marks(transcript: Path) -> tuple[int, int, int]:
    """The MARKS of the base harness that wrote the transcript."""
    return adapter_of_transcript(transcript).MARKS


def said_since(transcript: Path, since: datetime) -> list[tuple[datetime, str]]:
    """What the agent said in the session after `since`, each text it wrote with when, oldest first. Read from the
    end, for a caller that asks again and again while the transcript grows; none where there is no transcript yet."""
    said: list[tuple[datetime, str]] = []
    adapter = None
    for line in from_the_end(transcript):
        adapter = adapter or claimed("transcript", lambda a: a.owns_line(line))
        for entry in adapter.entries([line], transcript):
            if "timestamp" not in entry:
                continue
            if (at := datetime.fromisoformat(entry["timestamp"])) <= since:
                return said[::-1]
            content = (entry.get("message") or {}).get("content")
            if entry.get("type") == "assistant" and not entry.get("isSidechain") and isinstance(content, list):
                said += [(at, b["text"]) for b in reversed(content) if b.get("type") == "text" and b["text"].strip()]
    return said[::-1]


def transcript_of(home: Path, session: str) -> Path | None:
    """The transcript of a session whose `session-pages/` is in `home`; None where there is none."""
    return holding("transcript", home).transcript_of(home, session)
