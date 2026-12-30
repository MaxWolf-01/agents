"""A machine for a check that sends a command through `run-checks`: this one, with a home of the check's own."""

import os
from pathlib import Path

HOME = Path.home()  # as the module is loaded: a test may have moved it since


def one_machine(home: Path) -> dict[str, str]:
    """What to add to the environment of a call, so that it runs its command here, leaves what it keeps in `home` and
    waits for none of the machine's room."""
    home.mkdir(exist_ok=True)
    kept = {"UV_CACHE_DIR": ".cache/uv", "UV_PYTHON_INSTALL_DIR": ".local/share/uv/python"}  # uv looks for both in HOME
    return {"HOME": str(home), "ROOM_DIR": os.devnull, "MACHINES_FILE": str(home / "no-list.json"),
            "XDG_STATE_HOME": str(home / "state"), **{name: os.environ.get(name) or str(HOME / at) for name, at in kept.items()}}
