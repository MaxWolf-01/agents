#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro"]
# ///
"""Land a merge, or the commits a command makes, on a branch of this repo through that branch's queue.

Each target branch has one queue. Requests into one target land one at a time, in the order they were queued; requests into different targets run at the same time. A call queues its request, says on stderr at once whether it is running or at which position it waits and behind what, says so again when its turn comes, and returns when the request has landed or been refused. A call that is killed gives up its place. `status` lists the queues without joining one.

In its turn the request is built on the target's tip in a scratch worktree of its own, never in a checkout: `merge` makes a merge commit there (always one, as --no-ff does, its message read from stdin), `commit` runs a command there that makes the commits. The check then runs in that worktree, on the exact tree the target would point at. A green check moves the target from that tip to the new commit. A tip that moved in the meantime sends the request round again on the new tip.

Every checkout that has the target out then follows it to the new commit and keeps its uncommitted changes. A checkout whose index another git holds the lock on follows once that git lets go, waiting at most --lock-wait. A checkout with an uncommitted change to a file the new commits also changed, or whose lock is still held after the wait, is not touched: its HEAD is detached at the old tip, and `git checkout <target>` there catches it up once that change or lock is out of the way.

The landed commit's id goes to stdout, progress and refusals to stderr.

Exit codes:

- 0: landed.
- 1: refused for another reason, which stderr gives; the target is unchanged.
- 2: usage error.
- 3: conflict: the branch does not merge into the target's tip; the target is unchanged.
- 4: red: the check failed; the target is unchanged, and the check's whole output stays in the file stderr names.

JSON schema (merge and commit, --json), on stdout for every outcome but a usage error:

    {"outcome": "landed|conflict|red|refused", "target": "str", "commit": "the landed commit, or null",
     "reason": "str, for refused", "conflicts": ["path"], "tail": "the failed command's last lines",
     "log": "the failed check's whole output, a path, or null", "followed": ["checkout"],
     "left": [{"checkout": "path", "at": "the old tip its HEAD is detached at", "why": "str"}]}

JSON schema (status --json), one entry per target with a request, each queue in the order queued:

    [{"target": "str", "running": REQUEST, "waiting": [REQUEST]}]

    REQUEST = {"what": "the branch, or the build command", "queued": "ISO time", "started": "ISO time, or null while it waits",
               "check": "the check running, or null before one runs", "log": "the running check's output, a path, or null"}

Examples:

    mq status
    mq merge ticket/fix-login --into master < message.txt
    mq merge hotfix --into release-2 --check 'make test' --json < message.txt | jq -r .commit
    mq commit --into master --build 'make release-commit' --check 'make check test'
"""

import ctypes
import fcntl
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import quote, unquote

import tyro

EXIT = {"landed": 0, "refused": 1, "conflict": 3, "red": 4}
TAIL = 30
# From <sys/inotify.h>: a name in the watched directory was removed, or renamed away.
IN_DELETE, IN_MOVED_FROM = 0x200, 0x40


@dataclass
class Merge:
    """Merge a branch into the target with a merge commit, its message read from stdin."""

    branch: Annotated[str, tyro.conf.Positional]
    """The branch, or any commit, to merge. Its tip is read once, when the request is queued."""

    into: str
    """The target branch."""

    check: str = ""
    """Shell command that checks the result, run in the scratch worktree. Default: `make check` where the Makefile there has a check target, else `make test` where it has a test target, else nothing."""

    lock_wait: float = 10
    """Seconds to wait, per checkout, for another git to let go of that checkout's index lock before the checkout follows the target. A lock still there after that leaves the checkout on the old tip, as a local change in the way would."""

    json: bool = False
    """Print the outcome as JSON on stdout."""


@dataclass
class Commit:
    """Land the commits a command makes on top of the target's tip."""

    into: str
    """The target branch."""

    build: str
    """Shell command run in the scratch worktree, whose HEAD is the target's tip. It commits there; every commit it adds to HEAD lands. It runs again on each new tip."""

    check: str = ""
    """Shell command that checks the result, run in the scratch worktree. Default: `make check` where the Makefile there has a check target, else `make test` where it has a test target, else nothing."""

    lock_wait: float = 10
    """Seconds to wait, per checkout, for another git to let go of that checkout's index lock before the checkout follows the target. A lock still there after that leaves the checkout on the old tip, as a local change in the way would."""

    json: bool = False
    """Print the outcome as JSON on stdout."""


@dataclass
class Status:
    """List each target branch's request running and those waiting, in order. It reads the queues and takes no place in one."""

    json: bool = False
    """Print the queues as JSON on stdout."""


@dataclass
class Outcome(Exception):
    outcome: str
    target: str
    commit: str | None = None
    reason: str = ""
    conflicts: list[str] = field(default_factory=list)
    tail: str = ""
    log: str | None = None
    followed: list[str] = field(default_factory=list)
    left: list[dict[str, str]] = field(default_factory=list)


def main(args: "Merge | Commit | Status") -> int:
    if isinstance(args, Status):
        return status(args)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        if isinstance(args, Merge):
            what, candidate = args.branch, merging(args.branch, args.into, sys.stdin.read())
        else:
            what, candidate = args.build, building(args.build, args.into)
        result = land(args.into, what, candidate, args.check, args.lock_wait)
    except Outcome as refusal:
        result = refusal
    report(result)
    if args.json:
        print(json.dumps(asdict(result)))
    elif result.commit:
        print(result.commit)
    return EXIT[result.outcome]


def report(result: Outcome) -> None:
    if result.outcome == "landed":
        say(f"landed on {result.target} as {result.commit}")
    elif result.outcome == "conflict":
        say(f"conflict: {result.reason}, so {result.target} is unchanged. Conflicting: {', '.join(result.conflicts)}")
    else:
        say(f"{result.outcome}: {result.reason}, so {result.target} is unchanged")
    if result.tail:
        print(result.tail, file=sys.stderr)
    if result.log:
        say(f"the check's whole output: {result.log}")
    for left in result.left:
        say(f"{left['checkout']} did not follow and its HEAD is detached at {left['at']}, the old tip: {left['why']}. "
            f"With that out of the way, `git checkout {result.target}` there catches it up.")


def say(line: str) -> None:
    print(f"mq: {line}", file=sys.stderr, flush=True)


Candidate = Callable[[Path, Path, str], None]
"""Builds the commits to land on HEAD of the scratch worktree, which is at the tip given. Its arguments: the worktree, the request's scratch directory, the tip."""


def merging(branch: str, target: str, message: str) -> Candidate:
    if not message.strip():
        raise Outcome("refused", target, reason="the merge commit's message comes on stdin, and stdin was empty")
    found = git("rev-parse", "--verify", "-q", f"{branch}^{{commit}}")
    if found.returncode:
        raise Outcome("refused", target, reason=f"{branch} names no commit")
    commit = found.stdout.strip()

    def merge(tree: Path, scratch: Path, tip: str) -> None:
        (scratch / "message").write_text(message)
        merged = git("merge", "--no-ff", "-F", str(scratch / "message"), commit, cwd=tree)
        conflicts = git("diff", "--name-only", "--diff-filter=U", cwd=tree).stdout.split()
        if conflicts:
            raise Outcome("conflict", target, reason=f"{branch} does not merge into {target} at {tip}", conflicts=conflicts)
        if merged.returncode:
            raise Outcome("refused", target, reason=f"git did not merge {branch} into {target}", tail=merged.stderr.strip())
        if git("rev-parse", "HEAD", cwd=tree).stdout.strip() == tip:
            raise Outcome("refused", target, reason=f"{branch} is already in {target}")

    return merge


def building(command: str, target: str) -> Candidate:
    def build(tree: Path, scratch: Path, tip: str) -> None:
        if not passes(command, tree, scratch / "build.log"):
            raise Outcome("refused", target, reason=f"`{command}` failed on {target} at {tip}", tail=tail(scratch / "build.log"))
        head = git("rev-parse", "HEAD", cwd=tree).stdout.strip()
        if head == tip or git("merge-base", "--is-ancestor", tip, head, cwd=tree).returncode:
            raise Outcome("refused", target, reason=f"`{command}` left HEAD at {head}, which adds no commit to {target} at {tip}")

    return build


def land(target: str, what: str, candidate: Candidate, check: str, lock_wait: float) -> Outcome:
    ref = f"refs/heads/{target}"
    common = git("rev-parse", "--path-format=absolute", "--git-common-dir")
    if common.returncode or git("rev-parse", "--verify", "-q", ref).returncode:
        raise Outcome("refused", target, reason=f"{Path.cwd()} is in no git repo with a branch {target}")
    with turn(Path(common.stdout.strip()) / "mq" / quote(target, safe=""), what, target) as note:
        scratch = Path(tempfile.mkdtemp(prefix="mq-"))
        tree = scratch / "tree"
        must("worktree", "add", "-q", "--detach", str(tree), ref)
        try:
            while True:
                tip = must("rev-parse", ref)
                must("reset", "-q", "--hard", tip, cwd=tree)
                must("clean", "-q", "-fd", cwd=tree)
                candidate(tree, scratch, tip)
                new = must("rev-parse", "HEAD", cwd=tree)
                command = check or default_check(tree)
                if not command:
                    say(f"{target} has no check (no --check, no Makefile check or test target), so this lands unchecked")
                else:
                    note(check=command, log=str(scratch / "check.log"))
                    say(f"checking {new} with `{command}`, its output in {scratch / 'check.log'}")
                    if not passes(command, tree, scratch / "check.log"):
                        kept = tempfile.mkstemp(prefix="mq-", suffix=".log")[1]
                        shutil.move(scratch / "check.log", kept)
                        raise Outcome("red", target, reason=f"`{command}` failed on {what} on top of {target} at {tip}", tail=tail(Path(kept)), log=kept)
                if not git("update-ref", "-m", f"mq: {what}", ref, new, tip).returncode:
                    break
                say(f"{target} moved off {tip} during the check, so the request goes round again on its new tip")
        finally:
            git("worktree", "remove", "--force", str(tree))
            shutil.rmtree(scratch)
        followed, left = follow(ref, tip, new, lock_wait)
        return Outcome("landed", target, commit=new, followed=followed, left=left)


@contextmanager
def turn(queue: Path, what: str, target: str) -> Iterator[Callable[..., None]]:
    """Holds a place in the queue from the moment it is queued until the block ends, and enters the block when every
    request queued before it has ended. The block gets a function that writes fields into the request, for `status`.

    A request is a file its caller holds a lock on for as long as it lives, so the kernel tells a waiter the moment the
    request ahead of it ends, however it ended, and a file nobody holds a lock on is a dead caller's. The queue's own
    lock is held for each read and write of the request files, never across a wait.
    """
    queue.mkdir(parents=True, exist_ok=True)
    ahead, last = [], 0
    request = {"what": what, "queued": now(), "started": None, "check": None, "log": None}
    with open(queue / "lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for path in queue.glob("*.json"):
            last = max(last, int(path.stem))
            other = open(path)
            try:
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                ahead.append((int(path.stem), other, json.load(other)["what"]))
            else:
                path.unlink()
                other.close()
        mine = queue / f"{last + 1}.json"
        own = open(mine, "x")
        json.dump(request, own)
        own.flush()
        fcntl.flock(own, fcntl.LOCK_EX)

    def note(**fields: str) -> None:
        request.update(fields)
        with open(queue / "lock") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            own.seek(0)
            own.truncate()
            json.dump(request, own)
            own.flush()

    ahead.sort()
    if ahead:
        say(f"queued into {target} at position {len(ahead) + 1}, behind: {', '.join(waiting for _, _, waiting in ahead)}")
    for _, other, _ in ahead:
        fcntl.flock(other, fcntl.LOCK_SH)
        other.close()
    note(started=now())
    say(f"{'its turn: running' if ahead else 'running now:'} {what} into {target}")
    try:
        yield note
    finally:
        mine.unlink()
        own.close()


def queues(root: Path) -> list[dict]:
    """Each target's live requests in the order queued, the first of them the one running."""
    listed = []
    for lock in sorted(root.glob("*/lock")):
        with open(lock) as held:
            fcntl.flock(held, fcntl.LOCK_SH)
            live = sorted((int(path.stem), json.loads(path.read_text())) for path in lock.parent.glob("*.json") if has_a_caller(path))
        if live:
            listed.append({"target": unquote(lock.parent.name), "running": live[0][1], "waiting": [request for _, request in live[1:]]})
    return listed


def has_a_caller(request: Path) -> bool:
    with open(request) as file:
        try:
            fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        return False


def status(args: "Status") -> int:
    common = git("rev-parse", "--path-format=absolute", "--git-common-dir")
    if common.returncode:
        say(f"{Path.cwd()} is in no git repo")
        return 1
    listed = queues(Path(common.stdout.strip()) / "mq")
    if args.json:
        print(json.dumps(listed))
        return 0
    for queue in listed:
        running = queue["running"]
        print(queue["target"])
        print(f"  running  {running['what']}, since {running['started']}" + (f", check `{running['check']}`, its output in {running['log']}" if running["check"] else ""))
        for place, request in enumerate(queue["waiting"], start=2):
            print(f"  {place}        {request['what']}, queued {request['queued']}")
    if not listed:
        print("no request is running or queued in this repo")
    return 0


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def follow(ref: str, old: str, new: str, lock_wait: float) -> tuple[list[str], list[dict[str, str]]]:
    followed, left = [], []
    for entry in must("worktree", "list", "--porcelain", "-z").split("\0\0"):
        fields = dict(line.partition(" ")[::2] for line in entry.split("\0"))
        checkout = fields.get("worktree", "")
        if fields.get("branch") != ref or not Path(checkout).is_dir():
            continue
        why = move(checkout, ref, old, new, lock_wait)
        if why is None:
            continue
        if why:
            must("update-ref", "--no-deref", "-m", f"mq: left on {old}, {why}", "HEAD", old, cwd=checkout)
            left.append({"checkout": checkout, "at": old, "why": why})
        else:
            followed.append(checkout)
    return followed, left


def move(checkout: str, ref: str, old: str, new: str, lock_wait: float) -> str | None:
    """Moves the checkout's index and files from old to new and returns "", or returns why it did not, or returns None
    where the checkout no longer has ref out once another git let go of its index."""
    lock = Path(must("rev-parse", "--path-format=absolute", "--git-path", "index.lock", cwd=checkout))
    deadline = time.monotonic() + lock_wait
    while True:
        # A two-tree read-tree moves the index and the files from old to new as a checkout of new would, and touches
        # nothing where a local change is in the way. Unlike a checkout it trusts the index's timestamps, so they are
        # refreshed first: a file rewritten with the content it had is no local change. Each fails naming the lock
        # where another git holds it, and the refresh exits 1 on a real change, which the read-tree then meets.
        attempt = git("update-index", "--refresh", cwd=checkout)
        if str(lock) not in attempt.stderr:
            attempt = git("read-tree", "-m", "-u", old, new, cwd=checkout)
        if str(lock) not in attempt.stderr:
            return " ".join(attempt.stderr.split()).rstrip(".") if attempt.returncode else ""
        say(f"waiting up to {max(0, deadline - time.monotonic()):.1f}s for another git to let go of {lock} before {checkout} follows")
        if not gone(lock, deadline):
            return f"{lock} was still there after {lock_wait:g}s: another git holds it, or one that crashed left it behind"
        if git("symbolic-ref", "-q", "HEAD", cwd=checkout).stdout.strip() != ref:
            return None


def gone(path: Path, deadline: float) -> bool:
    """Whether the path is gone by the deadline, a time.monotonic() value. On Linux an inotify watch on its directory
    reports the removal; where inotify is missing or refuses the watch (a host out of watches), the path is checked
    every 0.1s."""
    notices = watch(path.parent)
    try:
        while path.exists():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            if notices < 0:
                time.sleep(min(0.1, remaining))
            elif select.select([notices], [], [], remaining)[0]:
                os.read(notices, 4096)
        return True
    finally:
        if notices >= 0:
            os.close(notices)


def watch(directory: Path) -> int:
    """An inotify descriptor that turns readable when a name in the directory is removed or renamed away, or -1."""
    if sys.platform != "linux":
        return -1
    libc = ctypes.CDLL(None, use_errno=True)
    notices = libc.inotify_init1(os.O_CLOEXEC)
    if notices >= 0 and libc.inotify_add_watch(notices, bytes(directory), IN_DELETE | IN_MOVED_FROM) < 0:
        os.close(notices)
        return -1
    return notices


def default_check(tree: Path) -> str:
    makefile = tree / "Makefile"
    targets = {line.split(":")[0] for line in makefile.read_text().splitlines()} if makefile.exists() else set()
    return next((f"make {target}" for target in ("check", "test") if target in targets), "")


def passes(command: str, tree: Path, log: Path) -> bool:
    """Whether the command exits 0. It runs in a process group of its own, which goes with this process when it is stopped."""
    with open(log, "wb") as out:
        process = subprocess.Popen(command, shell=True, cwd=tree, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            return process.wait() == 0
        except BaseException:
            os.killpg(process.pid, signal.SIGTERM)
            raise


def tail(log: Path) -> str:
    return "\n".join(log.read_text(errors="replace").splitlines()[-TAIL:])


def must(*args: str, cwd: Path | str | None = None) -> str:
    """The output of a git command that fails only where the repo is broken: git says how, and the call ends there."""
    return subprocess.run(["git", *args], cwd=cwd, stdout=subprocess.PIPE, text=True, check=True).stdout.strip()


def git(*args: str, cwd: Path | str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


if __name__ == "__main__":
    command = tyro.cli(
        Annotated[Merge, tyro.conf.subcommand(name="merge", prefix_name=False)] | Annotated[Commit, tyro.conf.subcommand(name="commit", prefix_name=False)]
        | Annotated[Status, tyro.conf.subcommand(name="status", prefix_name=False)],
        description=__doc__,
        prog="mq",
    )
    sys.exit(main(command))
