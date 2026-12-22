"""Claude Code's adapter: what its operations, each a `claude_<operation>.py` beside this file, share."""

import os
from pathlib import Path

from looks import looked

HOLDS = ("CLAUDE_CONFIG_DIR", '.claude"', "~/.claude")
MODELS: tuple[str, ...] = ()  # none of its own: it is the default for every model no other adapter claims
# Files of Claude Code's outside this directory, where Claude Code looks for them.
ELSEWHERE = ("hooks/hooks.json", ".claude-plugin/plugin.json")


def home() -> Path:
    """The profile's directory, which names the account."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def homes() -> list[Path]:
    """This profile's directory, then every profile's on this host."""
    for holds in ("projects", "sessions"):  # one that holds neither yet, as a lock directory, is heard of once it does
        looked(home().parent, f".claude*/{holds}")
    return [home(), *sorted(d for d in home().parent.glob(".claude*") if d.is_dir())]
