"""What a command starts to run on after it: `job` ends whatever its command leaves running, and a worker's run what the
worker leaves, but for a process that has asked the user's systemd for a scope of its own. Where there is no such systemd,
nothing ends it, and it runs as it is.
"""

import os
import subprocess
from collections.abc import Sequence

IN_OWN_SCOPE = ('systemctl --user show-environment > /dev/null 2>&1 && '
                'exec systemd-run --user --scope --quiet --collect --expand-environment=no -- "$@"; exec "$@"')


def outliving(command: Sequence[str]) -> list[str]:
    """The command line that runs `command` in a scope of its own."""
    return ["/bin/sh", "-c", IN_OWN_SCOPE, "sh", *command]


def outlive() -> None:
    """Moves this process into a scope of its own, and returns once it is there, so that what it starts is born there."""
    systemd = ("org.freedesktop.systemd1", "/org/freedesktop/systemd1", "org.freedesktop.systemd1.Manager")
    scope = f"mx-{os.getpid()}-{os.urandom(4).hex()}.scope"
    asked = ("ssa(sv)a(sa(sv))", scope, "fail",
             "2", "PIDs", "au", "1", str(os.getpid()), "CollectMode", "s", "inactive-or-failed", "0")
    try:
        # the first is answered before the process has moved, the second once it has
        for command in (["busctl", "--user", "--quiet", "call", *systemd, "StartTransientUnit", *asked],
                        ["systemctl", "--user", "--quiet", "start", scope]):
            if subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=10, check=False).returncode:
                return
    except (OSError, subprocess.TimeoutExpired):
        pass
