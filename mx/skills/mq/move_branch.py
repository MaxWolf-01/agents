"""Moves a branch together with every checkout that has it out. `move` is the interface; `git`, `must` and `signals_deferred` are what mq.py runs git with too.

A branch moved from outside a checkout leaves that checkout's index on the old tip, where a commit undoes what the branch just gained.
Git writes an index, and commits from one, only after creating `index.lock` beside it, and fails where that file exists (https://git-scm.com/docs/api-lockfile).
So `move` holds that lock in each checkout from before the branch moves until the checkout matches it.
"""

import os
import shutil
import signal
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

PATIENCE = 10
"""Seconds another git may hold a checkout's index lock before the move is refused."""

ENDINGS = {signal.SIGHUP, signal.SIGINT, signal.SIGQUIT, signal.SIGTERM}


@dataclass
class Moved:
    followed: list[str]
    """The checkouts now on the new tip, their uncommitted changes kept."""

    left: dict[str, str]
    """The checkouts an uncommitted change kept from following, each with git's words for it: untouched, their HEAD detached at the old tip."""


class Refused(Exception):
    """Why the branch cannot move. It and every checkout are as they were."""


class Held(Refused):
    """Another git holds a checkout's index lock."""


def move(ref: str, old: str, new: str, note: str) -> Moved | None:
    """Moves the full ref from old to new in the repo of the current directory, or returns None where it is no longer at old.

    The note goes into the reflogs. Another git's hold on a checkout's index is waited out for PATIENCE, and refuses the move after that.
    SIGHUP, SIGINT, SIGQUIT and SIGTERM take effect before anything has changed or after everything has.
    SIGKILL can leave an `index.lock` behind, which keeps every commit out of that checkout.
    A `git switch` to the branch that began before the move and ends after it goes unseen, and leaves its checkout on the old tip's index: git points HEAD at the branch only once that index is written.
    """
    deadline = time.monotonic() + PATIENCE
    while True:
        try:
            with signals_deferred(), locked(checkouts(ref)) as locks:
                in_the_way = {checkout: why for checkout, lock in locks.items() if (why := obstacle(checkout, lock, old, new))}
                # `git switch` writes the index first and HEAD after it, so a checkout can change branch while its index is locked here.
                if checkouts(ref) == list(locks):
                    return move_locked(ref, old, new, note, locks, in_the_way)
        except Held:
            if time.monotonic() >= deadline:
                raise
        time.sleep(0.1)


def move_locked(ref: str, old: str, new: str, note: str, locks: dict[str, Path], in_the_way: dict[str, str]) -> Moved | None:
    detached = []
    try:
        for checkout, why in in_the_way.items():
            detach(checkout, old, note, why)
            detached.append(checkout)
        must("update-ref", "-m", note, ref, new, old)
    except subprocess.CalledProcessError as failed:
        for checkout in detached:
            must("-C", checkout, "symbolic-ref", "HEAD", ref)
        if git("rev-parse", "--verify", "-q", ref).stdout.strip() != old:
            return None
        raise Refused(f"git did not move {ref}: {one_line(failed.stderr)}") from None

    # Taken out of what the caller lets go: whatever fails from here on, a checkout left behind the branch stays locked.
    held = dict(locks)
    locks.clear()
    followed, left = [], dict(in_the_way)
    for checkout, lock in held.items():
        if checkout not in left:
            brought = git("-C", checkout, "read-tree", "-m", "-u", old, new, index=lock)
            if not brought.returncode:
                os.replace(lock, index_of(lock))
                followed.append(checkout)
                continue
            # A file saved since `obstacle` looked: no lock covers the files.
            left[checkout] = one_line(brought.stderr)
            detach(checkout, old, note, left[checkout])
        lock.unlink()
    return Moved(followed, left)


def obstacle(checkout: str, lock: Path, old: str, new: str) -> str:
    """Git's words for what keeps the checkout from following, or ""."""
    # read-tree trusts the index's timestamps, so a file rewritten with the content it had would count as a change.
    refreshed = git("-C", checkout, "update-index", "--refresh", index=lock)
    if refreshed.returncode > 1:  # 1 is a changed file
        raise Refused(f"git cannot work on the index of {checkout}: {one_line(refreshed.stderr)}")
    tried = git("-C", checkout, "read-tree", "-n", "-m", "-u", old, new, index=lock)
    return one_line(tried.stderr) if tried.returncode else ""


def detach(checkout: str, old: str, note: str, why: str) -> None:
    must("-C", checkout, "update-ref", "--no-deref", "-m", f"{note}: left on {old}, {why}", "HEAD", old)


def checkouts(ref: str) -> list[str]:
    entries = [dict(line.partition(" ")[::2] for line in entry.split("\0"))
               for entry in must("worktree", "list", "--porcelain", "-z").split("\0\0")]
    return [entry["worktree"] for entry in entries if entry.get("branch") == ref and Path(entry["worktree"]).is_dir()]


@contextmanager
def locked(checkouts: list[str]) -> Iterator[dict[str, Path]]:
    """Each checkout's index lock, holding a copy of its index. Those still in the dict at the end are let go."""
    locks = {}
    try:
        for checkout in checkouts:
            lock = Path(must("-C", checkout, "rev-parse", "--path-format=absolute", "--git-path", "index.lock"))
            try:
                lock.touch(exist_ok=False)
            except FileExistsError:
                raise Held(f"{lock} is there, so {checkout} cannot follow: another git holds that lock, or one that was killed left it") from None
            except OSError as error:
                raise Refused(f"{checkout} cannot follow: {error}") from None
            locks[checkout] = lock
            if index_of(lock).exists():
                # With its timestamp, by which git tells the entries it cannot trust (https://git-scm.com/docs/racy-git).
                shutil.copy2(index_of(lock), lock)
            else:
                must("-C", checkout, "read-tree", "--empty", index=lock)
        yield locks
    finally:
        for lock in locks.values():
            lock.unlink()


def index_of(lock: Path) -> Path:
    return lock.with_suffix("")


@contextmanager
def signals_deferred() -> Iterator[None]:
    """Holds ENDINGS back from this process and the gits it starts, which a Ctrl-C reaches too, until the block ends."""
    before = signal.pthread_sigmask(signal.SIG_BLOCK, [])
    try:
        signal.pthread_sigmask(signal.SIG_BLOCK, ENDINGS)
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, before)


def one_line(text: str) -> str:
    return " ".join(text.split()).rstrip(".")


def must(*args: str, cwd: Path | None = None, index: Path | None = None) -> str:
    """The output of a git command that fails only where the repo is broken: the error then holds what git said."""
    done = git(*args, cwd=cwd, index=index)
    try:
        done.check_returncode()
    except subprocess.CalledProcessError as failed:
        failed.add_note(done.stderr)
        raise
    return done.stdout.strip()


def git(*args: str, cwd: Path | None = None, index: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "GIT_INDEX_FILE": str(index)} if index else None
    # A path may hold bytes that are no text, and comes through whole.
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, errors="surrogateescape")
