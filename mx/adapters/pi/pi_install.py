"""Puts max's instructions where pi loads them."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from installing import link, repo

HOLDS = (".pi/agent",)


@dataclass(frozen=True)
class Install:
    """pi: max's instructions. mx is no pi package, so there is no plugin."""

    def run(self) -> dict[str, str]:
        link(Path.home() / ".pi/agent/AGENTS.md", repo() / "base-harness/AGENTS.md")
        return {}


def plugin_updates() -> dict[Path, Callable[[Path], str]]:
    return {}
