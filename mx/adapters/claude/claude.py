"""Claude Code's adapter: its hook events, what its environment says of the session a process runs in, its transcripts,
which are the common shape (`transcripts.py`) but for the keys an adapter adds, and the sessions on this host.

Only the standard library, since the live hook imports this on every tool call.
"""

import json
import os
import re
import socket
import subprocess
from collections.abc import Iterator
from pathlib import Path

from base_harness import Ask, BackgroundSession, Call, Kind, Launch, LiveSession, Reading, Session, State, Unreachable, began
from transcripts import flat

IMPLEMENTS = ("run", "hook", "transcript", "sessions", "send", "open", "permissions")
MODELS: tuple[str, ...] = ()  # none of its own: it is the default for every model no other adapter claims
HOLDS = (
    "CLAUDE_CODE_SESSION_ID", "CLAUDE_CONFIG_DIR", "hook_event_name", "transcript_path", "stop_hook_active", "last_assistant_message", "PostToolUseFailure",
    "permissionDecision", "permissionDecisionReason", "hookSpecificOutput", "additionalContext",
    "CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_PID", "CLAUDE_PLUGIN_DATA", "CLAUDE_ACCOUNT",
    "cross-session-message", "custom-title", "customTitle", "ai-title", "aiTitle", "sessionId", "procStart",
    "--setting-sources", "--strict-mcp-config", "--permission-mode", "--allowedTools", "--disallowedTools", "--json-schema",
    "--session-id", "--fork-session", "--plugin-dir", "--no-session-persistence", "FORCE_PROMPT_CACHING_5M", "CLAUDE_CODE_SUBAGENT_MODEL", "CLAUDECODE",
    "claude --resume", "claude auto-mode", "claude agents", "hasTrustDialogAccepted", "messagingSocketPath", ".claude.json",
    '.claude"', "~/.claude",
)
# Files of Claude Code's outside this directory, where Claude Code looks for them.
ELSEWHERE = ("hooks/hooks.json", ".claude-plugin/plugin.json")

# ---- run ----------------------------------------------------------------------

# What Claude Code sets in its shells for the session they belong to.
SESSION_VARIABLES = (
    "CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT", "AI_AGENT", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_CHILD_NOTES_DIR", "CLAUDE_CODE_SESSION_ATTENDED",
    "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_CODE_EXECPATH",
    "CLAUDE_CODE_STARTER_READS_FOLDER_SETTINGS",
)


def launch(ask: Ask) -> Launch:
    import claude_run  # as it is called, since the live hook never needs it
    return claude_run.launch(ask)


def bare_flags() -> list[str]:
    import claude_run
    return claude_run.BARE


def read_run(output: Path) -> Reading:
    """Its events are the ones `model-runs` reads."""
    return Reading()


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


def entries(lines: list[dict], transcript: Path) -> list[dict]:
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
        now = began(pid)
        if now is not None and str(entry.get("procStart") or now) == now:
            yield LiveSession(session, home, resume(session), pid=pid, name=str(entry.get("name") or ""),
                              state=STATES.get(entry.get("status"), "idle"), updated=entry.get("updatedAt") or 0,
                              cwd=Path(entry["cwd"]) if entry.get("cwd") else None, pane=pane_of(entry))


def pane_of(entry: dict) -> str:
    """The pane in the entry's `<session>:@<window>.%<pane>`."""
    return m[0] if (m := re.search(r"%\d+$", entry.get("tmux") or "")) else ""


def background(live: set[int]) -> list[BackgroundSession]:
    """What `claude agents` lists beside the processes in `live`."""
    try:
        listed = subprocess.run(["claude", "agents", "--json"], capture_output=True, text=True, check=True).stdout
    except FileNotFoundError:  # not installed here
        return []
    return [BackgroundSession(id=str(a.get("id") or a.get("sessionId") or ""), name=a.get("name") or "",
                              state=a.get("state") or a.get("status") or "", cwd=Path(a["cwd"]) if a.get("cwd") else None)
            for a in json.loads(listed.strip() or "[]") if a.get("pid") not in live]


def title(transcript: Path, entries: list[dict]) -> str:
    """The last title a `/rename` gave the session, else the last one Claude Code generated."""
    return next((titles[-1] for key in ("customTitle", "aiTitle") if (titles := [str(e[key]) for e in entries if e.get(key)])), "")


def resume(session: str) -> str:
    return f"claude --resume {session}"


# ---- send ---------------------------------------------------------------------

INBOX_SECONDS = 5  # how long a session has to take a message


def send(session: LiveSession, text: str, sender: str) -> None:
    """Write the message to the session's inbox socket."""
    try:
        inbox = json.loads((registry(session.home) / f"{session.pid}.json").read_text()).get("messagingSocketPath")
    except (OSError, ValueError):
        inbox = None
    if not inbox:
        raise Unreachable("it has no inbox socket")
    try:
        with socket.socket(socket.AF_UNIX) as connection:
            connection.settimeout(INBOX_SECONDS)
            connection.connect(inbox)
            connection.sendall(framed(text, sender).encode())
            connection.shutdown(socket.SHUT_WR)
            while connection.recv(4096):  # it closes the connection once it has read the message
                pass
    except OSError as error:
        raise Unreachable(f"{inbox}: {error}") from error


def framed(text: str, sender: str) -> str:
    """The line an inbox takes: a user message wrapped as Claude Code wraps a cross-session message, with no address to
    reply to.

    `from-mode` is the sender's permission class, `prompting` or `bypass`.
    A session delivers a message whose class matches its own, or that names none while it prompts, and holds any other
    for the user's approval.
    So one in auto mode, which Claude Code counts as prompting, takes this message at once, and one that bypasses
    permissions holds it.
    """
    content = f'<cross-session-message from-name="{sender}" from-mode="prompting">\n{text}\n</cross-session-message>'
    return json.dumps({"type": "user", "message": {"role": "user", "content": content}, "priority": "next"}) + "\n"


# ---- open ---------------------------------------------------------------------


def interactive(name: str, prompt: str) -> list[str]:
    return ["claude", "--permission-mode", "auto", "--name", name, "--", prompt]


def one_shot(prompt: str) -> list[str]:
    return ["claude", "-p", "--permission-mode", "auto", "--setting-sources", "user,project,local", "--output-format", "text", "--", prompt]


def held_up(directory: Path) -> str:
    """Claude Code asks whether to trust a directory before it takes a first prompt there, unless its config records
    that for the directory or one above it."""
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home()) / ".claude.json"
    try:
        projects = json.loads(config.read_text()).get("projects") or {}
    except (OSError, ValueError):
        projects = {}
    if any(projects.get(str(at), {}).get("hasTrustDialogAccepted") is True for at in (directory, *directory.parents)):
        return ""
    return f"Claude Code has no record of being trusted in {directory}, so its trust dialog may hold the prompt until it is accepted in that window."


# ---- permissions --------------------------------------------------------------
# Imported as they are called, since they need what the live hook never loads.


def permissions(home: Path, cwd: Path) -> dict[str, str]:
    import auto_mode
    return auto_mode.permissions(home, cwd)


def critique(proposed: dict[str, list[str]]) -> tuple[bool, str]:
    import auto_mode
    return auto_mode.critique(proposed, home())
