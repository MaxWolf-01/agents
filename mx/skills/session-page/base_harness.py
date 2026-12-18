"""What a hook reads and answers, and what a process knows of its session, the same under every base harness.

`read` turns the JSON a base harness hands a hook into its Event, which answers in the JSON that base harness reads.
Only the standard library, since the live hook imports this on every tool call.
"""

import json
import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from transcripts import SENT_BACK, SHELLS, WRITES, from_agy_tool, from_the_end, read_transcript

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
    return Antigravity(hook) if "conversationId" in hook else ClaudeCode(hook)


class ClaudeCode:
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


class Antigravity:
    """Antigravity fires PreInvocation and PostInvocation around every call of the model and has no event for a turn's
    end or a compaction: both are read off the transcript. `agy_when.py` keeps the hooks that want those two from
    running on the rest."""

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
        started_or_sent = (e for e in reversed(read_transcript(self.transcript))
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


# ---- what a process knows of the session it runs in ---------------------------


def state() -> Path:
    """Where mx keeps files of its own between runs."""
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "mx"


def in_agy() -> bool:
    """Whether the session is Antigravity's. A base harness started inside another's session passes that session's
    variables on, so with both set the one nearest above this process is it, and Claude Code where neither is found."""
    if not os.environ.get("ANTIGRAVITY_CONVERSATION_ID"):
        return False
    if not os.environ.get("CLAUDE_CODE_SESSION_ID"):
        return True
    for pid, argv in above():
        if str(pid) == os.environ.get("CLAUDE_PID"):
            return False
        if is_agy(argv):
            return True
    return False


def above() -> Iterator[tuple[int, list[str]]]:
    """Each process above this one, nearest first, with its command line."""
    pid = os.getppid()
    while pid > 1:
        try:
            yield pid, Path(f"/proc/{pid}/cmdline").read_text().split("\0")[:-1]
            pid = int(Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[1])
        except OSError:  # it has ended
            return


def is_agy(argv: list[str]) -> bool:
    return bool(argv) and Path(argv[0]).name == "agy"


def session_id() -> str:
    """The session this command runs in, a subagent's being the one that started it; empty outside one."""
    if not in_agy():
        return os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    made_by = json.loads(os.environ.get("ANTIGRAVITY_SOURCE_METADATA") or "{}")
    return made_by.get("rootConversationId") or os.environ["ANTIGRAVITY_CONVERSATION_ID"]


def print_mode() -> bool:
    """Whether the session answers one prompt with nobody sitting at it. Antigravity says so nowhere but on its own
    command line."""
    if not in_agy():
        return os.environ.get("CLAUDE_CODE_SESSION_ATTENDED") == "0"
    argv = next((argv for _, argv in above() if is_agy(argv)), [])
    return any(a.startswith("-") and a.lstrip("-").partition("=")[0] in ("p", "print", "prompt") for a in argv[1:])


def home() -> Path:
    """The directory the session's `session-pages/` is in: the Claude Code profile's, which names the account, and for
    Antigravity mx's own."""
    return state() if in_agy() else claude_home()


def claude_home() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def homes() -> list[Path]:
    """Every directory the `session-pages/` of a session on this host may be in, this session's first: a handoff picked
    up under another account or another base harness continues there."""
    return [home(), claude_home(), *sorted(d for d in claude_home().parent.glob(".claude*") if d.is_dir()), state()]


def transcript_of(home: Path, session: str) -> Path | None:
    """The transcript of a session whose `session-pages/` is in `home`; None where there is none."""
    if home == state():
        there = Path.home() / ".gemini" / "antigravity-cli" / "brain" / session / ".system_generated" / "logs" / "transcript_full.jsonl"
        return there if there.is_file() else None
    return next((home / "projects").glob(f"*/{session}.jsonl"), None)


# The account the session runs on, where whatever started claude says so in this variable: max's
# `claude` wrapper, which can run a profile on another account's token.
ACCOUNT_VARIABLE = "CLAUDE_ACCOUNT"


def named_account() -> str:
    """The account ACCOUNT_VARIABLE names; empty where nothing says."""
    return "" if in_agy() else os.environ.get(ACCOUNT_VARIABLE, "")


def on_the_hub() -> bool:
    """Whether the container hub has a tab for the session: it lists Claude Code's alone."""
    return not in_agy()


def plugin_data() -> Path | None:
    """Where the plugin keeps files of its own between sessions, where the base harness names a place."""
    return Path(data) if (data := os.environ.get("CLAUDE_PLUGIN_DATA")) else None
