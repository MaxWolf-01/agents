"""A repo sent to a machine, and a command run there, for whoever needs a machine of max's to do something: the retro's
stages, `run-checks`, and dispatch, which sends its repos through it.

A host is `user@host`; the one this process runs as is reached without ssh.

**A repo** goes by `git push` into a bare repo there, which first takes what the host's copies of it hold, so the line
carries only what the host lacks. The copies are those dispatch pushes to, and those under `~/.cache/mx-kept/`, one for
each repo `send` sent, which stay. A copy is only ever read, through a `git fetch` that checks every object, so one that
is damaged or outdated costs a bigger send and changes nothing. `send` replaces a kept copy whole; one that nobody
sent for KEPT_DAYS goes with the next run there. `~/.cache/mx-kept/` is open to its user alone.

**A run** has a tree, a directory under `~/.cache/mx-runs/` that `make` makes and `remove` removes. `start` runs a script
in it, detached, holding a lock on the tree for as long as it runs. The caller
follows it with `wait` and may sleep, lose the network or be killed meanwhile: the tree's name is all a later `wait`
needs. A tree nobody removed goes with the first run there after IDLE_DAYS."""

from __future__ import annotations

import os
import pwd
import shlex
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, MutableMapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "adapters"))
from outlives import IN_OWN_SCOPE  # noqa: E402

RUNS = ".cache/mx-runs"  # in the user's home on the host
KEPT = ".cache/mx-kept"  # there too
KEPT_DAYS = 60  # well past the longest a gated retro waits (retro_decisions.BACKSTOP)
IDLE_DAYS = 7
GIVE_UP = 3600  # seconds without an answer from a host, on a clock that stands still while this machine sleeps
CONNECTED = 60  # a connection that held this long before it dropped was an answer
RETRY = 30  # seconds at most between two tries to reach a host that does not answer; the first come sooner
FULL, GONE = "full", "gone"  # how a run ended that its machine had no room for, and one whose tree is not there
SSH = ("ssh", "-oBatchMode=yes", "-oConnectTimeout=10", "-oServerAliveInterval=15", "-oServerAliveCountMax=3")

# What tells one run from another at the end of a tree's name; the name before it may end in a digit of its own, as `web-2` beside `web`.
DATED = "[0-9]" * 4 + "-[0-9][0-9]-[0-9][0-9]T" + "[0-9]" * 6 + "Z"

TAKEN_OVER = f"[ ! -d ~/.cache/retro-kept ] || [ -e ~/{KEPT} ] || mv ~/.cache/retro-kept ~/{KEPT}  # its name until mx 1.3"
MAKE = f"""mkdir -p ~/.cache && cd ~/.cache || exit
{TAKEN_OVER}
mkdir -p -m 700 ~/{RUNS} ~/{KEPT} && cd ~/{RUNS} || exit
find . -mindepth 1 -maxdepth 1 -mtime +{IDLE_DAYS} | while read -r idle; do
    (exec 8>> "$idle/lock"; flock -n 8 && rm -rf -- "$idle")
done
[ -z "$2" ] || rm -rf -- "$2"-{DATED}
mkdir "$1\""""
# A line for each copy of a repo there: its path in the home, then its refs' objects and a sample of its commits, dense
# among the newest, so that a copy whose tips are unknown here still shows how far back the two agree.
LIST = fr"""cd && shopt -s dotglob && for copy in {KEPT}/*.git repos/dispatch/*.git; do
    [ -d "$copy" ] || continue
    printf '%s\t' "$copy"
    {{ git --git-dir="$copy" for-each-ref --format='%(objectname)'
      git --git-dir="$copy" rev-list --all | awk 'NR >= next_shown {{ print; next_shown = NR * 1.1 }}'; }} 2> /dev/null | sort -u | tr '\n' ' '
    echo
done"""
# git keeps no copy up behind the script's back, and says nothing of a clone at a commit no branch holds.
GIT_THERE = """export GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=maintenance.auto GIT_CONFIG_VALUE_0=false
export GIT_CONFIG_KEY_1=advice.detachedHead GIT_CONFIG_VALUE_1=false"""
# First in a script that writes in the tree, so that REMOVE can end it.
WRITES = f"""{GIT_THERE}
cd ~/{RUNS}/"$1" && exec 7> writing && flock 7 && echo $$ > writing || exit"""
# Reads lines of a bare repo, a copy and the objects to take from it, both paths in the home; prints lines of a bare repo
# and an object it then holds, with everything it reaches: git refuses a ref whose history is cut off in a shallow copy.
FILL = fr"""{TAKEN_OVER}
mkdir -p -m 700 ~/{KEPT}; exec 8> ~/{KEPT}/lock && flock -s 8 || exit
while IFS=$'\t' read -r bare copy objects; do
    refspecs=(); for object in $objects; do refspecs+=("$object:refs/held/$object"); done
    git --git-dir="$HOME/$bare" fetch --quiet --no-tags "$HOME/$copy" "${{refspecs[@]}}" < /dev/null ||
        echo "$copy is damaged or was just replaced; doing without it" >&2
    git --git-dir="$HOME/$bare" for-each-ref --format="$bare"$'\t%(objectname)' refs/held
done"""
# A shallow repo's push is refused without receive.shallowUpdate.
BARE = """git init --quiet --bare "$bare" && git --git-dir="$bare" config receive.shallowUpdate true && git --git-dir="$bare" config transfer.unpackLimit 1"""
EMPTY_REPOS = f"""{WRITES}
for number in $(seq 0 $(($2 - 1))); do bare=repos/$number.git; {BARE} || exit; done"""
# Prints `empty` for a bare repo no push has reached.
BARE_REPO = f"""{GIT_THERE}
cd && bare=$1 && {{ [ -d "$bare" ] || {{ mkdir -p "$(dirname "$bare")" && {BARE}; }}; }} || exit
[ -n "$(git --git-dir="$bare" for-each-ref --count=1 refs/heads)" ] || {{ echo empty; exit 0; }}
git --git-dir="$bare" for-each-ref --format='delete %(refname)' refs/held | git --git-dir="$bare" update-ref --stdin"""
# Reads a line for each repo pushed: where it goes in the tree, the path it has at the caller's, the name its copy is kept
# by, and its HEAD, empty where that is the commit pushed to refs/sent/head. The clone fails where an object is missing,
# before the copy is kept.
LAND = fr"""{WRITES}
set -e
exec 8> ~/{KEPT}/lock
number=0
while IFS=$'\t' read -r at origin name head; do
    copy=repos/$number.git number=$((number + 1))
    git --git-dir="$copy" for-each-ref --format='delete %(refname)' refs/held | git --git-dir="$copy" update-ref --stdin
    if [ -n "$head" ]; then git --git-dir="$copy" symbolic-ref HEAD "$head"
    else git --git-dir="$copy" update-ref --no-deref HEAD refs/sent/head; fi
    # not --local, which would carry objects no branch or tag reaches
    git clone --quiet --no-local "$copy" "./$at" < /dev/null
    git -C "./$at" fetch --quiet --update-head-ok origin '+refs/heads/*:refs/heads/*' < /dev/null
    git -C "./$at" remote set-url origin "$origin"
    kept=~/{KEPT}/$name.git
    flock 8
    rm -rf -- "$kept"
    mv -- "$copy" "$kept"
    touch -- "$kept"
    flock -u 8
done
rm -rf repos
flock 8
find ~/{KEPT} -mindepth 1 -maxdepth 1 -name '*.git' -mtime +{KEPT_DAYS} -exec rm -rf -- {{}} +"""
# A run that counts as a worker asks its machine as dispatch's do: for room, or, where it keeps no list, for a slot.
ADMITTED = """asked=4
if command -v room > /dev/null; then room admit "$(basename "$PWD")"; asked=$?; fi
if [ $asked != 0 ] && [ $asked != 3 ] && command -v host-slots > /dev/null; then host-slots take $$ "$0"; asked=$?; fi
[ $asked != 3 ] || { echo full > status; exit; }
"""
RUN = """#!/usr/bin/env bash
cd "$(dirname "$0")" || exit
%sbash "$PWD/script" "$@" 9>&-
echo $? > status
"""
# A shell starts what it leaves in the background deaf to Ctrl-C, which a test may send. In a scope of its own the run has an
# owner once the ssh that started it has ended, and nothing takes it for a leftover of that login.
START = f'cd ~/{RUNS}/"$1" && shift && cat > run && exec 9> lock && flock -n 9 && {{ env --default-signal=INT,QUIT setsid sh -c {shlex.quote(IN_OWN_SCOPE)} sh bash "$PWD/run" "$@" > out 2>&1 < /dev/null & echo $! > pid; }}'
# Prints what the run prints, from byte $2 on, until it has ended. A pid is the run's only while the lock is held: after a
# reboot it may be anyone's. Fails, as a host that does not answer, while the home is locked: the tree is still in it.
FOLLOW = f"""[ -d "$HOME" ] || exit 1
cd ~/{RUNS}/"$1" 2> /dev/null && [ -e out ] || exit 0
exec 9>> lock
flock -n -s 9 || {{ tail -c +"$2" -f --pid="$(< pid)" out; exit 0; }}
tail -c +"$2" out"""
# Its exit status, empty where it was cut off.
STATUS = f'[ -d "$HOME" ] || exit 1; cd ~/{RUNS}/"$1" 2> /dev/null || {{ echo {GONE}; exit 0; }}; flock -s lock true; cat status 2> /dev/null || echo'
# A script outlives the ssh that started it, and the git command it was in outlives the script. `stop`, where the run wrote
# one, ends what its process group does not hold, and does so for a run that was cut off too.
REMOVE = f"""[ -d "$HOME" ] || exit 1; cd ~/{RUNS}/"$1" 2> /dev/null || {{ echo removed; exit 0; }}
exec 7>> writing; flock -n 7 || {{ kill "$(< writing)"; flock 7; }}
exec 9>> lock; group=; flock -n 9 || {{ group=$(< pid); kill -TERM -- "-$group"; }}
if [ -n "$group" ]; then  # looked at again and again, since nothing tells of the end of a group that is not one's own
    for _ in {{1..100}}; do kill -0 -- "-$group" 2> /dev/null || break; sleep 0.1; done
    kill -KILL -- "-$group" 2> /dev/null; flock 9
fi
[ ! -e stop ] || bash stop
rm -rf -- ~/{RUNS}/"$1" && echo removed"""


@dataclass(frozen=True)
class Sent:
    """A repo's branches, tags and a commit, to be cloned into a tree."""

    repo: Path
    at: str
    """The clone's path in the tree, where `head` is checked out."""

    head: str
    """The branch, by its full ref, or the commit."""


# ---- a repo -----------------------------------------------------------------


def lacking(host: str, tree: str, repos: Sequence[Sent]) -> list[int]:
    """Start a bare repo in the tree for each of `repos`, from what the host's copies hold of it; the bytes each still
    lacks, about, as they lie on the disk here."""
    on(host, "make the repos", EMPTY_REPOS, tree, str(len(repos)))
    held = take_from_copies(host, {f"{RUNS}/{tree}/repos/{number}.git": sent.repo for number, sent in enumerate(repos)}, f"{WRITES}\n", tree)
    return [int(git(sent.repo, "rev-list", "--disk-usage", "--objects", "--branches", "--tags", sent.head, "--stdin",
                    given="".join(f"^{have}\n" for have in having)))
            for sent, having in zip(repos, held.values())]


def send(host: str, tree: str, repos: Sequence[Sent]) -> None:
    """Clone each of `repos` into the tree, after `lacking`."""
    lines = []
    for number, sent in enumerate(repos):
        branch = sent.head if sent.head.startswith("refs/") else ""
        pushes = [["+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*", *([] if branch else [f"{sent.head}:refs/sent/head"])]]
        if shallow(sent.repo):  # git 2.56 refuses one push of several branches whose history it has to cut off there
            pushes = [[f"+{ref}:{ref}"] for ref in git(sent.repo, "for-each-ref", "--format=%(refname)", "refs/heads", "refs/tags").split()]
            pushes += [] if branch else [[f"{sent.head}:refs/sent/head"]]
        for refspecs in pushes:
            ran(f"send {sent.repo} to {host}", push(sent.repo, address(host, f"{RUNS}/{tree}/repos/{number}.git"), *refspecs),
                env=os.environ | {"GIT_SSH_COMMAND": shlex.join(SSH)})
        home = home_of(sent.repo)
        lines.append(f"{sent.at}\t{home}\t{str(home).replace('/', '%')}\t{branch}\n")
    on(host, "rebuild the repos", LAND, tree, given="".join(lines))


def push(repo: Path, to: str, *refspecs: str, into_worktree: bool = False) -> tuple[str, ...]:
    """The push of `refspecs` to a copy on a host; `into_worktree`, with the files of a worktree that has the branch out,
    where nothing in it is uncommitted. A repo's own pre-push hook is for its pushes to its real remotes (the
    knowledge-base's publishes a site), never for this one."""
    receiving = ("--receive-pack=git -c receive.denyCurrentBranch=updateInstead receive-pack",) if into_worktree else ()
    return ("git", "-C", str(repo), "push", "-q", "--no-verify", *receiving, to, *refspecs)


def bare_repo(host: str, repo: Path, at: str) -> None:
    """Make the bare repo `at`, a path in the home there, where it is missing, and where no push has reached it yet, start
    it from the host's copies, so the first one sends what they lack."""
    if on(host, f"make {at}", BARE_REPO, at).strip() == "empty":
        take_from_copies(host, {at: repo})


def take_from_copies(host: str, bares: dict[str, Path], before: str = "", *args: str) -> dict[str, list[str]]:
    """Give each of `bares`, bare repos there by their path in the home, what the copies there have in common with the
    repo here that goes into it; the objects each then holds with everything they reach."""
    copies = [line.split("\t") for line in on(host, "list its copies", LIST).splitlines()]
    wanted = []
    for bare, repo in bares.items():
        known = known_here(repo, {held for _, listed in copies for held in listed.split()})
        wanted += [f"{bare}\t{copy}\t{' '.join(common)}\n" for copy, listed in copies
                   if copy != bare and (common := [held for held in listed.split() if held in known])]
    held_by: dict[str, list[str]] = {bare: [] for bare in bares}
    for line in on(host, "take what its copies hold", before + FILL, *args, given="".join(wanted)).splitlines():
        bare, held = line.split("\t")
        held_by[bare].append(held)
    return held_by


def known_here(repo: Path, objects: Iterable[str]) -> set[str]:
    """Those of `objects` that `repo` holds; none for a shallow one, which a copy would give history it lacks here."""
    if shallow(repo):
        return set()
    found = git(repo, "cat-file", "--batch-check=%(objectname) %(objecttype)", given="".join(f"{o}\n" for o in objects))
    return {line.split()[0] for line in found.splitlines() if not line.endswith(" missing")}


def has_dev_shell(repo: Path, commit: str) -> bool:
    """Whether the commit's flake.nix names a dev shell. Read off its text, since evaluating a flake fetches its inputs."""
    return "devShell" in ran(f"read {repo}", ["git", "-C", str(repo), "show", f"{commit}:flake.nix"], check=False, quiet=True)


def shallow(repo: Path) -> bool:
    return git(repo, "rev-parse", "--is-shallow-repository").strip() == "true"


def home_of(repo: Path) -> Path:
    """The main checkout of `repo`, the same for each of its worktrees; the repo itself where it is bare."""
    common = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip())
    return common.parent if common.name == ".git" else common


def git(repo: Path, *args: str, given: str = "") -> str:
    return ran(f"read {repo}", ["git", "-C", str(repo), *args], given=given)


# ---- a run ------------------------------------------------------------------


def make(host: str, tree: str, replacing: str = "") -> None:
    """Make a run's tree; with `replacing`, in place of every tree of that name and a date."""
    on(host, "make the tree", MAKE, tree, replacing)


def write(host: str, tree: str, path: str, text: str) -> None:
    on(host, f"write {path}", f'cd ~/{RUNS}/"$1" && mkdir -p "$(dirname "$2")" && cat > "$2"', tree, path, given=text)


def start(host: str, tree: str, script: str, *args: str, as_worker: bool = True) -> None:
    """Run the bash `script` in the tree, detached; `as_worker`, only where the machine has room for one more worker."""
    write(host, tree, "script", script)
    on(host, "start the run", START, tree, *args, given=RUN % (ADMITTED if as_worker else ""))


def wait(host: str, tree: str, log: BinaryIO) -> str | None:
    """`followed`, over as many connections as that takes; None once the host has not answered for GIVE_UP."""
    return answer_of(lambda: followed(host, tree, log))


def followed(host: str, tree: str, log: BinaryIO, show: Callable[[bytes], object] = lambda new: None) -> str | None:
    """Follow the run over one connection until it has ended, `log` holding what it printed, continued where it stops, and
    `show` given each new piece. The run's exit status; FULL where the machine had no room after all, GONE where it no
    longer holds the tree, empty where the run was cut off, and None where the connection did not last."""
    def mirror(new: bytes) -> None:
        log.write(new)
        log.flush()
        show(new)

    log.seek(0, os.SEEK_END)
    status: list[bytes] = []
    if heard(reaching(host, FOLLOW, tree, str(log.tell() + 1)), mirror) or heard(reaching(host, STATUS, tree), status.append):
        return None
    return b"".join(status).decode().strip()


def heard(command: Sequence[str], hear: Callable[[bytes], object]) -> int:
    """The command's exit status, `hear` given each piece it prints as it comes. Its stderr goes to this process's once it
    has ended: ssh makes the stderr it is given non-blocking for everyone who holds it, this process's stdout among them
    where the two are one pipe."""
    with tempfile.TemporaryFile() as errors:
        running = begun(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors)
        try:
            while new := os.read(running.stdout.fileno(), 65536):
                hear(new)
        except BaseException:  # a caller stopped here leaves the run going, and no connection to it
            running.kill()
            raise
        finally:
            running.stdout.close()
            running.wait()
            STARTED.discard(running)
        errors.seek(0)
        sys.stderr.write(errors.read().decode(errors="replace"))
        sys.stderr.flush()
    return running.returncode


def answer_of(ask: Callable[[], str | None], sleep: Callable[[float], None] = time.sleep,
              clock: Callable[[], float] = time.monotonic) -> str | None:
    """The answer to `ask`, over as many tries as that takes; None once the host has not answered for GIVE_UP."""
    answered, began, pause = clock(), clock(), 1
    while (answer := ask()) is None:
        now = clock()
        if now - began > CONNECTED:
            answered, pause = now, 1
        elif now - answered > GIVE_UP:
            return None
        print(f"no connection; trying again in {pause}s", file=sys.stderr, flush=True)
        sleep(pause)
        pause = min(2 * pause, RETRY)
        began = clock()
    return answer


def remove(host: str, tree: str) -> bool:
    """End what still runs in the tree, and remove it; whether the host answered that both are done."""
    return "removed" in on(host, "remove the tree", REMOVE, tree, check=False)


# ---- a host -----------------------------------------------------------------


def answers(host: str) -> bool:
    """Whether the host answers, its home open."""
    return "yes" in ran(f"reach {host}", reaching(host, '[ -d "$HOME" ] && echo yes'), check=False, quiet=True)


def leave_uvs_environment(env: MutableMapping[str, str]) -> None:
    """Takes out what `uv run` set to run this script, its virtualenv, that virtualenv's bin/ on PATH, and uv's own markers,
    so that a project's tools which it starts find the project's environment and never this script's."""
    venv = env.pop("VIRTUAL_ENV", None)
    for set_by_uv in ("UV", "UV_RUN_RECURSION_DEPTH"):
        env.pop(set_by_uv, None)
    env["PATH"] = os.pathsep.join(entry for entry in env.get("PATH", "").split(os.pathsep) if entry != f"{venv}/bin")


def this_host() -> str:
    return f"{pwd.getpwuid(os.getuid()).pw_name}@{os.uname().nodename}"


def reaching(host: str, script: str, *args: str) -> list[str]:
    """`script` with its arguments on `host`; over ssh as the one line it hands the login shell, whatever shell that is."""
    command = ["bash", "-c", script, "mx", *args]
    return command if host == this_host() else [*SSH, host, shlex.join(command)]


def address(host: str, path: str) -> str:
    """`path` in the home on `host`, as git and rsync take it."""
    return str(Path.home() / path) if host == this_host() else f"{host}:{path}"


def on(host: str, step: str, script: str, *args: str, check: bool = True, given: str = "") -> str:
    """What `script` prints on `host`, `given` being its input. Exits where it fails, naming the `step` it is."""
    return ran(f"{step} on {host}", reaching(host, script, *args), check, given)


def copy(step: str, *args: str) -> str:
    """What `rsync` prints. Exits where it fails, naming the `step` it is."""
    return ran(step, ["rsync", "--archive", "--compress", f"--rsh={' '.join(SSH)}", *args])


def ran(step: str, command: Sequence[str], check: bool = True, given: str = "", env: dict[str, str] | None = None, quiet: bool = False) -> str:
    with begun(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env) as running:
        try:
            done = subprocess.CompletedProcess(command, 0, *running.communicate(given))
            done.returncode = running.returncode
        except BaseException:  # not read to the end, which what the command started may hold off
            running.kill()
            raise
        finally:
            STARTED.discard(running)
    if check and done.returncode:
        said = "; ".join(line for line in done.stderr.splitlines() if line.strip())  # so the log's last line holds the step and the reason
        sys.exit(f"could not {step}: {said or f'exited {done.returncode}'}")
    if not quiet:
        sys.stderr.write(done.stderr)
    return done.stdout


# ---- every process started here, so that a caller with several at work can end them all -----


STARTED: set[subprocess.Popen] = set()
STARTING = threading.RLock()  # taken again by `hang_up` where a signal came while this thread held it
HUNG_UP = threading.Event()


def begun(command: Sequence[str], **how: object) -> subprocess.Popen:
    with STARTING:
        if HUNG_UP.is_set():
            sys.exit("the call is over")
        running = subprocess.Popen(command, **how)
        STARTED.add(running)
    return running


def hang_up() -> None:
    """End every connection and start no other; what runs on a host goes on there."""
    with STARTING:
        HUNG_UP.set()
        for running in list(STARTED):  # which other threads take theirs from meanwhile
            running.kill()
