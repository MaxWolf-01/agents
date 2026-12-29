"""A retro's stages on a worker host, for `retro_run.py --place`: the host `hosts place` names gets a tree
(`run-checks/on_host.py`), and `retro_run.py --stages-only` runs there with that tree's copy of this host's home bound over
the home's own path, so every path a prompt, a digest or a report names is the one it has here.

The tree holds the run directory, a clone of each repo the stages read, so nothing ignored or untracked, the user's comments
on the report's page, the seed, and this mx.
It is removed once the run directory is back, with the profile the stages kept their transcripts in.

This host may sleep, lose the network or shut down while the stages run: the run directory's `placed.json` says where they
are, and the next run with --place brings them back before it starts another."""

from __future__ import annotations

import fcntl
import json
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import IO

import on_host
import retro_decisions as decide
from on_host import KEPT, RUNS, Sent, copy, make, on, remove, start, wait
from retro_collect import git

MX = Path(__file__).resolve().parents[2]
RECORD = "placed.json"  # in the run directory, while its stages are on another host
SLOT_WAIT = 60  # seconds between two looks for a free host, which has no way to say it became one
MX_KEPT = f"{KEPT}/mx"  # the mx the last run there had, which the next one's is copied from
# Runs the stages, given the home whose copy the tree holds and their command.
# The worker's own uv and model run log stay in use, though its home is not the one the stages see.
STAGES = r"""home=$1
shift
export UV_CACHE_DIR=${UV_CACHE_DIR:-$HOME/.cache/uv} UV_PYTHON_INSTALL_DIR=${UV_PYTHON_INSTALL_DIR:-$HOME/.local/share/uv/python}
export MODEL_RUNS_LOG=${MODEL_RUNS_LOG:-$HOME/logs/agent/runs.jsonl}
HOME=$home exec bwrap --die-with-parent --dev-bind / / --bind "$PWD$home" "$home" --chdir "$home" "$PWD/$1" "${@:2}"
"""
KEEP_MX = f'exec 8> ~/{KEPT}/lock && flock 8 && rm -rf ~/{MX_KEPT} && cp -a ~/{RUNS}/"$1"/mx ~/{MX_KEPT}'


def still_out(home: Path) -> Path | None:
    """The run under the retro's data directory `home` whose stages were left on another host, the newest first."""
    return max((record.parent for record in (home / "runs").glob(f"*/{RECORD}")), default=None)


def waited_for(run: Path) -> bool:
    """Whether another process of this host waits for the stages of `run`."""
    with (run / RECORD).open() as record:
        return not locked(record)


def locked(record: IO[str]) -> bool:
    """Take the lock on a run's record, which lasts until it is closed; False where another process holds it."""
    try:
        fcntl.flock(record, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


def hosts(*args: str) -> tuple[int, str]:
    done = subprocess.run(["hosts", *args], stdout=subprocess.PIPE, text=True)
    return done.returncode, done.stdout


def free_host(account: str, ask: Callable[..., tuple[int, str]] = hosts, sleep: Callable[[float], None] = time.sleep,
              clock: Callable[[], float] = time.monotonic) -> str:
    """The best host for a worker on `account`; empty when none is free for GIVE_UP. `ask` runs `hosts`."""
    targets, since = ask("targets", "--json")[1], clock()
    while not (host := decide.isolated_host(account, targets, *ask("place", account))) and clock() - since <= decide.GIVE_UP:
        print(f"no worker host on {account} is free; looking again in {SLOT_WAIT}s", file=sys.stderr)
        sleep(SLOT_WAIT)
    return host


def send(host: str, run: Path, name: str, repos: Sequence[Path], files: Sequence[Path], command: Sequence[str],
         at_most: int, say: Callable[[str], None]) -> None:
    """Put the tree of `run`, a run of the repo `name`, on `host` and start its stages: `command`, whose first word is a
    path in mx, on clones of `repos` and copies of `files`. `say` is told how much is sent, before it is; more than
    `at_most` MB exits instead. Where that fails or is stopped, nothing of the run stays on the host."""
    home, tree = Path.home(), f"{name}-{run.name}"
    if refused := decide.outside(home, (run, *repos, *files)):
        sys.exit(refused)
    there = f"{host}:{RUNS}/{tree}"
    the_run = ["--relative", "--no-implied-dirs", *map(str, (run, *files)), f"{there}/"]
    # by checksum: every install of the plugin gives its files new times
    this_mx = ["--exclude=__pycache__", "--checksum", f"--copy-dest=../../../../{MX_KEPT}", f"{MX}/", f"{there}/mx/"]
    make(host, tree, replacing=name)
    try:
        on(host, "make mx's directory", f'mkdir -p ~/{MX_KEPT} ~/{RUNS}/"$1"/mx', tree)
        clones = [Sent(repo, f".{repo}", head_of(repo)) for repo in sorted(repos)]  # a repo before the one inside it
        sizes = {str(sent.repo): size for sent, size in zip(clones, on_host.lacking(host, tree, clones))}
        sizes |= {"the run directory": to_copy(f"measure the run directory for {host}", *the_run), "mx": to_copy(f"measure mx for {host}", *this_mx)}
        say(decide.sending(host, sizes))
        if refused := decide.too_much(sizes, at_most, run):
            sys.exit(refused)
        on_host.send(host, tree, clones)
        copy(f"send mx to {host}", *this_mx)
        on(host, "keep mx", KEEP_MX, tree)
        copy(f"send the run directory to {host}", *the_run)
        (run / RECORD).write_text(json.dumps({"host": host, "tree": tree}) + "\n")
        start(host, tree, STAGES, str(home), f"mx/{command[0]}", *command[1:])
    except BaseException:
        (run / RECORD).unlink(missing_ok=True)
        remove(host, tree)
        raise


def head_of(repo: Path) -> str:
    """The branch out in `repo`, or the commit where its HEAD is detached."""
    head = git(repo, "rev-parse", "--symbolic-full-name", "HEAD").strip()
    return git(repo, "rev-parse", "HEAD").strip() if head == "HEAD" else head


def bring_back(run: Path, last_try: bool = False) -> decide.Ended:
    """Wait until the stages of `run` have ended, copy its directory back and remove the tree.
    Exits when the host stays silent; the run is then given up on `last_try`."""
    with (run / RECORD).open() as record:
        if not locked(record):
            sys.exit(f"another retro is already waiting for the stages of {run}")
        where = json.load(record)
        host, tree = where["host"], where["tree"]
        with tempfile.TemporaryFile() as log:
            status = wait(host, tree, log)
            log.seek(0)
            printed = log.read().decode(errors="replace")
        if status is None:
            if last_try:
                (run / RECORD).unlink()
            sys.exit(decide.given_up(host, f"{RUNS}/{tree}", last_try))
        ended = decide.Ended(printed.strip(), status)
        if ended.ran:
            # a worker's files are data for reading, so no link or device of theirs lands here
            copy(f"bring back the run directory from {host}", "--no-links", "--no-D", "--no-perms", f"{host}:{RUNS}/{tree}{run}", f"{run.parent}/")
        (run / RECORD).unlink()
    if ended.ran:
        subprocess.run(["bash", str(MX / "skills/model-runs/model-runs"), "pull", host])
    remove(host, tree)
    return ended


def host_of(run: Path) -> str:
    return json.loads((run / RECORD).read_text())["host"]


def to_copy(step: str, *args: str) -> int:
    """The bytes `copy` would send for `args`, before it compresses them."""
    return decide.transferred(copy(step, "--dry-run", "--stats", "--no-human-readable", *args))
