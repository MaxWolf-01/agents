"""The service `unfinished watch` of this machine, run from the newest mx it has, and the work that a version new here leaves it."""

import getpass
import re
import shlex
import shutil
from collections.abc import Callable
from pathlib import Path

from installing import Failed, run, say, write

UNIT = "unfinished-work.service"
REDRAWS = "skills/session-page/redraw_pages.py"  # in the plugin, what draws the pages of the open sessions anew
LINGER = Path("/var/lib/systemd/linger")  # a file for each user whose services run without a login: loginctl(1)


def unit(version: str, plugin: Path) -> str:
    return f"""[Unit]
Description=Unfinished work of mx's programs, started again after a crash (mx {version})

[Service]
Type=notify
ExecStart={plugin}/bin/unfinished watch
Restart=always
RestartSec=10
# What the watch has started goes on without it.
KillMode=process

[Install]
WantedBy=default.target
"""


def unit_file() -> Path:
    return Path.home() / ".config/systemd/user" / UNIT


def follow(version: str, plugin: Path, ask: Callable = run) -> None:
    """Moves the service to an mx that Claude Code has put beside the one it runs from, by its own update and not by `install`."""
    if unit_file().is_file() and (on := re.search(r"^ExecStart=(.*)/bin/unfinished watch$", unit_file().read_text(), re.MULTILINE)):
        runs = Path(on[1])
        if runs.parent == plugin.parent and runs != plugin and newest([(runs.name, runs), (version, plugin)]) == (version, plugin):
            for name, why in put_in_place([(version, plugin)], ask).items():
                say(f"{name}: {why}")


def newest(found: list[tuple[str, Path]]) -> tuple[str, Path] | None:
    return max((mx for mx in found if (mx[1] / "bin/unfinished").is_file()), key=lambda mx: [int(part) for part in re.findall(r"\d+", mx[0])], default=None)


def put_in_place(found: list[tuple[str, Path]], ask: Callable = run, lingers: Path | None = None) -> dict[str, str]:
    """The service on the newest of the mx found here, and why it is not on, by its name. The watch starts anew each time, also where
    nothing is new: what it started goes on, and it finds everything again."""
    if not shutil.which("systemctl"):
        say(f"no systemd here, so no {UNIT}: nothing starts unfinished work again after a crash")
    elif not (mx := newest(found)):
        say(f"the mx here keeps no unfinished work, so no {UNIT}")
    else:
        write(unit_file(), unit(*mx))
        version, plugin = mx
        if not (lingers or LINGER / getpass.getuser()).exists():
            say(f"{UNIT} runs only while this user is logged in: `loginctl enable-linger` has it start with the machine")
        try:
            if (redraws := plugin / REDRAWS).is_file():  # `put` takes a name once, so each version draws the pages once
                ask(plugin / "bin/unfinished", "put", f"session-pages:{version}", "--go", shlex.quote(str(redraws)))
            for step in (("daemon-reload",), ("enable", "--quiet", UNIT), ("restart", UNIT)):
                ask("systemctl", "--user", *step)
        except Failed as why:
            return {UNIT: str(why)}
    return {}
