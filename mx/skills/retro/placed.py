"""A retro's stages on a worker host, for `retro_run.py --place`: the host `hosts place` names gets a tree under
`~/.cache/retro/`, and `retro_run.py --stages-only` runs there with that tree's copy of this host's home bound over the
home's own path, so every path a prompt, a digest or a report names is the one it has here.

The tree holds the run directory, a clone of each repo the stages read, so nothing ignored or untracked, max's comments
on the report's page, the seed, and this mx.
It is removed once the run directory is back, with the profile the stages kept their transcripts in.

Of a repo, only the objects the host lacks are sent.
It takes the others from its copies: those dispatch pushes to, and those under `~/.cache/retro-kept/`, one for each repo
a placed run sent, which stay between runs.
A run only ever reads a copy, through a `git fetch` that checks every object, so one that is damaged or outdated costs a
bigger send and changes nothing the stages get.
A kept copy is replaced whole by each run that sends its repo, with what the repo's branches and tags reach by then and
at most what the host's copies had in common with it, and goes once no run has sent its repo for KEPT_DAYS.
The directory is open to the worker's user alone, so to every worker and every stage that runs there as that user.

The stages run detached and hold a lock on the tree for as long as they run. This host waits on that lock, and may
sleep, lose the network or shut down meanwhile: the run directory's `placed.json` says where its stages are, and the
next run with --place brings them back before it starts another."""

from __future__ import annotations

import fcntl
import json
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import IO

import retro_decisions as decide

MX = Path(__file__).resolve().parents[2]
RECORD = "placed.json"  # in the run directory, while its stages are on another host
TREES = ".cache/retro"  # in the worker user's home
KEPT = ".cache/retro-kept"  # there too
KEPT_DAYS = 60  # well past decide.BACKSTOP, within which a gated retro of a repo with commits runs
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
CLEAR = f'mkdir -p -m 700 ~/{TREES} ~/{KEPT} && mkdir -p ~/{KEPT}/mx && cd ~/{TREES} && rm -rf -- "$1"-[0-9]* && mkdir "$2" "$2/mx"'
# A line for each copy of a repo there: its path in the home, then its refs' objects and a sample of its commits, dense
# among the newest, so that a copy whose tips are unknown here still shows how far back the two agree.
LIST = fr"""cd && shopt -s dotglob && for copy in {KEPT}/*.git repos/dispatch/*.git; do
    [ -d "$copy" ] || continue
    printf '%s\t' "$copy"
    {{ git --git-dir="$copy" for-each-ref --format='%(objectname)'
      git --git-dir="$copy" rev-list --all | awk 'NR >= next_shown {{ print; next_shown = NR * 1.1 }}'; }} 2> /dev/null | sort -u | tr '\n' ' '
    echo
done"""
NO_UPKEEP = "export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=maintenance.auto GIT_CONFIG_VALUE_0=false"
# Reads lines of a repo's number, a copy and the objects to take from it; prints lines of a number and an object the
# host then holds, with everything it reaches: git refuses a ref whose history is cut off in a shallow copy.
FILL = fr"""{NO_UPKEEP}
cd ~/{TREES}/"$1" && exec 8> ~/{KEPT}/lock && flock -s 8 || exit
while IFS=$'\t' read -r repo copy objects; do
    git init --quiet --bare "repos/$repo/copy.git" || exit
    refspecs=(); for object in $objects; do refspecs+=("$object:refs/held/$object"); done
    git --git-dir="repos/$repo/copy.git" fetch --quiet --no-tags "$HOME/$copy" "${{refspecs[@]}}" < /dev/null ||
        echo "$copy is damaged or was just replaced; doing without it" >&2
    git --git-dir="repos/$repo/copy.git" for-each-ref --format="$repo %(objectname)" refs/held
done"""
# Each repo from what `pack` wrote and what FILL took. The clone fails where an object is missing, before the copy is kept.
LAND = fr"""{NO_UPKEEP}
set -e
cd ~/{TREES}/"$1"
exec 8> ~/{KEPT}/lock
for repo in repos/*/; do
    copy=${{repo}}copy.git path=$(< "${{repo}}path") head=$(< "${{repo}}head")
    git init --quiet --bare "$copy"
    git --git-dir="$copy" for-each-ref --format='delete %(refname)' | git --git-dir="$copy" update-ref --stdin
    git --git-dir="$copy" index-pack --stdin --fix-thin < "${{repo}}pack" > /dev/null
    [ ! -e "${{repo}}shallow" ] || cp "${{repo}}shallow" "$copy/shallow"
    git --git-dir="$copy" update-ref --stdin < "${{repo}}refs"
    case $head in
        refs/*) git --git-dir="$copy" symbolic-ref HEAD "$head" ;;
        *) git --git-dir="$copy" update-ref --no-deref HEAD "$head" ;;
    esac
    # not --local, which would carry objects no branch or tag reaches
    git clone --quiet --no-local "$copy" "./$path"
    git -C "./$path" fetch --quiet --update-head-ok origin '+refs/heads/*:refs/heads/*'
    git -C "./$path" remote set-url origin "$path"
    kept=~/{KEPT}/${{path//\//%}}.git
    flock 8
    rm -rf -- "$kept"
    mv -- "$copy" "$kept"
    touch -- "$kept"
    flock -u 8
done
rm -rf repos
flock 8
rm -rf ~/{KEPT}/mx
cp -a mx ~/{KEPT}/mx
find ~/{KEPT} -mindepth 1 -maxdepth 1 -name '*.git' -mtime +{KEPT_DAYS} -exec rm -rf -- {{}} +"""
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


def send(host: str, run: Path, name: str, repos: Sequence[Path], files: Sequence[Path], command: Sequence[str],
         at_most: int = decide.SEND_AT_MOST, say: Callable[[str], None] = print) -> None:
    """Put the tree of `run`, a run of the repo `name`, on `host` and start its stages: `command`, whose first word is a
    path in mx, on clones of `repos` and copies of `files`. `say` is told how much is sent, before it is; more than
    `at_most` MB exits instead. Where that fails or is stopped, nothing of the run stays on the host."""
    home, tree = Path.home(), f"{name}-{run.name}"
    if refused := decide.outside(home, (run, *repos, *files)):
        sys.exit(refused)
    there = f"{host}:{TREES}/{tree}"
    the_run = ["--relative", "--no-implied-dirs", *map(str, (run, *files)), f"{there}/"]
    # by checksum: every install of the plugin gives its files new times
    this_mx = ["--exclude=__pycache__", "--checksum", f"--copy-dest=../../../../{KEPT}/mx", f"{MX}/", f"{there}/mx/"]
    on(host, CLEAR, name, tree)
    try:
        with tempfile.TemporaryDirectory(dir=run.parent) as scratch:
            (Path(scratch) / "stages").write_text(STAGES)
            sizes = pack(host, tree, sorted(repos), Path(scratch) / "repos")  # a repo before the one inside it
            sizes |= {"the run directory": to_copy(*the_run), "mx": to_copy(*this_mx)}
            say(decide.sending(host, sizes))
            if refused := decide.too_much(sizes, at_most):
                sys.exit(refused)
            copy(f"{scratch}/", f"{there}/")
        copy(*this_mx)
        on(host, LAND, tree)
        copy(*the_run)
        (run / RECORD).write_text(json.dumps({"host": host, "tree": tree}) + "\n")
        on(host, START, tree, str(home), f"mx/{command[0]}", *command[1:])
    except BaseException:
        (run / RECORD).unlink(missing_ok=True)
        on(host, REMOVE, tree, check=False)
        raise


def pack(host: str, tree: str, repos: Sequence[Path], into: Path) -> dict[str, int]:
    """Write what LAND makes each repo from, a directory each under `into`: its branches, tags and HEAD, and the objects
    of theirs `host` lacks. The bytes of each."""
    copies = [line.split("\t") for line in on(host, LIST).splitlines()]
    known = {repo: known_here(repo, {object for _, objects in copies for object in objects.split()}) for repo in repos}
    wanted = "".join(f"{number:03}\t{copy}\t{' '.join(common)}\n" for number, repo in enumerate(repos) for copy, objects in copies
                     if (common := [object for object in objects.split() if object in known[repo]]))
    held = [line.split() for line in on(host, FILL, tree, given=wanted).splitlines()]
    sizes = {}
    for number, repo in enumerate(repos):
        parts = into / f"{number:03}"
        parts.mkdir(parents=True)
        refs = [line.split() for line in git(repo, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads", "refs/tags").splitlines()]
        head = git(repo, "rev-parse", "--symbolic-full-name", "HEAD").strip()
        if head == "HEAD":  # detached
            head = git(repo, "rev-parse", "HEAD").strip()
        (parts / "path").write_text(str(repo))
        (parts / "head").write_text(head)
        (parts / "refs").write_text("".join(f"create {ref} {tip}\n" for ref, tip in refs))
        shallow = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-path", "shallow").strip())
        if shallow.is_file():
            shutil.copy(shallow, parts)
        tips = [*(tip for _, tip in refs), *([] if head.startswith("refs/") else [head])]
        haves = [f"^{object}" for of, object in held if int(of) == number]
        with (parts / "pack").open("wb") as out:
            subprocess.run(["git", "-C", str(repo), "pack-objects", "--quiet", "--revs", "--thin", "--delta-base-offset", "--stdout"],
                           input="".join(f"{line}\n" for line in (*tips, *haves)).encode(), stdout=out, check=True)
        sizes[str(repo)] = sum(part.stat().st_size for part in parts.iterdir())
    return sizes


def known_here(repo: Path, objects: Iterable[str]) -> set[str]:
    """Those of `objects` that `repo` holds."""
    found = git(repo, "cat-file", "--batch-check=%(objectname) %(objecttype)", given="".join(f"{o}\n" for o in objects))
    return {line.split()[0] for line in found.splitlines() if not line.endswith(" missing")}


def git(repo: Path, *args: str, given: str = "") -> str:
    return subprocess.run(["git", "-C", str(repo), *args], input=given, stdout=subprocess.PIPE, text=True, check=True).stdout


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


def on(host: str, script: str, *args: str, check: bool = True, given: str = "") -> str:
    """What `script` prints on `host`, `given` being its input."""
    return subprocess.run([*SSH, host, remote(script, *args)], check=check, input=given, stdout=subprocess.PIPE, text=True).stdout


def copy(*args: str) -> str:
    return subprocess.run(["rsync", "--archive", "--compress", f"--rsh={' '.join(SSH)}", *args], check=True, stdout=subprocess.PIPE, text=True).stdout


def to_copy(*args: str) -> int:
    """The bytes `copy` would send for `args`, before it compresses them."""
    return decide.transferred(copy("--dry-run", "--stats", "--no-human-readable", *args))
