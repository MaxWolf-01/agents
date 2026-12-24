"""Read a session's transcript as entries of the common shape (`transcripts.py`), and find it."""

from collections.abc import Iterator
from itertools import chain
from pathlib import Path

from base_harness import claimed, holding
from transcripts import from_the_end, loaded, parsed

ADAPTER_DEFINES = ("owns_line", "entries", "usage", "transcript_of", "homes")


def read_transcript(transcript: Path) -> list[dict]:
    """The transcript's entries, in the common shape."""
    lines = parsed(transcript.read_text(errors="replace").splitlines())
    return list(claimed("transcript", lambda adapter: bool(lines) and adapter.owns_line(lines[0])).entries(lines, transcript))


def entries_from_the_start(transcript: Path) -> Iterator[dict]:
    """The same, for a caller that takes the first few: a long transcript is not read whole where its adapter reads it
    line by line."""
    with transcript.open(errors="replace") as text:
        lines = loaded(text)
        first = next(lines, {})
        yield from claimed("transcript", lambda adapter: adapter.owns_line(first)).entries(chain([first], lines), transcript)


def context_tokens(transcript: Path) -> int | None:
    """What the last request sent as its prompt, everything read from and written to the cache included; None where
    the transcript holds no request."""
    for line in from_the_end(transcript):
        if usage := claimed("transcript", lambda adapter: adapter.owns_line(line)).usage(line):
            return sum(usage.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    return None


def transcript_of(home: Path, session: str) -> Path | None:
    """The transcript of a session whose `session-pages/` is in `home`; None where there is none."""
    return holding("transcript", home).transcript_of(home, session)
