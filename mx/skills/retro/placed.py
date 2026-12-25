"""A retro's stages on a worker host, for `retro_run.py --place`: the host `hosts place` names gets a tree under
`~/.cache/retro/`, and `retro_run.py --stages-only` runs there with that tree's copy of this host's home bound over the
home's own path, so every path a prompt, a digest or a report names is the one it has here.

The tree holds the run directory, a clone of each repo the stages read, so nothing ignored or untracked, max's comments
on the report's page, the seed, and this mx.
It is removed once the run directory is back, with the profile the stages kept their transcripts in.

The stages run detached and hold a lock on the tree for as long as they run. This host waits on that lock, and may
sleep, lose the network or shut down meanwhile: the run directory's `placed.json` says where its stages are, and the
next run with --place brings them back before it starts another."""

from __future__ import annotations

import fcntl
import json
import shlex
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import IO

import retro_decisions as decide

MX = Path(__file__).resolve().parents[2]
RECORD = "placed.json"  # in the run directory, while its stages are on another host
TREES = ".cache/retro"  # in the worker user's home
SLOT_WAIT = 60  # seconds between two looks for a free host, which has no way to say it became one
RETRY = 30  # seconds between two tries to reach a host that does not answer
SSH = ["ssh", "-oBatchMode=yes", "-oConnectTimeout=10", "-oServerAliveInterval=15", "-oServerAliveCountMax=3"]

# Runs the stages, given the home whose copy the tree holds and their command.
# The worker's own uv and model run log stay in use, though its home is not the one the stages see.
STAGES = r"""#!/usr/bin/env bash
cd "$(dirname "$0")" || exit
if command -v host-slots > /dev/null; then
    host-slots take $$ "$0"
    [ $? = 3 ] && { echo full > status; exit; }
fi
home=$1
shift
export UV_CACHE_DIR=${UV_CACHE_DIR:-$HOME/.cache/uv} UV_PYTHON_INSTALL_DIR=${UV_PYTHON_INSTALL_DIR:-$HOME/.local/share/uv/python}
export MODEL_RUNS_LOG=${MODEL_RUNS_LOG:-$HOME/logs/agent/runs.jsonl}
HOME=$home bwrap --die-with-parent --dev-bind / / --bind "$PWD$home" "$home" --chdir "$home" "$PWD/$1" "${@:2}" 9>&-
echo $? > status
"""
CLEAR = f'mkdir -p -m 700 ~/{TREES} && cd ~/{TREES} && rm -rf -- "$1"-[0-9]* && mkdir "$2"'
REMOVE = f'rm -rf -- ~/{TREES}/"$1"'
START = f'cd ~/{TREES}/"$1" && shift && exec 9> lock && flock -n 9 && (setsid bash "$PWD/stages" "$@" > out 2>&1 < /dev/null &)'
# What the stages printed, then their exit status on a line of its own: empty where they ended without one.
# Fails, as a host that does not answer, while the home is locked: the tree is still in it.
WAIT = f'[ -d "$HOME" ] || exit 1; cd ~/{TREES}/"$1" 2> /dev/null || {{ echo gone; exit 0; }}; flock -s lock true; cat out; echo; cat status 2> /dev/null || echo'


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


def send(host: str, run: Path, name: str, repos: Sequence[Path], files: Sequence[Path], command: Sequence[str]) -> None:
    """Put the tree of `run`, a run of the repo `name`, on `host` and start its stages: `command`, whose first word is a
    path in mx, on clones of `repos` and copies of `files`. Where that fails or is stopped, nothing stays on the host."""
    home, tree = Path.home(), f"{name}-{run.name}"
    if refused := decide.outside(home, (run, *repos, *files)):
        sys.exit(refused)
    on(host, CLEAR, name, tree)
    try:
        with tempfile.TemporaryDirectory(dir=run.parent) as scratch:
            for repo in sorted(repos):  # a repo before the one inside it
                clone = f"{scratch}{repo}"
                # not --local, which would carry objects no branch or tag reaches
                subprocess.run(["git", "clone", "--quiet", "--no-local", str(repo), clone], check=True)
                subprocess.run(["git", "-C", clone, "fetch", "--quiet", "--update-head-ok", "origin", "+refs/heads/*:refs/heads/*"], check=True)
            (Path(scratch) / "stages").write_text(STAGES)
            copy(f"{scratch}/", f"{host}:{TREES}/{tree}/")
        copy("--relative", "--no-implied-dirs", *map(str, (run, *files)), f"{host}:{TREES}/{tree}/")
        copy("--exclude=__pycache__", f"{MX}/", f"{host}:{TREES}/{tree}/mx/")
        (run / RECORD).write_text(json.dumps({"host": host, "tree": tree}) + "\n")
        on(host, START, tree, str(home), f"mx/{command[0]}", *command[1:])
    except BaseException:
        (run / RECORD).unlink(missing_ok=True)
        on(host, REMOVE, tree, check=False)
        raise


def bring_back(run: Path, last_try: bool = False) -> decide.Ended:
    """Wait until the stages of `run` have ended, copy its directory back and remove the tree.
    Exits when the host stays silent; the run is then given up on `last_try`."""
    with (run / RECORD).open() as record:
        if not locked(record):
            sys.exit(f"another retro is already waiting for the stages of {run}")
        where = json.load(record)
        host, tree = where["host"], where["tree"]
        answer = wait(lambda: ask_whether_ended(host, tree))
        if answer is None:
            if last_try:
                (run / RECORD).unlink()
            sys.exit(decide.given_up(host, f"{TREES}/{tree}", last_try))
        ended = decide.Ended.of(answer)
        if ended.ran:
            # a worker's files are data for reading, so no link or device of theirs lands here
            copy("--no-links", "--no-D", "--no-perms", f"{host}:{TREES}/{tree}{run}", f"{run.parent}/")
        (run / RECORD).unlink()
    if ended.ran:
        subprocess.run(["bash", str(MX / "skills/model-runs/model-runs"), "pull", host])
    on(host, REMOVE, tree, check=False)
    return ended


def ask_whether_ended(host: str, tree: str) -> str | None:
    """What WAIT prints once the stages have ended; None where the connection failed or dropped before."""
    waited = subprocess.run([*SSH, host, remote(WAIT, tree)], stdout=subprocess.PIPE, text=True)
    return waited.stdout if waited.returncode == 0 else None


def wait(ask: Callable[[], str | None], sleep: Callable[[float], None] = time.sleep,
         clock: Callable[[], float] = time.monotonic) -> str | None:
    """The answer to `ask`, over as many tries as that takes; None once the host has not answered for GIVE_UP."""
    answered, began = clock(), clock()
    while (answer := ask()) is None:
        if (heard := decide.last_answer(answered, began, clock())) is None:
            return None
        answered = heard
        print(f"no connection; trying again in {RETRY}s", file=sys.stderr)
        sleep(RETRY)
        began = clock()
    return answer


def host_of(run: Path) -> str:
    return json.loads((run / RECORD).read_text())["host"]


def remote(script: str, *args: str) -> str:
    """`script` with its arguments as the one line ssh hands the login shell, whatever shell that is."""
    return shlex.join(["bash", "-c", script, "retro", *args])


def on(host: str, script: str, *args: str, check: bool = True) -> None:
    subprocess.run([*SSH, host, remote(script, *args)], check=check, stdin=subprocess.DEVNULL)


def copy(*args: str) -> None:
    subprocess.run(["rsync", "--archive", f"--rsh={' '.join(SSH)}", *args], check=True)
