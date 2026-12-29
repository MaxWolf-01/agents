#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""SessionEnd hook, and the hook of each turn's end under Antigravity, which has no event for a session's: a session's
records reach the agent repo's history.

It reads the hook's JSON on stdin, copies the session's `session.md`, `turns/`, `notes/`, `plan` and
the record of the session it forks (`FORKED_FROM`), with the artefacts of its own work under
`show/`, from its directory, which is outside every checkout, into
`sessions/<id>/` of the agent repo the directory names, so that they stand there as they stand in
the directory, a file it no longer holds removed, and commits them there, in a commit holding those
paths and nothing else, with a `Session:` trailer. Where `sessions/` is ignored, they are
force-added. The page (`index.html`) is derived and stays where it is, and so is whatever under
`show/` the agent repo's ignore rules for its own `show/` keep out (a runnable artefact's `out/`, a
PNG rendered on demand), which a force-add would otherwise sweep in. A session that ends again after
a resume commits what changed since; one whose records are as last committed commits nothing.

The commit runs in a child detached from the hook, since every SessionEnd hook shares a budget of
about a second and a half, and git killed mid-commit leaves the index locked for every session
sharing the checkout. The child waits out another session's lock for a few seconds.

It leaves alone a session nobody reads the page of (`session_dir.left_alone`): a dispatched
worker's records sit in its own worktree, and committing them would put them in the ticket's diff.

Every decision, and what came of the commit, is one JSON line in `session_log.LOG`.
"""

import contextlib
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2] / "adapters")]

import session_log  # noqa: E402
from base_harness import read  # noqa: E402
from session_dir import ARTEFACTS, FORKED_FROM, NOTES, SESSIONS, agent_repo_of, left_alone, session_directory  # noqa: E402
from session_plan import PLAN  # noqa: E402

OWN = ("session.md", "turns", NOTES, PLAN)  # what the session itself writes, without which there is nothing to commit
RECORDS = (*OWN, FORKED_FROM)  # what a session's directory holds that its history keeps
LOCK_WAIT = 5.0  # seconds the child waits out another process holding the agent repo's index lock


def main() -> None:
    if sys.argv[1:2] == ["commit"]:  # the detached child, told the session's directory and the log
        directory, session_log.LOG = Path(sys.argv[2]), Path(sys.argv[3])
        try:
            committed = commit_records(directory)
        except Exception as error:  # the child's stderr goes nowhere, so the log is the one place a failure shows
            committed = f"failed: {error!r}"
        session_log.log(directory.name, committed=committed)
        return
    end_session(json.load(sys.stdin), start_commit)


def end_session(hook: dict, starts: Callable[[Path], object]) -> None:
    """Have `starts` commit the records of the session the hook JSON describes, where it has any and someone reads its page."""
    event = read(hook)
    directory = session_directory(event.cwd, event.session)
    if unread := left_alone():
        why = unread
    elif directory is None:
        why = "no project with an agent repo"
    elif not any((directory / name).exists() for name in OWN):
        why = "no records"
    else:
        starts(directory)
        why = "commit started"
    session_log.log(event.session, ended=event.why, why=why, directory=directory and str(directory))


def start_commit(directory: Path) -> None:
    subprocess.Popen([sys.executable, __file__, "commit", str(directory), str(session_log.LOG)],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def commit_records(directory: Path) -> str:
    """Copy the records in `directory`, a session's, into the agent repo it names and commit them
    there, and say what came of it.

    Only where that agent directory is a repo of its own: where it is part of the code repo, the
    commit would land on whatever branch its main checkout holds and travel to its remote. A commit
    that fails unstages the records again, since the index is shared and the next session's commit
    would carry them, and puts the agent repo's copy back as it was, so nothing of the session is
    left in the checkout that its history does not hold. Another process's commit landing between
    the add and the commit could sweep them all the same; the two run back to back to keep that
    window short."""
    session_id = directory.name
    if (agent := agent_repo_of(directory)) is None:
        return f"{directory} names no agent repo"
    top = git(agent, "rev-parse", "--show-toplevel")
    if top.returncode != 0 or Path(top.stdout.strip()) != agent.resolve():
        return "the agent directory is not a repo of its own"
    records = sorted(p.relative_to(directory).as_posix()
                     for name in RECORDS for p in [directory / name, *(directory / name).rglob("*")] if p.is_file())
    if set(records) <= {FORKED_FROM}:  # the hub's record of the fork alone is nothing the session wrote
        return "no records"
    sessions = agent / SESSIONS.name
    kept = RECORDS
    try:
        records += artefacts(directory, agent)
        kept += (ARTEFACTS,)
        without = ""
    except (RuntimeError, OSError) as error:  # the records still go; the artefacts wait for the next end
        without = f", without its artefacts: {error}"
    # -z: without it git quotes a path holding a non-ASCII character, and a space would split one in two
    listed = git(agent, "ls-files", "-z", "--", *(f"{SESSIONS.name}/{session_id}/{name}" for name in kept)).stdout
    tracked = {path for path in listed.split("\0") if path}
    tracked = {path.removeprefix(f"{SESSIONS.name}/") for path in tracked}
    wanted = {f"{session_id}/{record}" for record in records}
    # what git cannot put back: each untracked path the copy writes, as it was, None where it was not there
    untracked = {path: (sessions / path).read_bytes() if (sessions / path).is_file() else None for path in wanted - tracked}
    try:
        copy_records(directory, sessions, records, tracked - wanted)
    except OSError:  # as where the disk fills
        put_back(sessions, untracked, tracked)
        raise
    paths = sorted(wanted | tracked)
    message = f"session {session_id}: its records"
    deadline = time.monotonic() + LOCK_WAIT
    while True:
        done = git_over(paths, sessions, "add", "--force")
        if done.returncode == 0:
            staged = git(sessions, "diff", "--cached", "--name-only", "--no-renames", "--relative", "-z", "--", session_id)
            if staged.returncode == 0 and not {*staged.stdout.split("\0")} & {*paths}:
                return "nothing changed since the last commit"
            # less a file that is a directory now, which commit refuses; the paths under it take it out of the index
            files = [path for path in paths if not (sessions / path).is_dir()]
            done = git_over(files, sessions, "commit", "--quiet", "-m", message, "--trailer", f"Session: {session_id}")
            if done.returncode == 0:
                return "committed " + " ".join(f"{sessions.name}/{path}" for path in paths) + without
        if "index.lock" not in done.stderr or time.monotonic() > deadline:
            unstaged = git_over(paths, sessions, "reset", "--quiet")
            left = "unstaged" if unstaged.returncode == 0 else f"left staged: {unstaged.stderr.strip()}"
            put_back(sessions, untracked, tracked)
            return f"git {done.args[3]} failed: {done.stderr.strip()}; {left}"
        time.sleep(0.2)


def copy_records(directory: Path, sessions: Path, records: list[str], gone: set[str]) -> None:
    """Make the agent repo's copy of the session what `directory` holds: `records` copied over, the `gone` ones deleted."""
    for path in gone:  # first, since a file may stand now where a directory stood, or the other way round
        (sessions / path).unlink(missing_ok=True)
        with contextlib.suppress(OSError):  # up to the first that still holds something
            os.removedirs((sessions / path).parent)
    for record in records:
        (sessions / directory.name / record).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(directory / record, sessions / directory.name / record)


def put_back(sessions: Path, untracked: dict[str, bytes | None], tracked: set[str]) -> None:
    """Take the copy back: each untracked path as it was, the tracked ones as git has them."""
    for path, was in untracked.items():
        if was is None:
            with contextlib.suppress(NotADirectoryError):  # never reached: a file still stands where its directory would
                (sessions / path).unlink(missing_ok=True)
        else:
            (sessions / path).write_bytes(was)
    if tracked:
        git_over(sorted(tracked), sessions, "checkout")


def artefacts(directory: Path, agent: Path) -> list[str]:
    """The files under the session's `show/`, relative to its directory, less those `agent` would
    ignore were they under its own `show/`: one set of rules says what a show directory keeps,
    wherever it sits. `check-ignore --no-index` reads the rules for a path that need not exist.
    Raises RuntimeError, git's own words, where git cannot say which files it ignores, and OSError
    where `show/` cannot be walked."""
    show = directory / ARTEFACTS
    files = sorted(path.relative_to(show).as_posix() for path in show.rglob("*")
                   if path.is_file() and ".git" not in path.relative_to(show).parts)  # git adds no path that holds one
    if not files:
        return []
    # -z on both ends: without it git quotes a path holding a non-ASCII character
    asked = subprocess.run(["git", "-C", str(agent), "check-ignore", "--no-index", "--stdin", "-z"],
                           input="".join(f"{ARTEFACTS}/{directory.name}/{path}\0" for path in files),
                           capture_output=True, text=True, errors="surrogateescape")
    if asked.returncode not in (0, 1):  # 1 is "none of them ignored"
        raise RuntimeError(f"git check-ignore failed: {asked.stderr.strip()}")
    ignored = set(asked.stdout.split("\0"))
    return [f"{ARTEFACTS}/{path}" for path in files if f"{ARTEFACTS}/{directory.name}/{path}" not in ignored]


def git_over(paths: list[str], where: Path, *args: str) -> subprocess.CompletedProcess:
    """git on `paths`, handed over on its input, since a `show/` can hold more of them than a command line takes."""
    return git(where, *args, "--pathspec-from-file=-", "--pathspec-file-nul", given="\0".join(paths))


def git(where: Path, *args: str, given: str = "") -> subprocess.CompletedProcess:
    """Its output as text, a file name that is no UTF-8 as Python has one, so it names the file again."""
    return subprocess.run(["git", "-C", str(where), *args], input=given, capture_output=True, text=True, errors="surrogateescape")


if __name__ == "__main__":
    main()
