"""Claude Code's adapter: its hook events, what its environment says of the session a process runs in, its transcripts,
which are the common shape (`transcripts.py`) but for the keys an adapter adds, and the sessions on this host.

Only the standard library, since the live hook imports this on every tool call.
"""

import json
import os
import re
from collections.abc import Iterator
from pathlib import Path

from base_harness import Call, Kind, LiveSession, Session, State
from transcripts import flat

IMPLEMENTS = ("hook", "transcript", "sessions", "permissions")
MODELS: tuple[str, ...] = ()  # none of its own: it is the default for every model no other adapter claims
HOLDS = (
    "CLAUDE_CODE_SESSION_ID", "CLAUDE_CONFIG_DIR", "hook_event_name", "transcript_path", "stop_hook_active", "last_assistant_message", "PostToolUseFailure",
    "permissionDecision", "permissionDecisionReason", "hookSpecificOutput", "additionalContext",
    "CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_PID", "CLAUDE_PLUGIN_DATA", "CLAUDE_ACCOUNT",
    "cross-session-message", "custom-title", "customTitle", "ai-title", "aiTitle", "sessionId", "procStart",
    "claude --resume", "claude auto-mode",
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


# ---- transcript ---------------------------------------------------------------


# How a prompt another session sent opens: under a line of Claude Code's where it starts a turn, bare where it was
# queued mid-turn.
SENT = re.compile(r"\s*(?:Another Claude session sent a message:\s*)?<cross-session-message\b")
# One message in such a prompt, which can carry several: its attributes, its text.
PEER = re.compile(r"<cross-session-message\b([^>]*)>\n?(.*?)(?:\n?</cross-session-message>|$)", re.S)
FROM_NAME = re.compile(r'\bfrom-name="([^"]+)"')


def entries(lines: list[dict]) -> list[dict]:
    return [line | keys if (keys := added(line)) else line for line in lines]


def added(line: dict) -> dict:
    """The keys of the common shape a line's own wording amounts to."""
    kind, queued, decision = line.get("type"), line.get("attachment") or {}, line.get("permissionDecision")
    prompt = flat(line.get("message", {}).get("content")) if kind == "user" else flat(queued.get("prompt")) if kind == "attachment" else ""
    keys: dict = {}
    if SENT.match(prompt):
        keys["peers"] = [{"name": m[1] if (m := FROM_NAME.search(own)) else "", "text": text} for own, text in PEER.findall(prompt)]
    if isinstance(decision, dict) and decision.get("decision") == "accept" and decision.get("reasonType") == "classifier":
        keys["classifier_allowed"] = True
    return keys


def usage(line: dict) -> dict | None:
    return line.get("message", {}).get("usage") if line.get("type") == "assistant" else None


def transcript_of(home: Path, session: str) -> Path | None:
    """The newest, since a session resumed in another directory writes a second one."""
    return max((home / "projects").glob(f"*/{session}.jsonl"), key=lambda t: t.stat().st_mtime, default=None)


# ---- sessions -----------------------------------------------------------------

# What Claude Code's registry says of a session, as 2.1.354 writes it: `shell` is a turn that is over with a shell of
# its own still running.
STATES: dict[str, State] = {"busy": "busy", "waiting": "waiting", "shell": "background"}


def recorded(home: Path) -> Iterator[Session]:
    return (Session(t.stem, home, t, resume(t.stem)) for t in sorted((home / "projects").glob("*/*.jsonl")))


def registry(home: Path) -> Path:
    """One `<pid>.json` per running process."""
    return home / "sessions"


def live(home: Path) -> Iterator[LiveSession]:
    for path in sorted(registry(home).glob("*.json")):
        try:
            entry = json.loads(path.read_text())
            session, pid = str(entry["sessionId"]), int(entry["pid"])
        except (OSError, ValueError, KeyError, TypeError):
            continue  # half written, or gone since the glob
        if runs(pid, entry.get("procStart")):
            yield LiveSession(session, home, transcript_of(home, session), resume(session), pid=pid, name=str(entry.get("name") or ""),
                              state=STATES.get(entry.get("status"), "idle"), updated=entry.get("updatedAt") or 0)


def runs(pid: int, started: str | None) -> bool:
    """Whether the process still runs, and is not another that took its pid since."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return False
    return started is None or stat.rpartition(")")[2].split()[19] == str(started)


def title(transcript: Path, entries: list[dict]) -> str:
    """The last title a `/rename` gave the session, else the last one Claude Code generated."""
    return next((titles[-1] for key in ("customTitle", "aiTitle") if (titles := [str(e[key]) for e in entries if e.get(key)])), "")


def resume(session: str) -> str:
    return f"claude --resume {session}"


# ---- permissions --------------------------------------------------------------
# Imported as they are called, since they need what the live hook never loads.


def permissions(home: Path, cwd: Path) -> dict[str, str]:
    import auto_mode
    return auto_mode.permissions(home, cwd)


def critique(proposed: dict[str, list[str]]) -> tuple[bool, str]:
    import auto_mode
    return auto_mode.critique(proposed, home())
