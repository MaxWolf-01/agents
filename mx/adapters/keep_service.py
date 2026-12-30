"""The service `keep watch` of this machine, run from the newest mx it has."""

import re
import shutil
from pathlib import Path

from base_harness import mx_installed
from installing import run, say, write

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


def put_in_place() -> None:
    """The watch starts anew each time, also where nothing is new: what it started goes on, and it finds everything again."""
    if not shutil.which("systemctl"):
        return say(f"no systemd here, so no {UNIT}: nothing starts again what a crash cuts off")
    if not (mx := newest(mx_installed())):
        return say(f"the mx here has no `keep`, so no {UNIT}")
    write(Path.home() / ".config/systemd/user" / UNIT, unit(*mx))
    for step in (("daemon-reload",), ("enable", "--quiet", UNIT), ("restart", UNIT)):
        run("systemctl", "--user", *step)
