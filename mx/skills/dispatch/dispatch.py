#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro", "pyyaml"]
# ///
"""The orchestrator's side of dispatch and its one door to the worker hosts. Run
it on the branch ticket branches cut from and merge into. A ticket's branch is ticket/<slug> in the code repo,
the agent repo at `agent/`, and each listed repo its `repos:` names
(`tracker repos --help`).

claim <slug>    writes `claimed`, committed in the agent repo. Exit 1: already
                claimed, or the tracker refused (rule printed).
prompt <slug> < <file>
                stores stdin as the message of the ticket's next spawn or
                resume, staged under its context as it stands then; a
                resume sends it alone, flagged when that context changed.
ctl [--host <host>] [--account <name>] [--needs <capability>]...
    [--setup-cmd <cmd>] <dispatch-ctl args>
                runs dispatch-ctl on a worker host (`dispatch ctl --help`).
                With no --host, a spawn goes to the queue (`queue --help`),
                or, without one, where `hosts place` puts it, on --account
                (DISPATCH_ACCOUNT, else personal) with each --needs.
                Others wait for room.
                Later commands go to the run's host.
                `probe` with no --host first retires the run of each
                ticket done or out of the tracker whose work merged, then
                asks every host this branch has a run on.
                --setup-cmd replaces the line each new worktree runs
                first (default `make install`, under `nix develop -c` with a
                flake.nix). `resume` first fetches the round, imports its
                report, claims a ticket in `review` again and brings the
                host the bases as a spawn does; `cleanup`
                forgets the run. Exit 1: the ticket needs the
                user, has no message, or the host could not be staged or
                refused a base (named).
wait <slug> [--stall SECS] [--deadline SECS]
                prints the run's probe line once it ends, its start
                awaited too. Exit 0 exited; 1 gone, not started, or the host
                unreachable two minutes; 2 worklog silent for --stall;
                5 --deadline passed. The worker runs on.
fetch <slug>    brings every ticket/<slug> branch of the run here. Exit 1,
                none moved: one is missing or drops a local commit.
push            pushes this branch, runs' listed bases and ended runs'
                moved ticket branches, worktrees too, to their hosts.
                Exit 1: a host refused or was silent (named); others have it.
review <slug> [--merge [--verify <cmd>]]
                lands the round (`tracker land --help` says what it gives the
                ticket), a squashed or rebased PR read from GitHub first, then
                renders agent/diffviews/<slug>.html; a `done` retires the run.
                An unmerged branch leaves the ticket in `review`; a merged one
                is found by its --no-ff merge commit.
                --merge first lands unmerged branches through `mq`: here
                (<cmd> checks), on a listed repo's local base without `gh:`
                PR (repos.toml's `check`, `setup`). Exit 1: a conflict or red
                check (repos merged named), a ticket not in review, no such
                base, a page in the way (named), an unread PR or one missing a
                commit, a tracker refusal, unretired run.
accept <slug> [--verify <cmd>]
                a childless ticket merges as with `review --merge` and must
                land `done`; a parent and its children in `review` get `done`,
                one commit, squashed or rebased PRs read as `review` does.
                Exit 1: as for review, or an unmerged parent.
ps [--color] [--follow | --session <id>...]
                every worker on every host; --follow redraws it
                until Ctrl-C. Exit 1: a host or a scratch dir unread.
                --session lists the runs those sessions started, resumed or
                waited on from here.
attach <worker> a worker's tmux pane; Ctrl-C in it stops the run, resumably.
peek <worker> [lines]
                a worker's pane, its last 100 lines by default.
<worker> is a slug or a session name; one held twice lists the forms to type.

Env: DISPATCH_PERMISSION_MODE, DISPATCH_EFFORT, AGENT_FILE_LIMIT reach the worker;
DISPATCH_RUNNER is a runner file here that a spawn or resume runs the worker
on (`dispatch ctl --help`).
"""

from __future__ import annotations

import contextlib
import fcntl
import functools
import hashlib
import io
import os
import pwd
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Where the scripts it stages are: beside this file as it was named, a link to it included.
SKILL = Path(os.path.abspath(__file__)).parent
ADAPTERS = SKILL.parents[1] / "adapters"
UNFINISHED = SKILL.parents[1] / "unfinished" / "unfinished.py"
sys.path[:0] = [str(SKILL.parent / "tracker"), str(SKILL.parent / "run-checks"), str(SKILL.parent / "model-runs"), str(ADAPTERS)]

import base_harness  # noqa: E402
import dispatch_steps as steps  # noqa: E402  what each command does, for this file to perform
import landing  # noqa: E402
from outlives import outliving  # noqa: E402
import on_host  # noqa: E402
import ticket_files  # noqa: E402  the repos a ticket lands in, as the tracker reads them
import trial  # noqa: E402
import tracker  # noqa: E402  the only reader and writer of ticket files; it runs here, never on a host
from dispatch_table import backoff, fit, fleet_change, following, size, table, unanswered  # noqa: E402

# A read may carry a worklog's last line, which holds whatever bytes the worker wrote.
AS_TEXT = {"text": True, "errors": "replace"}


def main(argv: Sequence[str]) -> int:
    sys.stdout.reconfigure(line_buffering=True)
    if not argv or argv[0] in ("", "-h", "--help"):
        print(__doc__.strip())
        return 0
    clock = FileClock(os.environ["DISPATCH_CLOCK"]) if os.environ.get("DISPATCH_CLOCK") else CLOCK
    runner = os.environ.get("DISPATCH_RUNNER")
    env = dict(os.environ)
    # What a queue says of this one spawn. A tmux server the spawn starts would hand it to every session after.
    session = [os.environ.pop(name, "") for name in (steps.SESSION, steps.QUEUED, steps.START)][0]
    caller = steps.Caller(f"{pwd.getpwuid(os.getuid()).pw_name}@{os.uname().nodename}", Path.home(), env, SKILL,
                          session or base_harness.session_id(), os.getpid(), os.path.realpath(runner) if runner else "")
    with contextlib.ExitStack() as leaving:
        try:
            return perform(steps.dispatched(argv[0], list(argv[1:]), caller), Shell(clock, leaving))
        except steps.Died as died:
            if died.said:
                landing.say(died.said)
            return 1
        except KeyboardInterrupt:
            return 130


class Clock:
    """The time dispatch's loops read and wait on: the machine's."""

    def now(self) -> float:
        return time.time()

    def wait_until(self, deadline: float, stop: threading.Event | None = None, what: str = "") -> bool:
        """Returns at <deadline>, or once <stop> is set, which it says; <what> names the wait."""
        left = max(0.0, deadline - self.now())
        if stop is None:
            time.sleep(left)
            return False
        return stop.wait(left)


CLOCK = Clock()


class FileClock(Clock):
    """A check's stand-in, which DISPATCH_CLOCK names: the epoch second the file <path> holds, which
    only the check moves. Each wait is a line of <path>.waits, its deadline and what it is for, so
    the check sees it begin."""

    def __init__(self, path: str) -> None:
        self.path = Path(path)

    def now(self) -> float:
        return float(self.path.read_text())

    def wait_until(self, deadline: float, stop: threading.Event | None = None, what: str = "") -> bool:
        with open(f"{self.path}.waits", "a") as waits:
            waits.write(f"{deadline:.0f}\t{what}\n")
        stop = stop or threading.Event()
        # Nothing says when the stand-in moves.
        while self.now() < deadline:
            if stop.wait(0.05):
                return True
        return stop.is_set()


# ---- the steps, performed ----------------------------------------------------


@dataclass
class Shell:
    clock: Clock
    leaving: contextlib.ExitStack  # unwound as the command ends

    @functools.cached_property
    def aside(self) -> Path:
        """A directory of the command's own."""
        return Path(self.leaving.enter_context(tempfile.TemporaryDirectory()))


def perform(command: steps.Steps, shell: Shell) -> Any:
    """What <command> returns, each step it yields performed and answered."""
    answer = None
    while True:
        try:
            step = command.send(answer)
        except StopIteration as ended:
            return ended.value
        answer = act(step, shell)


@functools.singledispatch
def act(step: Any, shell: Shell) -> Any:
    raise TypeError(f"no step: {step}")


@act.register
def _(step: steps.Run, shell: Shell) -> steps.Done:
    if step.echo:
        echo(*step.echo)
    sys.stdout.flush()
    if step.out == "relayed":
        pushing = subprocess.Popen(step.command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **AS_TEXT)
        said = []
        for line in pushing.stdout or ():
            sys.stderr.write(line)
            said.append(line)
        return steps.Done(pushing.wait(), "".join(said))
    streams = {"shown": {}, "kept": {"stdout": subprocess.PIPE}, "read": {"stdout": subprocess.PIPE, "stderr": subprocess.DEVNULL},
               "both": {"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT}}[step.out]
    done = landing.called(step.command, cwd=step.cwd, input=step.input, **streams, **AS_TEXT)
    return steps.Done(done.returncode, done.stdout or "")


@act.register
def _(step: steps.Together, shell: Shell) -> list[steps.Done]:
    with ThreadPoolExecutor(len(step.runs)) as asking:
        return list(asking.map(lambda one: act(one, shell), step.runs))


@act.register
def _(step: steps.AsTheyEnd, shell: Shell) -> Iterator[tuple[int, steps.Done]]:
    with ThreadPoolExecutor(max(1, len(step.runs))) as asking:
        places = {asking.submit(act, one, shell): at for at, one in enumerate(step.runs)}
        for ended in as_completed(places):
            yield places[ended], ended.result()


@act.register
def _(step: steps.Tracker, shell: Shell) -> str | None:
    """Run in this process. One write at a time: two dispatches at once commit in the agent repo's one
    checkout, where git refuses a commit made during another."""
    turn: contextlib.AbstractContextManager = contextlib.nullcontext()
    if step.write:
        echo(str(SKILL.parent / "tracker" / "tracker.py"), *step.args)
        common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True)
        turn = locked(Path(common.stdout.strip()) / "dispatch" / "tracker")
    out = io.StringIO()
    with turn, contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()) if step.quiet else contextlib.nullcontext():
        rc = tracker.cli(step.args)
    return out.getvalue() if rc == 0 else None


@act.register
def _(step: steps.Say, shell: Shell) -> None:
    print(f"{step.prefix}{step.line}", file=sys.stderr, flush=True)


@act.register
def _(step: steps.Print, shell: Shell) -> None:
    print(step.line)


@act.register
def _(step: steps.OnStderr, shell: Shell) -> Any:
    # At the descriptor, as the commands print to it.
    sys.stdout.flush()
    kept = os.dup(1)
    os.dup2(2, 1)
    try:
        with contextlib.redirect_stdout(sys.stderr):
            return perform(step.steps, shell)
    finally:
        os.dup2(kept, 1)
        os.close(kept)


@act.register
def _(step: steps.Read, shell: Shell) -> str | None:
    return step.path.read_text() if step.path.is_file() else None


@act.register
def _(step: steps.Write, shell: Shell) -> None:
    step.path.parent.mkdir(parents=True, exist_ok=True)
    step.path.write_text(step.text)


@act.register
def _(step: steps.Edit, shell: Shell) -> None:
    with locked(step.path):
        aside = step.path.with_name(f"{step.path.name}.tmp")
        aside.write_text(step.change(step.path.read_text() if step.path.is_file() else ""))
        aside.replace(step.path)


@act.register
def _(step: steps.IsFile, shell: Shell) -> bool:
    return step.path.is_file()


@act.register
def _(step: steps.Enter, shell: Shell) -> None:
    os.chdir(step.path)


@act.register
def _(step: steps.Installed, shell: Shell) -> bool:
    return shutil.which(step.command) is not None


@act.register
def _(step: steps.Tossed, shell: Shell) -> trial.Worked | None:
    return trial.for_worker(step.ticket, step.picked, step.checkout)


@act.register
def _(step: steps.Stdin, shell: Shell) -> str:
    return sys.stdin.read()


@act.register
def _(step: steps.Terminal, shell: Shell) -> tuple[int, int] | None:
    if not sys.stdout.isatty():
        return None
    try:
        return tuple(os.get_terminal_size(sys.stdout.fileno()))
    except OSError:
        return 0, 0


@act.register
def _(step: steps.Wait, shell: Shell) -> None:
    # Read before it is said, so a check that heard it can move its clock past it.
    deadline = shell.clock.now() + step.seconds
    landing.say(step.line)
    shell.clock.wait_until(deadline, what=step.what)


@act.register
def _(step: steps.Now, shell: Shell) -> str:
    return datetime.fromtimestamp(shell.clock.now(), UTC).isoformat(timespec="seconds")


@act.register
def _(step: steps.HistoryOf, shell: Shell) -> tracker.Repo:
    return ticket_files.git_at(step.top)


@act.register
def _(step: steps.PullRequests, shell: Shell) -> landing.Landed:
    histories = {name: ticket_files.git_at(Path(top)) for name, top in step.tops.items()}
    return landing.on_github(step.slug, step.tickets, step.repos, step.unmerged, histories, landing.Gh(step.tops), landing.say)


@act.register
def _(step: steps.Staged, shell: Shell) -> tuple[str, list[Path]]:
    files = staged_files(shell.aside)
    digest = hashlib.sha256(b"".join(one.read_bytes() for one in files)).hexdigest()
    if step.setup:
        files.append(shell.aside / "setup")
        files[-1].write_text(f"{step.setup}\n")
    return digest, files


@act.register
def _(step: steps.BareRepo, shell: Shell) -> bool:
    echo("make", f"{step.host}:{step.at}")
    try:
        on_host.bare_repo(step.host, step.top, step.at)
    except SystemExit as failed:
        landing.say(str(failed))
        return False
    return True


@act.register
def _(step: steps.DrawBoard, shell: Shell) -> None:
    """Renders the board in the background, which nothing here waits on: a landing is done once its
    ticket file is, and a watcher of the board re-renders on that file anyway. One render at a
    time, so a second landing's render reads the tracker after the first one's. The lock is taken
    here where it is free and handed to the render, so it is held from before this returns until
    the render ends. `board` is on PATH beside `dispatch`, as diffview is."""
    tickets, state = str(step.here.tickets), step.here.state
    state.mkdir(parents=True, exist_ok=True)
    echo("board", tickets, "--no-watch", "--no-open")
    landing.say(f"the board renders in the background; {state / 'board.log'} says how it went")
    with open(state / "board.lock", "a") as lock, open(state / "board.log", "a") as log:
        with contextlib.suppress(BlockingIOError):  # held by an earlier render, which the one below waits for
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        subprocess.Popen(outliving(["bash", "-c", 'flock "$1" && shift && exec "$@"', "_", str(lock.fileno()),
                                    "board", tickets, "--no-watch", "--no-open"]),
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log, pass_fds=(lock.fileno(),), start_new_session=True)


@act.register
def _(step: steps.Become, shell: Shell) -> None:
    sys.stdout.flush()
    os.environ.pop(step.without, None)
    os.execvp(step.command[0], step.command)


def echo(*command: str) -> None:
    print("+ " + " ".join(command), file=sys.stderr, flush=True)


@contextlib.contextmanager
def locked(record: Path) -> Iterator[None]:
    record.parent.mkdir(parents=True, exist_ok=True)
    with open(f"{record}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def staged_files(aside: Path) -> list[Path]:
    """What `steps.stage` copies to a host's scratch dir, no reader of a ticket file among them. The base
    harnesses' adapters go with the module they keep a session's mail in, as an archive in <aside>, whose bytes depend on their contents alone, as
    their digest is the host's stamp."""
    def plain(member: tarfile.TarInfo) -> tarfile.TarInfo | None:
        name = os.path.basename(member.name)
        if name in ("__pycache__", "fixtures") or name.startswith("test_"):
            return None
        mode = 0o755 if member.isdir() or member.mode & 0o100 else 0o644
        return member.replace(mtime=0, mode=mode, uid=0, gid=0, uname="", gname="", deep=False)

    # dereference: a checkout may link them in.
    with tarfile.open(aside / "adapters.tar", "w", dereference=True) as archive:
        archive.add(ADAPTERS, "adapters", filter=plain)
        archive.add(UNFINISHED, "unfinished/unfinished.py", filter=plain)
    return [SKILL / "dispatch-ctl", SKILL / "start-numbers", UNFINISHED, SKILL / "run-worker.sh", SKILL / "worker-prompt.md", SKILL.parent / "model-runs" / "model-runs",
            SKILL.parent / "tracker" / "pre-commit", SKILL.parents[1] / "bin" / "job", SKILL.parents[1] / "bin" / "room", aside / "adapters.tar"]


# ---- ps --follow -------------------------------------------------------------


@act.register
def follow(step: steps.Follow, shell: Shell) -> None:
    """A dispatch-ps --follow connection per host, the table redrawn as each host's frame arrives and
    every second. The host list is reread every 30s. Ends on Ctrl-C."""
    clock, fleet = shell.clock, Fleet(step.caller, shell.clock)
    targets, rows, _ = perform(steps.fleet_hosts(step.caller), shell)

    def stop(*_: object) -> None:
        raise SystemExit(0)

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    try:
        fleet.follow(targets, rows)
        sys.stdout.write("\033[H\033[2J")
        shown, asked = None, clock.now()
        while True:
            fleet.arrived.clear()
            now = clock.now()
            if now - asked >= 30:
                # A failed read keeps the hosts there rather than ending the follow; a line it said
                # would land in the table.
                with contextlib.suppress(steps.Died):
                    targets, rows, _ = perform(steps.fleet_hosts(step.caller, quiet=True), shell)
                fleet.follow(targets, rows)
                asked = now
            cols, lines = size(act(steps.Terminal(), shell), step.caller.env)
            drawing = following(rows, targets, fleet.frames, int(now))
            drawn = fit(table(drawing, cols, step.color), drawing, cols, lines, step.color)
            # Drawn over the last frame, each line cleared to its end, so it does not flicker.
            if drawn != shown:
                sys.stdout.write("\033[H" + drawn.replace("\n", "\033[K\n") + "\033[K\033[J")
                sys.stdout.flush()
            shown = drawn
            clock.wait_until(int(now) + 1, fleet.arrived, "redraw")
    finally:
        fleet.follow([], [])


@dataclass
class Fleet:
    """The hosts followed. A host's latest frame is `frames[host]`, stamped with the second it
    arrived, replaced whole so a draw never reads half, and `arrived` set once it is."""

    caller: steps.Caller
    clock: Clock
    frames: dict[str, tuple[int, list[str]]] = field(default_factory=dict)
    arrived: threading.Event = field(default_factory=threading.Event)
    followers: dict[str, Follower] = field(default_factory=dict)

    def follow(self, targets: Sequence[str], rows: Sequence[str]) -> None:
        left, joined = fleet_change(rows, targets, list(self.followers))
        for host in left:
            self.followers.pop(host).stop()
            self.frames.pop(host, None)
        for host in joined:
            self.followers[host] = Follower(host, self)


class Follower:
    """One host's connection, opened again with backoff each time it drops."""

    def __init__(self, host: str, fleet: Fleet) -> None:
        self.host, self.fleet = host, fleet
        self.stopped = threading.Event()
        self.connection: subprocess.Popen | None = None
        threading.Thread(target=self.follow, daemon=True).start()

    def follow(self) -> None:
        clock, delay = self.fleet.clock, None
        asking = steps.look(self.fleet.caller.me, self.host, "bash", "-s", steps.STATE_ROOT, "--follow")
        while not self.stopped.is_set():
            opened = clock.now()
            with open(SKILL / "dispatch-ps") as script:
                self.connection = subprocess.Popen(asking.command, stdin=script, stdout=subprocess.PIPE, **AS_TEXT)
            kept: list[str] = []
            for line in self.connection.stdout or ():
                line = line.rstrip("\n")
                if line == "":
                    self.publish([f"{self.host}\t{one}" for one in kept])
                    kept = []
                elif line != ".":
                    kept.append(line)
            rc, ended = self.connection.wait(), clock.now()
            if self.stopped.is_set():
                return
            self.publish([unanswered(self.host, rc)])
            delay = backoff(delay, ended - opened)
            if clock.wait_until(ended + delay, self.stopped, f"backoff {self.host}"):
                return

    def publish(self, rows: list[str]) -> None:
        self.fleet.frames[self.host] = (int(self.fleet.clock.now()), rows)
        self.fleet.arrived.set()

    def stop(self) -> None:
        self.stopped.set()
        if self.connection and self.connection.poll() is None:
            self.connection.kill()
            self.connection.wait()


def leave_environment() -> None:
    """`uv run --script` names this script's environment in VIRTUAL_ENV and puts it first on PATH, where
    a setup line run on this machine, and every pane of a tmux server a spawn starts here, would take
    it for the project's."""
    if made := os.environ.pop("VIRTUAL_ENV", ""):
        os.environ["PATH"] = os.pathsep.join(at for at in os.environ["PATH"].split(os.pathsep) if at != f"{made}/bin")


if __name__ == "__main__":
    leave_environment()
    sys.exit(main(sys.argv[1:]))
