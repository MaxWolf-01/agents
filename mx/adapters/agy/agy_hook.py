"""Antigravity's hook events, and what its environment says of the session a process runs in."""

import json
import os
from pathlib import Path

from agy_transcript import SENT_BACK, from_agy_tool, translated
from base_harness import Call, Kind, above
from transcripts import from_the_end, loaded

HOLDS = (
    "conversationId", "rootConversationId", "transcriptPath", "lastUserInput", "invocationNum", "terminationReason",
    "toolCall", "overwriteResult", "injectSteps", "terminationBehavior", "PreInvocation", "PostInvocation",
    "ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_SOURCE_METADATA",
)
SESSION_VARIABLES = ("ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_SOURCE_METADATA")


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
    from_session = False  # agy marks no prompt as another session's

    @property
    def kind(self) -> Kind:
        if self.name == "PreInvocation":
            return "prompt" if self.hook["invocationNum"] == 0 else "step"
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
        started_or_sent = (e for e in reversed(translated(loaded(self.transcript.read_bytes().splitlines())))
                           if e.get("subtype") == SENT_BACK or e["type"] == "user" and isinstance(e["message"]["content"], str))
        return next(started_or_sent, {}).get("subtype") == SENT_BACK

    @property
    def calls(self) -> tuple[Call, ...]:
        call = self.hook["toolCall"]
        failed = self.hook.get("error") or ""
        return (Call(call["id"], *from_agy_tool(call["name"], call["args"]), failed or self.hook.get("result"), bool(failed)),)

    def answer(self, context: str = "", shown: str = "", refuse: str = "", called: str = "") -> None:
        """On PreToolUse nothing but a refusal, since any answer there decides the call's permission."""
        if refuse and self.kind == "call":
            print(json.dumps({"decision": "deny", "reason": refuse}))
        elif self.name == "PostToolUse" and context:
            print(json.dumps({"overwriteResult": f"{self.hook.get('result') or ''}\n\n{context}"}))
        elif refuse and self.kind == "prompt":
            print(json.dumps({"injectSteps": [{"errorMessage": {"userMessage": refuse}}], "terminationBehavior": "terminate"}))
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
    return any(a.startswith("-") and a.lstrip("-").partition("=")[0] in ("p", "print", "prompt", "output-format") for a in argv[1:])


def account_of(home: Path) -> str:
    return ""


def named_account() -> str:
    return ""


def on_the_hub() -> bool:
    return True


def plugin_data() -> Path | None:
    return None
