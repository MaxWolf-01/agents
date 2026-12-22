#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro", "pyyaml"]
# ///
"""The orchestrator's side of dispatch and its one door to the worker hosts. Run
it on the branch ticket branches cut from and merge back into: a parent
ticket's, or the trunk. A ticket's branch is ticket/<slug> in the code repo,
in the agent repo at `agent/`, and in each listed repo its `repos:` names
(`tracker repos --help`).

claim <slug>    writes `claimed`, committed in the agent repo. Exit 1: already
                claimed, or the tracker refused (rule printed).
prompt <slug> < <file>
                stores stdin as the message of the ticket's next spawn or
                resume, staged under the ticket's context as it stands then;
                a resume sends it alone, flagged when that context changed.
ctl [--host <host>] [--account <name>] [--needs <capability>]...
    [--setup-cmd <cmd>] <dispatch-ctl args>
                runs dispatch-ctl on a worker host (`dispatch ctl --help`).
                With no --host, a spawn goes where `hosts place`
                puts it, on --account (DISPATCH_ACCOUNT, else personal)
                with each --needs. Spawn and resume wait for a free slot.
                Later commands find the host from the ticket's run.
                `probe` with no --host first retires the run of each
                ticket done or out of the tracker whose work merged, then
                asks every host this branch has a run on.
                --setup-cmd replaces the line each new worktree there runs
                first (default `make install`, under `nix develop -c` with a
                flake.nix). `resume` fetches the round and imports its report
                first (`tracker import`), then claims a ticket in `review`
                again; `cleanup` forgets the run. Exit 1: the ticket needs the
                user, has no message, or the host could not be staged (named).
wait <slug> [--stall SECS] [--deadline SECS]
                prints the run's probe line once it ends. Exit 0 exited; 1
                gone, or the host unreachable for two minutes; 2 worklog
                silent for --stall; 5 --deadline passed. The worker runs on.
fetch <slug>    brings every ticket/<slug> branch of the run here. Exit 1,
                none moved: one is missing or drops a local commit.
push            pushes this branch, and each run's listed bases, to every host
                with a run of it. Exit 1: a host refused (named); the rest
                have it.
review <slug> [--merge [--verify <cmd>]]
                lands the round (`tracker land --help` says what it gives the
                ticket), a squashed or rebased PR read from GitHub first, then
                renders agent/diffviews/<slug>.html; a `done` retires the run.
                An unmerged branch leaves the ticket in `review`, waiting for a
                ruling; a merged one is found by its --no-ff merge commit.
                --merge first lands unmerged branches through `mq`: here
                (<cmd> checks), on a listed repo's local base without `gh:`
                PR (repos.toml's `check`). Exit 1: a conflict or red check
                (repos merged named), a ticket not in review, no such base,
                a page in the way (named), an unread PR or one missing a
                commit, a tracker refusal, an unretired run.
accept <slug> [--verify <cmd>]
                a childless ticket merges as with `review --merge` and must
                land `done`; a parent and its children in `review` get `done`,
                one commit, squashed or rebased PRs read as `review` does.
                Exit 1: as for review, or an unmerged parent.
ps [--color] [--follow]
                every worker on every host, as a table; --follow redraws it
                as the hosts change, until Ctrl-C. Exit 1: a host or a
                scratch dir unread.
attach <worker> a worker's tmux pane; Ctrl-C in it stops the run, resumably.
peek <worker> [lines]
                the last lines of a worker's pane, 100 by default.
<worker> is a slug or a session name; one held twice lists the forms to type.

Env: DISPATCH_PERMISSION_MODE and DISPATCH_EFFORT reach the worker;
DISPATCH_RUNNER is a runner file here that a spawn or resume runs the worker
on (`dispatch ctl --help`).
"""

from __future__ import annotations

import contextlib
import fcntl
import functools
import hashlib
import io
import json
import os
import pwd
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TypeVar

T = TypeVar("T")
# Where the scripts it stages are: beside this file as it was named, a link to it included.
SKILL = Path(os.path.abspath(__file__)).parent
sys.path.insert(0, str(SKILL.parent / "tracker"))

import landing  # noqa: E402  what a round landed as, decided over the tickets and the repos' history
import tracker  # noqa: E402  the only reader and writer of ticket files; it runs here, never on a host

# Every host's scratch dirs, relative to its home, as ssh and scp resolve it.
STATE_ROOT = ".local/state/dispatch"
TRACKER = SKILL.parent / "tracker" / "tracker.py"
# A fetch or a cleanup pulls the host's model-runs log lines here (`model-runs --help`).
MODEL_RUNS = SKILL.parent / "model-runs" / "model-runs"
# Every merge into a branch here goes through it (`mq --help`).
MQ = SKILL.parent / "mq" / "mq.py"
CONFLICT, RED = 3, 4  # mq's exits for a branch that does not merge, and for a check that failed
CTL = SKILL / "dispatch-ctl"
ADAPTERS = SKILL.parents[1] / "adapters"
# The files `stage` copies to a host's scratch dir as they are here; `staged_files` adds the adapters.
STAGED = (CTL, SKILL / "run-worker.sh", SKILL / "worker-prompt.md", MODEL_RUNS, SKILL.parent / "tracker" / "pre-commit")
# This machine, as the run record and the placer name a host. Commands for it run here rather than
# over ssh, and its ticket branches are cut from the checkouts here rather than pushed to bare repos.
SELF = f"{pwd.getpwuid(os.getuid()).pw_name}@{os.uname().nodename}"
# The keepalive drops a dead connection in ~30s, so `wait` retries rather than hangs; BatchMode,
# since `ps` asks its hosts at once in the background, where a passphrase prompt would have no
# terminal of its own.
SSH_OPTIONS = ("-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=2")
SSH_LOST = 255  # ssh's own exit, a lost connection
# A read that carries a worklog's last line, which holds whatever bytes the worker wrote.
WORKLOG_TEXT = {"text": True, "errors": "replace"}
FULL = 3  # dispatch-ctl's exit for a machine with every slot held


def main(argv: Sequence[str]) -> int:
    sys.stdout.reconfigure(line_buffering=True)
    command, args = (argv[0] if argv else ""), list(argv[1:])
    clock = FileClock(os.environ["DISPATCH_CLOCK"]) if os.environ.get("DISPATCH_CLOCK") else CLOCK
    commands: dict[str, Callable[[list[str]], int]] = {
        "claim": claim, "push": push, "prompt": prompt, "ctl": functools.partial(ctl, clock=clock),
        "wait": functools.partial(wait, clock=clock), "fetch": fetch, "review": review, "accept": accept,
        "ps": functools.partial(ps, clock=clock), "attach": attach, "peek": peek}
    if command in ("", "-h", "--help"):
        print(__doc__.strip())
        return 0
    if command not in commands:
        print(f"dispatch: unknown command: {command}", file=sys.stderr)
        return 1
    try:
        if command in ("claim", "prompt", "wait", "fetch", "review", "accept") and not args:
            raise Died(f"{command} takes a ticket's slug")
        return commands[command](args)
    except Died as died:
        died.tell()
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


class Died(Exception):
    """A command stopping, with what it says on stderr; nothing where the line above said it."""

    def __init__(self, said: str = "") -> None:
        super().__init__(said)
        self.said = said

    def tell(self) -> None:
        if self.said:
            say(self.said)


say = landing.say


# ---- the commands ----------------------------------------------------------


def claim(args: list[str]) -> int:
    slug = args[0]
    locate()
    ticket = one_ticket(tracked(slug), slug)
    # Refused here, since `tracker set` accepts the status a ticket already has.
    if ticket["status"] == "claimed":
        raise Died(f"{slug} is already claimed; a claim is taken from the frontier")
    if not tracker_ran("set", slug, "status=claimed", "--message", f"claim {slug}"):
        raise Died()
    return 0


def prompt(args: list[str]) -> int:
    """Kept here until a spawn or resume carries it to the host."""
    here = locate()
    here.prompts.mkdir(parents=True, exist_ok=True)
    (here.prompts / f"prompt-{args[0]}.md").write_text(sys.stdin.read())
    return 0


def push(args: list[str]) -> int:
    """This branch of both repos, and each run's listed bases, to every host with a run of it; a
    host that fails stops none of the others."""
    here = locate()
    hosts = hosts_used(here)
    if not hosts:
        print(f"no run recorded for {here.base}: no host holds it yet")
        return 0
    ok = True
    for host in hosts:
        ok &= push_to(here, host)
        for slug in runs_on(here, host):
            if not (here.tickets / f"{slug}.md").is_file():  # retired
                continue
            try:  # one unreadable ticket stops no other
                ticket = one_ticket(tracked(slug), slug)
                ok &= push_listed(here, host, ticket_listed(here, ticket))
            except Died as died:
                died.tell()
                ok = False
    return 0 if ok else 1


def ctl(args: list[str], clock: Clock) -> int:
    if args[:1] in ([], ["-h"], ["--help"]):
        os.execvp("bash", ["bash", str(CTL), "--help"])
    # Absolute before locate moves to the worktree root.
    runner = os.path.realpath(os.environ["DISPATCH_RUNNER"]) if os.environ.get("DISPATCH_RUNNER") else ""
    host, setup, account, needs, flagged = "", "", os.environ.get("DISPATCH_ACCOUNT") or "personal", [], False
    while args:
        flag, value = args[0], (args[1] if len(args) > 1 else "")
        if flag == "--host":
            if not value:
                raise Died("--host takes user@host")
            host = value
        elif flag == "--account":
            if not value:
                raise Died("--account takes the account a record names")
            account, flagged = value, True
        elif flag == "--needs":
            if not value:
                raise Died("--needs takes a capability a host offers (`hosts`)")
            needs += ["--needs", value]
            flagged = True
        elif flag == "--setup-cmd":
            if not value:
                raise Died("--setup-cmd takes the project's setup line")
            setup = value
        else:
            break
        args = args[2:]
    sub = args[0] if args else ""
    slugged = sub in ("spawn", "wait", "stop", "resume", "log", "cleanup")
    if slugged and len(args) < 2:
        raise Died(f"{sub} takes a ticket's slug")
    name = args[1] if slugged else ""
    here = locate()
    if sub in ("spawn", "resume"):
        if len(args) < 3 or not args[2] or args[2].startswith("-"):
            raise Died(f"{sub} takes the model right after the slug: dispatch ctl {sub} {name} <model>")
        # Refused here, as the host reads no ticket.
        if one_ticket(tracked(name), name)["needs-user"]:
            raise Died(f"{name} needs the user in the loop: it is worked with them, never handed to a worker")
        # Before anything is staged or recorded, so a mistyped path leaves the host as it was.
        if runner and not os.path.isfile(runner):
            raise Died(f"DISPATCH_RUNNER={runner} is not a file")
    if not host and name:
        host = host_of(here, name)
    placing = not host and sub == "spawn"
    if not host and sub == "probe":
        return probe_all(here)
    if not host and not placing:
        raise Died(f"no run of {name or sub} recorded here; --host names the host to run this on")
    if flagged and not placing:
        raise Died(f"--account and --needs place a spawn, and {name or sub} goes to {host}: pass them to a spawn with no run recorded and no --host")
    if placing and not shutil.which("hosts"):
        raise Died(f"no `hosts` here to place {name} from; --host names the host to run it on")
    if host == "local":
        raise Died(f"--host takes this machine by its name, {SELF}, as it takes any other")
    if sub == "spawn":
        return spawn(here, host, (account, needs) if placing else None, setup, runner, args, clock)
    if sub == "resume":
        return resume(here, host, setup, runner, args, clock)
    if sub == "cleanup":
        # Staged, so a host that lost its scratch dir with the run can still forget it.
        stage(here, host, setup)
        if rc := forward(here, host, args):
            return rc
        pull_runs(host)
        forget_run(here, name)
        return 0
    return forward(here, host, args)


def spawn(here: Here, host: str, placed: tuple[str, list[str]] | None, setup: str, runner: str, args: list[str],
          clock: Clock) -> int:
    """The ticket's branches cut from this branch's current tip, pushed to a remote host, its round
    carried there and its worker started: on <host>, or where `hosts place` puts it on <placed>'s
    account and needs."""
    name = args[1]

    def on(candidate: str) -> int:
        if placed:
            say(f"placing {name} on {candidate}")
        stage(here, candidate, setup)
        if not push_to(here, candidate):
            raise Died(f"{name} is not spawned: {candidate} did not take this branch's tip, as the lines above say")
        listed = ticket_listed(here, one_ticket(tracked(name), name))
        repos, listed_prompt = spawn_repos(here, candidate, name, listed)
        if not (is_here(candidate) or (bare_repos(here, candidate, listed) and push_listed(here, candidate, listed))):
            raise Died(f"{name} is not spawned: {candidate} did not take the base of a listed repo, as the lines above say")
        if not push_branches(here, candidate, name, listed):
            raise Died(f"{name} is not spawned: {candidate} did not take its ticket branches, as the lines above say")
        record_run(here, name, candidate)
        rc = carried(here, candidate, "spawn", name, listed_prompt, runner, [*args, *repos])
        if rc == FULL and placed:  # nothing started there, so the run's record must not send a later command to it
            forget_run(here, name)
        return rc

    where = f"any machine {name} may go to" if placed else f"the machine of {host}"
    return in_a_slot(where, (lambda: place_spawn(name, *placed)) if placed else (lambda: [host]), on, clock)


def resume(here: Here, host: str, setup: str, runner: str, args: list[str], clock: Clock) -> int:
    """The run's conversation on the message: the last round fetched and its report imported
    before the worker can replace it, so the context staged carries it, and a ticket in `review`
    claimed again."""
    name = args[1]
    stage(here, host, setup)
    try:
        fetch_round(here, host, one_ticket(tracked(name), name))
    except Died as died:
        died.tell()
        raise Died(f"fetching {name}'s round from {host} failed, so it was not resumed")
    if not tracker_ran("import", name):
        raise Died(f"the tracker refused {name}'s report, so it was not resumed; the lines above say why")
    # Before anything below can fail, so the ticket never reads as waiting in `review`.
    if one_ticket(tracked(name), name)["status"] == "review" and \
            not tracker_ran("set", name, "status=claimed", "--message", f"claim {name}"):
        raise Died()
    return in_a_slot(f"the machine of {host}", lambda: [host],
                     lambda candidate: carried(here, candidate, "resume", name, "", runner, args), clock)


SLOT_WAIT = 60  # seconds between two rounds of asking machines that were all full


def in_a_slot(where: str, candidates: Callable[[], list[str]], attempt: Callable[[str], int],
              clock: Clock) -> int:
    """<attempt> on each candidate until one is not a machine full (exit 3); once every one is, the
    candidates are asked again SLOT_WAIT seconds later on <clock>."""
    while True:
        for candidate in candidates():
            if (rc := attempt(candidate)) != FULL:
                return rc
        # Read before it is said, so a check that heard it can move its clock past it.
        deadline = clock.now() + SLOT_WAIT
        say(f"no slot free on {where}; looking again in {SLOT_WAIT}s")
        clock.wait_until(deadline, what="slot")


def carried(here: Here, host: str, sub: str, name: str, listed_prompt: str, runner: str, args: list[str]) -> int:
    """The round's prompt, context and runner copied to <host> and `dispatch-ctl <args>` run on them;
    once it starts, its context is the one the next round's is compared with."""
    scratch = scratch_dir(here, host)
    message = here.prompts / f"prompt-{name}.md"
    if not message.is_file():
        raise Died(f"no message for {name} here; write one: dispatch prompt {name} < <file>")
    env = [f"DISPATCH_HARNESS={harness_of(args[2])}"]
    if sub == "resume":
        # The one no model names, which a run recorded without its base harness ran on.
        env.append(f"DISPATCH_DEFAULT_HARNESS={harness_of('')}")
    files = compose_round(here, sub, name, message, listed_prompt)
    if files is None:
        raise Died(f"could not assemble {name}'s prompt; `tracker context {name}` says why")
    copy_to(host, scratch, files)
    if runner:
        # Copied as runner-<slug>, so it can replace no scratch-dir file (the manifest, say) and no
        # other ticket's runner; dispatch-ctl gets the name and finds it beside itself.
        with tempfile.TemporaryDirectory() as aside:
            copy = Path(aside) / f"runner-{name}"
            shutil.copy(runner, copy)
            copy_to(host, scratch, [copy])
        env.append(f"DISPATCH_RUNNER=runner-{name}")
    if rc := forward(here, host, args, env):
        return rc
    rounds = here.prompts / "round"
    (rounds / f"ticket-{name}.next").replace(rounds / f"ticket-{name}.md")
    return 0


def harness_of(model: str) -> str:
    """The base harness <model> runs on."""
    said = subprocess.run([str(ADAPTERS / "runs-on"), model], stdout=subprocess.PIPE, text=True)
    if said.returncode != 0:
        raise Died(f"adapters/runs-on did not name the base harness of {model}")
    return said.stdout.strip()


def forward(here: Here, host: str, args: list[str], env: Sequence[str] = ()) -> int:
    """`dispatch-ctl <args>` on <host>, with the worker's settings set here; unset, the host's
    default holds. Exit 3 is that machine with every slot held."""
    settings = [f"{key}={os.environ[key]}" for key in ("DISPATCH_PERMISSION_MODE", "DISPATCH_EFFORT") if os.environ.get(key)]
    return on_host(host, "env", *settings, *env, "bash", f"{scratch_dir(here, host)}/dispatch-ctl", *args, shown=True).returncode


def place_spawn(name: str, account: str, needs: list[str]) -> list[str]:
    """The user@hosts `hosts place` names for this spawn, best first; none while each is full or down."""
    placed = subprocess.run(["hosts", "place", account, *needs], stdout=subprocess.PIPE, text=True)
    if placed.returncode == 0:
        return [line.split("\t")[0] for line in placed.stdout.splitlines()]
    if placed.returncode == 3:
        return []
    if placed.returncode == 1:
        raise Died(f"no worker host could ever take {name}; `hosts place` says why above")
    raise Died(f"`hosts place` failed, so no host was chosen for {name}")


def wait(args: list[str], clock: Clock) -> int:
    here = locate()
    host = ticket_host(here, args[0])
    for attempt in range(1, 9):
        rc = on_host(host, "bash", f"{scratch_dir(here, host)}/dispatch-ctl", "wait", *args).returncode
        if rc != SSH_LOST:  # a lost connection is retried for two minutes
            return rc
        deadline = clock.now() + 15
        say(f"no connection to {host} (attempt {attempt} of 8); retrying in 15s")
        clock.wait_until(deadline, what="retry")
    raise Died(f"{host} unreachable for two minutes; probe it when it is back and arm a new wait")


def fetch(args: list[str]) -> int:
    here = locate()
    ticket = one_ticket(tracked(args[0]), args[0])
    fetch_round(here, ticket_host(here, args[0]), ticket)
    return 0


def review(args: list[str]) -> int:
    slug, rest = args[0], args[1:]
    if rest not in ([], ["--merge"]) and rest[:2] != ["--merge", "--verify"]:
        raise Died("review takes --merge, then --verify <cmd>, after the slug, or nothing")
    verify = rest[2] if len(rest) > 2 else ""
    if rest[:2] == ["--merge", "--verify"] and not verify:
        raise Died("--verify takes the command that checks a merge")
    here = locate()
    read = tracked(slug)
    listed = Listed(here, one_ticket(read, slug)["parent"])
    if rest:
        merge_ticket(here, read, slug, verify, listed)
    return landed_round(here, read, slug, ["land", slug, *rest[:1]], "review", listed)


def accept(args: list[str]) -> int:
    """`tracker accept` on the ticket, then retires its trees and each child's run. A childless
    ticket goes through `merge_ticket` and `landed_round`; a parent's squashed or rebased PRs are
    recorded first (`land_on_github`)."""
    slug, rest = args[0], args[1:]
    if rest and rest[0] != "--verify":
        raise Died("accept takes --verify <cmd> after the slug, or nothing")
    verify = rest[1] if len(rest) > 1 else ""
    if rest and not verify:
        raise Died("--verify takes the command that checks a merge")
    here = locate()
    read = tracked()
    parent = one_ticket(read, slug)["parent"]
    listed = Listed(here, parent)
    if not [one for one in read["tickets"] if one["parent"] == slug]:
        merge_ticket(here, read, slug, verify, listed)
        return landed_round(here, read, slug, ["accept", slug], "accept", listed)
    named = any(one["repos"] for one in read["tickets"] if slug in (one["slug"], one["parent"]))
    if named:
        unmerged = [name for name, repo in listed.repos().items()
                    if (own := tip_of(repo.top, f"refs/heads/{slug}")) and not is_merged(repo, own)]
        if unmerged:
            land_on_github(here, read, slug, unmerged, listed)
    # Each child's listed branches merged into this ticket's branch, where retire checks them.
    listed = Listed(here, slug)
    if named:
        listed.repos()
    said = tracker_said("accept", slug, shown=True)
    if said is None:
        raise Died()
    retire_trees()
    draw_board(here)
    # Each child's run is recorded under the parent's branch.
    ok = True
    for child in (one for one in json.loads(said)["tickets"] if one["slug"] != slug):
        try:
            ok &= retire(replace(here, base=slug), child["slug"], child["repos"], listed)
        except Died as died:
            died.tell()
            ok = False
    return 0 if ok else 1


# ---- where a command runs --------------------------------------------------


@dataclass(frozen=True)
class Here:
    """The checkout a command runs in: the code repo's root and the branch it has out, the
    tracker's root, and the agent repo and its branch; the project's name and its dispatch state."""

    root: Path
    base: str
    tickets: Path
    agent: Path
    agent_base: str
    repo: str
    state: Path  # the run record and the staged messages, beside the history

    @property
    def runs(self) -> Path:
        return self.state / "runs"

    @property
    def prompts(self) -> Path:
        return self.state / "prompts" / self.base

    @property
    def diffviews(self) -> Path:
        return self.agent / "diffviews"


def locate() -> Here:
    """The repos, branches and paths every command works with, from the checkout it runs in, which
    becomes the working directory the tracker reads from."""
    top = git_out(Path.cwd(), "rev-parse", "--show-toplevel")
    if top is None:
        raise Died("not in a git worktree")
    root = Path(top)
    os.chdir(root)
    base = git_out(root, "branch", "--show-current") or ""
    if not base:
        raise Died("detached HEAD; run this on the branch the ticket branches cut from")
    said = tracker_said("root")
    if said is None:
        raise Died()
    tickets = Path(said.strip())
    agent = tickets.parent
    if git_out(agent, "rev-parse", "--show-toplevel") != str(agent):
        raise Died(f"{agent} is no git repo of its own, so this project is not two repos yet; /mx:project-setup splits it out")
    # The agent repo's base is the branch its main checkout has out, where ticket files are written.
    agent_base = git_out(agent, "branch", "--show-current") or ""
    if not agent_base:
        raise Died(f"{agent} is on a detached HEAD; ticket files are written on the branch it has out")
    gitdir = os.path.realpath(git_out(root, "rev-parse", "--git-common-dir") or ".git")
    # The repo's name, off <repo>/.git in a checkout or <repo>.git in a bare repo.
    here = Here(root, base, tickets, agent, agent_base, os.path.basename(gitdir.removesuffix(".git").rstrip("/")),
                Path(gitdir) / "dispatch")
    adopt_local(here.runs)
    return here


def is_here(host: str) -> bool:
    return host == SELF


def scratch_dir(here: Here, host: str) -> str:
    """One per repo and branch, so a dispatcher on another branch, maybe on another plugin version,
    never replaces the scripts this one's workers run."""
    at = f"{STATE_ROOT}/{here.repo}-{here.base}"
    return f"{Path.home()}/{at}" if is_here(host) else at


# ---- the tracker -----------------------------------------------------------


def tracker_said(*args: str, shown: bool = False) -> str | None:
    """What the tracker prints for `args`, run in this process; None where it refused, which it said.
    `shown` is for a write, and says it first."""
    if shown:
        echo(str(TRACKER), *args)
    out = io.StringIO()
    with tracker_turn() if shown else contextlib.nullcontext(), contextlib.redirect_stdout(out):
        rc = tracker.cli(args)
    return out.getvalue() if rc == 0 else None


def tracker_turn() -> contextlib.AbstractContextManager[None]:
    """Held for one tracker write: two dispatches at once commit in the agent repo's one checkout, where
    git refuses a commit made during another."""
    common = git_out(Path.cwd(), "rev-parse", "--path-format=absolute", "--git-common-dir") or ".git"
    return locked(Path(common) / "dispatch" / "tracker")


def tracker_ran(*args: str) -> bool:
    """A tracker write, said before it runs, its output shown as it prints it."""
    said = tracker_said(*args, shown=True)
    if said:
        sys.stdout.write(said)
    return said is not None


def tracked(slug: str = "") -> dict:
    """`tracker data` of the ticket, or of every ticket."""
    said = tracker_said("data", *([slug] if slug else []))
    if said is None:
        raise Died()
    return json.loads(said)


def one_ticket(read: dict, slug: str) -> dict:
    found = next((one for one in read["tickets"] if one["slug"] == slug), None)
    if found is None:
        raise Died(f"no ticket {slug} in the tracker at {read['root']}")
    return found


def retire_trees() -> None:
    """`tracker retire` after a committed `done`; a refusal is said, and the `done` stands."""
    if not tracker_ran("retire"):
        say("the done is committed, and `tracker retire` refused; run it again once that is fixed")


# ---- the repos -------------------------------------------------------------


@dataclass(frozen=True)
class Repo:
    """A repo a round lands in, by its checkout, and the branches its ticket branch merges into:
    a listed repo's are local and origin's trunk where both exist, as a local merge lands on one
    and a PR's on the other."""

    top: Path
    onto: tuple[str, ...]
    into: str  # the local branch a merge made here lands on
    check: str = ""  # what that merge has to pass, as the repo list names it


@dataclass
class Listed:
    """The repos `tracker repos` lists, read on first use, each based on the parent ticket's
    branch where it has one, else on its trunk."""

    here: Here
    parent: str | None
    read: dict[str, Repo] | None = field(default=None, repr=False)

    def repos(self) -> dict[str, Repo]:
        if self.read is None:
            said = tracker_said("repos")
            if said is None:
                raise Died()
            self.read = {}
            for line in said.splitlines():
                name, path, integration, check = line.split("\t")
                top = Path(path)
                if self.parent and git_ok(top, "rev-parse", "-q", "--verify", f"refs/heads/{self.parent}"):
                    self.read[name] = Repo(top, (self.parent,), self.parent, check)
                    continue
                onto = tuple(ref for ref in (integration, f"origin/{integration}")
                             if git_ok(top, "rev-parse", "-q", "--verify", f"{ref}^{{commit}}"))
                self.read[name] = Repo(top, onto, integration, check)
        return self.read

    def loaded(self) -> dict[str, Repo]:
        """The repos read so far: none where nothing asked for them."""
        return self.read or {}

    def all(self) -> dict[str, Repo]:
        """Every repo a round may land in, the code and agent repos first, the listed ones as read so far."""
        return {"code": Repo(self.here.root, (self.here.base,), self.here.base),
                "agent": Repo(self.here.agent, (self.here.agent_base,), self.here.agent_base), **self.loaded()}

    def tops(self) -> dict[str, str]:
        return {name: str(repo.top) for name, repo in self.all().items()}

    def history(self) -> landing.Git:
        return landing.Git(self.tops())


@dataclass(frozen=True)
class TicketRepos:
    """The listed repos a ticket's `repos:` names, and the ref each ticket branch cuts from: of local
    and origin's trunk, the one ahead, the local one where they have diverged."""

    names: tuple[str, ...]
    cut_from: dict[str, str]
    listed: Listed


def ticket_listed(here: Here, ticket: dict) -> TicketRepos:
    """The list is read only where the ticket names a repo."""
    listed = Listed(here, ticket["parent"])
    if not ticket["repos"]:
        return TicketRepos((), {}, listed)
    cut_from = {}
    for name in ticket["repos"]:
        if name not in listed.repos():
            raise Died(f"{ticket['slug']}'s repos: names {name}, which `tracker repos` does not list")
        repo = listed.repos()[name]
        cut_from[name] = repo.onto[0] if repo.onto else ""
        if len(repo.onto) > 1 and git_ok(repo.top, "merge-base", "--is-ancestor", repo.onto[0], repo.onto[1]):
            cut_from[name] = repo.onto[1]
    return TicketRepos(tuple(ticket["repos"]), cut_from, listed)


def remote_of(here: Here, repo: str, host: str) -> str:
    """The remote for <host> in a repo here. A listed repo's carries the project's name, since that
    repo may be another project's code repo with a remote of its own for the host."""
    remote = re.sub(r"[@.]", "-", host)
    return remote if repo in ("code", "agent") else f"{remote}-{here.repo}"


def is_merged(repo: Repo, tip: str) -> bool:
    """Whether <tip> has merged into one of the branches its repo's ticket branch merges into."""
    return any(git_ok(repo.top, "merge-base", "--is-ancestor", tip, onto) for onto in repo.onto)


def landed(name: str, repo: Repo, tip: str) -> bool:
    return landing.landed(name, tip, repo.onto, landing.Git({name: str(repo.top)}))


# ---- git -------------------------------------------------------------------


def git_out(top: Path, *args: str) -> str | None:
    """A git read's output, stripped; None where it failed."""
    said = subprocess.run(["git", "-C", str(top), *args], capture_output=True, text=True)
    return said.stdout.strip() if said.returncode == 0 else None


def git_ok(top: Path, *args: str) -> bool:
    return subprocess.run(["git", "-C", str(top), *args], capture_output=True).returncode == 0


def tip_of(top: Path, ref: str) -> str | None:
    return git_out(top, "rev-parse", "-q", "--verify", ref) or None


def echo(*command: str) -> None:
    """A command that changes something, said before it runs, so a step can be redone by hand."""
    print("+ " + " ".join(command), file=sys.stderr, flush=True)


def run(*command: str, **options) -> subprocess.CompletedProcess:
    echo(*command)
    sys.stdout.flush()
    return landing.called(command, **options)


# ---- the run record ----------------------------------------------------------
# base TAB slug TAB host, a line per run; the newest line of a slug wins. Locked, as every branch's
# dispatcher writes it.


@contextlib.contextmanager
def locked(record: Path) -> Iterator[None]:
    record.parent.mkdir(parents=True, exist_ok=True)
    with open(f"{record}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def run_lines(record: Path) -> list[tuple[str, str, str]]:
    if not record.is_file():
        return []
    return [(cells[0], cells[1], cells[2]) for line in record.read_text().splitlines() if len(cells := line.split("\t", 2)) == 3]


def record_run(here: Here, name: str, host: str) -> None:
    """Written before the spawn runs, so a failed one still says where to look."""
    with locked(here.runs), here.runs.open("a") as record:
        record.write(f"{here.base}\t{name}\t{host}\n")


def adopt_local(record: Path) -> None:
    """Renames `local` in a run record to this machine's name, which it was recorded under before it
    was named like any other host, so a run started then is still found."""
    if not record.is_file() or "\tlocal\n" not in record.read_text() + "\n":
        return
    with locked(record):
        record.write_text("".join(re.sub(r"\tlocal$", f"\t{SELF}", line) + "\n" for line in record.read_text().splitlines()))


def forget_run(here: Here, name: str) -> None:
    """Drops <name>'s lines for this branch, once its run is cleaned up."""
    if not here.runs.is_file():
        return
    with locked(here.runs):
        kept = [line for line in here.runs.read_text().splitlines() if line.split("\t")[:2] != [here.base, name]]
        aside = here.runs.with_name("runs.tmp")
        aside.write_text("".join(f"{line}\n" for line in kept))
        aside.replace(here.runs)


def host_of(here: Here, name: str) -> str:
    """The host <name> last ran on; empty when it never has."""
    return next((host for base, slug, host in reversed(run_lines(here.runs)) if (base, slug) == (here.base, name)), "")


def runs_on(here: Here, host: str) -> list[str]:
    """Every ticket this branch has a run of there."""
    at = {slug: on for base, slug, on in run_lines(here.runs) if base == here.base}
    return [slug for slug, on in at.items() if on == host]


def hosts_used(here: Here) -> list[str]:
    """Every host this branch has a run on, once each."""
    return list(dict.fromkeys(host for base, _, host in run_lines(here.runs) if base == here.base))


def ticket_host(here: Here, slug: str) -> str:
    host = host_of(here, slug)
    if not host:
        raise Died(f"no run of {slug} recorded here; spawn it: dispatch ctl spawn {slug} <model>")
    return host


# ---- the hosts -------------------------------------------------------------


def on_host(host: str, *command: str, shown: bool = False, **options) -> subprocess.CompletedProcess:
    """A command on a worker host, run here for this machine."""
    if shown:
        echo("on_host", host, *command)
    sys.stdout.flush()
    if is_here(host):
        return subprocess.run(command, **options)
    return subprocess.run(["ssh", *SSH_OPTIONS, host, remote_line(command)], **options)


def remote_line(words: Sequence[str]) -> str:
    """Each word quoted for the remote login shell, which ssh hands one joined line; a leading `=`
    is escaped too, since zsh reads `=ls` as the path of ls."""
    quoted = (shlex.quote(word) for word in words)
    return " ".join("\\" + one if one.startswith("=") else one for one in quoted)


def host_said(host: str, *command: str) -> str | None:
    """A read on a host: its output, or None where it failed."""
    said = on_host(host, *command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    return said.stdout if said.returncode == 0 else None


def copy_to(host: str, into: str, files: Sequence[Path | str]) -> None:
    """Copies through a side directory and a rename, never in place: bash reads a running runner by
    offset, so new bytes under it would run from the middle. The side directory carries this pid, so
    two dispatchers staging one scratch dir never publish each other's files."""
    staging = f"{into}/.staging.{os.getpid()}"
    names = [str(one) for one in files]
    if not (on_host(host, "mkdir", "-p", staging, shown=True).returncode == 0
            and (run("cp", *names, f"{staging}/") if is_here(host) else run("scp", "-q", *names, f"{host}:{staging}/")).returncode == 0
            and all(on_host(host, "mv", f"{staging}/{os.path.basename(one)}", f"{into}/{os.path.basename(one)}", shown=True).returncode == 0
                    for one in names)
            and on_host(host, "rmdir", staging).returncode == 0):
        raise Died(f"copying {', '.join(os.path.basename(one) for one in names)} to {host}:{into} failed")


def staged_files(aside: Path) -> list[Path]:
    """What `stage` copies to a host's scratch dir, no reader of a ticket file among them: STAGED, and
    the base harnesses' adapters as an archive written in <aside>, its bytes theirs alone."""
    def plain(member: tarfile.TarInfo) -> tarfile.TarInfo | None:
        name = os.path.basename(member.name)
        if name in ("__pycache__", "fixtures") or name.startswith("test_"):
            return None
        mode = 0o755 if member.isdir() or member.mode & 0o100 else 0o644
        return member.replace(mtime=0, mode=mode, uid=0, gid=0, uname="", gname="", deep=False)

    # dereference: a checkout may link them in.
    with tarfile.open(aside / "adapters.tar", "w", dereference=True) as archive:
        archive.add(ADAPTERS, "adapters", filter=plain)
    return [*STAGED, aside / "adapters.tar"]


def stage(here: Here, host: str, setup: str) -> None:
    """The git remotes here, then dispatch-ctl and what it runs copied to the host's scratch dir and
    `dispatch-ctl init`, skipped where its `stamp`, their digest, already matches. <setup> is staged
    as `setup`, which every later spawn there runs until another --setup-cmd."""
    scratch = scratch_dir(here, host)
    with tempfile.TemporaryDirectory() as aside:
        staged = staged_files(Path(aside))
        stamp = hashlib.sha256(b"".join(one.read_bytes() for one in staged)).hexdigest()
        if setup:
            (Path(aside) / "setup").write_text(f"{setup}\n")
            staged.append(Path(aside) / "setup")
        # Before the stamp check: the remotes are this machine's, the stamp the host's.
        if not is_here(host):
            remote = remote_of(here, "code", host)
            if not (host_remote(here.root, remote, f"{host}:repos/dispatch/{here.repo}.git")
                    and host_remote(here.agent, remote, f"{host}:repos/dispatch/{here.repo}-agent.git")):
                raise Died(f"staging {host} stopped at its git remotes; the line above says why")
        if (host_said(host, "cat", f"{scratch}/stamp") or "").strip() == stamp:
            # A new --setup-cmd is all a staged host still takes.
            if setup:
                copy_to(host, scratch, [Path(aside) / "setup"])
            return
        # A locked host fails here, before anything is written: its login lands in `/`.
        if on_host(host, "mkdir", "-p", scratch, shown=True).returncode != 0:
            raise Died(f"{host}: {locked_said(host)}" if host_gap(here, host) == 3 else f"cannot reach {host}")
        copy_to(host, scratch, staged)
        # This machine's checkouts are its own; the empty three take a remote host's defaults for its
        # bare repos and worktree dir.
        checkouts = (str(here.root), str(here.root.parent), str(here.agent)) if is_here(host) else ("", "", "")
        if on_host(host, "bash", f"{scratch}/dispatch-ctl", "init", here.repo, here.base, *checkouts, here.agent_base,
                   shown=True).returncode != 0:
            raise Died(f"init on {host} failed")
    # Last, so a staging that broke halfway is redone.
    on_host(host, "tee", f"{scratch}/stamp", input=f"{stamp}\n", stdout=subprocess.DEVNULL, text=True)


def host_remote(top: Path, remote: str, url: str) -> bool:
    """Adds <remote> for <url> in <top> where missing. One at another of the host's dispatch repos
    (the project was renamed) is repointed; one anywhere else is somebody else's, and fails."""
    at = git_out(top, "remote", "get-url", remote)
    if at is None:
        return run("git", "-C", str(top), "remote", "add", remote, url).returncode == 0
    if at == url:
        return True
    if at.startswith(url.split(":")[0] + ":repos/dispatch/") and at.endswith(".git"):
        return run("git", "-C", str(top), "remote", "set-url", remote, url).returncode == 0
    say(f"remote {remote} at {top} names {at}, not {url}, the host's bare repo, so nothing is pushed there")
    return False


def push_to(here: Here, host: str) -> bool:
    """This branch of the code and agent repos to <host>; this machine cuts ticket branches from
    these checkouts."""
    if is_here(host):
        return True
    ok = True
    for name, top, base in (("agent", here.agent, here.agent_base), ("code", here.root, here.base)):
        ok &= push_named(host, f"{base} of the {name} repo", top, remote_of(here, name, host), base)
    return ok


def push_listed(here: Here, host: str, listed: TicketRepos) -> bool:
    """Each listed base the ticket names to its bare repo on <host>, origin/<trunk> arriving as <trunk>."""
    if is_here(host):
        return True
    ok = True
    for name in listed.names:
        top, remote = listed.listed.repos()[name].top, remote_of(here, name, host)
        if not host_remote(top, remote, f"{host}:repos/dispatch/{here.repo}-{name}.git"):
            ok = False
            continue
        # Forced: the host's copy is dispatch's own, and the base may switch between local and origin's.
        base = listed.cut_from[name]
        ok &= push_named(host, f"{base} of {name}", top, remote, f"+{base}:refs/heads/{base.removeprefix('origin/')}")
    return ok


def push_named(host: str, what: str, top: Path, remote: str, refspec: str) -> bool:
    """Pushes <refspec> from <top> to <remote>, git's lines shown as they come; a refusal is named
    with the reason the host's git gave, which it prints in parentheses on its ` ! [...]` line."""
    # --no-verify: a repo's own pre-push hook is for its pushes to its real remotes (the knowledge-base's
    # publishes a site), never for this copy to a worker host.
    command = ["git", "-C", str(top), "push", "-q", "--no-verify", remote, refspec]
    echo(*command)
    pushing = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    said = []
    for line in pushing.stdout or ():
        sys.stderr.write(line)
        said.append(line.rstrip("\n"))
    if pushing.wait() == 0:
        return True
    # ` ! [remote rejected] main -> main (branch is currently checked out)`
    why = next((found[1] for line in said if (found := re.match(r"^ ! \[[^]]*\] .* \((.*)\)$", line))), "")
    say(f"pushing {what} to {host} failed: {why or 'the lines above say why'}")
    return False


def push_branches(here: Here, host: str, slug: str, listed: TicketRepos) -> bool:
    """Each ticket/<slug> branch this machine holds, in the code, agent and listed repos, to <host>,
    so a spawn there starts on it. The push moves the remote-tracking ref, which a fetch reads as the
    tip last fetched (`fetched_over`). Never forced: a host whose branch is ahead, or out in a
    worktree there at another tip, refuses."""
    if is_here(host):
        return True
    branch = f"ticket/{slug}"
    for name, repo in [*((one, listed.listed.all()[one]) for one in ("code", "agent")),
                       *((one, listed.listed.repos()[one]) for one in listed.names)]:
        if not git_ok(repo.top, "show-ref", "--verify", "-q", f"refs/heads/{branch}"):
            continue
        if push_named(host, f"{branch} of the {name} repo", repo.top, remote_of(here, name, host), f"{branch}:refs/heads/{branch}"):
            continue
        say(f"a host whose branch is ahead wants `dispatch fetch {slug}` first. One with it out in a worktree at another tip wants `dispatch ctl cleanup {slug}`, once fetched.")
        return False
    return True


def spawn_repos(here: Here, host: str, slug: str, listed: TicketRepos) -> tuple[list[str], str]:
    """A spawn's --repo group per listed repo the ticket names, and the worker's lines for them. A
    listed repo inside the project sits at its path there in the worktree; one outside it beside the
    worktree, at `../<name>-<slug>`."""
    if not listed.names:
        return [], ""
    lines = [f"The listed repos your ticket names are each on `ticket/{slug}`, cut from the branch named here, at the path given; that branch is yours as the other two are, and your work in that repo is committed on it:"]
    groups: list[str] = []
    project = os.path.realpath(here.agent.parent)
    for name in listed.names:
        top = str(listed.listed.repos()[name].top)
        place = top.removeprefix(f"{project}/") if top.startswith(f"{project}/") else ""
        # The base by its name on the host, where origin/<trunk> is <trunk>.
        base = listed.cut_from[name] if is_here(host) else listed.cut_from[name].removeprefix("origin/")
        groups += ["--repo", name, base, place, top if is_here(host) else ""]
        lines.append(f"- {name}: `{place}/` in your worktree, from `{base}`" if place
                     else f"- {name}: `../{name}-{slug}`, beside your worktree, from `{base}`")
    return groups, "\n".join(lines)


def bare_repos(here: Here, host: str, listed: TicketRepos) -> bool:
    """A remote host's bare repo for each listed repo the ticket names (`dispatch-ctl bare`)."""
    return not listed.names or on_host(host, "bash", f"{scratch_dir(here, host)}/dispatch-ctl", "bare", *listed.names,
                                       shown=True).returncode == 0


def host_gap(here: Here, host: str) -> int:
    """Why a host that answers ssh has no probe to give: 3 its home is not there, which is how a
    host whose /home stays encrypted after a boot reads until it is unlocked; 4 its scratch dir holds
    no dispatch-ctl, its home emptied or lost since the run was spawned; 0 neither, the probe itself
    failed. Anything else is ssh's own exit."""
    return on_host(host, "sh", "-c", 'test -d "$HOME" || exit 3; test -f "$1" || exit 4', "sh",
                   f"{scratch_dir(here, host)}/dispatch-ctl").returncode


def locked_said(host: str) -> str:
    return f"its /home is locked: `hosts unlock {host.split('@', 1)[-1]}` opens it, and nothing is spawned or resumed there till then"


def pull_runs(host: str) -> None:
    """Appends a remote host's new model-runs lines here; a run on this machine already writes its own."""
    if not is_here(host) and run("bash", str(MODEL_RUNS), "pull", host).returncode != 0:
        say(f"the model-runs log on {host} could not be pulled; model-runs pull {host} tries again")


def probe_all(here: Here) -> int:
    """The probe of every host this branch has a run on, each line prefixed with its host: a line
    per run the record names there: `locked` for each on a host whose home is locked (`host_gap`),
    `gone` for each the host holds no trace of. A host that does not answer is said on stderr, as
    are the sweep's lines."""
    # Every line the sweep's commands print too, at the descriptor, as they print to it.
    sys.stdout.flush()
    kept = os.dup(1)
    os.dup2(2, 1)
    try:
        with contextlib.redirect_stdout(sys.stderr):
            sweep(here)
    finally:
        os.dup2(kept, 1)
        os.close(kept)
    hosts = hosts_used(here)
    if not hosts:
        raise Died(f"no run recorded for {here.base}; nothing has been spawned from here")
    ok = True
    for host in hosts:
        probed = on_host(host, "bash", f"{scratch_dir(here, host)}/dispatch-ctl", "probe",
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **WORKLOG_TEXT)
        out = probed.stdout.rstrip("\n")
        if probed.returncode != 0:
            gap = host_gap(here, host) if probed.returncode != SSH_LOST else 0
            if gap == 3:
                for slug in runs_on(here, host):
                    print(f"{host}  dispatch-{here.repo}-{slug} locked  ({locked_said(host)})")
                continue
            if gap != 4:
                print(f"{host}  unreachable, or dispatch-ctl failed there: {out}", file=sys.stderr)
                ok = False
                continue
            out = ""
        for line in out.splitlines() if out else []:
            print(f"{host}  {line}")
        for slug in runs_on(here, host):
            if not any(line.startswith(f"dispatch-{here.repo}-{slug} ") for line in out.splitlines()):
                print(f"{host}  dispatch-{here.repo}-{slug} gone  ({host} holds no trace of the run: its home was emptied or lost)")
    return 0 if ok else 1


# ---- a round's prompt --------------------------------------------------------


def compose_round(here: Here, sub: str, slug: str, message: Path, listed_prompt: str) -> list[Path] | None:
    """context-<slug>.md, `tracker context` with the message and listed repos' lines under it, and
    prompt-<slug>.md: that whole for a spawn, else the message, flagged where the context differs
    from the last round's (ticket-<slug>.md; `carried` replaces it with .next once the round starts).
    The two files to carry; None where the tracker refused the context."""
    rounds = here.prompts / "round"
    rounds.mkdir(parents=True, exist_ok=True)
    if sub == "spawn":
        (rounds / f"listed-{slug}").write_text(listed_prompt)
    listed = (rounds / f"listed-{slug}").read_text().rstrip("\n") if (rounds / f"listed-{slug}").is_file() else ""
    context = tracker_said("context", slug)
    if context is None:
        return None
    (rounds / f"ticket-{slug}.next").write_text(context)
    told = message.read_text()
    (rounds / f"context-{slug}.md").write_text(f"{context}\n## this round's message\n\n{told}" + (f"\n{listed}\n" if listed else ""))
    last = rounds / f"ticket-{slug}.md"
    if sub == "spawn":
        shutil.copy(rounds / f"context-{slug}.md", rounds / f"prompt-{slug}.md")
    elif last.is_file() and last.read_text() == context:
        shutil.copy(message, rounds / f"prompt-{slug}.md")
    else:
        # No record of the last round's context: say it may have changed.
        changed = "changed" if last.is_file() else "may have changed"
        (rounds / f"prompt-{slug}.md").write_text(
            f"Your ticket's context {changed} since your last round: read `$DISPATCH_CONTEXT` again, whole, before you act on the message under this line.\n\n{told}")
    return [rounds / f"prompt-{slug}.md", rounds / f"context-{slug}.md"]


# ---- a fetch ---------------------------------------------------------------


def fetch_round(here: Here, host: str, ticket: dict) -> None:
    """Fetches every ticket/<slug> branch of the run on <host>, moving each local one to the host's
    tip, rebased or not, unless that drops a commit made here since the last fetch (`fetched_over`),
    when none moves."""
    slug = ticket["slug"]
    branch = f"ticket/{slug}"
    listed = ticket_listed(here, ticket)
    names = ["code", "agent", *listed.names]
    if is_here(host):
        for name in names:
            top = top_of(listed.listed, name)
            if not git_ok(top, "rev-parse", "-q", "--verify", branch):
                raise Died(f"no branch {branch} in {top}")
        print(f"{host}: {branch} is already here, in every repo")
    else:
        # Also each listed repo the host still holds for the ticket that its repos: no longer
        # names, whose branch the host's cleanup would delete.
        for name in held_listed(here, host, slug):
            if name in names:
                continue
            if name not in listed.listed.repos():
                raise Died(f"{host} holds {branch} of {name} for {slug}, which `tracker repos` does not list")
            say(f"{slug}'s repos: no longer names {name}, whose {branch} {host} still holds, so it is fetched too")
            names.append(name)
        fetched_over(here, host, branch, names, listed.listed)
    pull_runs(host)


def top_of(listed: Listed, name: str) -> Path:
    return listed.all()[name].top if name in ("code", "agent") else listed.repos()[name].top


def held_listed(here: Here, host: str, slug: str) -> list[str]:
    """The listed repos <host> holds ticket/<slug> of, as its spawn recorded them."""
    said = host_said(host, "cat", f"{scratch_dir(here, host)}/repos-{slug}") or ""
    return [line.split("\t")[0] for line in said.splitlines() if line]


def fetched_over(here: Here, host: str, branch: str, names: Sequence[str], listed: Listed) -> None:
    """The fetch of <branch> from <host> into each repo named. The host's tip lands at the
    remote-tracking ref, which records the tip last fetched (or pushed, `push_branches`), and each
    local branch moves where `landing.fetch_of` says. Where it names commits made here that a move
    would drop: every ref is put back, the commits named, and the command stops."""
    last: dict[str, str | None] = {}
    fetched: dict[str, str] = {}
    marks = {name: f"refs/remotes/{remote_of(here, name, host)}/{branch}" for name in names}
    tops = {name: top_of(listed, name) for name in names}

    def put_back(moved: dict[str, str | None]) -> None:
        """Each remote-tracking ref moved, and each local branch in <moved>, as it was before."""
        for name in fetched:
            if last[name]:
                git_ok(tops[name], "update-ref", marks[name], last[name] or "")
            else:
                git_ok(tops[name], "update-ref", "-d", marks[name])
        for name, had in moved.items():
            git_ok(tops[name], "branch", "-q", "-f", branch, had) if had else git_ok(tops[name], "branch", "-q", "-D", branch)

    for name in names:
        top = tops[name]
        # Before any ref moves, as `git branch -f` cannot move a branch out in a worktree.
        if f"branch refs/heads/{branch}" in (git_out(top, "worktree", "list", "--porcelain") or "").splitlines():
            put_back({})
            raise Died(f"{branch} is out in a worktree of {top} here, so no branch was fetched; `git worktree list` there names it")
        last[name] = tip_of(top, marks[name])
        if run("git", "-C", str(top), "fetch", "-q", remote_of(here, name, host), f"+{branch}:{marks[name]}").returncode != 0:
            put_back({})
            raise Died(f"fetching {branch} from {host} into {top} failed")
        fetched[name] = tip_of(top, marks[name]) or ""
    plan = landing.fetch_of(branch, {name: {"fetched": fetched[name], "last": last[name]} for name in names}, listed.history())
    for name in plan["ahead"]:
        say(f"{branch} in {tops[name]} is ahead of {host}'s, which lacks what was committed here, so it stays")
    if plan["lost"]:
        lost = "".join(f"  in {tops[name]}, whose branch on {host} is at {git_out(tops[name], 'rev-parse', '--short', fetched[name])}:\n"
                       + "".join(f"    {one}\n" for one in made) for name, made in plan["lost"].items())
        put_back({})
        raise Died(f"{branch} on {host} lacks commits made here since its last fetch, so no branch moved:\n{lost}"
                  f"keep them by merging the host's tip into {branch} here, then `dispatch ctl cleanup` there and a spawn, which pushes it; "
                  f"or let them go with `git branch -f {branch} <the host's tip>` in that repo")
    moved: dict[str, str | None] = {}
    for name, move in plan["moves"].items():
        if run("git", "-C", str(tops[name]), "branch", "-q", "-f", branch, move["to"]).returncode != 0:
            put_back(moved)
            raise Died(f"moving {branch} in {tops[name]} to {move['to']} failed, so every branch and ref is back where it was")
        moved[name] = move["had"]


# ---- a landing ---------------------------------------------------------------


def landed_round(here: Here, read: dict, slug: str, landing_args: list[str], cmd: str, listed: Listed) -> int:
    """Lands the ticket's round with the tracker command given (`land`, or `accept` for a childless
    ticket), then renders its page, updates the board, and retires the run on a `done`."""
    ticket = one_ticket(read, slug)
    named = ticket["repos"]
    # The list is read only where a listed repo is named, so one missing here stops no other review.
    if named or any(not re.match(r"^((code|agent)@|[0-9a-f]+\.\.|$)", one) for one in ticket["diff"]):
        listed.repos()
    for name in named:
        if name not in listed.repos():
            raise Died(f"{slug}'s repos: names {name}, which `tracker repos` does not list")
    # An unmerged listed branch may have landed as a squashed or rebased PR (`land_on_github`).
    # `shown` keeps the specs before that, which the page may be replaced over.
    unmerged = [name for name in named if (tip := tip_of(listed.repos()[name].top, f"refs/heads/ticket/{slug}"))
                and not is_merged(listed.repos()[name], tip)]
    shown: list[dict] = []
    asked = False
    if unmerged:
        # No --merge, which an unmerged branch would refuse.
        before, written = round_read("land", slug, "--dry-run")
        shown = decided(lambda: landing.page_specs(slug, one_ticket(before, slug), written, listed.tops()))
        asked = not land_on_github(here, read, slug, unmerged, listed)
    after, written = round_read(*landing_args)
    # A round with no commit on any branch has nothing to render.
    if not written:
        return 0
    landed_ticket = one_ticket(after, slug)
    retiring = after["merged"] and after["tickets"][0]["status"] == "done"
    # Read after the write above, so the round that just landed is in the list once.
    kept = render_page(here, slug, landed_ticket, written, shown, cmd, listed)
    if retiring:
        retire_trees()
    draw_board(here)
    # Last: the page above is rendered from SHAs, which outlive the branches this deletes.
    if retiring and not retire(here, slug, named, listed):
        return 1
    return 0 if not kept and not asked else 1


def round_read(*args: str) -> tuple[dict, list[str]]:
    """`tracker land` or `accept` on the round: the ticket it leaves, and the round's
    `<repo>@<range>`s, one per branch that committed something."""
    said = tracker_said(*args, shown=True)
    if said is None:
        raise Died()
    read = json.loads(said)
    return read, [one["range"] for one in read.get("round", []) if one.get("range")]


def decided(decision: Callable[[], T]) -> T:
    """A landing decision; one refused is said, and stops the command."""
    try:
        return decision()
    except landing.Refused as refused:
        raise Died(str(refused))


def render_page(here: Here, slug: str, ticket: dict, written: list[str], shown: list[dict], cmd: str, listed: Listed) -> bool:
    """Renders and serves agent/diffviews/<slug>.html over the ticket's ranges, unless
    `landing.page_of` keeps the page already there; True where it is kept."""
    out = here.diffviews / slug
    names = list(listed.loaded())
    plan = decided(lambda: landing.page_of(slug, ticket, written, shown, landing.sources_of(f"{out}.html"), listed.tops(),
                                           names, listed.history()))
    if plan["render"] == "none":
        say(f"no round of {slug} carries code, so it gets no review page; its artefacts are on the board")
        return False
    if plan["render"] == "keep":
        say(f"{out}.html shows sources `dispatch {cmd} {slug}` does not render, so it leaves that page as it is; move it aside and run `dispatch {cmd} {slug}` again for its page")
        return True
    out.parent.mkdir(parents=True, exist_ok=True)
    Path(f"{out}.notes.json").write_text(json.dumps(plan["notes"], indent=2) + "\n")
    run("diffview", *(one["spec"] for one in plan["specs"]), "--notes", f"{out}.notes.json", "-o", f"{out}.html")
    run("diffview", "--serve", str(here.diffviews))
    return False


def merge_ticket(here: Here, read: dict, slug: str, verify: str, listed: Listed) -> None:
    """Lands each ticket branch `landing.merges_of` names through `mq`, on its repo's own base whatever
    the checkout there has out. The merge commit has the ticket's H1 as its subject and a `Ticket: <slug>`
    trailer, by which the tracker finds the merge once the branch is gone. The code repo's check is
    <verify>, a listed repo's the one the repo list names, and mq's default where there is neither. A
    conflict or a red check stops there and names the repos already merged, which a second run leaves
    as they are."""
    ticket = one_ticket(read, slug)
    if ticket["repos"]:
        listed.repos()
    repos = listed.all()
    merged: list[str] = []
    for name in decided(lambda: landing.merges_of(slug, ticket, list(listed.loaded()), repos, listed.history())):
        top, into = repos[name].top, repos[name].into
        check = verify if name == "code" else repos[name].check
        out = git_out(top, "branch", "--show-current")
        rc = run(str(MQ), "merge", f"ticket/{slug}", "--into", into, *(["--check", check] if check else []),
                 cwd=top, input=f"{ticket['title']}\n\nTicket: {slug}\n", text=True).returncode
        so = f"it is merged in {' '.join(merged)} alone, where `git revert -m 1` undoes it" if merged else "nothing is merged"
        if rc == CONFLICT:
            raise Died(f"ticket/{slug} does not merge cleanly into {into} in {name}, so {so}: `dispatch push`, then resume the worker with \"the branch moved: rebase onto it, resolve, re-verify, report again\"")
        if rc == RED:
            raise Died(f"the check went red on ticket/{slug} merged into {into} in {name}, so {so}: fix it on the ticket's branch, by a resume of its worker")
        if rc:
            raise Died(f"mq refused ticket/{slug} into {into} in {name}, so {so}")
        if out == into and git_out(top, "branch", "--show-current") != into:
            raise Died(f"ticket/{slug} is merged into {into} in {name}, whose checkout could not follow, as mq says above: catch it up, then run this again")
        merged.append(name)


def land_on_github(here: Here, read: dict, slug: str, unmerged: list[str], listed: Listed) -> bool:
    """For the ticket's `gh:` PRs in the unmerged listed repos, merged by squash or rebase: records
    what landed in place of each branch's range and deletes the branches the PR carried, as
    `landing.on_github` decides. False for a PR it could not read or a branch with commits it lacked."""
    if not one_ticket(read, slug)["gh"]:
        return True
    # The whole tracker: a parent's PR carries its descendants' work, so theirs is recorded too.
    whole = tracked()
    history = listed.history()
    plan = decided(lambda: landing.on_github(slug, whole["tickets"], list(listed.loaded()), unmerged, history,
                                             landing.Gh(history), landing.say))
    for one, ranges in plan.diffs.items():
        if not tracker_ran("set", one, f"diff=[{', '.join(ranges)}]", "--message", f"{one}: the ranges that landed on GitHub"):
            raise Died()
    ok = not plan.failed
    for name, branch in plan.drops:
        ok &= run("git", "-C", str(listed.repos()[name].top), "branch", "-q", "-D", branch).returncode == 0
    return ok


def retire(here: Here, slug: str, named: Sequence[str], listed: Listed) -> bool:
    """Removes a done ticket's run under `here.base`: `ctl cleanup` on its host, held back by a
    listed branch there that repos: no longer names and is missing or unmerged here; then each merged
    ticket/<slug> branch here, stopping at an unmerged code or agent one, keeping and naming an
    unmerged listed one."""
    host = host_of(here, slug)
    if host:
        # The host's cleanup deletes every listed branch it holds; one repos: no longer names was
        # in no round, so it must be here and merged first.
        for name in held_listed(here, host, slug):
            if name in named:
                continue
            repo = listed.repos().get(name)
            tip = tip_of(repo.top, f"refs/heads/ticket/{slug}") if repo else None
            if not tip:
                if is_here(host) and repo:  # cut in that checkout, and deleted from it since
                    continue
                say(f"{slug} is done, and ticket/{slug} in {name}, which {host} holds, is not here, so its run stays; `dispatch fetch {slug}` brings it")
                return False
            assert repo
            if not is_merged(repo, tip):
                say(f"{slug} is done, and ticket/{slug} in {name} is not merged into {' or '.join(repo.onto)}, so its run on {host} stays; `dispatch ctl cleanup {slug}` retires it once that work is merged or let go")
                return False
        if on_host(host, "bash", f"{scratch_dir(here, host)}/dispatch-ctl", "cleanup", slug, shown=True).returncode != 0:
            say(f"{slug} is done, and its cleanup on {host} failed; `dispatch ctl cleanup {slug}` from {here.base} tries again")
            return False
        pull_runs(host)
        forget_run(here, slug)
    for name, top, base in (("code", here.root, here.base), ("agent", here.agent, here.agent_base)):
        repo = Repo(top, (base,), base)
        if not (tip := tip_of(top, f"refs/heads/ticket/{slug}")):
            continue
        if not landed(name, repo, tip):
            say(f"ticket/{slug} in the {name} repo is merged into neither {base} nor the branch out here, so it stays")
            return False
        if run("git", "-C", str(top), "branch", "-q", "-D", f"ticket/{slug}").returncode != 0:
            return False
    # Every listed repo read, as the ticket file may be retired by now. -D after `is_merged`, since
    # `-d` would check the merge against whatever branch is out.
    ok = True
    for name, repo in listed.loaded().items():
        if not (tip := tip_of(repo.top, f"refs/heads/ticket/{slug}")):
            continue
        if not is_merged(repo, tip):
            say(f"ticket/{slug} in {name} is not merged into {' or '.join(repo.onto)}, so it stays")
            ok = False
        else:
            ok &= run("git", "-C", str(repo.top), "branch", "-q", "-D", f"ticket/{slug}").returncode == 0
    return ok


def sweep(here: Here) -> None:
    """Retires the run of every ticket `done` or gone from the tracker, from any branch, where
    `retirable` allows; each run that stays says why. One probe per scratch dir; a host that does
    not answer is asked nothing more."""
    if not here.runs.is_file():
        return
    try:
        whole = {one["slug"]: one for one in tracked()["tickets"]}
    except Died:
        say("the tracker did not read, so no run of a done ticket was retired")
        return
    probed: dict[tuple[str, str], str] = {}
    down: set[str] = set()
    last = {(base, slug): host for base, slug, host in run_lines(here.runs)}
    for (spawned, slug), host in last.items():
        if (slug in whole and whole[slug]["status"] != "done") or host in down:
            continue
        # The run's own branch, so one that stays stops no other.
        there = replace(here, base=spawned)
        if (spawned, host) not in probed:
            said = on_host(host, "bash", f"{scratch_dir(there, host)}/dispatch-ctl", "probe",
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **WORKLOG_TEXT)
            if said.returncode == SSH_LOST:
                down.add(host)
                say(f"{host} did not answer, so its runs of tickets done or out of the tracker stay")
                continue
            probed[spawned, host] = said.stdout
        try:
            retire_swept(there, slug, host, whole.get(slug), probed[spawned, host])
        except Died as died:
            died.tell()


def retire_swept(here: Here, slug: str, host: str, ticket: dict | None, probe: str) -> None:
    left = "done"
    if ticket is None:
        left = "gone from the tracker"
        # A ticket retired from under a parent still open is read from history, where `data` finds
        # it; one dropped is not, and its parent and repos are then nobody's.
        with contextlib.redirect_stderr(io.StringIO()):
            said = tracker_said("data", slug)
        ticket = json.loads(said)["tickets"][0] if said else {"slug": slug, "parent": None, "repos": []}
    listed = Listed(here, ticket["parent"])
    why = retirable(here, slug, host, probe, listed)
    if why is not None:
        say(f"{slug} is {left}, and its run on {host} stays: {why or 'its branches could not be read'}")
    else:
        retire(here, slug, ticket["repos"], listed)


def retirable(here: Here, slug: str, host: str, probe: str, listed: Listed) -> str | None:
    """Why <slug>'s run on <host> may not go yet: its worker runs, or a branch the host holds for
    it has a tip this machine lacks or that has not `landed`, or a read fails; None where it may."""
    if any(line.split()[:2] == [f"dispatch-{here.repo}-{slug}", "running"] for line in probe.splitlines()):
        return "its worker is still running"
    for name in ["code", "agent", *held_listed(here, host, slug)]:
        repo = listed.all().get(name) if name in ("code", "agent") else listed.repos().get(name)
        if repo is None:
            return f"{host} holds its branch in {name}, which `tracker repos` does not list"
        if is_here(host):
            tip = tip_of(repo.top, f"refs/heads/ticket/{slug}") or ""
        else:
            heads = git_out(repo.top, "ls-remote", "--heads", remote_of(here, name, host), f"refs/heads/ticket/{slug}")
            if heads is None:
                return f"ticket/{slug} in {name} could not be read on {host}"
            tip = heads.split()[0] if heads.split() else ""
        if not tip:
            continue
        if not git_ok(repo.top, "cat-file", "-e", f"{tip}^{{commit}}"):
            return f"ticket/{slug} in {name} holds commits this machine lacks; fetch them, or let them go with `dispatch ctl cleanup {slug}` from {here.base}"
        if not landed(name, repo, tip):
            return f"ticket/{slug} in {name} has not merged into {' or '.join(repo.onto)} here; `dispatch ctl cleanup {slug}` from {here.base} retires it once that work is merged or let go"
    return None


def draw_board(here: Here) -> None:
    """Renders the board in the background, which nothing here waits on: a landing is done once its
    ticket file is, and a watcher of the board re-renders on that file anyway. One render at a
    time, so a second landing's render reads the tracker after the first one's. The lock is taken
    here where it is free and handed to the render, so it is held from before this returns until
    the render ends. `board` is on PATH beside `dispatch`, as diffview is."""
    here.state.mkdir(parents=True, exist_ok=True)
    echo("board", str(here.tickets), "--no-watch", "--no-open")
    say(f"the board renders in the background; {here.state / 'board.log'} says how it went")
    with open(here.state / "board.lock", "a") as lock, open(here.state / "board.log", "a") as log:
        with contextlib.suppress(BlockingIOError):  # held by an earlier render, which the one below waits for
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        subprocess.Popen(["bash", "-c", 'flock "$1" && shift && exec "$@"', "_", str(lock.fileno()),
                          "board", str(here.tickets), "--no-watch", "--no-open"],
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log, pass_fds=(lock.fileno(),), start_new_session=True)



# ---- ps, attach and peek; dispatch-ps is the part that runs on each host ----


def ps(args: list[str], clock: Clock) -> int:
    """A row per worker, then a count per state; what went unread is an `unreachable`,
    `unreadable` or `incomplete` row. In color on a terminal or with --color, unless NO_COLOR."""
    color = sys.stdout.isatty()
    for arg in args:
        if arg not in ("--color", "--follow"):
            raise Died("ps takes --color and --follow and nothing else")
    color = (color or "--color" in args) and not os.environ.get("NO_COLOR")
    if "--follow" in args:
        follow(color, clock)
    rows, missing = gather()
    print(table(rows, measure()[0], color))
    return 1 if missing else 0


def look(host: str, *command: str, **options) -> subprocess.CompletedProcess:
    """A command on a host, against its default tmux server, whichever server the caller is in."""
    env = {key: value for key, value in os.environ.items() if key != "TMUX"}
    return on_host(host, *command, env=env, **options)


def fleet(published: str) -> list[str]:
    """Every host the register publishes and every host this repo's runs name, once each."""
    hosts = published.splitlines()
    common = git_out(Path.cwd(), "rev-parse", "--git-common-dir")
    if common is not None and (record := Path(common) / "dispatch" / "runs").is_file():
        adopt_local(record)
        hosts += [host for _, _, host in run_lines(record)]
    return sorted({host for host in hosts if host})


def fleet_hosts(stderr: int | None = None) -> tuple[list[str], list[str], list[str]]:
    """Every host the register publishes and this repo's runs name, with the rows and the unread
    things that start a table off: the register's failure, if it failed. What the register says on
    stderr goes to <stderr>, or to dispatch's own."""
    published, failed = "", ""
    if shutil.which("hosts"):
        said = subprocess.run(["hosts", "targets"], stdout=subprocess.PIPE, stderr=stderr, text=True)
        published = said.stdout
        if said.returncode != 0:
            failed = f"`hosts targets` failed (exit {said.returncode}): the hosts listed are only the ones this repo has run on"
    targets = fleet(published)
    rows, missing = ([host_row("`hosts targets`", "incomplete", failed)], ["`hosts targets`"]) if failed else ([], [])
    if not targets:
        raise Died(f"{failed}, and it has run on none" if failed else "no worker host: `hosts targets` publishes none and this repo has run on none")
    return targets, rows, missing


def host_row(host: str, state: str, detail: str) -> str:
    """A row that stands for a whole host, or the register, rather than one worker."""
    return f"{host}\t-\t-\t{state}\t-\t-\t-\tn\t{detail}"


def unanswered(host: str, rc: int) -> str:
    """The row of a host whose dispatch-ps ended with <rc> before it answered."""
    return host_row(host, "unreachable", "no answer from the host (ssh exit 255)" if rc == SSH_LOST else f"dispatch-ps failed there (exit {rc})")


def gather() -> tuple[list[str], list[str]]:
    """dispatch-ps's row per worker with its host in front, and what went unread, over every
    scratch dir of every repo and branch on every host. Every host at once, so one that is off costs
    only its own timeout."""
    targets, rows, missing = fleet_hosts()
    answers: dict[str, tuple[int, str]] = {}

    def ask(host: str) -> None:
        # The root travels relative, so the home it is under is the host's.
        with open(SKILL / "dispatch-ps") as script:
            said = look(host, "bash", "-s", STATE_ROOT, stdin=script, stdout=subprocess.PIPE, **WORKLOG_TEXT)
        answers[host] = (said.returncode, said.stdout)

    asking = [threading.Thread(target=ask, args=(host,)) for host in targets]
    for one in asking:
        one.start()
    for one in asking:
        one.join()
    for host in targets:
        rc, said = answers.get(host, (SSH_LOST, ""))  # a missing answer is a connection that never finished
        if rc != 0:
            missing.append(host)
            rows.append(unanswered(host, rc))
            continue
        lines = said.splitlines()
        rows += [f"{host}\t{line}" for line in lines]
        # An `unreadable` scratch dir on a host that answered.
        missing += [f"{host}/{cells[0]}" for line in lines if len(cells := line.split("\t")) > 2 and cells[2] == "unreadable"]
    return rows, missing


def measure() -> tuple[int, int]:
    """The size the table is cut to: the terminal's, else COLUMNS and LINES where set (as under
    `watch`), else 0, uncut."""
    if sys.stdout.isatty():
        try:
            size = os.get_terminal_size(sys.stdout.fileno())
            return size.columns, size.lines
        except OSError:
            return 0, 0
    def number(key: str) -> int:
        value = os.environ.get(key, "")
        return int(value) if re.fullmatch(r"[0-9]+", value) else 0
    return number("COLUMNS"), number("LINES")


def ago(seconds: str) -> str:
    if not re.fullmatch(r"[0-9]+", seconds):
        return "-"
    s = int(seconds)
    return f"{s}s" if s < 60 else f"{s // 60}m" if s < 3600 else f"{s // 3600}h" if s < 86400 else f"{s // 86400}d"


def hue(state: str) -> str:
    """Every state but these two is something that did not get read."""
    return "1;32" if state == "running" else "" if state == "exited" else "1;31"


def sort_number(cell: str) -> int:
    """A cell as `sort -n` reads it: its leading digits, 0 where it has none."""
    found = re.match(r"-?[0-9]+", cell)
    return int(found[0]) if found else 0


def table(rows: Sequence[str], cols: int, color: bool, folded: bool = False) -> str:
    """gather's rows as a table: running first, exited last, youngest first; cut to <cols>, painted
    with <color>. <folded> packs the cleanly exited onto a few lines per host and base."""

    def paint(text: str, code: str) -> str:
        return f"\033[{code}m{text}\033[0m" if color and code else text

    cells = [(row.split("\t") + [""] * 9)[:9] for row in rows]
    rank = {"running": 0, "exited": 2}
    cells.sort(key=lambda c: (rank.get(c[3], 1), sort_number(c[4]), sort_number(c[5]), c[0], c[1], c[2],
                              "\t".join(c)))
    if not cells:
        return "no workers"
    grid = [["HOST", "BASE", "TICKET", "STATE", "AGE", "IDLE", "DETAIL"]]
    stale, fold, count, order = [False], [False], {}, ["running", "exited"]
    for c in cells:
        grid.append([c[0], c[1], c[2], c[3], ago(c[4]), ago(c[5]), c[8]])
        # A running worker whose worklog has been silent this long is worth a peek.
        stale.append(c[3] == "running" and bool(re.fullmatch(r"[0-9]+", c[5])) and int(c[5]) >= 900)
        # A run that failed or left no report keeps its row and the detail saying so.
        fold.append(folded and cols > 0 and c[3] == "exited" and bool(re.search(r"(^| )exit=0( |$)", c[8]))
                    and bool(re.search(r"(^| )report=yes( |$)", c[8])))
        count[c[3]] = count.get(c[3], 0) + 1
        if c[3] not in order:
            order.append(c[3])
    w = [max(len(row[c]) for row in grid) for c in range(6)]
    out = []
    for k, row in enumerate(grid):
        if fold[k]:
            continue
        # Padded and cut as plain text, then painted, so an escape sequence counts for no width.
        pad = [row[c].rjust(w[c]) if c >= 4 else row[c].ljust(w[c]) for c in range(6)]
        plain = "  ".join(pad) + "  "
        detail = row[6]
        if cols > 0 and len(plain) >= cols:
            out.append(plain[:cols])
            continue
        if cols > 0:
            detail = detail[:max(0, cols - len(plain))]
        if k == 0:
            out.append(paint(plain + detail, "1"))
            continue
        state = row[3]
        # A finished run steps back, so the live ones and the broken ones stand out.
        quiet = "2" if state == "exited" else ""
        out.append(paint(f"{pad[0]}  {pad[1]}  {pad[2]}  ", quiet) + paint(pad[3], hue(state)) + "  "
                   + paint(pad[4], quiet) + "  " + paint(pad[5], "33" if stale[k] else quiet) + "  " + paint(detail, quiet))
    # The folded workers line up under TICKET, as many to a line as the width holds. A host and
    # base comes where its youngest worker would, and its workers in the order they came.
    groups: dict[tuple[str, str], list[int]] = {}
    for k in range(1, len(grid)):
        if fold[k]:
            groups.setdefault((grid[k][0], grid[k][1]), []).append(k)
    if groups:
        ws = max(len(grid[k][2]) for members in groups.values() for k in members)
        wi = max(len(grid[k][5]) for members in groups.values() for k in members)
        lead = w[0] + 2 + w[1] + 2
        per = max(1, (cols - lead + 2) // (ws + 1 + wi + 2))
        out.append(paint((" " * lead + "exited, each beside its IDLE")[:cols], "2"))
        for (host, base), members in groups.items():
            line = f"{host.ljust(w[0])}  {base.ljust(w[1])}  "
            for m, k in enumerate(members):
                if m and m % per == 0:
                    out.append(paint(line[:cols], "2"))
                    line = " " * lead
                line += ("  " if m % per else "") + f"{grid[k][2].ljust(ws)} {grid[k][5].rjust(wi)}"
            out.append(paint(line[:cols], "2"))
    # Running and exited always first, zero or not, so a redraw keeps each number where it was; the
    # rest as they appear.
    tally = "  ".join(paint(f"{count.get(state, 0)} {state}", hue(state) if count.get(state) else "2") for state in order)
    return "\n".join([*out, "", tally])


def fit(out: str, rows: Sequence[str], cols: int, lines: int, color: bool) -> str:
    """<out> fitted to <lines>, so it never scrolls: folded first, then cut between header and tally."""
    if lines < 5 or len(out.split("\n")) <= lines:
        return out
    out = table(rows, cols, color, folded=True)
    drawn = out.split("\n")
    if len(drawn) <= lines:
        return out
    return "\n".join([*drawn[:lines - 3], f"({len(drawn) - lines + 1} more rows than the screen holds)", *drawn[-2:]])


def follow(color: bool, clock: Clock) -> None:
    """ps --follow: a dispatch-ps --follow connection per host, the table redrawn as each host's
    frame arrives and every second, each frame's ages counted on from its arrival. The host list is
    reread every 30s. Ends on Ctrl-C."""
    targets, rows, _ = fleet_hosts()
    frames: dict[str, tuple[int, list[str]]] = {}
    followers: dict[str, Follower] = {}
    arrived = threading.Event()

    def stop(*_: object) -> None:
        raise SystemExit(0)

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    try:
        follow_fleet(targets, rows, followers, frames, clock, arrived)
        sys.stdout.write("\033[H\033[2J")
        shown, asked = None, clock.now()
        while True:
            arrived.clear()
            now = clock.now()
            if now - asked >= 30:
                # A failed read keeps the hosts there rather than ending the follow.
                with contextlib.suppress(Died):
                    targets, rows, _ = fleet_hosts(stderr=subprocess.DEVNULL)  # a line there would land in the table
                follow_fleet(targets, rows, followers, frames, clock, arrived)
                asked = now
            cols, lines = measure()
            drawing = list(rows)
            for host in targets:
                if host not in frames:
                    drawing.append(host_row(host, "connecting", "no answer yet"))
                    continue
                stamp, said = frames[host]
                for line in said:
                    cells = line.split("\t")
                    for at in (4, 5):  # age and idle, counted on from the frame's arrival
                        if len(cells) > at and re.fullmatch(r"[0-9]+", cells[at]):
                            cells[at] = str(int(cells[at]) + int(now) - stamp)
                    drawing.append("\t".join(cells))
            drawn = fit(table(drawing, cols, color), drawing, cols, lines, color)
            # Drawn over the last frame, each line cleared to its end, so it does not flicker.
            if drawn != shown:
                sys.stdout.write("\033[H" + drawn.replace("\n", "\033[K\n") + "\033[K\033[J")
                sys.stdout.flush()
            shown = drawn
            clock.wait_until(int(now) + 1, arrived, "redraw")
    finally:
        for one in followers.values():
            one.stop()


def follow_fleet(targets: list[str], rows: list[str], followers: dict[str, Follower],
                 frames: dict[str, tuple[int, list[str]]], clock: Clock, arrived: threading.Event) -> None:
    """A follower for each host in <targets> that has none, and the one of each host that left
    stopped. A register that failed (its `incomplete` row is in <rows>) has left no host."""
    if not rows:
        for host in [one for one in followers if one not in targets]:
            followers.pop(host).stop()
            frames.pop(host, None)
    for host in targets:
        if host not in followers:
            followers[host] = Follower(host, frames, clock, arrived)


def backoff(delay: int | None, held: float) -> int:
    """The wait before a host's next connection, after a wait of <delay> (None before the first)
    and a connection that held <held> seconds: doubling from 2 up to 60, and 2 again once one held
    a minute."""
    if delay is None or held >= 60:
        return 2
    return delay * 2 if delay < 30 else 60


class Follower:
    """One host's connection, opened again with backoff each time it drops; its latest frame is
    `frames[host]`, stamped with the second it arrived, replaced whole so a draw never reads half,
    and <arrived> set once it is."""

    def __init__(self, host: str, frames: dict[str, tuple[int, list[str]]], clock: Clock,
                 arrived: threading.Event) -> None:
        self.host, self.frames, self.clock, self.arrived = host, frames, clock, arrived
        self.stopped = threading.Event()
        self.connection: subprocess.Popen | None = None
        self.thread = threading.Thread(target=self.follow, daemon=True)
        self.thread.start()

    def follow(self) -> None:
        env = {key: value for key, value in os.environ.items() if key != "TMUX"}
        command = ["bash", "-s", STATE_ROOT, "--follow"]
        if not is_here(self.host):
            command = ["ssh", *SSH_OPTIONS, self.host, remote_line(command)]
        delay = None
        while not self.stopped.is_set():
            opened = self.clock.now()
            with open(SKILL / "dispatch-ps") as script:
                self.connection = subprocess.Popen(command, stdin=script, stdout=subprocess.PIPE, env=env, **WORKLOG_TEXT)
            kept: list[str] = []
            for line in self.connection.stdout or ():
                line = line.rstrip("\n")
                if line == ".":
                    continue
                if line == "":
                    self.publish([f"{self.host}\t{one}" for one in kept])
                    kept = []
                else:
                    kept.append(line)
            rc = self.connection.wait()
            ended = self.clock.now()
            if self.stopped.is_set():
                return
            self.publish([unanswered(self.host, rc)])
            delay = backoff(delay, ended - opened)
            if self.clock.wait_until(ended + delay, self.stopped, f"backoff {self.host}"):
                return

    def publish(self, rows: list[str]) -> None:
        self.frames[self.host] = (int(self.clock.now()), rows)
        self.arrived.set()

    def stop(self) -> None:
        self.stopped.set()
        if self.connection and self.connection.poll() is None:
            self.connection.kill()
            self.connection.wait()


def resolve(args: list[str], cmd: str) -> list[str]:
    """The one row <worker> names: a slug or a session name, bare or behind `<host>/`. Exact, since
    a fragment that matched would make `attach` a guess."""
    if not args:
        raise Died(f"{cmd} takes a worker: a ticket's slug, as `dispatch ps` lists them")
    asked = args[0]
    rows, missing = gather()
    hits = [cells for row in rows if (cells := (row.split("\t") + [""] * 9)[:9])[2] != "-"
            and asked in (cells[2], cells[6], f"{cells[0]}/{cells[2]}", f"{cells[0]}/{cells[6]}")]
    if not hits:
        if missing:
            raise Died(f"no worker called `{asked}` on the hosts that answered; {' '.join(missing)} did not")
        raise Died(f"no worker called `{asked}`; `dispatch ps` lists them")
    if len(hits) > 1:
        # Each as host/slug, or host/session where one host holds the slug twice.
        say(f"`{asked}` is {len(hits)} workers; name the one you mean:")
        held = [f"{one[0]}/{one[2]}" for one in hits]
        for one in hits:
            form = f"{one[0]}/{one[2]}" if held.count(f"{one[0]}/{one[2]}") == 1 else f"{one[0]}/{one[6]}"
            print(f"  {one[0]}  {one[1]}  dispatch {cmd} {form}", file=sys.stderr)
        raise Died()
    host, base, ticket, state, _, _, session, pane, _ = hits[0]
    if pane != "y":
        raise Died(f"{ticket} on {host} is {state} and its tmux session is gone; `dispatch ps` has what is left of it")
    print(f"{host}  {base}  {ticket}  {state}  {session}", file=sys.stderr)
    return hits[0]


def attach(args: list[str]) -> int:
    """Opens the pane. What is typed into it while the runner runs, its shell runs once the runner exits."""
    host, *_, session, _, _ = resolve(args, "attach")
    say_how = "nested in your own session: detach with your prefix twice, then d" if os.environ.get("TMUX") \
        else "detach with your prefix, then d"
    print(say_how, file=sys.stderr, flush=True)
    if is_here(host):
        os.environ.pop("TMUX", None)
        os.execvp("tmux", ["tmux", "attach", "-t", f"={session}:"])
    os.execvp("ssh", ["ssh", "-t", host, remote_line(["tmux", "attach", "-t", f"={session}:"])])


def peek(args: list[str]) -> int:
    lines = args[1] if len(args) > 1 else "100"
    if not re.fullmatch(r"[0-9]+", lines):
        raise Died(f"peek takes a number of lines, not `{lines}`")
    host, *_, session, _, _ = resolve(args, "peek")
    # `=name:` is the session by its exact name: a bare one also matches a longer name by prefix.
    # The capture is the history plus the screen, blank rows included, so the last <lines> written
    # are cut out below; captured first, so a failure is not an empty pane.
    pane = look(host, "tmux", "capture-pane", "-p", "-J", "-t", f"={session}:", "-S", f"-{lines}",
                stdout=subprocess.PIPE, text=True)
    if pane.returncode != 0:
        raise Died(f"could not read the pane of {session} on {host}")
    written = pane.stdout.rstrip("\n").split("\n")
    last = max((at for at, line in enumerate(written, 1) if line), default=0)
    for line in written[max(0, last - int(lines)):last]:
        print(line)
    return 0


def leave_environment() -> None:
    """`uv run --script` names this script's environment in VIRTUAL_ENV and puts it first on PATH, where
    a setup line run on this machine, and every pane of a tmux server a spawn starts here, would take
    it for the project's."""
    if made := os.environ.pop("VIRTUAL_ENV", ""):
        os.environ["PATH"] = os.pathsep.join(at for at in os.environ["PATH"].split(os.pathsep) if at != f"{made}/bin")


if __name__ == "__main__":
    leave_environment()
    sys.exit(main(sys.argv[1:]))
