"""Say what the sessions of a home may do unasked."""

from pathlib import Path

from base_harness import holding

ADAPTER_DEFINES = ("homes", "permissions")


def permissions(home: Path, cwd: Path) -> dict[str, str]:
    """What the sessions of `home` may do unasked, as files, each by its name; none where its base harness says nothing.
    `cwd` is a directory of no project."""
    adapter = holding("hook", home)
    return adapter.permissions(home, cwd) if "permissions" in adapter.IMPLEMENTS else {}
