"""Puts max's instructions, status line and the mx plugin where agy loads them, and updates the plugin."""

import json
import shlex
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from installing import Failed, link, repo, run, say, there, tilde, write

SOURCE = "https://github.com/MaxWolf-01/agents.git"
MANIFEST = ".antigravity-plugin/plugin.json"
HOLDS = ("agy plugin", "statusLine")


@dataclass(frozen=True)
class Install:
    """agy: max's instructions, its status line and the mx plugin, updated where an older one is there."""

    also: tuple[Path, ...] = ()
    """Further instruction files every session loads, and no subagent of one. One given before stays."""

    def run(self) -> dict[str, str]:
        self.place()
        return {gemini().name: update_plugin(gemini())}

    def place(self) -> None:
        """Put everything but the plugin into agy's home."""
        also, source = there(self.also), repo() / "agy"
        link(gemini() / "config/AGENTS.md", source / "AGENTS.md")
        link(gemini() / "config/rules/mx-answering.md", source / "answering.md")
        link(gemini() / "config/rules/mx-permissions.md", source / "permissions.md")
        link(gemini() / "config/rules/mx-tools.md", source / "tools.md")
        show_status(source / "statusline.sh")
        if also:
            hook_in(also)


def gemini() -> Path:
    return Path.home() / ".gemini"


def plugin_updates() -> dict[Path, Callable[[Path], str]]:
    """~/.gemini alone says nothing of agy: Gemini CLI keeps its files there too."""
    import shutil  # here, since the live hook never needs it
    return {gemini(): update_plugin} if (gemini() / "config/plugins/mx").exists() or shutil.which("agy") else {}


def mx_in(home: Path) -> tuple[str, Path] | None:
    here = home / "config/plugins/mx"
    return (version(here), here) if version(here) else None


def hook_in(files: list[Path]) -> None:
    """A rule would reach every subagent too, which a hook can tell from the session that started it."""
    at, adapter = gemini() / "config/hooks.json", repo() / "mx/adapters/agy"
    try:
        hooks = json.loads(at.read_text()) if at.is_file() else {}
    except ValueError:
        raise Failed(f"{tilde(at)} is not JSON; repair it and run again") from None
    for file in files:
        command = shlex.join(map(str, (adapter / "agy_when.py", "context-new", adapter / "agy_also.py", file)))
        run_it = [{"type": "command", "command": command, "timeout": 30}]
        hooks[f"also {tilde(file)}"] = {"SessionStart": run_it, "PreInvocation": run_it}
    write(at, json.dumps(hooks, indent=2) + "\n")


def show_status(script: Path) -> None:
    at = gemini() / "antigravity-cli/settings.json"
    text = at.read_text() if at.is_file() else "{}"
    try:
        drawn = with_status_line(text, tilde(script))
    except ValueError:
        raise Failed(f"{tilde(at)} is not JSON; repair it and run again") from None
    if drawn != text:
        write(at, drawn)


def with_status_line(text: str, command: str) -> str:
    """The settings with their status line drawn by `command`. agy rewrites its settings itself, leaving out what is at its
    default, so the command alone is compared (https://antigravity.google/docs/settings)."""
    settings = json.loads(text)
    line = settings.get("statusLine")
    line = line if isinstance(line, dict) else {}
    if line.get("command") == command:
        return text
    return json.dumps(settings | {"statusLine": line | {"command": command}}, indent=2) + "\n"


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
