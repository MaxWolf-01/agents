"""Put max's instructions, the mx plugin and the status line where the base harness loads them."""

from collections.abc import Callable
from pathlib import Path

from base_harness import implementing

ADAPTER_DEFINES = ("Install", "plugin_updates", "mx_in")


def installers() -> dict[str, type]:
    """What installs each base harness, by its name: a dataclass of the options it takes, whose `run` gives the version
    of mx in each home it installed the plugin into. Each takes `also`, further instruction files that a session the user
    sits at loads and a subagent does not."""
    return {adapter.name: adapter.Install for adapter in implementing("install")}


def plugin_updates(names: tuple[str, ...] = ()) -> dict[Path, Callable[[Path], str]]:
    """Every home on this host the mx plugin goes into: one that has plugins, or whose base harness is on PATH. Each with
    what updates the plugin there and gives its version. Of the base harnesses named, or of all."""
    return {home: update for adapter in implementing("install") if not names or adapter.name in names for home, update in adapter.plugin_updates().items()}


def mx_installed() -> list[tuple[str, Path]]:
    """The version of the mx plugin in each home on this host that has it, and its directory. A home whose base harness is gone is left out."""
    from installing import Failed  # here, since it imports from base_harness
    found = []
    for adapter in implementing("install"):
        for home in adapter.plugin_updates():
            try:
                found.append(adapter.mx_in(home))
            except Failed:
                continue
    return [mx for mx in found if mx]
