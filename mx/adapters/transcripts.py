"""The common shape of a transcript's entries, which every adapter's transcript is read as, and the reading of a
transcript's lines.

The shape is Claude Code's own: `type`, `timestamp`, and a `message` of content blocks and a `usage`, its tools by the
names and fields Claude Code gives them. The session page reads its turns, steps and token counts from entries of that
shape.
An adapter adds what Claude Code says in wording of its own under a key of the shape's: `peers`, the messages in a prompt
that the user did not send, each a `name`, empty where the sender gave none, a `text`, `session`, false where the
sender is no session but a background task, a subagent or a job, and `failed`, true where it says that what it ran
failed; `titled` on an entry that gives the session a title; `classifier_allowed` on a tool's result whose call an
automatic classifier judged and let run; and `more` on one that goes on from the call's result before it, where any other
stands for that.
Only the standard library, since the live hook imports this on every tool call.
"""

import json
import re
from collections.abc import Iterable, Iterator
from datetime import datetime
from itertools import islice
from pathlib import Path

BLOCK = 64 * 1024

# The input field each tool names its file or its command by, for the tools that write a file and run a shell command.
WRITES = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path"}
SHELLS = {"Bash": "command"}

# How a message of `mx/bin/job`'s opens, with the job's name.
JOB_SAYS = re.compile(r"Job (\S+) (?:ended with exit|is still running|lost its runner)")
# What stands in a request that `mx/adapters/idle-caches` types into a session.
ASKED_BY = "(asked by idle-caches, not by the user)"
# What a message ends in that one session sends another by `mx/adapters/sessions tell`, with the sender's code,
# and `--wake` after it where the answer is to wake the sender.
TO_ANSWER = "(To answer: `sessions tell --to {}`, with the message on stdin.)"
# What mx types into a session it wakes for another's message, which its hook then hands over: what an agent wrote never
# comes the way the user's own words do.
MAIL_CAME = "New mail came. (typed by mx, not by the user)"
BY_MX = {"peers": [{"name": "mx", "text": MAIL_CAME, "session": False, "failed": False}]}
# The line a pickup starts on, which the user pastes or the hub types.
PICKUP_LINE = re.compile(r"^Continue from .*\bfirst run\b.*\bpickup\.py\b.*\n?", re.M)
JOB_FAILED = re.compile(r"Job \S+ (?:ended with exit (?!0\b)|lost its runner)")


def parsed(lines: list[str]) -> list[dict]:
    """Each line's JSON; a line that is not JSON, as the one being written can be, is skipped."""
    return list(loaded(lines))


def loaded(lines: Iterable[str | bytes]) -> Iterator[dict]:
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        yield whole(entry) if ("\\ud" if isinstance(line, str) else b"\\ud") in line else entry


HALVES = re.compile("[\ud800-\udfff]")


def whole(value: object) -> object:
    """What JSON gave, each half of a character in its strings made U+FFFD. JavaScript keeps an emoji as two halves, so a
    text it cut between them ends on one, which JSON writes as an escape and Python cannot write to a file."""
    if isinstance(value, str):
        return HALVES.sub("\ufffd", value)
    if isinstance(value, list):
        return [whole(one) for one in value]
    if isinstance(value, dict):
        return {whole(key): whole(one) for key, one in value.items()}
    return value


def user_entry(at: str, content: object) -> dict:
    return {"type": "user", "timestamp": at, "message": {"content": content}}


def call_entry(tool: str, given: dict, at: str, key: str = "") -> dict:
    """The entry of one tool call made `at`."""
    return {"type": "assistant", "timestamp": at, "message": {"content": [{"type": "tool_use", "id": key, "name": tool, "input": given}]}}


def flat(content: object) -> str:
    """A prompt's text; none for a tool result."""
    if isinstance(content, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return ""
        content = "\n\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return content if isinstance(content, str) else ""


def from_the_end(transcript: Path) -> Iterator[dict]:
    """The transcript's own lines, last first, skipped as `parsed` skips them; none where there is no file."""
    return loaded(lines_from_the_end(transcript))


def lasted(transcript: Path, key: str) -> int | None:
    """Whole seconds from the first line that holds a time under `key` to the last, among the end's 50 lines; None
    where either holds it deeper than its top level, or there is none."""
    holds = re.compile(rf'"{key}": ?"'.encode())

    def at(lines: Iterable[bytes]) -> int:
        return int(datetime.fromisoformat(json.loads(next(filter(holds.search, lines)))[key]).timestamp())
    try:
        with transcript.open("rb") as lines:
            first = at(lines)
        return at(islice(filter(None, lines_from_the_end(transcript)), 50)) - first
    except (OSError, StopIteration, ValueError, KeyError):
        return None


def lines_between(path: Path, start: int, end: int) -> Iterator[str]:
    """The lines from one byte of the file to another, each the start of a line."""
    with path.open("rb") as f:
        f.seek(start)
        while start < end and (line := f.readline(end - start)):
            start += len(line)
            yield line.decode(errors="replace")


def lines_from_the_end(path: Path) -> Iterator[bytes]:
    """Read a block at a time, since a transcript grows to megabytes and what is asked of its end is in its last
    lines."""
    try:
        end = path.stat().st_size
    except OSError:
        return
    with path.open("rb") as f:
        cut = b""  # the start of a line whose beginning an earlier block holds
        while end > 0:
            start = max(0, end - BLOCK)
            f.seek(start)
            cut, *whole = (f.read(end - start) + cut).split(b"\n")
            yield from reversed(whole)
            end = start
        yield cut
