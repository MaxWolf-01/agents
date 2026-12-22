"""Claude Code's permission rules and its auto mode: what a profile sets, what is in effect, and what Claude Code finds
of rules proposed for it."""

import json
import os
import subprocess
from pathlib import Path

from claude import home

HOLDS = ("claude auto-mode",)
SETTINGS = ("settings.json", "settings.local.json")  # a profile's own settings files
CRITIQUE_TIMEOUT = 600  # seconds; a critique of a few entries takes about 30
NO_CRITIQUE = "No critique was generated"


def permissions(profile: Path, cwd: Path) -> dict[str, str]:
    """`rules.json`, the permission rules and auto mode settings of the profile's own settings files, and
    `auto-mode.json`, the effective auto mode config, or `auto-mode.failed`, why there is none. `cwd` is a directory
    with no project settings, which the config would otherwise merge in."""
    settings = [profile / name for name in SETTINGS if (profile / name).is_file()]
    ran, said = auto_mode("config", profile, cwd, timeout=120)
    return {"rules.json": json.dumps({p.name: rules(p) for p in settings}, indent=1) + "\n",
            **({"auto-mode.json": said} if ran else {"auto-mode.failed": f"{said}\n"})}


def rules(settings: Path) -> dict:
    """A settings file's permission rules and auto mode settings."""
    try:
        data = json.loads(settings.read_text())
    except json.JSONDecodeError as e:
        return {"unreadable": str(e)}
    return {key: data[key] for key in ("permissions", "autoMode") if key in data}


def critique(proposed: dict[str, list[str]]) -> tuple[bool, str]:
    """Run on a throwaway profile whose settings hold the shipped defaults and the proposed entries alone, logged in as
    this one: a critique judges every rule of the profile it runs under, and fails on a rule set as long as max's (cut
    off halfway, or NO_CRITIQUE)."""
    import tempfile  # here, since the live hook never needs it
    with tempfile.TemporaryDirectory(prefix="auto-mode-critique-") as made:
        credentials = home() / ".credentials.json"
        if credentials.is_file():
            (Path(made) / credentials.name).symlink_to(credentials)
        settings = {"autoMode": {section: ["$defaults", *entries] for section, entries in proposed.items()}}
        (Path(made) / "settings.json").write_text(json.dumps(settings, indent=1))
        ran, said = auto_mode("critique", Path(made), Path(made), CRITIQUE_TIMEOUT)
    if not ran:
        return False, said
    text = "\n".join(line for line in said.splitlines() if not line.startswith("Analyzing your auto mode rules")).strip()
    if not text or NO_CRITIQUE in text:
        return False, f"claude auto-mode critique printed no critique: {text or 'nothing'}"
    return True, text


def auto_mode(what: str, profile: Path, cwd: Path, timeout: int) -> tuple[bool, str]:
    """`claude auto-mode <what>` under `profile`: whether it ran, and what it printed or why it did not."""
    try:
        done = subprocess.run(["claude", "auto-mode", what], capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL, cwd=cwd, env={**os.environ, "CLAUDE_CONFIG_DIR": str(profile)})
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, f"claude auto-mode {what} failed: {e}"
    if done.returncode != 0:
        return False, f"claude auto-mode {what} exited {done.returncode}: {done.stderr.strip()}"
    return True, done.stdout
