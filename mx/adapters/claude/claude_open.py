"""The command line of a Claude Code session, the account it runs on, and what may hold it up."""

import json
import os
from pathlib import Path

from base_harness import isolated
from claude import homes
from claude_hook import ACCOUNT_VARIABLE, account_of

HOLDS = ("hasTrustDialogAccepted", ".claude.json")
UNATTENDED = "auto"


def interactive(name: str, prompt: str, model: str, effort: str) -> list[str]:
    chosen = [word for flag, value in (("--model", model), ("--effort", effort)) if value for word in (flag, value)]
    # Joined, since `test_launches.py` reads a `claude` list that unpacks another as an unattended launch.
    return ["claude", "--permission-mode", "bypassPermissions", "--name", name] + chosen + ["--", prompt]


def held_by(alone: bool) -> str:
    return "classifier" if alone else "isolated host" if isolated() else "instructions"


def accounts() -> dict[str, dict[str, str | None]]:
    """Each with what starts a session in its profile, on the login that profile has and not on a token the caller runs
    on. For the default profile the directory is unset: where the variable names it, Claude Code looks for its
    `.claude.json` inside it."""
    default = Path.home() / ".claude"
    callers = dict.fromkeys((ACCOUNT_VARIABLE, "CLAUDE_CODE_OAUTH_TOKEN"))
    return {account: callers | {"CLAUDE_CONFIG_DIR": None if home == default else str(home)} for home in homes() if (account := account_of(home))}


def held_up(directory: Path, env: dict[str, str | None]) -> str:
    """Claude Code asks whether to trust a directory before it takes a first prompt there, unless its config records
    that for the directory, by the path its links lead to, or for one above it."""
    config = Path((os.environ | env).get("CLAUDE_CONFIG_DIR") or Path.home()) / ".claude.json"
    try:
        projects = json.loads(config.read_text()).get("projects") or {}
    except (OSError, ValueError):
        projects = {}
    real = directory.resolve()
    if any(projects.get(str(at), {}).get("hasTrustDialogAccepted") is True for at in (real, *real.parents)):
        return ""
    return f"Claude Code has no record of being trusted in {directory}, so its trust dialog may hold the prompt until it is accepted in that window."
