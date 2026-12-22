"""Say what the sessions of a home may do unasked, and judge rules proposed for them."""

from pathlib import Path

from base_harness import holding, implementing

ADAPTER_DEFINES = ("homes", "permissions", "critique")


def permissions(home: Path, cwd: Path) -> dict[str, str]:
    """What the sessions of `home` may do unasked, as files, each by its name; none where its base harness says nothing.
    `cwd` is a directory of no project."""
    adapter = holding("hook", home)
    return adapter.permissions(home, cwd) if "permissions" in adapter.IMPLEMENTS else {}


def critique(proposed: dict[str, list[str]]) -> tuple[bool, str]:
    """What the base harness finds of the rules proposed for its automatic classifier, by section; or False, and why it
    found nothing."""
    return implementing("permissions")[0].critique(proposed)
