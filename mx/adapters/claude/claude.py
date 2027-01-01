"""Claude Code's adapter: what its operations, each a `claude_<operation>.py` beside this file, share."""

import os
from pathlib import Path

from looks import looked

HOLDS = ("CLAUDE_CONFIG_DIR", '.claude"', "~/.claude", "claude -p", "allow_large", "bypassPermissions", "SendMessage")
MESSAGES_BY = ("SendMessage",)
LOOKED_UP_IN = "2.1.358"
MODELS: tuple[str, ...] = ()  # none of its own: it is the default for every model no other adapter claims
# Files of Claude Code's outside this directory, where Claude Code looks for them.
ELSEWHERE = ("hooks/hooks.json", ".claude-plugin/plugin.json")


def home() -> Path:
    """The profile's directory, which names the account."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


profiles: dict[str, tuple[int, list[Path]]] = {}
"""The profiles' directories beside this one's, with when the directory they are in had last changed as they were listed. A front
end asks at every session it shows."""


def homes() -> list[Path]:
    """This profile's directory, then every profile's on this host."""
    own = home()
    beside = os.path.dirname(own)
    for holds in ("projects", "sessions"):  # one that holds neither yet, as a lock directory, is heard of once it does
        looked(beside, f".claude*/{holds}")
    try:
        at = os.stat(beside).st_mtime_ns
    except OSError:
        return [own]
    if beside not in profiles or profiles[beside][0] != at:
        profiles[beside] = at, sorted(d for d in Path(beside).glob(".claude*") if d.is_dir())
    return [own, *profiles[beside][1]]
