"""Puts max's instructions and the two extensions, one running pi's calls under `job` and one keeping its sessions' records, where pi loads them."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from installing import link, repo, there, tilde, with_lines, write

HOLDS = (".pi/agent",)


@dataclass(frozen=True)
class Install:
    """pi: max's instructions and mx's extension. mx is no pi package, so there is no plugin."""

    also: tuple[Path, ...] = ()
    """Further instruction files every session in pi's TUI loads. One given before stays."""

    def run(self) -> dict[str, str]:
        also, home = there(self.also), Path.home() / ".pi/agent"
        for name, file in (("AGENTS.md", "AGENTS.md"), ("APPEND_SYSTEM.md", "PERMISSIONS.md")):
            link(home / name, repo() / "base-harness" / file)
        link(home / "extensions/mx-job.ts", repo() / "mx/adapters/pi/job.ts")
        link(home / "extensions/mx-session.ts", repo() / "mx/adapters/pi/session.ts")
        if also:
            link(home / "extensions/mx-also.ts", repo() / "mx/adapters/pi/pi_also.ts")
            listed = home / "mx-also.txt"
            write(listed, with_lines(listed.read_text() if listed.is_file() else "", [tilde(file) for file in also]))
        return {}


def plugin_updates() -> dict[Path, Callable[[Path], str]]:
    return {}


def mx_in(home: Path) -> tuple[str, Path] | None:
    return None
