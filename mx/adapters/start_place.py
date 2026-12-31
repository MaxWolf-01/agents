"""Where a session starts, for the hub's start form and `sessions start` alike: which machine by default, and in a checkout brought up to
date with its remote."""

import os
import signal
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

FETCH_WAIT = 30  # seconds a remote has to answer, which a train's network or a captive portal can hold forever
Git = Callable[..., tuple[int, str]]
"""git on the arguments given: its exit code, and what it printed, on stderr where it failed."""


def machines_for_sessions(machines: Sequence[Mapping], here: str) -> list[str]:
    """The machines of the list (`hosts --help`) that run the user's sessions, the one a new session starts on first; this one alone
    where none does."""
    return [one["name"] for one in machines if one.get("sessions")] or [here]


def brought_up(directory: Path, git: Git | None = None) -> str:
    """Fast-forward the checkout to its branch's upstream, uncommitted changes left as they are: "" where it is then up to date, or is
    no checkout of a repo with a remote; else what kept it from that."""
    git = git or git_in(directory)
    why = kept_behind(git)
    return f"{directory} was not brought up to date with its remote: {why}" if why else ""


def kept_behind(git: Git) -> str:
    code, said = git("remote")
    if code:
        return "" if "not a git repository" in said else f"git cannot read it ({said[-200:]})"
    if not said:
        return ""
    code, branch = git("symbolic-ref", "--short", "--quiet", "HEAD")
    if code:
        return "it is on no branch"
    _, followed = git("for-each-ref", "--format=%(upstream:short) %(upstream:remotename) %(upstream:remoteref)", f"refs/heads/{branch}")
    if len(names := followed.split()) != 3:
        return f"its branch {branch} follows none of the remote's"
    upstream, remote, ref = names
    code, said = git("fetch", "--quiet", remote, ref)
    if code:
        return f"{remote} could not be fetched ({said[-200:]})"
    code, counts = git("rev-list", "--left-right", "--count", f"HEAD...{upstream}")
    if code:
        return f"how it stands against {upstream} could not be read ({counts[-200:]})"
    ahead, behind = map(int, counts.split())
    if not behind:
        return ""
    if ahead:
        return f"{branch} has {commits(ahead)} {upstream} does not, and lacks {behind} it has"
    # An autostash would put the uncommitted changes back with conflicts in them, and git by default overwrites an ignored file.
    code, said = git("merge", "--ff-only", "--no-autostash", "--no-overwrite-ignore", "--quiet", upstream)
    return f"it lacks {commits(behind)} of {upstream}, and git would not merge them ({said[:300]})" if code else ""


def commits(count: int) -> str:
    return f"{count} commit{'s' * (count != 1)}"


def git_in(directory: Path) -> Git:
    def git(*args: str) -> tuple[int, str]:  # pragma: no cover: starts git; test_start_place_full_path.py holds it
        # In a session of its own, so that ssh has no terminal to ask in, and ends with git where the remote says nothing.
        process = subprocess.Popen(["git", "-C", str(directory), "-c", "safe.bareRepository=explicit", *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   env=os.environ | {"GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}, start_new_session=True)
        try:
            out, err = process.communicate(timeout=FETCH_WAIT if args[0] == "fetch" else None)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            return 1, f"no answer within {FETCH_WAIT} s"
        return process.returncode, " ".join((err if process.returncode else out).split())
    return git
