"""Antigravity's adapter: its hook events, what its environment says of the session a process runs in, and its
transcripts, translated into the common shape (`transcripts.py`), its tools by the names and fields Claude Code gives
the same tools, and the sessions on this host.

Only the standard library, since the live hook imports this on every tool call.
"""

import contextlib
import json
import os
import re
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path

from base_harness import Ask, BackgroundSession, Call, Kind, Launch, LiveSession, Reading, Session, above, began, state
from transcripts import call_entry, from_the_end, parsed, user_entry

IMPLEMENTS = ("run", "hook", "transcript", "sessions")
MODELS = ("gemini-*",)
HOLDS = (
    "conversationId", "rootConversationId", "transcriptPath", "lastUserInput", "invocationNum",
    "terminationReason", "toolCall", "overwriteResult", "injectSteps", "terminationBehavior", "PreInvocation",
    "PostInvocation", "PLANNER_RESPONSE", "USER_INPUT", "step_index", "ANTIGRAVITY_CONVERSATION_ID",
    "ANTIGRAVITY_SOURCE_METADATA", "transcript_full.jsonl", "antigravity-cli", ".gemini", ".system_generated",
    "conversation_summaries", "--conversation", "agent_state", "fullyIdle", "--dangerously-skip-permissions",
)
# Files of agy's outside this directory, where agy looks for them.
ELSEWHERE = ("hooks.json", ".antigravity-plugin/plugin.json")

# ---- run ----------------------------------------------------------------------
# Imported as they are called, since the live hook needs neither.

SESSION_VARIABLES = ("ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_SOURCE_METADATA")


def launch(ask: Ask) -> Launch:
    import agy_run
    return agy_run.launch(ask)


def read_run(output: Path) -> Reading:
    import agy_run
    return agy_run.read_run(output)


# ---- hook ---------------------------------------------------------------------


def owns(hook: dict) -> bool:
    return "conversationId" in hook


class Event:
    """Antigravity fires PreInvocation and PostInvocation around every call of the model. It has no event for a
    compaction, and Stop, which it fires on a turn's end, takes no answer that shows the user anything: both are read
    off the transcript. `agy_when.py` keeps the hooks that want those two from running on the rest."""

    def __init__(self, hook: dict):
        self.hook = hook
        self.name = hook["hookEventName"]

    session = property(lambda self: self.hook["rootConversationId"])
    cwd = property(lambda self: Path(self.hook["cwd"]))
    prompt = property(lambda self: self.hook["lastUserInput"])

    @property
    def kind(self) -> Kind:
        if self.name == "PreInvocation":
            return "prompt" if self.hook["invocationNum"] == 0 else ""
        if self.name == "PostInvocation":
            return "turn end" if not self.subagent and self.reply else ""
        kinds: dict[str, Kind] = {"SessionStart": "session start", "PreToolUse": "call", "PostToolUse": "calls done"}
        return kinds.get(self.name, "")

    @property
    def subagent(self) -> str:
        own = self.hook["conversationId"]
        return "" if own == self.session else own

    @property
    def transcript(self) -> Path:
        """The session's, where a subagent's event names the subagent's own."""
        return Path(self.hook["transcriptPath"].replace(self.hook["conversationId"], self.session))

    @property
    def why(self) -> str | None:
        return "compact" if self.compacted else self.hook.get("terminationReason")

    @property
    def reply(self) -> str:
        """The text the transcript ends on, where its reply calls no tool. An empty one ends no turn: agy refuses it and
        calls the model again."""
        last = next(from_the_end(self.transcript), {})
        return last.get("content", "") if last.get("type") == "PLANNER_RESPONSE" and not last.get("tool_calls") else ""

    @property
    def compacted(self) -> bool:
        """Whether the model has not been called since the conversation was compacted, which fires no SessionStart."""
        since = next((line for line in from_the_end(self.transcript) if line["type"] in ("PLANNER_RESPONSE", "CHECKPOINT")), {})
        return self.name == "PreInvocation" and since.get("type") == "CHECKPOINT"

    @property
    def again(self) -> bool:
        started_or_sent = (e for e in reversed(translated(parsed(self.transcript.read_text().splitlines())))
                           if e.get("subtype") == SENT_BACK or e["type"] == "user" and isinstance(e["message"]["content"], str))
        return next(started_or_sent, {}).get("subtype") == SENT_BACK

    @property
    def calls(self) -> tuple[Call, ...]:
        call = self.hook["toolCall"]
        failed = self.hook.get("error") or ""
        return (Call(call["id"], *from_agy_tool(call["name"], call["args"]), failed or self.hook.get("result"), bool(failed)),)

    def answer(self, context: str = "", shown: str = "", refuse: str = "") -> None:
        """Nothing on PreToolUse, where any answer decides the call's permission, so a refusal is never said."""
        if self.name == "PostToolUse" and context:
            print(json.dumps({"overwriteResult": f"{self.hook.get('result') or ''}\n\n{context}"}))
        elif self.name in ("SessionStart", "PreInvocation", "PostInvocation") and (context or shown):
            # an error message is the one thing a hook can show the user without the model reading it
            steps = [{"systemMessage": {"systemMessage": context}}] if context else []
            steps += [{"errorMessage": {"userMessage": shown}}] if shown else []
            on = {"terminationBehavior": "force_continue"} if context and self.name == "PostInvocation" else {}
            print(json.dumps({"injectSteps": steps, **on}))


def present() -> bool:
    return bool(os.environ.get("ANTIGRAVITY_CONVERSATION_ID"))


def is_it(pid: int, argv: list[str]) -> bool:
    return bool(argv) and Path(argv[0]).name == "agy"


def session_id() -> str:
    """A subagent's being the session that started it."""
    made_by = json.loads(os.environ.get("ANTIGRAVITY_SOURCE_METADATA") or "{}")
    return made_by.get("rootConversationId") or os.environ["ANTIGRAVITY_CONVERSATION_ID"]


def print_mode() -> bool:
    """Antigravity says so nowhere but on its own command line."""
    return prints(process()[1])


def process() -> tuple[int, list[str]]:
    """The agy above this process, with its command line; 0 where there is none."""
    return next(((pid, argv) for pid, argv in above() if is_it(pid, argv)), (0, []))


def prints(argv: list[str]) -> bool:
    return any(a.startswith("-") and a.lstrip("-").partition("=")[0] in ("p", "print", "prompt") for a in argv[1:])


def home() -> Path:
    """mx's own, since agy has no profile directory naming an account."""
    return state()


def homes() -> list[Path]:
    return [home()]


def account_of(home: Path) -> str:
    return ""


def named_account() -> str:
    return ""


def on_the_hub() -> bool:
    return False


def plugin_data() -> Path | None:
    return None


# ---- transcript ---------------------------------------------------------------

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


def owns_line(line: dict) -> bool:
    return "step_index" in line


def entries(lines: list[dict], transcript: Path) -> list[dict]:
    """The lines translated, each with what agy writes nowhere in them: the directory the session runs in, and, as
    Claude Code marks it, that someone sat at it."""
    known = loaded_json(about(home(), conversation_of(transcript)))
    keys = ({"cwd": known["cwd"]} if known else {}) | ({"entrypoint": "cli"} if known.get("interactive") else {})
    return [entry | keys for entry in translated(lines)]


def translated(lines: list[dict]) -> list[dict]:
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


# ---- sessions -----------------------------------------------------------------

LOG = Path(".system_generated", "logs", "transcript_full.jsonl")


def agy_directory() -> Path:
    return Path.home() / ".gemini" / "antigravity-cli"


def conversation_of(transcript: Path) -> str:
    return transcript.parents[len(LOG.parts) - 1].name


def registry(home: Path) -> Path:
    """One `<pid>.json` per running agy, which `agy_registry.py` writes."""
    return home / "agy-running"


def about(home: Path, session: str) -> Path:
    """What `agy_registry.py` keeps of a session once its process has ended: whether someone ever sat at it
    (`interactive`), and its `cwd`, which agy leaves as it was when the session is resumed from another directory."""
    return home / "agy-sessions" / f"{session}.json"


def recorded(home: Path) -> Iterator[Session]:
    subagents = {session for session, parent in summaries("parent_conversation_id") if parent}
    for transcript in sorted((agy_directory() / "brain").glob(f"*/{LOG}")):
        if (session := conversation_of(transcript)) not in subagents:
            yield Session(session, home, transcript, resume(session))


def live(home: Path) -> Iterator[LiveSession]:
    for path in sorted(registry(home).glob("*.json")):
        entry = loaded_json(path)
        if entry and began(pid := int(path.stem)) == entry["began"]:
            where = loaded_json(about(home, entry["session"])).get("cwd")
            yield LiveSession(entry["session"], home, resume(entry["session"]), pid=pid, name="", state=entry["state"], updated=entry["updated"],
                              cwd=Path(where) if where else None)


def background(live: set[int]) -> list[BackgroundSession]:
    """None: every agy session is a process its registry lists."""
    return []


def loaded_json(path: Path) -> dict:
    """Empty where there is no such file."""
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return {}


def title(transcript: Path, entries: list[dict]) -> str:
    """The one agy generated."""
    return dict(summaries("title")).get(conversation_of(transcript)) or ""


def summaries(column: str) -> list[tuple[str, str]]:
    """Each conversation's id and `column`, from the database agy lists its conversations from; none where it cannot
    be read."""
    import sqlite3  # here, since the live hook never needs it
    try:
        with contextlib.closing(sqlite3.connect(f"file:{agy_directory()}/conversation_summaries.db?mode=ro", uri=True)) as database:
            return database.execute(f"SELECT conversation_id, {column} FROM conversation_summaries").fetchall()
    except sqlite3.Error:
        return []


def resume(session: str) -> str:
    return f"agy --conversation {session}"
