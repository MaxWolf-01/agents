"""A session's transcript, read the same under every base harness.

The shape of an entry is Claude Code's own: `type`, `timestamp`, and a `message` of content blocks and a `usage`. The
session page reads its turns, steps and token counts from entries of that shape, and Antigravity's lines are translated
into it, its tools by the names and fields Claude Code gives the same tools. Only the standard library, since the live
hook imports this on every tool call.
"""

import json
import re
from collections.abc import Iterable, Iterator
from datetime import datetime, timedelta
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

# Claude Code's name for an Antigravity tool, and for the fields it shares with it; any other tool or field keeps its own.
AGY_TOOLS = {
    "run_command": ("Bash", {"CommandLine": "command", "toolSummary": "description"}),
    "read_file": ("Read", {"Path": "file_path", "StartLine": "offset"}),
    "write_file": ("Write", {"Path": "file_path", "Content": "content"}),
    "edit_file": ("Edit", {"Path": "file_path", "Target": "old_string", "Replacement": "new_string"}),
    "search_web": ("WebSearch", {}),
    "invoke_subagent": ("Agent", {"Role": "description", "Prompt": "prompt"}),
}
# The subtype of the entry that stands where a hook sent an Antigravity turn back, which Claude Code marks nowhere.
SENT_BACK = "sent_back"
# What a tool's result opens with in an Antigravity transcript; a call still running has no second line.
AGY_HEADER = re.compile(r"Created At: .*\n(?:Completed At: (.*)\n)?")


def read_transcript(transcript: Path) -> list[dict]:
    """The transcript's entries."""
    entries = parsed(transcript.read_text().splitlines())
    return from_agy(entries) if entries and "step_index" in entries[0] else entries


def parsed(lines: list[str]) -> list[dict]:
    """Each line's JSON; a line that is not JSON, as the one being written can be, is skipped."""
    return list(loaded(lines))


def loaded(lines: Iterable[str | bytes]) -> Iterator[dict]:
    for line in lines:
        try:
            yield json.loads(line)
        except ValueError:
            continue


def from_agy(lines: list[dict]) -> list[dict]:
    """An Antigravity transcript's lines as entries. Its results name no call: they follow the reply that made the
    calls, in the calls' order. A call is dated from its result, which holds when it began."""
    entries: list[dict] = []
    open_calls: list[dict] = []  # the last reply's calls with no result yet
    resting = False  # whether the last reply ended its turn
    for line in lines:
        kind, at, text = line["type"], agy_time(line, line["created_at"]), line.get("content") or ""
        if kind == "USER_INPUT":
            if not (typed := agy_request(text)).startswith("/compact"):  # agy answers that one itself
                entries.append(user_entry(at, typed))
        elif kind == "PLANNER_RESPONSE":
            entries.append({"type": "assistant", "timestamp": at, "message": {"usage": agy_usage(line), "content": [
                *([{"type": "thinking", "thinking": line["thinking"]}] if line.get("thinking") else []),
                *([{"type": "text", "text": text}] if text else [])]}})
            named = [(f"{line['step_index']}.{i}", *from_agy_tool(c["name"], c.get("args") or {})) for i, c in enumerate(line.get("tool_calls") or [])]
            open_calls = [call_entry(tool, given, at, key) for key, tool, given in named]
            entries += open_calls
            resting = not open_calls
        elif kind == "GENERIC" and open_calls:
            call, *open_calls = open_calls
            call["timestamp"] = at
            header = AGY_HEADER.match(text)
            done = agy_time(line, header[1]) if header and header[1] else at
            entries.append(user_entry(done, [{"type": "tool_result", "tool_use_id": call["message"]["content"][0]["id"],
                                              "content": text[header.end():] if header else text,
                                              "is_error": line["status"] in ("ERROR", "INVALID", "CANCELED")}]))
        elif kind == "SYSTEM_MESSAGE" and line["source"] == "SYSTEM" and resting:  # a finished task's, which starts a turn
            entries.append(user_entry(at, text) | {"origin": {"kind": "task"}})
            resting = False
        elif kind == "SYSTEM_MESSAGE" and "injected by a PostInvocation hook" in text:
            entries.append({"type": "system", "subtype": SENT_BACK, "timestamp": at})
    return entries


def agy_time(line: dict, at: str) -> str:
    """A time of the line's, which counts whole seconds, moved on by its place in the transcript so that no two lines
    share one."""
    return (datetime.fromisoformat(at) + timedelta(microseconds=line["step_index"])).isoformat()


def agy_request(text: str) -> str:
    """What the user typed, without what Antigravity adds under it."""
    typed = re.search(r"<USER_REQUEST>\n(.*?)\n</USER_REQUEST>", text, re.S)
    return typed[1] if typed else text


def agy_usage(line: dict) -> dict:
    names = {"input_tokens": "input_tokens", "cache_read_input_tokens": "cache_read_tokens", "output_tokens": "output_tokens"}
    return {name: line[own] for name, own in names.items() if own in line}


def from_agy_tool(tool: str, given: dict) -> tuple[str, dict]:
    """An Antigravity tool and its arguments, as Claude Code names them."""
    name, fields = AGY_TOOLS.get(tool, (tool, {}))
    return name, {fields.get(k, k): v for k, v in given.items()}


def user_entry(at: str, content: object) -> dict:
    return {"type": "user", "timestamp": at, "message": {"content": content}}


def call_entry(tool: str, given: dict, at: str, key: str = "") -> dict:
    """The entry of one tool call made `at`."""
    return {"type": "assistant", "timestamp": at, "message": {"content": [{"type": "tool_use", "id": key, "name": tool, "input": given}]}}


def context_tokens(transcript: Path) -> int | None:
    """What the last request sent as its prompt, everything read from and written to the cache included; None where
    the transcript holds no request."""
    return next((sent for entry in from_the_end(transcript) if (sent := prompt_tokens(entry)) is not None), None)


def prompt_tokens(entry: dict) -> int | None:
    usage = (entry.get("message", {}).get("usage") if entry.get("type") == "assistant"
             else agy_usage(entry) if entry.get("type") == "PLANNER_RESPONSE" else None)
    return sum(usage.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")) if usage else None


def from_the_end(transcript: Path) -> Iterator[dict]:
    """The transcript's own lines, last first, skipped as `parsed` skips them; none where there is no file."""
    return loaded(lines_from_the_end(transcript))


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
