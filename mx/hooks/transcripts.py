"""A session's transcript, read the same under every base harness.

The shape of an entry is Claude Code's own: `type`, `timestamp`, and a `message` of content blocks and a `usage`. The
session page reads its turns, steps and token counts from entries of that shape. Only the standard library, since the
live hook imports this on every tool call.
"""

import json
from collections.abc import Iterator
from pathlib import Path

BLOCK = 64 * 1024

# The input field each tool names its file or its command by, for the tools that write a file and run a shell command.
WRITES = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path"}
SHELLS = {"Bash": "command"}

# The words a step's line opens with, by its tool, and the input field it names what it acted on by.
SUMMARIES = {
    "Bash": ("ran", ("description", "command")),
    "Read": ("read", ("file_path",)),
    "Write": ("wrote", ("file_path",)),
    "Edit": ("edited", ("file_path",)),
    "MultiEdit": ("edited", ("file_path",)),
    "NotebookEdit": ("edited", ("notebook_path",)),
    "Agent": ("subagent", ("description", "prompt")),
    "Task": ("subagent", ("description", "prompt")),
    "Skill": ("skill", ("skill",)),
    "Grep": ("searched", ("pattern",)),
    "Glob": ("listed", ("pattern",)),
    "WebSearch": ("searched the web", ("query",)),
    "WebFetch": ("fetched", ("url",)),
    "ToolSearch": ("tools", ("query",)),
}
# What kind of step a tool's call is, which picks the icon its line shows.
KINDS = {"Bash": "command", "Read": "read", "Grep": "read", "Glob": "read", "Write": "write", "Edit": "write",
         "MultiEdit": "write", "NotebookEdit": "write", "Agent": "subagent", "Task": "subagent", "WebSearch": "web", "WebFetch": "web"}


def read_transcript(transcript: Path) -> list[dict]:
    """The transcript's entries."""
    return parsed(transcript.read_text().splitlines())


def parsed(lines: list[str]) -> list[dict]:
    """Each line's JSON; a line that is not JSON, as the one being written can be, is skipped."""
    entries = []
    for line in lines:
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries


def call_entry(tool: str, given: dict, at: str) -> dict:
    """The entry of one tool call made `at`, for a call the transcript does not hold yet."""
    return {"type": "assistant", "timestamp": at, "message": {"content": [{"type": "tool_use", "name": tool, "input": given}]}}


def context_tokens(transcript: Path) -> int | None:
    """What the last request sent as its prompt, everything read from and written to the cache included; None where
    the transcript holds no request."""
    for line in from_the_end(transcript):
        if b'"assistant"' not in line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if (sent := prompt_tokens(entry)) is not None:
            return sent
    return None


def prompt_tokens(entry: dict) -> int | None:
    usage = entry.get("message", {}).get("usage") if entry.get("type") == "assistant" else None
    return sum(usage.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")) if usage else None


def from_the_end(path: Path) -> Iterator[bytes]:
    """The file's lines, last first, read a block at a time, since a transcript grows to megabytes and the answer is
    in its last lines. No line where there is no file."""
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
