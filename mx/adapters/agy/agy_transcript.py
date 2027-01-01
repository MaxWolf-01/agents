"""Antigravity's transcripts, translated into the common shape (`transcripts.py`), its tools by the names and fields Claude
Code gives the same tools."""

import re
from collections.abc import Iterable
from datetime import datetime, timedelta
from pathlib import Path

from agy import LOG, about, agy_directory, conversation_of, home
from base_harness import loaded_json
from transcripts import BY_MX, JOB_FAILED, JOB_SAYS, MAIL_CAME, call_entry, user_entry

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
# What the first result of a call that goes on without its turn names the task or the subagents by, each the sender of
# the messages that bring the rest.
STARTED = {"Bash": re.compile(r"Tool is running as a background task with task id: (\S+)"), "Agent": re.compile(r'"conversationId":\s*"([^"]+)"')}
# How a background task's last message opens, and what it says of a command that failed, above what the command printed.
FINISHED = re.compile(r'\ATask id "[^"]*" finished with result:\n')
FAILED = re.compile(r"^Command exited with code (?!0\.)", re.M)
# What a tool's result opens with in an Antigravity transcript; a call still running has no second line.
AGY_HEADER = re.compile(r"Created At: .*\n(?:Completed At: (.*)\n)?")


def owns_line(line: dict) -> bool:
    return "step_index" in line


LINE_BY_LINE = False
# Below the 512,000 tokens at which agy 1.6.2 compacts a conversation by itself, as its `/context` says for Gemini 4 Neon and 3.1 Pro.
MARKS = (300_000, 400_000, 450_000)


def entries(lines: Iterable[dict], transcript: Path) -> list[dict]:
    """The lines translated, each with what agy writes nowhere in them: the directory the session runs in, and, as
    Claude Code marks it, that someone sat at it."""
    known = loaded_json(about(home(), conversation_of(transcript)))
    keys = ({"cwd": known["cwd"]} if known else {}) | ({"entrypoint": "cli"} if known.get("interactive") else {})
    return [entry | keys for entry in translated(lines)]


def translated(lines: Iterable[dict]) -> list[dict]:
    """An Antigravity transcript's lines as entries. Its results name no call: they follow the reply that made the
    calls, in the calls' order. A call is dated from its result, which holds when it began. One that goes on in the
    background gets another result from each message that brings what came of it.
    A message that lands while the session rests starts a turn, as do those that land with it; one that lands mid-turn
    joins the turn, unless a call's result holds it."""
    entries: list[dict] = []
    open_calls: list[dict] = []  # the last reply's calls with no result yet
    started: dict[str, str] = {}  # the call each task and subagent came of, by the id it sends under
    answered: set[str] = set()  # those of the calls a message has brought something of
    woke: dict = {}  # the entry of the message that started this turn, until the first reply
    resting = False  # whether the last reply ended its turn
    for line in lines:
        kind, at, text = line["type"], agy_time(line, line["created_at"]), line.get("content") or ""
        if kind == "USER_INPUT":
            if not (typed := agy_request(text)).startswith("/compact"):  # agy answers that one itself
                entries.append(user_entry(at, typed) | (BY_MX if typed.strip() == MAIL_CAME else {}))
                resting, woke = False, {}
        elif kind == "PLANNER_RESPONSE":
            entries.append({"type": "assistant", "timestamp": at, "message": {"usage": usage(line), "content": [
                *([{"type": "thinking", "thinking": line["thinking"]}] if line.get("thinking") else []),
                *([{"type": "text", "text": text}] if text else [])]}})
            named = [(f"{line['step_index']}.{i}", *from_agy_tool(c["name"], c.get("args") or {})) for i, c in enumerate(line.get("tool_calls") or [])]
            open_calls = [call_entry(tool, given, at, key) for key, tool, given in named]
            entries += open_calls
            resting, woke = not open_calls, {}
        elif kind == "GENERIC" and open_calls:
            call, *open_calls = open_calls
            call["timestamp"] = at
            header = AGY_HEADER.match(text)
            made = call["message"]["content"][0]
            if names := STARTED.get(made["name"]):
                started |= dict.fromkeys(names.findall(text), made["id"])
            done = agy_time(line, header[1]) if header and header[1] else at
            entries.append(result_entry(done, made["id"], text[header.end():] if header else text, line["status"] in ("ERROR", "INVALID", "CANCELED")))
        elif kind == "SYSTEM_MESSAGE" and line["source"] == "SYSTEM":
            sender, said, wrapper = message(text)
            failed = bool(FAILED.search(said.split("\nCommand output:\n")[0]) if FINISHED.match(said) else JOB_FAILED.match(said))
            brought = brings(sender, said, started)
            if brought:
                made = started[sender]
                entries.append(result_entry(at, made, brought, failed) | {"more": made in answered})
                answered.add(made)
            name = sender_name(sender, said, started)
            sent_in = {"name": name, "text": FINISHED.sub("", said), "session": not name, "failed": failed}
            if resting:
                # its text is counted once, with the call's result where that holds it
                woke = user_entry(at, wrapper if brought else text) | {"peers": [sent_in]}
                entries.append(woke)
                resting = False
            elif woke:
                woke["peers"].append(sent_in)
            elif not brought:
                entries.append({"type": "attachment", "timestamp": at, "attachment": {"type": "queued_command", "prompt": text}, "peers": [sent_in]})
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


def message(text: str) -> tuple[str, str, str]:
    """The sender's id and the text of a message Antigravity gave the session, and how agy introduces it: no sender and
    the whole of it, where its wrapper is another agy version's."""
    found = MESSAGE.search(text)
    return (found[1], found[2].strip(), text[:found.start(2)]) if found else ("", text, "")


def brings(sender: str, said: str, started: dict[str, str]) -> str:
    """What a message adds to the result of the call its sender came of: a finished task's output, or what a subagent
    says. Nothing where it is of no call the transcript holds, a job's, or a task's word before its end."""
    if sender not in started or JOB_SAYS.match(said):
        return ""
    return said if "/task-" not in sender else said[end.end():] if (end := FINISHED.match(said)) else ""


def sender_name(sender: str, said: str, started: dict[str, str]) -> str:
    """Who sent a message, as `peers` names them. agy gives an id alone: a background task's is
    `<conversation>/task-<n>`, any other is a conversation's."""
    if not sender:
        return "Antigravity"
    if job := JOB_SAYS.match(said):
        return f"job {job[1]}"
    if "/task-" in sender:
        return "background task"
    return "subagent" if sender in started else ""


def result_entry(at: str, call: str, content: str, failed: bool) -> dict:
    return user_entry(at, [{"type": "tool_result", "tool_use_id": call, "content": content, "is_error": failed}])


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
