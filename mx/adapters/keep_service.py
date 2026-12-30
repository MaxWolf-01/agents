"""The service `keep watch` of this machine, run from the newest mx it has."""

import re
import shutil
from collections.abc import Callable
from pathlib import Path

from installing import Failed, run, say, write

UNIT = "mx-keep.service"


def unit(version: str, plugin: Path) -> str:
    return f"""[Unit]
Description=keep watch, of mx {version}

[Service]
Type=notify
ExecStart={plugin}/bin/keep watch
Restart=always
RestartSec=10
# What the watch has started goes on without it.
KillMode=process

[Install]
WantedBy=default.target
"""


def newest(found: list[tuple[str, Path]]) -> tuple[str, Path] | None:
    return max((mx for mx in found if (mx[1] / "bin/keep").is_file()), key=lambda mx: [int(part) for part in re.findall(r"\d+", mx[0])], default=None)


def put_in_place(found: list[tuple[str, Path]], ask: Callable = run) -> dict[str, str]:
    """The service on the newest of the mx found here, and why it is not on, by its name. The watch starts anew each time, also where
    nothing is new: what it started goes on, and it finds everything again."""
    if not shutil.which("systemctl"):
        say(f"no systemd here, so no {UNIT}: nothing starts again what a crash cuts off")
    elif not (mx := newest(found)):
        say(f"the mx here has no `keep`, so no {UNIT}")
    else:
        write(Path.home() / ".config/systemd/user" / UNIT, unit(*mx))
        try:
            for step in (("daemon-reload",), ("enable", "--quiet", UNIT), ("restart", UNIT)):
                ask("systemctl", "--user", *step)
        except Failed as why:
            return {UNIT: str(why)}
    return {}
