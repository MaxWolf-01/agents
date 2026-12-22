"""The command line of a Claude Code session in auto mode, and what may hold it up."""

import json
import os
from pathlib import Path

HOLDS = ("hasTrustDialogAccepted", ".claude.json")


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
