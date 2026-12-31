"""Whether agy's "Enable Telemetry" is on: while it is, Google collects what is sent to improve its models
(https://antigravity.google/docs/settings, Data collection settings).

The setting is the account's. In agy 1.6.2 it stands in no file and `agy -p /config` leaves it out, so it is read off the
`/config` screen of an agy started for that.
An agy that never heard from the account shows "off" too, so an "off" counts only where the account answers just before.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from contextlib import suppress
from pathlib import Path

from agy_quota import groups_of, reported
from agy_run import link_gemini
from base_harness import Tmux, Unread

HOLDS = ("Enable Telemetry",)
INPUT = re.compile(r"^>(?: |$)", re.MULTILINE)
TYPED = re.compile(r"^> /config\s*$", re.MULTILINE)
ROW = re.compile(r"^(?:> |  )Enable Telemetry {2,}(\S.*?)\s*$", re.MULTILINE)
WITHIN = 30.0  # seconds each screen has to come
SETTLES = 10.0  # seconds an "off" has to stand: agy fetches the account's settings after it starts, and nothing says when it has them
CLOSES = 10.0  # seconds agy has to end once told to
ENDS = 120  # seconds after which an agy whose reader was killed ends by itself


def telemetry() -> bool:
    if (lacks := [name for name in ("agy", "tmux") if not shutil.which(name)]):
        raise Unread(f"{' and '.join(lacks)} not on PATH")
    answers()
    with tempfile.TemporaryDirectory(prefix="agy-", ignore_cleanup_errors=True) as made:
        scratch = Path(made)
        (work := scratch / "work").mkdir()
        link_gemini(scratch / "home")
        tmux = tmux_of(scratch)
        settings = json.dumps({"trustedWorkspaces": [str(work)], "statusLine": {"enabled": False}})
        try:
            tmux("new-session", "-d", "-x", "150", "-y", "100", "-c", str(work),
                 "timeout", "--foreground", "-k", "5", str(ENDS), "agy", "--no-server", "--settings", settings)
            return read(tmux)
        except (subprocess.SubprocessError, OSError) as e:
            raise Unread(f"agy's settings could not be opened: {e}") from None
        finally:
            close(tmux)


def answers() -> None:
    """Raises Unread where the account does not: signed out, or no connection."""
    try:
        groups_of(reported())
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Unread("`agy usage --json` answered in a shape mx does not know") from None


def close(tmux: Tmux) -> None:
    """agy can outlive the hangup of its terminal, so it is told to end, and the server ends with it."""
    with suppress(subprocess.SubprocessError, OSError):
        tmux("run-shell", "kill #{pane_pid}")
        by = time.monotonic() + CLOSES
        while tmux("has-session").returncode == 0 and time.monotonic() < by:
            time.sleep(0.1)
    with suppress(subprocess.SubprocessError, OSError):
        tmux("kill-server")


def tmux_of(scratch: Path) -> Tmux:
    """A server of its own, whose panes live in the scratch home."""
    env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE")} | {"HOME": str(scratch / "home")}
    return lambda *args: subprocess.run(["tmux", "-f", "/dev/null", "-S", str(scratch / "tmux"), *args], env=env,
                                                    capture_output=True, text=True, check=False, timeout=10)


def read(tmux: Tmux) -> bool:
    """A terminal tells of no change in it, so it is looked at every 0.2 s."""
    def shows(what: re.Pattern[str], name: str) -> re.Match[str]:
        by = time.monotonic() + WITHIN
        while not (found := what.search(screen := tmux("capture-pane", "-p").stdout)):
            if time.monotonic() > by:
                last = next((line.strip() for line in reversed(screen.splitlines()) if line.strip()), "nothing")
                raise Unread(f"agy did not show {name} within {WITHIN:g} s; its last line was: {last[:200]}")
            time.sleep(0.2)
        return found

    shows(INPUT, "its input box")
    tmux("send-keys", "-l", "/config")
    shows(TYPED, "/config in its input box")
    tmux("send-keys", "Enter")
    settled = time.monotonic() + SETTLES
    while (says := shows(ROW, "Enable Telemetry in /config")[1]) in ("off", "off (disabled)") and time.monotonic() < settled:
        time.sleep(0.2)
    if says not in ("on", "off", "off (disabled)"):
        raise Unread(f"agy says of Enable Telemetry: {says}")
    return says == "on"
