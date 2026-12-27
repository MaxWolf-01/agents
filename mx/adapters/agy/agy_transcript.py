"""Antigravity's transcripts, translated into the common shape (`transcripts.py`), its tools by the names and fields Claude
Code gives the same tools."""

import re
from collections.abc import Iterable
from datetime import datetime, timedelta
from pathlib import Path

from agy import LOG, about, agy_directory, conversation_of, home
from base_harness import loaded_json
from transcripts import JOB_SAYS, call_entry, user_entry

HOLDS = ("PLANNER_RESPONSE", "USER_INPUT", "step_index", "run_command", "read_file", "invoke_subagent")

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
# A message in the wrapper Antigravity gives it: its sender's id, its text.
MESSAGE = re.compile(r"<SYSTEM_MESSAGE>\n\[Message\] timestamp=\S+ sender=(\S+) priority=\S+ content=(.*)\n</SYSTEM_MESSAGE>", re.S)
# What the result of a call that starts a subagent names it by, which is the sender of the subagent's messages.
SUBAGENT = re.compile(r'"conversationId":\s*"([^"]+)"')
# What a tool's result opens with in an Antigravity transcript; a call still running has no second line.
AGY_HEADER = re.compile(r"Created At: .*\n(?:Completed At: (.*)\n)?")


def owns_line(line: dict) -> bool:
    return "step_index" in line


def entries(lines: Iterable[dict], transcript: Path) -> list[dict]:
    """The lines translated, each with what agy writes nowhere in them: the directory the session runs in, and, as
    Claude Code marks it, that someone sat at it."""
    known = loaded_json(about(home(), conversation_of(transcript)))
    keys = ({"cwd": known["cwd"]} if known else {}) | ({"entrypoint": "cli"} if known.get("interactive") else {})
    return [entry | keys for entry in translated(lines)]


def translated(lines: Iterable[dict]) -> list[dict]:
    """An Antigravity transcript's lines as entries. Its results name no call: they follow the reply that made the
    calls, in the calls' order. A call is dated from its result, which holds when it began."""
    entries: list[dict] = []
    open_calls: list[dict] = []  # the last reply's calls with no result yet
    subagents: set[str] = set()
    resting = False  # whether the last reply ended its turn
    for line in lines:
        kind, at, text = line["type"], agy_time(line, line["created_at"]), line.get("content") or ""
        if kind == "USER_INPUT":
            if not (typed := agy_request(text)).startswith("/compact"):  # agy answers that one itself
                entries.append(user_entry(at, typed))
        elif kind == "PLANNER_RESPONSE":
            entries.append({"type": "assistant", "timestamp": at, "message": {"usage": usage(line), "content": [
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
            if call["message"]["content"][0]["name"] == "Agent":
                subagents.update(SUBAGENT.findall(text))
            done = agy_time(line, header[1]) if header and header[1] else at
            entries.append(user_entry(done, [{"type": "tool_result", "tool_use_id": call["message"]["content"][0]["id"],
                                              "content": text[header.end():] if header else text,
                                              "is_error": line["status"] in ("ERROR", "INVALID", "CANCELED")}]))
        elif kind == "SYSTEM_MESSAGE" and line["source"] == "SYSTEM" and resting:  # starts a turn
            entries.append(user_entry(at, text) | {"peers": [peer(text, subagents)]})
            resting = False
        elif kind == "SYSTEM_MESSAGE" and line["source"] == "SYSTEM" and entries and "peers" in entries[-1]:  # came with it
            entries[-1]["peers"].append(peer(text, subagents))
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


def peer(text: str, subagents: set[str]) -> dict:
    """A message Antigravity gave the session, as `peers` holds one. agy names a sender by its id alone: a background
    task's is `<conversation>/task-<n>`, any other is a conversation's."""
    message = MESSAGE.search(text)
    if not message:  # a wrapper of another agy version's
        return {"name": "Antigravity", "text": text, "session": False}
    sender, said = message.groups()
    if job := JOB_SAYS.match(said):
        name = f"job {job[1]}"
    elif "/task-" in sender:
        name = "background task"
    else:
        name = "subagent" if sender in subagents else ""
    return {"name": name, "text": said.strip(), "session": not name}


def usage(line: dict) -> dict | None:
    """A reply's tokens, by the names the common shape gives them; None for any other line."""
    if line.get("type") != "PLANNER_RESPONSE":
        return None
    names = {"input_tokens": "input_tokens", "cache_read_input_tokens": "cache_read_tokens", "output_tokens": "output_tokens"}
    return {name: line[own] for name, own in names.items() if own in line}


def from_agy_tool(tool: str, given: dict) -> tuple[str, dict]:
    """An Antigravity tool and its arguments, as Claude Code names them."""
    name, fields = AGY_TOOLS.get(tool, (tool, {}))
    return name, {fields.get(k, k): v for k, v in given.items()}


def transcript_of(home: Path, session: str) -> Path | None:
    there = agy_directory() / "brain" / session / LOG
    return there if there.is_file() else None
