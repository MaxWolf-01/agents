"""Claude Code's adapter: its hook events, what its environment says of the session a process runs in, and where its
transcripts are, which are written in the common shape (`transcripts.py`) already.

Only the standard library, since the live hook imports this on every tool call.
"""

import json
import os
from pathlib import Path

from base_harness import Call, Kind

IMPLEMENTS = ("hook", "transcript")
MODELS: tuple[str, ...] = ()  # none of its own: it is the default for every model no other adapter claims
HOLDS = (
    "CLAUDE_CODE_SESSION_ID", "CLAUDE_CONFIG_DIR", "hook_event_name", "transcript_path", "stop_hook_active", "last_assistant_message", "PostToolUseFailure",
    "permissionDecision", "permissionDecisionReason", "hookSpecificOutput", "additionalContext",
    "CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_PID", "CLAUDE_PLUGIN_DATA", "CLAUDE_ACCOUNT",
)
# Files of Claude Code's outside this directory, where Claude Code looks for them.
ELSEWHERE = ("hooks/hooks.json", ".claude-plugin/plugin.json")

# ---- hook ---------------------------------------------------------------------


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


def present() -> bool:
    return bool(os.environ.get("CLAUDE_CODE_SESSION_ID"))


def is_it(pid: int, argv: list[str]) -> bool:
    """Whether the process is the Claude Code its commands run under: the pid it gives them."""
    return str(pid) == os.environ.get("CLAUDE_PID")


def session_id() -> str:
    return os.environ.get("CLAUDE_CODE_SESSION_ID", "")


def print_mode() -> bool:
    return os.environ.get("CLAUDE_CODE_SESSION_ATTENDED") == "0"


def home() -> Path:
    """The profile's directory, which names the account."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def homes() -> list[Path]:
    """This profile's directory, then every profile's on this host."""
    return [home(), *sorted(d for d in home().parent.glob(".claude*") if d.is_dir())]


# The account the session runs on, where whatever started claude says so in this variable: max's
# `claude` wrapper, which can run a profile on another account's token.
ACCOUNT_VARIABLE = "CLAUDE_ACCOUNT"


def named_account() -> str:
    return os.environ.get(ACCOUNT_VARIABLE, "")


def on_the_hub() -> bool:
    return True


def plugin_data() -> Path | None:
    return Path(data) if (data := os.environ.get("CLAUDE_PLUGIN_DATA")) else None


# ---- transcript ---------------------------------------------------------------


def entries(lines: list[dict]) -> list[dict]:
    return lines


def usage(line: dict) -> dict | None:
    return line.get("message", {}).get("usage") if line.get("type") == "assistant" else None


def transcript_of(home: Path, session: str) -> Path | None:
    return next((home / "projects").glob(f"*/{session}.jsonl"), None)
