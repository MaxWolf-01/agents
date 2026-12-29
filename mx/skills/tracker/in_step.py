"""Two main checkouts of one agent repo, the laptop's and another machine's, kept in step through git.

A checkout in step has pushed every commit of its branch to the branch's upstream. A push refused
because the other checkout pushed first merges what it pushed, a plain merge that rewrites nothing,
and pushes again. Two machines that changed the same lines of one file stop at a conflict, as any
git merge does: the merge is left for whoever resolves it, and nothing is pushed until it is
committed.

A push runs in a process of its own, the pusher, which is this file run as a script. One that is still
sending after NETWORK_SECONDS goes on there while the sync that started it returns, and what is
committed meanwhile is pushed by it next. The pusher never merges: where the other checkout pushed
first, the next sync does.
"""

from __future__ import annotations

import fcntl
import json
import os
import select
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Literal, Protocol
from urllib.parse import quote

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
# How long a push that goes on may say nothing before its line counts as dead. ssh takes up to 2 MB from
# git ahead of what it has sent, and git says nothing while that drains: over 3 minutes at 10 KB/s.
STALLED_SECONDS = 300
# What git's progress says once the remote has answered and the objects are on their way.
SENDING = b"Writing objects"
NETWORK_CONFIG = ("-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=10")
# Pushes refused because the other checkout pushed first, before this one gives up for now.
ROUNDS = 3
UNDERWAY = {"rebase-merge": "a rebase", "rebase-apply": "a rebase", "MERGE_HEAD": "a merge",
            "CHERRY_PICK_HEAD": "a cherry-pick", "REVERT_HEAD": "a revert", "BISECT_LOG": "a bisect"}

Outcome = Literal["pushed", "pulled", "current", "sending", "offline", "conflict", "underway", "refused", "skipped"]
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


@dataclass(frozen=True)
class Sending:
    """A push that goes on in its pusher, started by this sync or an earlier one. `before` is how the
    last one that went on failed, which no sync was there to hear."""

    before: str = ""


class Upstream(Protocol):
    """A checkout's branch beside the branch it pushes to, as one sync asks and moves the two."""

    top: Path
    branch: str
    remote: str

    def ahead(self) -> int:
        """The commits here that the upstream, as last fetched, lacks."""

    def behind(self) -> int: ...

    def push(self) -> subprocess.CompletedProcess | Sending: ...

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
            if isinstance(pushed, Sending):
                return Synced("sending", f"{here} is still being sent to {up.remote}; the push goes on in the background, and what is committed meanwhile follows it" + (f" (the one before it failed: {pushed.before})" if pushed.before else ""))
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
        return self.count(f"{self.branch}@{{u}}..refs/heads/{self.branch}")

    def behind(self) -> int:
        return self.count("HEAD..@{u}")

    def count(self, span: str) -> int:
        return int(git(self.top, "rev-list", "--count", span).strip())

    def push(self) -> subprocess.CompletedProcess | Sending:
        pusher = subprocess.Popen([sys.executable, __file__, str(self.top), self.branch, self.remote, self.into, str(NETWORK_SECONDS)],
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
        with pusher.stdout:
            answer = told(pusher.stdout.read())
        if not isinstance(answer, Sending):
            pusher.wait()
        return answer

    def send(self, seconds: float, goes_on: Callable[[], None]) -> subprocess.CompletedProcess:
        """The push itself, in the pusher. It names the branch, since the checkout may have another
        out by the time a later round of it runs."""
        args = (*NETWORK_CONFIG, "push", "--progress", "--porcelain", self.remote, f"refs/heads/{self.branch}:{self.into}")
        with tempfile.TemporaryFile("w+") as out, started(self.top, *args, stdout=out, stderr=subprocess.PIPE, start_new_session=True) as push:
            try:
                said, given_up = attended(reading(push.stderr), time.monotonic, seconds, goes_on)
                if given_up:
                    return subprocess.CompletedProcess(args, 124, "", given_up)
                code = push.wait()
            finally:
                if push.returncode is None:
                    end(push)
            out.seek(0)
            return subprocess.CompletedProcess(args, code, out.read(), said.decode(errors="replace"))

    def fetch(self) -> subprocess.CompletedProcess:
        return tried(self.top, *NETWORK_CONFIG, "fetch", "-q", self.remote, timeout=NETWORK_SECONDS)

    def merge(self) -> subprocess.CompletedProcess:
        return tried(self.top, "merge", "-q", "--no-edit", "@{u}")

    def conflicting(self) -> list[str]:
        return tried(self.top, "diff", "--name-only", "--diff-filter=U").stdout.split()


class Sender(Protocol):
    """A checkout's branch as its pusher asks it."""

    top: Path
    branch: str

    def ahead(self) -> int: ...

    def send(self, seconds: float, goes_on: Callable[[], None]) -> subprocess.CompletedProcess: ...


def pusher(up: Sender, seconds: float, tell: Callable[[subprocess.CompletedProcess | Sending], None]) -> None:
    """Push `up` as the only pusher of its branch, and `tell` the sync that waits how that went, or that
    the push goes on without it. One that goes on pushes until nothing waits. It counts what waits
    after letting go of the lock: whoever found the lock held had committed by then."""
    alone = False

    def goes_on(before: str) -> None:
        nonlocal alone
        if not alone:
            alone = True
            tell(Sending(before))

    while True:
        with pushing(up.top, up.branch) as failure:
            if failure is None:
                return goes_on("")
            before = failure.read()
            pushed = up.send(seconds, lambda: goes_on(before))
            failure.truncate(0)
            if alone and pushed.returncode != 0:
                failure.write(said_by(pushed))
        if not alone:
            return tell(pushed)
        if pushed.returncode != 0 or not up.ahead():
            return


def tell(answer: subprocess.CompletedProcess | Sending) -> None:
    """Answer the sync that started this pusher, which reads to the end of its output. Where Ctrl-C
    ended that sync, nobody reads, and the push goes on all the same."""
    with suppress(BrokenPipeError):
        print(json.dumps({"before": answer.before} if isinstance(answer, Sending) else
                         {"args": answer.args, "returncode": answer.returncode, "stdout": answer.stdout, "stderr": answer.stderr}), flush=True)
    nowhere = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, 1)
    os.dup2(nowhere, 2)


def told(answer: str) -> subprocess.CompletedProcess | Sending:
    """What the pusher told; where it died first, its output is its traceback or nothing."""
    if not answer.startswith("{"):
        raise Failed(f"the push ended without an answer: {(answer.strip().splitlines() or ['it was killed'])[-1]}")
    fields = json.loads(answer)
    return Sending(**fields) if "before" in fields else subprocess.CompletedProcess(**fields)


def attended(read: Callable[[float], bytes | None], clock: Callable[[], float], seconds: float, goes_on: Callable[[], None]) -> tuple[bytes, str]:
    """All a push says until it ends, and why it was given up on, empty where it was not. `read` waits
    up to the seconds it is given and answers None where nothing came, or no bytes at the end. A push
    that is sending once `seconds` are over goes on for as long as it keeps saying something."""
    said, until, on = b"", clock() + seconds, False
    while (more := read(max(0, until - clock()))) != b"":
        said += more or b""
        if on and more:
            until = clock() + STALLED_SECONDS
        elif clock() >= until:
            if on or SENDING not in said:
                return said, f"nothing moved in {STALLED_SECONDS}s" if on else f"no answer in {seconds:.0f}s"
            on, until = True, clock() + STALLED_SECONDS
            goes_on()
    return said, ""


def reading(pipe: IO[bytes]) -> Callable[[float], bytes | None]:
    return lambda seconds: os.read(pipe.fileno(), 65536) if select.select([pipe], [], [], seconds)[0] else None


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
    with (common_dir(top) / "tracker-sync.lock").open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        yield


@contextmanager
def pushing(top: Path, branch: str) -> Iterator[IO[str] | None]:
    """One pusher of a branch at a time on this machine, or None where another is at it. The lock's file
    holds how the last push that went on failed."""
    with (common_dir(top) / f"tracker-push-{quote(branch, safe='')}.lock").open("a+") as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield None
            return
        held.seek(0)
        yield held


def common_dir(top: Path) -> Path:
    return Path(git(top, "rev-parse", "--path-format=absolute", "--git-common-dir").strip())


def git(top: Path, *args: str) -> str:
    """A git command that has to succeed: its stdout, or `Failed` saying what git said."""
    done = tried(top, *args)
    if done.returncode != 0:
        raise Failed(f"git {' '.join(args)} failed: {said_by(done)}")
    return done.stdout


def tried(top: Path, *args: str, timeout: float | None = None) -> subprocess.CompletedProcess:
    """A git command whose failing is an answer: a remote that does not answer, a merge that stops.
    One with a timeout ends at it with everything it started."""
    with started(top, *args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=timeout is not None) as process:
        try:
            out, err = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(args, 124, "", f"no answer in {timeout:.0f}s")
        finally:  # Ctrl-C too, which a session of its own does not hear
            if timeout and process.returncode is None:
                end(process)
        return subprocess.CompletedProcess(args, process.returncode, out, err)


def started(top: Path, *args: str, **how) -> subprocess.Popen:
    given = {key: value for key, value in os.environ.items() if key not in HOOK_ENV}
    given |= {SYNCING: "1", "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
    return subprocess.Popen(["git", "-C", str(top), *args], env=given, **how)


def end(process: subprocess.Popen) -> None:
    """Kill a command that leads a session of its own, with the ssh and the pack-objects under it. One
    that has ended by itself still holds the session's number until it is waited for here."""
    os.killpg(process.pid, signal.SIGKILL)
    process.wait()


if __name__ == "__main__":
    at, its_branch, its_remote, its_ref, allowed = sys.argv[1:]
    pusher(Checkout(Path(at), its_branch, its_remote, its_ref), float(allowed), tell)
