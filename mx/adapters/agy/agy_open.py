"""The command line of an interactive Antigravity session, and what may hold it up."""

from pathlib import Path

from agy import agy_directory, loaded_json
from base_harness import isolated

HOLDS = ("trustedWorkspaces", "--prompt-interactive")
UNATTENDED = "skip"


def interactive(name: str, prompt: str, model: str, effort: str) -> list[str]:
    """agy takes no name for a session, and which calls it asks about is the user's `toolPermission` setting."""
    return ["agy", "--model", model, *(["--effort", effort] if effort else []), "--prompt-interactive", prompt]


def held_by() -> str:
    return "isolated host" if isolated() else "instructions"


def accounts() -> list[str]:
    """None: agy has one sign-in."""
    return []


def on_account(account: str) -> dict[str, str | None]:
    return {}


def held_up(directory: Path, env: dict[str, str | None]) -> str:
    """agy 1.6.2 asks whether to trust a directory before it takes a first prompt there, though one above it is
    trusted and whatever its permission mode."""
    try:
        trusted = loaded_json(agy_directory() / "settings.json").get("trustedWorkspaces") or []
    except ValueError:
        trusted = []
    if str(directory) in trusted:
        return ""
    return f"Antigravity has no record of being trusted in {directory}, so its trust dialog may hold the prompt until it is accepted in that window."
