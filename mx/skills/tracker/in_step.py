"""Two main checkouts of one agent repo, the laptop's and another machine's, kept in step through git.

A checkout in step has pushed every commit of its branch to the branch's upstream. A push refused
because the other checkout pushed first merges what it pushed, a plain merge that rewrites nothing,
and pushes again. Two machines that changed the same lines of one file stop at a conflict, as any
git merge does: the merge is left for whoever resolves it, and nothing is pushed until it is
committed.
"""

from __future__ import annotations

import fcntl
import os
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

# Set for every git command a sync runs: the merge it makes fires the merge hook, which would
# otherwise start a sync of the checkout this one holds the lock of.
SYNCING = "TRACKER_SYNCING"
# What git hands a hook, which would make a sync act on the commit's temporary index or another
# worktree rather than the checkout it names.
HOOK_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY")
# How long a fetch or a push may take before the remote counts as unreachable: a captive portal
# answers nothing rather than refusing, and the commit that fired the hook waits on it. An HTTPS
# remote that stalls mid-transfer is cut sooner, by git's own low-speed limit.
NETWORK_SECONDS = 30
NETWORK_CONFIG = ("-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=10")
# Pushes refused because the other checkout pushed first, before this one gives up for now.
ROUNDS = 3
UNDERWAY = {"rebase-merge": "a rebase", "rebase-apply": "a rebase", "MERGE_HEAD": "a merge",
            "CHERRY_PICK_HEAD": "a cherry-pick", "REVERT_HEAD": "a revert", "BISECT_LOG": "a bisect"}

Outcome = Literal["pushed", "pulled", "current", "offline", "conflict", "underway", "refused", "skipped"]
FAILS = ("conflict", "underway", "refused")  # what `tracker sync` exits 1 on


@dataclass(frozen=True)
class Synced:
    """What one sync of one checkout did, and the line that says so; `said` is empty where there is
    nothing worth a reader's line (no upstream, nothing to move)."""

    outcome: Outcome
    said: str = ""


class Failed(Exception):
    """A git command that has to succeed for the sync to know where it stands, and did not."""


def sync(top: Path) -> Synced:
    """Bring the checkout at `top` in step with its branch's upstream."""
    if os.environ.get(SYNCING):
        return Synced("skipped")
    try:
        with locked(top):
            if underway := underway_in(top):
                return Synced("underway", f"{top}: {underway} is underway, so nothing was pushed; once it is committed, the commit pushes")
            branch = git(top, "branch", "--show-current").strip()
            remote = tried(top, "config", f"branch.{branch}.remote").stdout.strip() if branch else ""
            merge = tried(top, "config", f"branch.{branch}.merge").stdout.strip() if branch else ""
            if not remote or not merge or remote == ".":  # detached, or a branch with no upstream
                return Synced("skipped")
            return in_step(Checkout(top, branch, remote, merge))
    except Failed as failed:
        return Synced("refused", f"{top}: {failed}")


def underway_in(top: Path) -> str | None:
    """The operation the checkout is in the middle of, where it is in one. A merge whose commit is
    made is over, though git keeps its `MERGE_HEAD` until the post-merge hook has run."""
    gitdir = Path(git(top, "rev-parse", "--absolute-git-dir").strip())
    for name, what in UNDERWAY.items():
        if not (gitdir / name).exists():
            continue
        if name == "MERGE_HEAD" and tried(top, "rev-parse", "-q", "--verify", "HEAD^2").stdout.strip() == (gitdir / name).read_text().strip():
            continue
        return what
    return None


class Upstream(Protocol):
    """A checkout's branch beside the branch it pushes to, as one sync asks and moves the two."""

    top: Path
    branch: str
    remote: str

    def ahead(self) -> int:
        """The commits here that the upstream, as last fetched, lacks."""

    def behind(self) -> int: ...

    def push(self) -> subprocess.CompletedProcess: ...

    def fetch(self) -> subprocess.CompletedProcess: ...

    def merge(self) -> subprocess.CompletedProcess:
        """The upstream, as last fetched, merged in here."""

    def conflicting(self) -> list[str]:
        """The files a stopped merge left in conflict."""


def in_step(up: Upstream) -> Synced:
    """Push what the upstream lacks; where the other checkout pushed first, merge it and push again.
    With nothing to push, what the upstream has is merged in, which is a fast-forward."""
    pulled, here = 0, f"{up.top}: {up.branch}"
    for _ in range(ROUNDS):
        if up.ahead():
            pushed = up.push()
            if pushed.returncode == 0:
                return Synced("pushed", f"{here} pushed to {up.remote}" + (f", after merging {pulled} commit(s) from it" if pulled else ""))
            if not raced(pushed):
                if any(line.startswith("To ") for line in pushed.stdout.splitlines()):  # it answered, and said no
                    return Synced("refused", f"{up.top}: {up.remote} refused {up.branch}: {said_by(pushed)}")
                return unreachable(up, pushed)
        fetched = up.fetch()
        if fetched.returncode != 0:
            return unreachable(up, fetched)
        if not (behind := up.behind()):
            if up.ahead():
                continue  # the push raced a remote that has since settled: push again
            return Synced("pulled", f"{here} took {pulled} commit(s) from {up.remote}") if pulled else Synced("current")
        merged = up.merge()
        if merged.returncode != 0:
            return stopped(up, merged)
        pulled += behind
    return Synced("refused", f"{up.top}: {up.remote} moved on before each of {ROUNDS} pushes of {up.branch}; `tracker sync` tries again")


def stopped(up: Upstream, merged: subprocess.CompletedProcess) -> Synced:
    """A merge of the upstream that did not go through: a conflict, left for whoever resolves it, or
    a merge git would not start, which changed nothing."""
    if files := up.conflicting():
        return Synced("conflict", f"{up.top}: {', '.join(files)} changed here and at {up.remote} both, so the merge of {up.remote}'s {up.branch} is stopped at the conflict and nothing was pushed; resolve it and commit, and the commit pushes")
    return Synced("refused", f"{up.top}: the merge of {up.remote}'s {up.branch} did not run ({said_by(merged)}), so nothing was pushed; `tracker sync` once that is cleared")


def unreachable(up: Upstream, failed: subprocess.CompletedProcess) -> Synced:
    waiting = up.ahead()
    tail = f"; {waiting} commit(s) of {up.branch} wait here, and the next sync pushes them" if waiting else ""
    return Synced("offline", f"{up.top}: {up.remote} did not answer ({said_by(failed)}){tail}")


@dataclass(frozen=True)
class Checkout:
    """The checkout at `top` as git answers for it, `into` being the ref its branch pushes to."""

    top: Path
    branch: str
    remote: str
    into: str

    def ahead(self) -> int:
        return self.count("@{u}..HEAD")

    def behind(self) -> int:
        return self.count("HEAD..@{u}")

    def count(self, span: str) -> int:
        return int(git(self.top, "rev-list", "--count", span).strip())

    def push(self) -> subprocess.CompletedProcess:
        return tried(self.top, *NETWORK_CONFIG, "push", "--porcelain", self.remote, f"HEAD:{self.into}", timeout=NETWORK_SECONDS)

    def fetch(self) -> subprocess.CompletedProcess:
        return tried(self.top, *NETWORK_CONFIG, "fetch", "-q", self.remote, timeout=NETWORK_SECONDS)

    def merge(self) -> subprocess.CompletedProcess:
        return tried(self.top, "merge", "-q", "--no-edit", "@{u}")

    def conflicting(self) -> list[str]:
        return tried(self.top, "diff", "--name-only", "--diff-filter=U").stdout.split()


def raced(pushed: subprocess.CompletedProcess) -> bool:
    """Whether the push was refused for want of the commits the other checkout pushed meanwhile:
    before this push started, or while it was under way, which the remote refuses on the old value
    the push was sent with."""
    lost = ("fetch first", "non-fast-forward", "incorrect old value", "cannot lock ref")
    return any(line.startswith("!") and any(why in line for why in lost) for line in pushed.stdout.splitlines())


def said_by(failed: subprocess.CompletedProcess) -> str:
    lines = [line.strip() for line in (failed.stderr + failed.stdout).splitlines() if line.strip() and not line.startswith(("To ", "Done"))]
    return lines[-1] if lines else f"exit {failed.returncode}"


@contextmanager
def locked(top: Path) -> Iterator[None]:
    """One sync of a repo at a time on this machine: two sessions committing at once would otherwise
    merge into the same checkout twice over."""
    common = Path(git(top, "rev-parse", "--path-format=absolute", "--git-common-dir").strip())
    with (common / "tracker-sync.lock").open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        yield


def git(top: Path, *args: str) -> str:
    """A git command that has to succeed: its stdout, or `Failed` saying what git said."""
    done = tried(top, *args)
    if done.returncode != 0:
        raise Failed(f"git {' '.join(args)} failed: {said_by(done)}")
    return done.stdout


def tried(top: Path, *args: str, timeout: float | None = None) -> subprocess.CompletedProcess:
    """A git command whose failing is an answer: a remote that does not answer, a merge that stops."""
    given = {key: value for key, value in os.environ.items() if key not in HOOK_ENV}
    given |= {SYNCING: "1", "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
    try:
        return subprocess.run(["git", "-C", str(top), *args], capture_output=True, text=True, env=given, timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", f"no answer in {timeout:.0f}s")
