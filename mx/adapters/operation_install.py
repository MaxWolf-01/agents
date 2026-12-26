"""Put max's instructions, the mx plugin and the status line where the base harness loads them."""

from collections.abc import Callable
from pathlib import Path

from base_harness import implementing

ADAPTER_DEFINES = ("Install", "plugin_updates")


def installers() -> dict[str, type]:
    """What installs each base harness, by its name: a dataclass of the options it takes, whose `run` gives the version
    of mx in each home it installed the plugin into. Each takes `also`, further instruction files that a session the user
    sits at loads and a subagent does not."""
    return {adapter.name: adapter.Install for adapter in implementing("install")}


def plugin_updates(names: tuple[str, ...] = ()) -> dict[Path, Callable[[Path], str]]:
    """Every home on this host the mx plugin goes into: one that has plugins, or whose base harness is on PATH. Each with
    what updates the plugin there and gives its version. Of the base harnesses named, or of all."""
    return {home: update for adapter in implementing("install") if not names or adapter.name in names for home, update in adapter.plugin_updates().items()}
