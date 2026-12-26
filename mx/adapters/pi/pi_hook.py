"""What pi's extension hands mx's hooks (`session.ts`), and what the environment of a pi session's calls says of it."""

import json
import os
from pathlib import Path

from base_harness import Call, Kind

HOLDS = ("PI_SESSION_ID", "MX_PI_PID", "MX_PI_MODE", "MX_PI_PANE", "pi_event")
SESSION_VARIABLES = ("PI_SESSION_ID", "MX_PI_PID", "MX_PI_MODE", "MX_PI_PANE")


def owns(hook: dict) -> bool:
    return "pi_event" in hook


class Event:
    KINDS: dict[str, Kind] = {"session_start": "session start", "input": "prompt", "agent_settled": "turn end"}

    def __init__(self, hook: dict):
        self.hook = hook
        self.kind = self.KINDS.get(hook["pi_event"], "")

    session = property(lambda self: self.hook["session"])
    cwd = property(lambda self: Path(self.hook["cwd"]))
    transcript = property(lambda self: Path(self.hook["transcript"]))
    why = property(lambda self: "compact" if self.hook["pi_event"] == "session_compact" else self.hook.get("reason"))
    prompt = property(lambda self: self.hook.get("prompt", ""))
    subagent, from_session, reply, again = "", False, "", False
    calls: tuple[Call, ...] = ()

    def answer(self, context: str = "", shown: str = "", refuse: str = "", called: str = "") -> None:
        if said := {key: text for key, text in (("context", context), ("shown", shown), ("refuse", refuse), ("called", called)) if text}:
            print(json.dumps(said))


def present() -> bool:
    """A tmux server that a call started hands the call's variables to every pane, whose own pane then differs from pi's."""
    pane = os.environ.get("TMUX_PANE")
    return bool(os.environ.get("MX_PI_PID")) and (not pane or f"{os.environ.get('TMUX', '')} {pane}" == os.environ.get("MX_PI_PANE"))


def is_it(pid: int, argv: list[str]) -> bool:
    return str(pid) == os.environ.get("MX_PI_PID")


def session_id() -> str:
    return os.environ.get("PI_SESSION_ID", "")


def print_mode() -> bool:
    """`rpc` and `json` too, which another program drives."""
    return os.environ.get("MX_PI_MODE") != "tui"


def account_of(home: Path) -> str:
    return ""


def named_account() -> str:
    return ""


def on_the_hub() -> bool:
    return False


def plugin_data() -> Path | None:
    return None
