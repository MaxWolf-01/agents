"""Puts max's instructions, settings and plugins into a Claude Code profile, and updates the plugins."""

import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from installing import Failed, link, repo, run, say, there, tilde, with_lines, write

HOLDS = ("claude plugin",)
MX, MARKETPLACE, SOURCE = "mx@MaxWolf-01", "MaxWolf-01", "MaxWolf-01/agents"


@dataclass(frozen=True)
class Install:
    """Claude Code: max's instructions, output style and settings, the status line among them, and every plugin the
    settings enable or the profile has, updated."""

    profile: str = ""
    """The profile ~/.claude-PROFILE, in place of ~/.claude."""
    also: tuple[Path, ...] = ()
    """Further instruction files the profile imports. One imported before stays."""
    skills: tuple[Path, ...] = ()
    """Directories of skills, each skill linked into the profile."""

    def run(self) -> dict[str, str]:
        home = self.place()
        update_every_plugin(home, json.loads((home / "settings.json").read_text()))
        return {home.name: installed(home)[MX]}

    def place(self) -> Path:
        """Put everything but the plugins into the profile, and give its home."""
        also, skills = there(self.also), there(self.skills, Path.is_dir)
        source, home = repo() / "claude", default() if not self.profile else Path.home() / f".claude-{self.profile}"
        for name in ("settings.json", "commands", "output-styles", *(["mcp.json"] if home == default() else [])):
            link(home / name, source / name)
        import_into(home / "CLAUDE.md", [source / "CLAUDE.md", *also])
        for skill in (skill for directory in skills for skill in sorted(directory.glob("[!.]*/"))):
            link(home / "skills" / skill.name, skill)
        return home


def default() -> Path:
    return Path.home() / ".claude"


def plugin_updates() -> dict[Path, Callable[[Path], str]]:
    """Every profile that has plugins, and the default one where claude is on PATH."""
    import shutil  # here, since the live hook never needs it
    return {home: update_plugin for home in (default(), *sorted(Path.home().glob(".claude-*")))
            if (home / "plugins/installed_plugins.json").is_file() or home == default() and shutil.which("claude")}


def import_into(at: Path, files: list[Path]) -> None:
    """Add the imports the profile's CLAUDE.md lacks. It is a file, since each profile imports files of its own."""
    if at.is_symlink():
        say(f"{tilde(at)} no longer links to {tilde(at.readlink())}")
        at.unlink()
    write(at, with_lines(at.read_text() if at.is_file() else "", [imported(file) for file in files]))


def imported(file: Path) -> str:
    """The line that imports the file. Claude Code ends an import at a space with no backslash before it."""
    return "@" + tilde(file).replace(" ", r"\ ")


def claude(home: Path, *arguments: str, read: bool = False) -> str:
    """The default profile runs with CLAUDE_CONFIG_DIR unset: with it set to ~/.claude, claude keeps its state in
    ~/.claude/.claude.json and not in ~/.claude.json."""
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"} | ({} if home == default() else {"CLAUDE_CONFIG_DIR": str(home)})
    return run("claude", "plugin", *arguments, env=env, read=read)


def installed(home: Path) -> dict[str, str]:
    """The version of each plugin the user installed, by its id."""
    listed = json.loads(claude(home, "list", "--json", read=True))
    return {p["id"]: p["version"] for p in listed if p["scope"] == "user" and not p["id"].endswith("@builtin")}


def update_plugin(home: Path) -> str:
    """mx alone; its version."""
    claude(home, "marketplace", "add", SOURCE)
    claude(home, "marketplace", "update", MARKETPLACE)
    claude(home, "update" if MX in installed(home) else "install", MX)
    return installed(home)[MX]


def mx_in(home: Path) -> tuple[str, Path] | None:
    listed = json.loads(claude(home, "list", "--json", read=True))
    return next(((p["version"], Path(p["installPath"])) for p in listed if p["id"] == MX and p["scope"] == "user"), None)


def plugin_steps(settings: dict, has: set[str]) -> list[tuple[str, ...]]:
    """The `claude plugin` commands that bring the plugins the settings enable, and any other the profile `has`, up to date."""
    sources = [market["source"] for market in settings["extraKnownMarketplaces"].values()]
    enabled = {plugin for plugin, on in settings["enabledPlugins"].items() if on}
    return [*(("marketplace", "add", source.get("repo") or source["url"]) for source in sources), ("marketplace", "update"),
            *(("update" if plugin in has else "install", plugin) for plugin in sorted(enabled | has))]


def update_every_plugin(home: Path, settings: dict) -> None:
    """One plugin that fails keeps no other from its update."""
    failed = []
    for step in plugin_steps(settings, set(installed(home))):
        try:
            claude(home, *step)
        except Failed as why:
            failed.append(str(why))
    if failed:
        raise Failed("; ".join(failed))
