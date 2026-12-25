"""A machine for a check that sends a command through `run-checks`: this one, with a home and slots of the check's own."""

import os
from pathlib import Path

HOME = Path.home()  # as the module is loaded: a test may have moved it since


def one_machine(home: Path) -> dict[str, str]:
    """What to add to the environment of a call, so that it runs its command here, leaves what it keeps in `home` and
    takes none of the machine's slots."""
    slots = home / "bin/host-slots"
    if not slots.exists():
        slots.parent.mkdir(parents=True)
        slots.write_text("#!/bin/sh\n")
        slots.chmod(0o755)
    kept = {"UV_CACHE_DIR": ".cache/uv", "UV_PYTHON_INSTALL_DIR": ".local/share/uv/python"}  # uv looks for both in HOME
    return {"HOME": str(home), "PATH": f"{slots.parent}:{os.environ['PATH']}", "MACHINES_FILE": str(home / "no-list.json"),
            "XDG_STATE_HOME": str(home / "state"), **{name: os.environ.get(name) or str(HOME / at) for name, at in kept.items()}}
