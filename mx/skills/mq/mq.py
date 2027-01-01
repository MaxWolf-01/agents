#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro"]
# ///
"""Land a merge, or the commits a command makes, on a branch of this repo through that branch's queue.

Each target branch has one queue. Requests into one target land one at a time, in the order they were queued; requests into different targets run at the same time. A call queues its request, says on stderr at once whether it is running or at which position it waits and behind what, says so again when its turn comes, and returns when the request has landed or been refused. A call that is killed gives up its place. `status` lists the queues without joining one.

In its turn the request is built on the target's tip in a scratch worktree of its own, never in a checkout: `merge` makes a merge commit there (always one, as --no-ff does, its message read from stdin), `commit` runs a command there that makes the commits. The commit is then checked by `run-checks` (`run-checks --help`), in a fresh clone of it on the machine that is best at that moment, this one among them, or on this one first where the repo does not say what the check uses: a setup command installs the project's environment there, and the check runs after it. A setup that changes a tracked file, as one that rewrites a lockfile does, makes the request red before the check runs, each changed path in the reason; ignored and untracked files do not count. A repo says it with the dev shell of its `flake.nix`, which brings the tools: both commands run in it, on any machine that has nix. A repo without one is checked here, since nobody has said what its check uses, and elsewhere, with the tools that machine has, only where this one does not take the check (`run-checks --here-first`). `commit --needs` adds what no flake brings, as memory or a GPU. It starts on the first of them that has room for it, and on this one where no other answers. Whether this machine takes the check now (`room may`) is asked for an agent's request (ROOM_MAY=1 in the environment), never for a person's. Where no machine takes it, the request is refused, and stderr names each machine with its reason. The check `true` sends nothing anywhere. Every command mq runs on this machine gets the caller's environment, less what `uv run` set for mq's own Python, so a project's tools find the project's environment and never mq's. A green check moves the target from that tip to the new commit. A setup, check or build still running at --deadline is stopped with its process group, which is killed where that does not end it, and its request is refused; a process it moved to a session of its own, as a daemon does, runs on. The time a build waits for room in a `room run`, and a check for a machine that has room and answers, does not count towards --deadline: --room-wait limits it, and stderr says when such a wait begins and ends. In that wait it goes before what else waits there (`room --help`, a landing). Nothing a request runs on this machine can use the queues of its repo: any mq call made on them, `status` included, is refused. A tip that moved in the meantime sends the request round again on the new tip.

Every checkout that has the target out follows it to the new commit and keeps its uncommitted changes. A checkout with an uncommitted change to a file the new commits also changed is not touched: its HEAD is detached at the old tip, and `git checkout <target>` there catches it up once that change is out of the way.

The target moves with git's own lock on the index of each of those checkouts held, so a `git commit` there at that moment fails on `index.lock` rather than undo what landed, and works a moment later. Where another git holds that lock, mq waits for it, and after ten seconds refuses the request.

A call ended by a signal has either landed the request, every checkout brought along, or left the target and every checkout as they were; `git reflog <target>` says which. One ended by SIGKILL can leave an `index.lock` in a checkout, which keeps every commit out of it. Where `git status` there shows what landed as staged for reversal, remove `index.lock` and any `index.lock.lock` and run `git reset` there at once: no plain commit then undoes what landed, and `git diff` shows each file still to be brought along with `git checkout <target> -- <file>`, beside your own changes.

The landed commit's id goes to stdout, progress and refusals to stderr.

Exit codes:

- 0: landed.
- 1: refused for another reason, which stderr gives, a check that exited 125 for want of a result and a wait for room past --room-wait among them; the target is unchanged.
- 2: usage error.
- 3: conflict: the branch does not merge into the target's tip; the target is unchanged.
- 4: red: the setup or the check failed or was still running at --deadline, or the setup changed a tracked file; the target is unchanged, and that command's whole output stays in the file stderr names.

JSON schema (merge and commit, --json), on stdout for every outcome but a usage error:

    {"outcome": "landed|conflict|red|refused", "target": "str", "commit": "the landed commit, or null",
     "reason": "str, empty for landed", "conflicts": ["path"], "tail": "the last lines of the command that failed or was stopped",
     "log": "the whole output of a setup or check that did not pass, a path, or null", "followed": ["checkout"],
     "left": [{"checkout": "path", "at": "the old tip its HEAD is detached at", "why": "str"}]}

JSON schema (status --json), one entry per target with a request, each queue in the order queued:

    [{"target": "str", "running": REQUEST, "waiting": [REQUEST]}]

    REQUEST = {"what": "the branch, or the build command", "queued": "ISO time", "started": "ISO time, or null while it waits",
               "check": "the check running, or null before it runs", "log": "its output and its setup's, a path, or null"}

Examples:

    mq status
    mq merge ticket/fix-login --into master < message.txt
    mq merge hotfix --into release-2 --check 'make test' --json < message.txt | jq -r .commit
    mq commit --into master --build 'make release-commit' --check 'make check test' --needs mem=12G
"""

import fcntl
import json
import os
import re
import select
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import quote, unquote

import tyro

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "run-checks"))
import move_branch
import on_host
from move_branch import git, must, signals_deferred

EXIT = {"landed": 0, "refused": 1, "conflict": 3, "red": 4}
TAIL = 30
STOPS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)
RUN_CHECKS = os.environ.get("MQ_RUN_CHECKS") or str(Path(__file__).resolve().parents[2] / "bin" / "run-checks")  # set, a check's stand-in
GAVE_NONE = "gave no result"  # a check that exited 125, as run-checks does where no machine ran it
RAN_OUT = (124, 128 + signal.SIGKILL)  # how `timeout` exits past its deadline, the second where the command had to be killed
SETUP_SAYS = "mq: the setup of {}"
# Runs in the clone, each step held to the deadline from its own start. What a setup changed is read against the files as
# they were before it, on an index of its own, since a clone can show a file as modified that nobody touched (CRLF).
SET_UP_AND_CHECK = r"""deadline=$1 commit=$2 setup=$3 check=$4
tracked() (cp "$(git rev-parse --git-path index)" "$TMPDIR/index" && export GIT_INDEX_FILE=$TMPDIR/index && git add -u && git write-tree)
if [ -n "$setup" ]; then
    before=$(tracked) || exit 125
    timeout --kill-after=30 "$deadline" sh -c "$setup"; status=$?
    [ $status = 0 ] || { echo "mq: the setup of $commit exited $status"; exit 1; }
    after=$(tracked) || exit 125
    [ "$before" = "$after" ] || { echo "mq: the setup of $commit changed $(git diff --name-only --no-renames -z "$before" "$after" | sed -z '$!s/$/, /' | tr -d '\0')"; exit 1; }
fi
exec timeout --kill-after=30 "$deadline" sh -c "$check"
"""
GRACE = 30
"""Seconds a stopped check or build has to end before it is killed. An mq it runs in another repo gets a part of them for its own check, and ends only once `move_branch.move` is done: killed before that, it leaves that repo's checkouts behind their branch."""
RUNS_FOR = "MX_MQ_RUNS_FOR"
"""In the environment of everything a request runs: the git directory of each repo whose queue waits for it, one a line."""
ROOM_LANDING = "ROOM_LANDING"
"""In the environment of each command a request runs, 1: a `room run` in it, and that of the check `run-checks` sends, goes before the others that wait on its machine (`room --help`)."""
ROOM_WAITS = "ROOM_WAITS"
"""In the environment of each command a request runs: the FIFOs that a `room run` in it (`room --help`), and `run-checks` for the check it sent, hold open while they wait, one a line: this mq's, then those of each mq whose check runs this one."""


@dataclass
class Merge:
    """Merge a branch into the target with a merge commit, its message read from stdin."""

    branch: Annotated[str, tyro.conf.Positional]
    """The branch, or any commit, to merge. Its tip is read once, when the request is queued."""

    into: str
    """The target branch."""

    check: str = ""
    """Shell command that checks the result, run on a fresh clone of the merge commit. Default: `make check` where the Makefile there has a check target, else `make test` where it has a test target, else nothing."""

    setup: str = ""
    """Shell command that installs the project's environment in that clone, run before the check. Default: `make install` where the Makefile there has an install target, else nothing."""

    deadline: int = 3600
    """Seconds the setup and the check may each run before it is stopped."""

    room_wait: int = 7200
    """Seconds the setup and the check may wait together for a machine that has room and answers, before they are stopped."""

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
    """Shell command that checks the result, run on a fresh clone of the last of them. Default: `make check` where the Makefile there has a check target, else `make test` where it has a test target, else nothing."""

    needs: Annotated[tuple[str, ...], tyro.conf.UseAppendAction, tyro.conf.arg(metavar="NEED")] = ()
    """What the check needs of its machine beside what the repo's flake brings, as `run-checks --needs` takes it. Repeatable."""

    setup: str = ""
    """Shell command that installs the project's environment in that clone, run before the check. Default: `make install` where the Makefile there has an install target, else nothing."""

    deadline: int = 3600
    """Seconds the build, the setup and the check may each run before it is stopped. The time a machine takes to be free counts for none of them."""

    room_wait: int = 7200
    """Seconds the build may wait for room on this machine, and the setup and the check together for a machine that has room and answers, before they are stopped."""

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
    # A git alias or hook exports the checkout it runs in, and every git here would then act on that one instead of the scratch worktree.
    for name in must("rev-parse", "--local-env-vars").split():
        if not name.startswith("GIT_CONFIG"):
            os.environ.pop(name, None)
    if isinstance(args, Status):
        return status(args)
    for ending in STOPS:
        if signal.getsignal(ending) != signal.SIG_IGN:
            signal.signal(ending, stop)
    on_host.leave_uvs_environment(os.environ)
    try:
        if isinstance(args, Merge):
            what, candidate = args.branch, merging(args.branch, args.into, sys.stdin.read())
        else:
            what, candidate = args.build, building(args.build, args.into, args.deadline, args.room_wait)
        result = land(args.into, what, candidate, args.check, args.setup, args.deadline, args.room_wait, lambda tree: machine_for(getattr(args, "needs", ()), on_host.has_dev_shell(tree, "HEAD")))
    except Outcome as refusal:
        result = refusal
    report(result)
    if args.json:
        print(json.dumps(asdict(result)))
    elif result.commit:
        print(result.commit)
    return EXIT[result.outcome]


def machine_for(needs: tuple[str, ...], in_shell: bool) -> list[str]:
    """What tells `run-checks` where the check may go; `in_shell`, the repo's dev shell brings its tools."""
    return [*([] if in_shell else ["--here-first"]), *(word for need in needs for word in ("--needs", need))]


def stop(number: int, _: object) -> None:
    """Ends the call. What it started is then cleaned up, which a second signal, or the same one through `uv run`, leaves to finish."""
    for ending in STOPS:
        signal.signal(ending, signal.SIG_IGN)
    sys.exit(128 + number)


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
        say(f"the command's whole output: {result.log}")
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
        conflicts = git("diff", "--name-only", "-z", "--diff-filter=U", cwd=tree).stdout.split("\0")[:-1]
        if conflicts:
            raise Outcome("conflict", target, reason=f"{branch} does not merge into {target} at {tip}", conflicts=conflicts)
        if merged.returncode:
            raise Outcome("refused", target, reason=f"git did not merge {branch} into {target}", tail=merged.stderr.strip())
        if git("rev-parse", "HEAD", cwd=tree).stdout.strip() == tip:
            raise Outcome("refused", target, reason=f"{branch} is already in {target}")

    return merge


def building(command: str, target: str, deadline: int, room_wait: int) -> Candidate:
    def build(tree: Path, scratch: Path, tip: str) -> None:
        if failed := failure(command, tree, scratch / "build.log", deadline, room_wait):
            raise Outcome("refused", target, reason=f"on {target} at {tip}, `{command}` {failed.how}", tail=tail(scratch / "build.log"))
        head = git("rev-parse", "HEAD", cwd=tree).stdout.strip()
        if head == tip or git("merge-base", "--is-ancestor", tip, head, cwd=tree).returncode:
            raise Outcome("refused", target, reason=f"`{command}` left HEAD at {head}, which adds no commit to {target} at {tip}")

    return build


def land(target: str, what: str, candidate: Candidate, check: str, setup: str, deadline: int, room_wait: int, machine: Callable[[Path], list[str]]) -> Outcome:
    ref = f"refs/heads/{target}"
    found = git("rev-parse", "--path-format=absolute", "--git-common-dir")
    if found.returncode or git("rev-parse", "--verify", "-q", ref).returncode:
        raise Outcome("refused", target, reason=f"{Path.cwd()} is in no git repo with a branch {target}")
    common = found.stdout.strip()
    if refusal := inside(common):
        raise Outcome("refused", target, reason=refusal)
    os.environ[RUNS_FOR] = "\n".join([common, *running_for()])
    with turn(Path(common) / "mq" / quote(target, safe=""), what, target) as note:
        scratch = Path(tempfile.mkdtemp(prefix="mq-"))
        tree = scratch / "tree"
        try:
            with signals_deferred():
                must("worktree", "add", "-q", "--detach", str(tree), ref)
            while True:
                tip = must("rev-parse", ref)
                must("reset", "-q", "--hard", tip, cwd=tree)
                must("clean", "-q", "-fd", cwd=tree)
                candidate(tree, scratch, tip)
                new = must("rev-parse", "HEAD", cwd=tree)
                command = check or default_check(tree)
                if not command:
                    say(f"{target} has no check (no --check, no Makefile check or test target), so this lands unchecked")
                elif command != "true":
                    log = scratch / "check.log"
                    note(check=command, log=str(log))
                    installs = setup or default_setup(tree)
                    say(f"checking {new} with `{command}`{f' after `{installs}`' if installs else ''}, its output in {log}")
                    if failed := failed_check(new, tree, log, installs, command, deadline, room_wait, machine(tree)):
                        kept = tempfile.mkstemp(prefix="mq-", suffix=".log")[1]
                        shutil.move(log, kept)
                        raise Outcome(failed.outcome, target, reason=f"on {what} on top of {target} at {tip}, {failed.how}", tail=tail(Path(kept)), log=kept)
                try:
                    moved = move_branch.move(ref, tip, new, f"mq: {what}")
                except move_branch.Refused as refusal:
                    raise Outcome("refused", target, reason=str(refusal)) from None
                if moved:
                    break
                say(f"{target} moved off {tip} during the check, so the request goes round again on its new tip")
        finally:
            discard(tree, scratch)
        left = [{"checkout": checkout, "at": tip, "why": why} for checkout, why in moved.left.items()]
        return Outcome("landed", target, commit=new, followed=moved.followed, left=left)


def discard(tree: Path, scratch: Path) -> None:
    """Deletes the scratch worktree and what lies beside it. By then the outcome stands, so what cannot be deleted is said
    and raises nothing: a caller reads any other end of mq as a target that is unchanged."""
    if git("worktree", "remove", "--force", str(tree)).returncode:
        # A check can leave directories nobody may write to, as Go's module cache is, and nothing in one can be deleted.
        for at, inside, _ in os.walk(tree):
            for path in (os.path.join(at, name) for name in inside):
                if not os.path.islink(path):
                    with suppress(OSError):
                        os.chmod(path, 0o700)
    shutil.rmtree(scratch, ignore_errors=True)
    if scratch.exists():
        say(f"{scratch} could not be deleted whole; what is left of it is yours to delete")


def failed_check(commit: str, tree: Path, log: Path, setup: str, check: str, deadline: int, room_wait: int, machine: list[str]) -> Failure | None:
    """Which of the commit's setup and check failed on the machine they ran on, and how; None where both passed. What
    `run-checks` itself says, the tests it ran elsewhere among it, goes to this call's stderr."""
    asked = shlex.join([RUN_CHECKS, *machine, "--as", check, "--commit", commit, "bash", "-c", SET_UP_AND_CHECK, "mq", str(deadline), commit, setup, check])
    # Four times: the setup and the check, each of which runs again where its machine is lost.
    failed = failure(asked, tree, log, 4 * deadline, room_wait, held_to=deadline, called=check)
    if failed and (said := re.search(rf"^{re.escape(SETUP_SAYS.format(commit))} (exited|changed) (.*)$", log.read_text(errors="replace"), re.M)):
        how = f"changed tracked files, which would land without the change: {said[2]}" if said[1] == "changed" else overdue(deadline) if int(said[2]) in RAN_OUT else "failed"
        return Failure(f"`{setup}` {how}")
    return failed and replace(failed, how=f"`{check}` {failed.how}")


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
        with signals_deferred(), open(queue / "lock") as lock:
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
        with open(queue / "lock") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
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
    if refusal := inside(common.stdout.strip()):
        say(refusal)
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


def default_check(tree: Path) -> str:
    return next((f"make {target}" for target in ("check", "test") if target in make_targets(tree)), "")


def default_setup(tree: Path) -> str:
    return "make install" if "install" in make_targets(tree) else ""


def make_targets(tree: Path) -> set[str]:
    """Every target a rule of the Makefile names, one that names several included; `check := x` sets a variable."""
    makefile = tree / "Makefile"
    rules = re.findall(r"^([^\s:=#][^:=#\n]*)::?(?!:?=)", makefile.read_text(errors="replace"), re.M) if makefile.exists() else []
    return {target for targets in rules for target in targets.split()}


def inside(common: str) -> str:
    """Why this call is refused, where a request in the same repo's queues runs it."""
    if common not in running_for():
        return ""
    return f"what a request in {common} runs cannot use the queues there, one of which waits for it to end; {RUNS_FOR} in the environment says so, and what outlived that request may unset it"


def running_for() -> list[str]:
    return list(filter(None, os.environ.get(RUNS_FOR, "").split("\n")))


@dataclass
class Failure:
    how: str
    outcome: str = "red"


def failure(command: str, tree: Path, log: Path, deadline: float, room_wait: float, held_to: int = 0, called: str = "") -> Failure | None:
    """How the command failed, None where it exits 0. `held_to` is the deadline a `timeout` inside it keeps, where one does. `called` is what to say of it for a command that speaks for itself: its stderr goes to this call's then, and else to the log. It runs in a process group of its own, which goes with this process when it is stopped."""
    waits = log.with_name("room-waits")
    waits.unlink(missing_ok=True)
    os.mkfifo(waits)
    with open(log, "wb") as out:
        # Held back until the `try` that ends the command, since a signal before it would leave the command running.
        unheld = signal.pthread_sigmask(signal.SIG_BLOCK, move_branch.ENDINGS)
        process = subprocess.Popen(command, shell=True, cwd=tree, stdin=subprocess.DEVNULL, stdout=out, stderr=None if called else subprocess.STDOUT, start_new_session=True,
                                   env={**os.environ, ROOM_LANDING: "1", ROOM_WAITS: "\n".join(filter(None, [str(waits), os.environ.get(ROOM_WAITS)]))},
                                   preexec_fn=lambda: let_through(unheld))
        try:
            signal.pthread_sigmask(signal.SIG_SETMASK, unheld)
            overran = past_a_limit(called or command, process.pid, waits, deadline, room_wait)
            if not overran:
                return said_by(process.wait(), held_to)
            end(process)
            return stopped(overran, held_to)
        except BaseException:
            end(process)
            raise


def stopped(overran: Failure, held_to: int) -> Failure:
    """A command with a `timeout` inside had each of its steps stopped at the deadline, so what took the whole of its time was machines that were lost."""
    return Failure(GAVE_NONE, "refused") if held_to and overran.outcome == "red" else overran


def said_by(status: int, held_to: int) -> Failure | None:
    if held_to and status in RAN_OUT:
        return Failure(overdue(held_to))
    return {0: None, 125: Failure(GAVE_NONE, "refused")}.get(status, Failure("failed"))


def overdue(deadline: float) -> str:
    return f"was still running after {deadline} s and was killed"


def past_a_limit(command: str, pid: int, waits: Path, deadline: float, room_wait: float) -> Failure | None:
    """Which limit the command reached, None once it has ended. Its time counts towards `room_wait` while a wait holds the FIFO open, else towards `deadline`."""
    ran = waited = 0.0
    waiting = False
    fifo = reading(waits)
    try:
        while True:
            since = time.monotonic()
            if ended(pid, room_wait - waited if waiting else deadline - ran, fifo):
                return None
            took = time.monotonic() - since
            if waiting:
                waited += took
            else:
                ran += took
            if waiting and waited >= room_wait:
                return Failure(f"had waited {room_wait} s for room (--room-wait) and was stopped, though nothing in it is known to have failed; "
                               "`room list` on its machine shows what runs heavy there", "refused")
            if ran >= deadline:
                return Failure(overdue(deadline))
            try:
                held = bool(os.read(fifo, 4096))
            except BlockingIOError:  # held open, with no new line in it
                continue
            if held and not waiting:
                say(f"`{command}` waits for room, {room_wait - waited:.0f} s more at most, and its deadline stands still")
            if waiting and not held:
                say(f"`{command}` waits for room no longer, after {waited:.0f} s of waiting in all")
            if not held:
                # Once its writers are gone a FIFO reads as ended until it is opened anew; the old one stays open until then, which keeps a line written in between.
                fifo, old = reading(waits), fifo
                os.close(old)
            waiting = held
    finally:
        os.close(fifo)


def reading(fifo: Path) -> int:
    return os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)


def let_through(mask: set[signal.Signals]) -> None:  # pragma: no cover: runs between fork and exec; test_a_call_signalled_at_an_edge_of_its_check_ends_with_it holds it
    """In the forked child: a signal that reached it too ends it, where this process's handler would raise in Popen."""
    for ending in STOPS:
        if signal.getsignal(ending) != signal.SIG_IGN:
            signal.signal(ending, signal.SIG_DFL)
    signal.pthread_sigmask(signal.SIG_SETMASK, mask)


def end(process: subprocess.Popen[bytes]) -> None:
    """Stops the command's process group, and kills what is left of it once the grace is over. Each mq further in has a smaller one, so it is done before the mq that runs it kills it."""
    with suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGTERM)
        until = time.monotonic() + GRACE / len(running_for())
        while (left := until - time.monotonic()) > 0 and (pids := running(process.pid)):
            ended(pids[0], left)
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def running(group: int) -> list[int]:
    """The processes of the group that have not ended."""
    pids = []
    for stat in Path("/proc").glob("[0-9]*/stat"):
        with suppress(FileNotFoundError, ProcessLookupError):
            # The command name sits in parentheses and may hold any byte; the state, the parent and the group follow it.
            state, _, of = stat.read_bytes().rsplit(b")", 1)[1].split()[:3]
            if int(of) == group and state != b"Z":
                pids.append(int(stat.parent.name))
    return pids


def ended(pid: int, within: float, *or_read: int) -> bool:
    """Whether the process has ended, waiting for it up to that many seconds or until one of the files can be read."""
    with suppress(ProcessLookupError), open(os.pidfd_open(pid)) as process:
        return process in select.select([process, *or_read], [], [], max(0, within))[0]
    return True


def tail(log: Path) -> str:
    return "\n".join(log.read_text(errors="replace").splitlines()[-TAIL:])


if __name__ == "__main__":
    command = tyro.cli(
        Annotated[Merge, tyro.conf.subcommand(name="merge", prefix_name=False)] | Annotated[Commit, tyro.conf.subcommand(name="commit", prefix_name=False)]
        | Annotated[Status, tyro.conf.subcommand(name="status", prefix_name=False)],
        description=__doc__,
        prog="mq",
    )
    sys.exit(main(command))
