"""What the environment of a pi session's calls says of it, as `job.ts` puts it there. pi runs none of mx's hooks, so no
payload is ever pi's."""

import os
from pathlib import Path

HOLDS = ("PI_SESSION_ID", "MX_PI_PID", "MX_PI_MODE", "MX_PI_PANE")
SESSION_VARIABLES = HOLDS

Event = None


def owns(hook: dict) -> bool:
    return False


def present() -> bool:
    """A tmux server that a call started hands the call's variables to every pane, whose own pane then differs from pi's."""
    own_pane = os.environ.get("TMUX_PANE") and f"{os.environ.get('TMUX', '')} {os.environ['TMUX_PANE']}"
    return bool(os.environ.get("MX_PI_PID")) and own_pane in ("", None, os.environ.get("MX_PI_PANE"))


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
