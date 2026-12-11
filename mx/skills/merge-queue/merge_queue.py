#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro"]
# ///
"""Land a merge, or the commits a command makes, on a branch of this repo through that branch's queue.

Each target branch has one queue. Requests into one target land one at a time, in the order they were queued; requests into different targets run at the same time. A call queues its request, waits for its turn, and returns when the request has landed or been refused. A call that is killed gives up its place.

In its turn the request is built on the target's tip in a scratch worktree of its own, never in a checkout: `merge` makes a merge commit there (always one, as --no-ff does, its message read from stdin), `commit` runs a command there that makes the commits. The check then runs in that worktree, on the exact tree the target would point at. A green check moves the target from that tip to the new commit. A tip that moved in the meantime sends the request round again on the new tip.

Every checkout that has the target out then follows it to the new commit and keeps its uncommitted changes. A checkout with an uncommitted change to a file the new commits also changed is not touched: its HEAD is detached at the old tip, and `git checkout <target>` there catches it up once that change is out of the way.

The landed commit's id goes to stdout, progress and refusals to stderr.

Exit codes:

- 0: landed.
- 1: refused for another reason, which stderr gives; the target is unchanged.
- 2: usage error.
- 3: conflict: the branch does not merge into the target's tip; the target is unchanged.
- 4: red: the check failed; the target is unchanged, and the check's whole output stays in the file stderr names.

JSON schema (--json), on stdout for every outcome but a usage error:

    {"outcome": "landed|conflict|red|refused", "target": "str", "commit": "the landed commit, or null",
     "reason": "str, for refused", "conflicts": ["path"], "tail": "the failed command's last lines",
     "log": "the failed check's whole output, a path, or null", "followed": ["checkout"],
     "left": [{"checkout": "path", "at": "the old tip its HEAD is detached at", "why": "str"}]}

Examples:

    merge-queue merge ticket/fix-login --into master < message.txt
    merge-queue merge hotfix --into release-2 --check 'make test' --json < message.txt | jq -r .commit
    merge-queue commit --into master --build 'make release-commit' --check 'make check test'
"""

import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

import tyro

EXIT = {"landed": 0, "refused": 1, "conflict": 3, "red": 4}
TAIL = 30


@dataclass
class Merge:
    """Merge a branch into the target with a merge commit, its message read from stdin."""

    branch: Annotated[str, tyro.conf.Positional]
    """The branch, or any commit, to merge. Its tip is read once, when the request is queued."""

    into: str
    """The target branch."""

    check: str = ""
    """Shell command that checks the result, run in the scratch worktree. Default: `make check` where the Makefile there has a check target, else `make test` where it has a test target, else nothing."""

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

    json: bool = False
    """Print the outcome as JSON on stdout."""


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


def main(args: Merge | Commit) -> int:
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        if isinstance(args, Merge):
            what, candidate = args.branch, merging(args.branch, args.into, sys.stdin.read())
        else:
            what, candidate = args.build, building(args.build, args.into)
        result = land(args.into, what, candidate, args.check)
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
    print(f"merge-queue: {line}", file=sys.stderr, flush=True)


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


def land(target: str, what: str, candidate: Candidate, check: str) -> Outcome:
    ref = f"refs/heads/{target}"
    common = git("rev-parse", "--path-format=absolute", "--git-common-dir")
    if common.returncode or git("rev-parse", "--verify", "-q", ref).returncode:
        raise Outcome("refused", target, reason=f"{Path.cwd()} is in no git repo with a branch {target}")
    with turn(Path(common.stdout.strip()) / "merge-queue" / quote(target, safe=""), what, target):
        scratch = Path(tempfile.mkdtemp(prefix="merge-queue-"))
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
                    say(f"checking {new} with `{command}`, its output in {scratch / 'check.log'}")
                    if not passes(command, tree, scratch / "check.log"):
                        kept = tempfile.mkstemp(prefix="merge-queue-", suffix=".log")[1]
                        shutil.move(scratch / "check.log", kept)
                        raise Outcome("red", target, reason=f"`{command}` failed on {what} on top of {target} at {tip}", tail=tail(Path(kept)), log=kept)
                if not git("update-ref", "-m", f"merge-queue: {what}", ref, new, tip).returncode:
                    break
                say(f"{target} moved off {tip} during the check, so the request goes round again on its new tip")
        finally:
            git("worktree", "remove", "--force", str(tree))
            shutil.rmtree(scratch)
        followed, left = follow(ref, tip, new)
        return Outcome("landed", target, commit=new, followed=followed, left=left)


@contextmanager
def turn(queue: Path, what: str, target: str) -> Iterator[None]:
    """Holds a place in the queue from the moment it is queued until the block ends, and enters the block when every
    request queued before it has ended.

    A request is a file its caller holds a lock on for as long as it lives, so the kernel tells a waiter the moment the
    request ahead of it ends, however it ended, and a file nobody holds a lock on is a dead caller's.
    """
    queue.mkdir(parents=True, exist_ok=True)
    ahead, last = [], 0
    with open(queue / "lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for path in queue.glob("*.json"):
            last = max(last, int(path.stem))
            request = open(path)
            try:
                fcntl.flock(request, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                ahead.append((int(path.stem), request, json.load(request)["what"]))
            else:
                path.unlink()
                request.close()
        mine = queue / f"{last + 1}.json"
        own = open(mine, "x")
        json.dump({"what": what}, own)
        own.flush()
        fcntl.flock(own, fcntl.LOCK_EX)
    ahead.sort()
    if ahead:
        say(f"queued into {target} behind {len(ahead)}: {', '.join(waiting for _, _, waiting in ahead)}")
    for _, request, _ in ahead:
        fcntl.flock(request, fcntl.LOCK_SH)
        request.close()
    try:
        yield
    finally:
        mine.unlink()
        own.close()


def follow(ref: str, old: str, new: str) -> tuple[list[str], list[dict[str, str]]]:
    followed, left = [], []
    for entry in must("worktree", "list", "--porcelain", "-z").split("\0\0"):
        fields = dict(line.partition(" ")[::2] for line in entry.split("\0"))
        checkout = fields.get("worktree", "")
        if fields.get("branch") != ref or not Path(checkout).is_dir():
            continue
        # A two-tree read-tree moves the index and the files from old to new as a checkout of new would, and touches
        # nothing where a local change is in the way. Unlike a checkout it trusts the index's timestamps, so they are
        # refreshed first: a file rewritten with the content it had is no local change.
        git("update-index", "-q", "--refresh", cwd=checkout)
        moved = git("read-tree", "-m", "-u", old, new, cwd=checkout)
        if moved.returncode:
            must("update-ref", "--no-deref", "-m", f"merge-queue: left on {old}, local changes in the way of {new}", "HEAD", old, cwd=checkout)
            left.append({"checkout": checkout, "at": old, "why": " ".join(moved.stderr.split())})
        else:
            followed.append(checkout)
    return followed, left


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
        Annotated[Merge, tyro.conf.subcommand(name="merge", prefix_name=False)] | Annotated[Commit, tyro.conf.subcommand(name="commit", prefix_name=False)],
        description=__doc__,
        prog="merge-queue",
    )
    sys.exit(main(command))
