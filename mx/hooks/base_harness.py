"""What a hook reads and answers, and what a process knows of its session, the same under every base harness.

`read` turns the JSON a base harness hands a hook into its Event, which answers in the JSON that base harness reads.
Only the standard library, since the live hook imports this on every tool call.
"""

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from transcripts import SHELLS, WRITES

# What an event is to a hook, whatever the base harness calls it. `calls done` gives calls their results; an event
# no hook tells apart by its kind has none.
Kind = Literal["session start", "prompt", "call", "calls done", "turn end", ""]


@dataclass(frozen=True)
class Call:
    """A tool call an event names."""

    id: str
    tool: str
    input: dict
    output: object = None  # its result, as `steps.result_text` reads one, or its error; None while it runs
    failed: bool = False

    @property
    def command(self) -> str:
        """What a shell call runs; empty for any other."""
        return str(self.input.get(SHELLS.get(self.tool, ""), ""))

    @property
    def writes(self) -> str:
        """The path the call writes, as it names it; empty for a call that writes no file."""
        return str(self.input.get(WRITES.get(self.tool, ""), ""))


class Event(Protocol):
    """What a hook runs on. Each field is read from the payload as it is asked for, so one the base harness always
    sends and did not raises a KeyError naming it."""

    kind: Kind
    session: str
    cwd: Path
    transcript: Path
    subagent: str  # the subagent it happened in; empty in the session itself
    why: str | None  # what started the session, or ended it, as the base harness says it
    prompt: str  # the user's message, on a prompt
    reply: str  # the text the turn ended on, on a turn's end
    again: bool  # on a turn's end: a hook already sent this turn back
    calls: tuple[Call, ...]

    def answer(self, context: str = "", shown: str = "", refuse: str = "") -> None:
        """Print the hook's decision: `context` for the agent, which on a turn's end sends the turn back, `shown` for
        the user alone, or why a call is refused. Prints nothing where there is nothing to say."""


def read(hook: dict) -> Event:
    return ClaudeCode(hook)


class ClaudeCode:
    KINDS: dict[str, Kind] = {
        "SessionStart": "session start", "UserPromptSubmit": "prompt", "PreToolUse": "call",
        "PostToolBatch": "calls done", "PostToolUseFailure": "calls done", "Stop": "turn end",
    }

    def __init__(self, hook: dict):
        self.hook = hook
        # a SessionStart is told by its `source` too, and a Stop by `stop_hook_active`
        self.name = hook.get("hook_event_name") or ("SessionStart" if "source" in hook else "Stop" if "stop_hook_active" in hook else "PreToolUse")
        self.kind = self.KINDS.get(self.name, "")

    session = property(lambda self: self.hook["session_id"])
    cwd = property(lambda self: Path(self.hook["cwd"]))
    transcript = property(lambda self: Path(self.hook["transcript_path"]))
    subagent = property(lambda self: self.hook.get("agent_id") or "")
    why = property(lambda self: self.hook.get("source") or self.hook.get("reason"))
    prompt = property(lambda self: self.hook.get("prompt", ""))
    reply = property(lambda self: self.hook.get("last_assistant_message") or "")
    again = property(lambda self: bool(self.hook.get("stop_hook_active")))

    @property
    def calls(self) -> tuple[Call, ...]:
        failed = self.name == "PostToolUseFailure"
        named = self.hook.get("tool_calls", []) if self.name == "PostToolBatch" else [self.hook]
        return tuple(Call(c.get("tool_use_id", ""), c.get("tool_name", ""), c.get("tool_input") or {},
                          str(c.get("error", "")) if failed else c.get("tool_response"), failed) for c in named)

    def answer(self, context: str = "", shown: str = "", refuse: str = "") -> None:
        own = {"additionalContext": context} if context else {}
        own |= {"permissionDecision": "deny", "permissionDecisionReason": refuse} if refuse else {}
        said = {"systemMessage": shown} if shown else {}
        said |= {"hookSpecificOutput": {"hookEventName": self.name, **own}} if own else {}
        if said:
            print(json.dumps(said))


# ---- what a process knows of the session it runs in ---------------------------


def state() -> Path:
    """Where mx keeps files of its own between runs."""
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "mx"


def session_id() -> str:
    """The session this command runs in; empty outside one."""
    return os.environ.get("CLAUDE_CODE_SESSION_ID", "")


def print_mode() -> bool:
    """Whether the session answers one prompt with nobody sitting at it."""
    return os.environ.get("CLAUDE_CODE_SESSION_ATTENDED") == "0"


def home() -> Path:
    """The directory the session's `session-pages/` is in: the Claude Code profile's, which names the account."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def plugin_data() -> Path | None:
    """Where the plugin keeps files of its own between sessions, where the base harness names a place."""
    return Path(data) if (data := os.environ.get("CLAUDE_PLUGIN_DATA")) else None
