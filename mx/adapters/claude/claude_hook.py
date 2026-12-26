"""Claude Code's hook events, and what its environment says of the session a process runs in."""

import json
import os
from pathlib import Path

from base_harness import Call, Kind
from claude_transcript import SENT

HOLDS = (
    "CLAUDE_CODE_SESSION_ID", "hook_event_name", "tool_input", "transcript_path", "stop_hook_active", "last_assistant_message",
    "PostToolUseFailure", "permissionDecision", "permissionDecisionReason", "hookSpecificOutput", "additionalContext",
    "CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_PID", "CLAUDE_PLUGIN_DATA", "CLAUDE_ACCOUNT", "CLAUDECODE",
)
# What Claude Code sets in its shells for the session they belong to.
SESSION_VARIABLES = (
    "CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT", "AI_AGENT", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_CHILD_NOTES_DIR", "CLAUDE_CODE_SESSION_ATTENDED",
    "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_CODE_EXECPATH",
    "CLAUDE_CODE_STARTER_READS_FOLDER_SETTINGS",
)


class Event:
    KINDS: dict[str, Kind] = {
        "SessionStart": "session start", "UserPromptSubmit": "prompt", "PreToolUse": "call",
        "PostToolBatch": "calls done", "PostToolUseFailure": "calls done", "Stop": "turn end",
    }

    def __init__(self, hook: dict):
        self.hook = hook
        # Claude Code always sends the name. The checks of the hooks that run on one event leave it out, and say which
        # event they mean by the field only it has.
        self.name = hook.get("hook_event_name") or ("SessionStart" if "source" in hook else "Stop" if "stop_hook_active" in hook else "PreToolUse")
        self.kind = self.KINDS.get(self.name, "")

    session = property(lambda self: self.hook["session_id"])
    cwd = property(lambda self: Path(self.hook["cwd"]))
    transcript = property(lambda self: Path(self.hook["transcript_path"]))
    subagent = property(lambda self: self.hook.get("agent_id") or "")
    why = property(lambda self: self.hook.get("source") or self.hook.get("reason"))
    prompt = property(lambda self: self.hook.get("prompt", ""))
    from_session = property(lambda self: bool(SENT.match(self.prompt)))
    reply = property(lambda self: self.hook.get("last_assistant_message") or "")
    again = property(lambda self: bool(self.hook.get("stop_hook_active")))

    @property
    def calls(self) -> tuple[Call, ...]:
        failed = self.name == "PostToolUseFailure"
        named = self.hook.get("tool_calls", []) if self.name == "PostToolBatch" else [self.hook]
        return tuple(Call(c.get("tool_use_id", ""), c.get("tool_name", ""), c.get("tool_input") or {},
                          str(c.get("error", "")) if failed else c.get("tool_response"), failed) for c in named)

    def answer(self, context: str = "", shown: str = "", refuse: str = "", called: str = "") -> None:
        own = {"additionalContext": context} if context else {}
        if refuse and self.kind == "prompt":
            print(json.dumps({"decision": "block", "reason": refuse}))
            return
        own |= {"permissionDecision": "deny", "permissionDecisionReason": refuse} if refuse else {}
        said = {"systemMessage": shown} if shown else {}
        said |= {"hookSpecificOutput": {"hookEventName": self.name, **own}} if own else {}
        if said:
            print(json.dumps(said))


def present() -> bool:
    return bool(os.environ.get("CLAUDE_CODE_SESSION_ID"))


def is_it(pid: int, argv: list[str]) -> bool:
    """Whether the process is the Claude Code its commands run under: the pid it gives them."""
    return str(pid) == os.environ.get("CLAUDE_PID")


def session_id() -> str:
    return os.environ.get("CLAUDE_CODE_SESSION_ID", "")


def print_mode() -> bool:
    return os.environ.get("CLAUDE_CODE_SESSION_ATTENDED") == "0"


def account_of(home: Path) -> str:
    """`personal` for ~/.claude, `<x>` for ~/.claude-<x>."""
    return "personal" if home.name == ".claude" else home.name.removeprefix(".claude-") if home.name.startswith(".claude-") else ""


# The account the session runs on, where whatever started claude says so in this variable: max's
# `claude` wrapper, which can run a profile on another account's token.
ACCOUNT_VARIABLE = "CLAUDE_ACCOUNT"


def named_account() -> str:
    return os.environ.get(ACCOUNT_VARIABLE, "")


def on_the_hub() -> bool:
    return True


def plugin_data() -> Path | None:
    return Path(data) if (data := os.environ.get("CLAUDE_PLUGIN_DATA")) else None
