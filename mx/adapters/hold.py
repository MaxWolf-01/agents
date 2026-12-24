"""Holds one unattended run for `model-runs`: starts it and ends it whole.

Usage: hold.py <caller's pid> <secs> <program> [<argument>...]

The program runs in a session with no terminal, on the caller's stdin, stdout and stderr, and its exit status is this
one's. After <secs> (0 is no limit), on TERM, or once the caller has died, every process the program started gets TERM,
and what is left after its GRACE gets KILL: a session or process group of its own keeps none of them out. The status is
then 124 at the limit and 143 otherwise. What a program that ended by itself left running stays.

Linux only, and only the standard library.
"""

import ctypes
import os
import signal
import sys
from collections import defaultdict
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path

# Seconds from TERM to KILL. At the limit, `model-runs` has 5 to end the run and write its line (GRACE_S in
# session-page/model_call.py). A stop leaves an mq the run started time to end its check and finish its move, within the
# 30 that `dispatch-ctl stop` and `job stop` wait.
GRACE = {signal.SIGALRM: 2, signal.SIGTERM: 20}
PR_SET_PDEATHSIG, PR_SET_CHILD_SUBREAPER = 1, 36  # linux/prctl.h
HEARD = (signal.SIGCHLD, signal.SIGALRM, signal.SIGTERM)


def hold(caller: str, limit: str, program: str, *arguments: str) -> int:
    signal.pthread_sigmask(signal.SIG_BLOCK, HEARD)
    # agy without a login opens a sign-in page in the browser where it has a controlling terminal, and fails where it has none.
    os.setsid()
    libc = ctypes.CDLL(None)
    libc.prctl(PR_SET_PDEATHSIG, signal.SIGTERM)
    if os.getppid() != int(caller):  # it died before its death was a signal
        return 143
    libc.prctl(PR_SET_CHILD_SUBREAPER, 1)
    # python ignores these two as it starts, and a program it starts would too
    run = os.posix_spawn(program, [program, *arguments], os.environ, setsigmask=(), setsigdef=(signal.SIGPIPE, signal.SIGXFSZ))
    signal.alarm(int(limit))
    while (heard := signal.sigwait(HEARD)) == signal.SIGCHLD:
        for pid, status in ended():
            if pid == run:
                code = os.waitstatus_to_exitcode(status)
                return code if code >= 0 else 128 - code
    # KILL twice: a process forked while the first went round is missed by it.
    for by, grace in ((signal.SIGTERM, GRACE[heard]), (signal.SIGKILL, 1), (signal.SIGKILL, 1)):
        if ends(by, grace):
            break
    return 124 if heard == signal.SIGALRM else 143


def ended() -> Iterator[tuple[int, int]]:
    """Each child that has ended, with its wait status; ChildProcessError where there is no child."""
    while (found := os.waitpid(-1, os.WNOHANG))[0]:
        yield found


def ends(by: signal.Signals, grace: int) -> bool:
    """Signals every process of the run; whether all are gone within `grace` seconds."""
    signal.alarm(grace)
    for pid in descendants():
        with suppress(OSError):  # it has ended, or is another user's
            os.kill(pid, by)
    try:
        while signal.sigwait(HEARD) != signal.SIGALRM:
            for _ in ended():
                pass
    except ChildProcessError:
        return True
    return False


def descendants() -> list[int]:
    children = defaultdict(list)
    for stat in Path("/proc").glob("[0-9]*/stat"):
        with suppress(OSError):  # it has ended
            parent = int(stat.read_bytes().rpartition(b")")[2].split()[1])
            children[parent].append(int(stat.parent.name))
    found = [os.getpid()]
    for pid in found:
        found += children[pid]
    return found[1:]


if __name__ == "__main__":
    sys.exit(hold(*sys.argv[1:]))
