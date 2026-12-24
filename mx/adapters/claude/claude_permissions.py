"""Claude Code's permission rules and its auto mode: what a profile sets, and what is in effect."""

import json
import os
import subprocess
from pathlib import Path

HOLDS = ("claude auto-mode",)
SETTINGS = ("settings.json", "settings.local.json")  # a profile's own settings files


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
