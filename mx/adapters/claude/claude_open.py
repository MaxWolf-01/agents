"""The command line of a Claude Code session in auto mode, the account it runs on, and what may hold it up."""

import json
import os
from pathlib import Path

from claude import homes
from claude_hook import account_of

HOLDS = ("hasTrustDialogAccepted", ".claude.json")
UNATTENDED = "auto"


def interactive(name: str, prompt: str, model: str, effort: str) -> list[str]:
    chosen = [word for flag, value in (("--model", model), ("--effort", effort)) if value for word in (flag, value)]
    return ["claude", "--permission-mode", "auto", "--name", name] + chosen + ["--", prompt]


def held_by() -> str:
    return "classifier"


def accounts() -> list[str]:
    return [account for home in dict.fromkeys(homes()) if (account := account_of(home))]


def on_account(account: str) -> dict[str, str | None]:
    """Unset for the default profile: named there, Claude Code looks for its `.claude.json` inside the profile."""
    profile = next(home for home in homes() if account_of(home) == account)
    return {"CLAUDE_CONFIG_DIR": None if profile == Path.home() / ".claude" else str(profile)}


def held_up(directory: Path, env: dict[str, str | None]) -> str:
    """Claude Code asks whether to trust a directory before it takes a first prompt there, unless its config records
    that for the directory or one above it."""
    config = Path((os.environ | env).get("CLAUDE_CONFIG_DIR") or Path.home()) / ".claude.json"
    try:
        projects = json.loads(config.read_text()).get("projects") or {}
    except (OSError, ValueError):
        projects = {}
    if any(projects.get(str(at), {}).get("hasTrustDialogAccepted") is True for at in (directory, *directory.parents)):
        return ""
    return f"Claude Code has no record of being trusted in {directory}, so its trust dialog may hold the prompt until it is accepted in that window."
