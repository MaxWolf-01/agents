"""Puts max's instructions, status line and the mx plugin where agy loads them, and updates the plugin."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from installing import Failed, link, repo, run, say, tilde, write

SOURCE = "https://github.com/MaxWolf-01/agents.git"
MANIFEST = ".antigravity-plugin/plugin.json"
HOLDS = ("agy plugin", "statusLine")


@dataclass(frozen=True)
class Install:
    """agy: max's instructions, its status line and the mx plugin, updated where an older one is there."""

    def run(self) -> dict[str, str]:
        source = repo() / "agy"
        link(gemini() / "config/AGENTS.md", source / "AGENTS.md")
        link(gemini() / "config/rules/mx-answering.md", source / "answering.md")
        link(gemini() / "config/rules/mx-permissions.md", source / "permissions.md")
        link(gemini() / "config/rules/mx-tools.md", source / "tools.md")
        show_status(source / "statusline.sh")
        return {gemini().name: update_plugin(gemini())}


def gemini() -> Path:
    return Path.home() / ".gemini"


def plugin_updates() -> dict[Path, Callable[[Path], str]]:
    """~/.gemini alone says nothing of agy: Gemini CLI keeps its files there too."""
    import shutil  # here, since the live hook never needs it
    return {gemini(): update_plugin} if (gemini() / "config/plugins/mx").exists() or shutil.which("agy") else {}


def show_status(script: Path) -> None:
    """agy rewrites its settings itself, leaving out what is at its default, so the command alone is written and
    compared (https://antigravity.google/docs/settings)."""
    at = gemini() / "antigravity-cli/settings.json"
    try:
        settings = json.loads(at.read_text()) if at.is_file() else {}
    except ValueError:
        raise Failed(f"{tilde(at)} is not JSON; repair it and run again") from None
    line = settings.get("statusLine")
    line = line if isinstance(line, dict) else {}
    if line.get("command") != tilde(script):
        settings["statusLine"] = line | {"command": tilde(script)}
        write(at, json.dumps(settings, indent=2) + "\n")


def version(plugin: Path) -> str:
    """Empty where there is no plugin."""
    manifest = plugin / MANIFEST
    return json.loads(manifest.read_text())["version"] if manifest.is_file() else ""


def update_plugin(home: Path) -> str:
    """Install the mx on GitHub where its version is another than the one here, as Claude Code's update does. agy has
    no command that updates a plugin."""
    import tempfile  # here, since the live hook never needs it
    here = home / "config/plugins/mx"
    with tempfile.TemporaryDirectory() as scratch:
        run("git", "clone", "--quiet", "--depth", "1", SOURCE, scratch)
        published = Path(scratch) / "mx"
        if not version(published):
            raise Failed(f"the mx at {SOURCE} has no {MANIFEST}")
        if version(published) != version(here):
            run("agy", "plugin", "install", published)
            if version(published) != version(here):
                raise Failed(f"`agy plugin install` left mx {version(here) or 'out'} in {tilde(here)}, not {version(published)}")
        else:
            say(f"mx {version(here)} is the latest")
    return version(here)
