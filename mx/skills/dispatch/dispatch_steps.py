"""What each `dispatch` command does, as steps: a command is a generator that yields what it wants
read, run, written or said, each a value, and is sent the answer. `dispatch.py` performs them. So a
check plays a command against answers of its own, a host that is gone or a tracker that refuses
among them, and reads what it asked for. A command answers with its exit status, or raises `Died`.
"""

from __future__ import annotations

import json
import os
import re
import shlex
from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, NamedTuple, TypeVar

import landing
import on_host as shared
from dispatch_table import SSH_LOST, answered, host_row, last_lines, size, table, worker_named
from history import Repo as History, commit_of, reached
from landing import Died
from trial import PERSONAL, Worked

T = TypeVar("T")
# Every host's scratch dirs, relative to its home, as ssh and scp resolve it.
STATE_ROOT = ".local/state/dispatch"
CONFLICT, RED = 3, 4  # mq's exits for a branch that does not merge, and for a check that failed
# The keepalive drops a dead connection in ~30s, so `wait` retries rather than hangs; BatchMode,
# since `ps` asks its hosts at once in the background, where a passphrase prompt would have no
# terminal of its own.
SSH_OPTIONS = ("-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=2")
AT_ONCE = ("-o", "ConnectTimeout=5", "-o", "ServerAliveInterval=2", "-o", "ServerAliveCountMax=2")  # before SSH_OPTIONS, as ssh takes an option's first value
FULL = 3  # dispatch-ctl's exit for a machine with no room
LOCKED, UNSTAGED = 3, 4  # `host_gap`'s exits
SLOT_WAIT = 60  # seconds between two rounds of asking machines that were all full
FORWARDED = ("DISPATCH_PERMISSION_MODE", "DISPATCH_EFFORT", "AGENT_FILE_LIMIT")  # the worker's settings, which reach the host as set here
QUEUED = "DISPATCH_QUEUED"  # set for a spawn that `queue run` makes, to the branch it was handed to the queue from
SESSION = "DISPATCH_SESSION"  # set beside it, to the session that asked
START = "QUEUE_START"  # the number `queue` gives each start (`start-numbers`)
NOT_WAITING, NO_QUEUE = 3, 4  # `queue wait`'s exit for a worker the queue knows nothing of, and `queue`'s where no machine keeps one


# ---- the steps -------------------------------------------------------------


@dataclass(frozen=True)
class Run:
    """A command run here, answered with `Done`. `out` is where its output goes: `shown` as its own;
    `kept`, its stdout; `read`, that with its stderr dropped; `both`, the two as one; `relayed`, that
    with each line on stderr as it comes."""

    command: tuple[str, ...]
    out: Literal["shown", "kept", "read", "both", "relayed"] = "shown"
    echo: tuple[str, ...] = ()  # said before it runs, for one that changes something
    cwd: Path | None = None
    input: str | None = None


class Done(NamedTuple):
    code: int
    out: str = ""


@dataclass(frozen=True)
class Together:
    """Commands run at once, answered with a `Done` each."""

    runs: tuple[Run, ...]


@dataclass(frozen=True)
class AsTheyEnd:
    """Commands run at once, answered with an iterator over each one's place and its `Done`, the first to end first."""

    runs: tuple[Run, ...]


@dataclass(frozen=True)
class Tracker:
    """A `tracker` command, answered with what it prints, or None where it refused, which it said. A
    write is said before it runs; `quiet` drops what a refusal says."""

    args: tuple[str, ...]
    write: bool = False
    quiet: bool = False


@dataclass(frozen=True)
class Say:
    line: str  # on stderr
    prefix: str = "dispatch: "


@dataclass(frozen=True)
class Print:
    line: str  # on stdout


@dataclass(frozen=True)
class OnStderr:
    """Steps performed with all that they and their commands print on stderr."""

    steps: Generator


@dataclass(frozen=True)
class Read:
    path: Path  # its text; None where there is no such file


@dataclass(frozen=True)
class Write:
    path: Path
    text: str


@dataclass(frozen=True)
class Edit:
    """A file every branch's dispatcher writes, changed under its lock."""

    path: Path
    change: Callable[[str], str]


@dataclass(frozen=True)
class IsFile:
    path: Path


@dataclass(frozen=True)
class Enter:
    path: Path  # the working directory, from here on


@dataclass(frozen=True)
class Installed:
    command: str  # whether PATH holds it


@dataclass(frozen=True)
class Stdin:
    pass


@dataclass(frozen=True)
class Tossed:
    """What the trial on builds gives a ticket's worker, a `trial.Worked`, None where none runs for it (`trial.for_worker`)."""

    ticket: str
    picked: Mapping[str, str]
    checkout: Path


@dataclass(frozen=True)
class Terminal:
    """The columns and lines of the terminal on stdout, 0 where it does not say; None where it is none."""


@dataclass(frozen=True)
class Wait:
    seconds: int
    what: str
    line: str  # said once the clock is read


@dataclass(frozen=True)
class Now:
    """The time, in UTC, as ISO 8601 to the second."""


@dataclass(frozen=True)
class HistoryOf:
    top: Path  # the `history.Repo` there


@dataclass(frozen=True)
class PullRequests:
    """`landing.on_github` of the ticket, answered with its `Landed`."""

    slug: str
    tickets: Sequence[dict]
    repos: Sequence[str]
    unmerged: Sequence[str]
    tops: Mapping[str, str]


@dataclass(frozen=True)
class Staged:
    """What a host's scratch dir is given, answered with its digest and its files; <setup>, where
    there is one, is the last of them and outside the digest."""

    setup: str


@dataclass(frozen=True)
class BareRepo:
    """The bare repo <at>, a path in <host>'s home, made there to take the pushes of <top>; answered with whether it is there."""

    host: str
    top: Path
    at: str


@dataclass(frozen=True)
class DrawBoard:
    here: Here


@dataclass(frozen=True)
class Follow:
    """`ps --follow`, until it is stopped."""

    caller: Caller
    color: bool


@dataclass(frozen=True)
class Become:
    command: tuple[str, ...]
    without: str = ""  # an environment variable it is not given


Steps = Generator[Any, Any, T]


def run(*command: str, **options: Any) -> Run:
    """A command that changes something, said before it runs, so a step can be redone by hand."""
    return Run(command, echo=command, **options)


# ---- the commands ----------------------------------------------------------


def claim(args: list[str], caller: Caller) -> Steps[int]:
    slug = args[0]
    yield from locate(caller)
    ticket = one_ticket((yield from tracked(slug)), slug)
    # Refused here, since `tracker set` accepts the status a ticket already has.
    if ticket["status"] == "claimed":
        raise Died(f"{slug} is already claimed; a claim is taken from the frontier")
    yield from tracker_wrote("set", slug, "status=claimed", "--message", f"claim {slug}")
    return 0


def prompt(args: list[str], caller: Caller) -> Steps[int]:
    """Kept here until a spawn or resume carries it to the host."""
    here = yield from locate(caller)
    yield Write(here.prompts / f"prompt-{args[0]}.md", (yield Stdin()))
    return 0


def push(args: list[str], caller: Caller) -> Steps[int]:
    """This branch of both repos, each run's listed bases and each ended run's ticket branches, to every
    host with a run of it; a host that fails stops none of the others."""
    here = yield from locate(caller)
    record = yield from recorded(here)
    hosts = hosts_used(record, here.base)
    if not hosts:
        yield Print(f"no run recorded for {here.base}: no host holds it yet")
        return 0
    # This machine cuts ticket branches from these checkouts.
    hosts = [host for host in hosts if not here.on_me(host)]
    ok = True
    for at, probe in (yield AsTheyEnd(tuple(
            Run(("ssh", *AT_ONCE, *SSH_OPTIONS, host, remote_line(("bash", f"{scratch_dir(here, host)}/dispatch-ctl", "probe"))), "both") for host in hosts))):
        host = hosts[at]
        if probe.code == SSH_LOST:
            yield Say(f"{host} did not answer, so nothing was pushed there: {probe.out.strip()}")
            ok = False
            continue
        if probe.code:
            yield Say(f"the runs on {host} could not be read, so no ticket branch moved here goes there: {probe.out.strip()}")
            ok = False
        ok &= yield from push_to(here, host)
        for slug in runs_on(record, here.base, host):
            if not (yield IsFile(here.tickets / f"{slug}.md")):  # retired
                continue
            try:  # one unreadable ticket stops no other
                listed = yield from ticket_listed(here, one_ticket((yield from tracked(slug)), slug))
                ok &= yield from push_listed(here, host, listed)
                if any(line.startswith((f"{session_of(here, slug)} exited ", f"{session_of(here, slug)} gone ")) for line in probe.out.splitlines()):
                    ok &= yield from push_moved(here, host, slug, listed)
            except Died as died:
                yield from told(died)
                ok = False
    return 0 if ok else 1


@dataclass(frozen=True)
class Ctl:
    """`dispatch ctl`'s command line: its own flags, then dispatch-ctl's arguments."""

    host: str
    setup: str
    account: str
    needs: tuple[str, ...]
    flagged: bool  # --account or --needs was given
    args: tuple[str, ...]

    @property
    def sub(self) -> str:
        return self.args[0] if self.args else ""

    @property
    def name(self) -> str:
        """The ticket's slug, where the subcommand takes one."""
        return self.args[1] if self.sub in SLUGGED else ""


SLUGGED = ("spawn", "wait", "stop", "resume", "log", "cleanup")  # dispatch-ctl's commands that take a slug
CTL_FLAGS = {"--host": "user@host", "--account": "the account a record names",
             "--needs": "a capability a host offers (`hosts`)", "--setup-cmd": "the project's setup line"}


def ctl_args(args: Sequence[str], account: str) -> Ctl:
    given: dict[str, list[str]] = {flag: [] for flag in CTL_FLAGS}
    while args and args[0] in CTL_FLAGS:
        if len(args) < 2 or not args[1]:
            raise Died(f"{args[0]} takes {CTL_FLAGS[args[0]]}")
        given[args[0]].append(args[1])
        args = args[2:]
    sub = args[0] if args else ""
    if sub in SLUGGED and len(args) < 2:
        raise Died(f"{sub} takes a ticket's slug")
    if sub in ("spawn", "resume") and (len(args) < 3 or not args[2] or args[2].startswith("-")):
        raise Died(f"{sub} takes the model right after the slug: dispatch ctl {sub} {args[1]} <model>")
    last = {flag: values[-1] if values else "" for flag, values in given.items()}
    return Ctl(last["--host"], last["--setup-cmd"], last["--account"] or account,
               tuple(word for need in given["--needs"] for word in ("--needs", need)),
               bool(given["--account"] or given["--needs"]), tuple(args))


def host_for(asked: Ctl, recorded: str, me: str) -> str:
    """The host the command goes to: the one named, else the one its ticket's run is on; empty for a
    spawn to place and for a probe of every host."""
    host = asked.host or recorded
    placing = not host and asked.sub == "spawn"
    if not host and not asked.sub:
        raise Died("ctl takes a dispatch-ctl command after its flags")
    if not host and not placing and asked.sub != "probe":
        raise Died(f"no run of {asked.name or asked.sub} recorded here; `queue` shows what has not started yet, and --host names the host to run this on")
    if asked.flagged and host:
        raise Died(f"--account and --needs place a spawn, and {asked.name or asked.sub} goes to {host}: pass them to a spawn with no run recorded and no --host")
    if host == "local":
        raise Died(f"--host takes this machine by its name, {me}, as it takes any other")
    return host


def ctl(args: list[str], caller: Caller) -> Steps[int]:
    if args[:1] in ([], ["-h"], ["--help"]):
        yield Become(("bash", str(caller.skill / "dispatch-ctl"), "--help"))
    asked = ctl_args(args, caller.env.get("DISPATCH_ACCOUNT") or "personal")
    if asked.sub == "resume":
        # The host refuses a wrong option too, but only once the ticket is claimed and the host staged.
        options = yield Run(("bash", str(caller.skill / "dispatch-ctl"), "resume-options", *asked.args[1:]), "both")
        if options.code:
            raise Died(options.out.strip().removeprefix("dispatch-ctl: "))
    here = yield from locate(caller)
    name = asked.name
    if asked.sub in ("spawn", "resume"):
        # Refused here, as the host reads no ticket.
        if one_ticket((yield from tracked(name)), name)["needs-user"]:
            raise Died(f"{name} needs the user in the loop: it is worked with them, never handed to a worker")
        # Before anything is staged or recorded, so a mistyped path leaves the host as it was.
        if caller.runner and not (yield IsFile(Path(caller.runner))):
            raise Died(f"DISPATCH_RUNNER={caller.runner} is not a file")
        if asked.sub == "spawn" and (base := caller.env.get(QUEUED, here.base)) != here.base:
            raise Died(f"{here.root} has {here.base} out, and {name} was handed to the queue from {base}; spawn it again from there")
        if not (yield IsFile(here.prompts / f"prompt-{name}.md")):
            raise Died(no_message(name))
    if asked.sub == "spawn" and (mode := caller.env.get("DISPATCH_PERMISSION_MODE")):
        # No machine changes this, so nothing has to be asked or queued to know it.
        yield from mode_taken(here, asked, mode)
    host = host_for(asked, host_of((yield from recorded(here)), here.base, name), here.me)
    if asked.sub == "probe" and not host:
        return (yield from probe_all(here))
    if asked.sub == "spawn":
        if not host and (yield from handed_to_the_queue(here, asked)):
            return 0
        if not host and not (yield Installed("hosts")):
            raise Died(f"no `hosts` here to place {name} from; --host names the host to run it on")
        return (yield from spawn(here, host, asked))
    if asked.sub == "resume":
        return (yield from resume(here, host, asked))
    if asked.sub == "cleanup":
        # Staged, so a host that lost its scratch dir with the run can still forget it.
        yield from stage(here, host, asked.setup)
        if rc := (yield from forward(here, host, asked.args)):
            return rc
        yield from pull_runs(here, host)
        yield from forget_run(here, name)
        return 0
    return (yield from registered(here, host, asked.sub, name, forward(here, host, asked.args)))


def handed_to_the_queue(here: Here, asked: Ctl) -> Steps[bool]:
    """Whether the spawn waits in the queue now, which makes it with --host once a machine has room; false where no
    machine keeps a queue."""
    if not (yield Installed("queue")):
        return False
    env = {key: value for key in ("PATH", *FORWARDED) if (value := here.caller.env.get(key))}
    env |= {"DISPATCH_RUNNER": here.caller.runner} if here.caller.runner else {}
    env |= {SESSION: here.caller.session, QUEUED: here.base, "DISPATCH_ACCOUNT": asked.account}
    setup = ("--setup-cmd", asked.setup) if asked.setup else ()
    harness = yield from harness_of(here, asked.args[2])
    rc = (yield Run(("queue", "add", session_of(here, asked.name), "--account", asked.account, *asked.needs, "--harness", harness, "--",
                     "env", *(f"{key}={value}" for key, value in env.items()),
                     str(here.caller.skill / "dispatch.py"), "ctl", "--host", "{}", *setup, *asked.args))).code
    if rc not in (0, NO_QUEUE):
        raise Died(f"`queue add` failed, so {asked.name} is not started")
    return rc == 0


def session_of(here: Here, name: str) -> str:
    """The worker's tmux session, as dispatch-ctl names it."""
    return f"dispatch-{here.repo}-{name}"


def spawn(here: Here, host: str, asked: Ctl) -> Steps[int]:
    """The ticket's branches cut from this branch's current tip, pushed to a remote host, its round
    carried there and its worker started: on <host>, or, where that is empty, where `hosts place`
    puts it."""
    name = asked.name

    def on(candidate: str) -> Steps[int]:
        if not host:
            yield Say(f"placing {name} on {candidate}")
        yield from stage(here, candidate, asked.setup)
        listed = yield from bring_bases(here, candidate, name, "spawned")
        repos, listed_prompt = spawn_repos(here, candidate, name, listed)
        if not (yield from push_branches(here, candidate, name, listed)):
            raise Died(f"{name} is not spawned: {candidate} did not take its ticket branches, as the lines above say")
        # Written before the spawn runs, so a failed one still says where to look.
        yield Edit(here.runs, lambda record: f"{record}{here.base}\t{name}\t{candidate}\n")
        rc = yield from registered(here, candidate, "spawn", name, carried(here, candidate, "spawn", name, listed_prompt, [*asked.args, *repos], asked.account))
        if rc == FULL and (not host or QUEUED in here.caller.env):  # nothing started there, so the run's record must not send a later command to it
            yield from forget_run(here, name)
        return rc

    if QUEUED in here.caller.env:  # the queue waits, not the spawn it makes
        return (yield from on(host))
    return (yield from in_a_slot(here, host, asked, on))


def resume(here: Here, host: str, asked: Ctl) -> Steps[int]:
    """The run's conversation on the message: the last round fetched and its report imported
    before the worker can replace it, so the context staged carries it, a ticket in `review`
    claimed again, and the bases on the host as they stand here when the worker starts."""
    name = asked.name
    yield from stage(here, host, asked.setup)
    try:
        yield from fetch_round(here, host, one_ticket((yield from tracked(name)), name))
    except Died as died:
        yield from told(died)
        raise Died(f"fetching {name}'s round from {host} failed, so it was not resumed")
    yield from tracker_wrote("import", name, refused=f"the tracker refused {name}'s report, so it was not resumed; the lines above say why")
    # Before anything below can fail, so the ticket never reads as waiting in `review`.
    if one_ticket((yield from tracked(name)), name)["status"] == "review":
        yield from tracker_wrote("set", name, "status=claimed", "--message", f"claim {name}")

    def on(candidate: str) -> Steps[int]:
        yield from bring_bases(here, candidate, name, "resumed")
        return (yield from registered(here, candidate, "resume", name, carried(here, candidate, "resume", name, "", asked.args)))

    return (yield from in_a_slot(here, host, asked, on))


def in_a_slot(here: Here, host: str, asked: Ctl, attempt: Callable[[str], Steps[int]]) -> Steps[int]:
    """<attempt> on <host>, or on each host `hosts place` names where that is empty, until one is not
    a machine full (exit 3); once every one is, they are asked again SLOT_WAIT seconds later."""
    where = f"the machine of {host}" if host else f"any machine {asked.name} may go to"
    while True:
        for candidate in [host] if host else (yield from place_spawn(here, asked.name, asked)):
            if (rc := (yield from attempt(candidate))) != FULL:
                return rc
        yield Wait(SLOT_WAIT, "slot", f"no room on {where}; looking again in {SLOT_WAIT}s")


def carried(here: Here, host: str, sub: str, name: str, listed_prompt: str, args: Sequence[str], account: str = "") -> Steps[int]:
    """The round's prompt, context and runner copied to <host> and `dispatch-ctl <args>` run on them;
    once it starts, its context is the one the next round's is compared with."""
    message = yield Read(here.prompts / f"prompt-{name}.md")
    if message is None:
        raise Died(no_message(name))
    worked = yield from tried_on(here, host, sub, name, args, account)
    args = under(args, worked)
    env = [f"DISPATCH_HARNESS={(yield from harness_of(here, args[2]))}"]
    if sub == "resume":
        # The one no model names, which a run recorded without its base harness ran on.
        env.append(f"DISPATCH_DEFAULT_HARNESS={(yield from harness_of(here, ''))}")
    elif number := here.caller.env.get(START):
        env.append(f"{START}={number}")
    rounds = here.prompts / "round"
    if sub == "spawn":
        yield Write(rounds / f"listed-{name}", listed_prompt)
    listed = (yield Read(rounds / f"listed-{name}")) or ""
    context = yield Tracker(("context", name))
    if context is None:
        raise Died(f"could not assemble {name}'s prompt; `tracker context {name}` says why")
    last = rounds / f"ticket-{name}.md"
    told_worker, whole = round_files(sub, context, message, listed, (yield Read(last)))
    files = {rounds / f"prompt-{name}.md": told_worker, rounds / f"context-{name}.md": whole}
    for path, text in files.items():
        yield Write(path, text)
    # The side goes as a file, one that says none where there is none: the command is echoed to whoever dispatched it.
    of_trial = [f"tried-{name}", *([f"skill-{name}"] if worked and worked.skill_text else [])]
    yield from copy_to(here, host, {path.name: path for path in (*files, *(rounds / one for one in of_trial))})
    if here.caller.runner:
        # Copied as runner-<slug>, so it can replace no scratch-dir file (the manifest, say) and no
        # other ticket's runner; dispatch-ctl gets the name and finds it beside itself.
        yield from copy_to(here, host, {f"runner-{name}": Path(here.caller.runner)})
        env.append(f"DISPATCH_RUNNER=runner-{name}")
    if rc := (yield from forward(here, host, args, env)):
        return rc
    yield Write(last, context)
    yield from said_tried(name, worked)
    return 0


def tried_on(here: Here, host: str, sub: str, name: str, args: Sequence[str], account: str) -> Steps[Worked | None]:
    """What a trial gives the ticket's worker. It is settled at the spawn and kept among the round's files, a skill's text
    whole, so that a resume goes on as the round before did, the trial ended or taken away meanwhile or not."""
    kept = here.prompts / "round" / f"tried-{name}"
    if sub == "resume":
        if (yield Read(kept)) is None:  # its spawn, by an mx without trials, wrote none
            yield Write(kept, "")
        return (yield from tried_before(here, name))
    effort = args[args.index("--effort") + 1] if "--effort" in args[:-1] else here.caller.env.get("DISPATCH_EFFORT") or "medium"
    worked = yield Tossed(f"{here.repo} {name}", {"model": args[2], "effort": effort}, here.root)
    if worked and (yield from account_of(host, account)) != PERSONAL:
        worked = None
    if worked and worked.skill_text:
        yield Write(kept.with_name(f"skill-{name}"), (yield Read(here.caller.skill.parents[1] / "trials" / worked.value)) or "")
    yield Write(kept, json.dumps(asdict(worked)) if worked else "")
    return worked


def tried_before(here: Here, name: str) -> Steps[Worked | None]:
    held = yield Read(here.prompts / "round" / f"tried-{name}")
    return Worked(**json.loads(held)) if held else None


def account_of(host: str, spawns: str) -> Steps[str]:
    """The account the host works on, `spawns`, the spawn's own, where the machines list gives it none."""
    if not (yield Installed("hosts")):
        return spawns
    listed = yield Run(("hosts", "targets", "--json"), "kept")
    return next((one["account"] for one in json.loads(listed.out or "[]") if one["target"] == host), None) or spawns


def under(args: Sequence[str], worked: Worked | None) -> list[str]:
    """dispatch-ctl's arguments as the trial has them."""
    args = list(args)
    if worked and worked.value and worked.changes == "model":
        args[2] = worked.value
    elif worked and worked.value and worked.changes == "effort":
        if "--effort" in args[:-1]:
            del args[(at := args.index("--effort")):at + 2]
        args += ["--effort", worked.value]
    return args


def said_tried(name: str, worked: Worked | None) -> Steps[None]:
    if worked:
        yield Say(f"{name} is under the trial {worked.trial}, which sets part of what its worker gets: until that is ended, tell the user of {name} neither the model, "
                  "the effort nor the skill text it runs by")


def no_message(name: str) -> str:
    return f"no message for {name} here; write one: dispatch prompt {name} < <file>"


def harness_of(here: Here, model: str) -> Steps[str]:
    """The base harness <model> runs on."""
    said = yield Run((str(here.caller.skill.parents[1] / "adapters" / "runs-on"), model), "kept")
    if said.code != 0:
        raise Died(f"`runs-on {model}` failed, so nothing says which base harness the worker runs on")
    return said.out.strip()


def mode_taken(here: Here, asked: Ctl, mode: str) -> Steps[None]:
    """Dies where no worker on the spawn's model runs in the permission mode set here."""
    harness = yield from harness_of(here, asked.args[2])
    side = here.caller.skill.parents[1] / "adapters" / harness / f"{harness}_worker.sh"
    said = yield Run(("bash", "-c", 'source "$1" && mode=$2 && harness_takes_mode', "-", str(side), mode), "kept")
    if said.code:
        raise Died(f"{session_of(here, asked.name)} cannot run on {asked.args[2]} here: {said.out.strip() or f'no worker runs on {harness}'}")


def forward(here: Here, host: str, args: Sequence[str], env: Sequence[str] = ()) -> Steps[int]:
    """`dispatch-ctl <args>` on <host>, with the worker's settings set here; unset, the host's
    default holds. Exit 3 is that machine with no room."""
    settings = [f"{key}={value}" for key in FORWARDED if (value := here.caller.env.get(key))]
    return (yield on_host(here, host, "env", *settings, *env, "bash", f"{scratch_dir(here, host)}/dispatch-ctl", *args, shown=True)).code


def place_spawn(here: Here, name: str, asked: Ctl) -> Steps[list[str]]:
    """The user@hosts `hosts place` names for this spawn, best first; none while each is full or down."""
    placed = yield Run(("hosts", "place", asked.account, *asked.needs, "--harness", (yield from harness_of(here, asked.args[2]))), "kept")
    if placed.code == 0:
        return [line.split("\t")[0] for line in placed.out.splitlines()]
    if placed.code == 3:
        return []
    if placed.code == 1:
        raise Died(f"no worker host could ever take {name}; `hosts place` says why above")
    raise Died(f"`hosts place` failed, so no host was chosen for {name}")


def wait(args: list[str], caller: Caller) -> Steps[int]:
    here = yield from locate(caller)
    slug, options = args[0], args[1:]
    if (yield Installed("queue")):
        began = datetime.fromisoformat((yield Now()))
        at = options.index("--deadline") if "--deadline" in options[:-1] else len(options)
        until = options[at:at + 2]
        asked = ("queue", "wait", session_of(here, slug))
        if host_of((yield from recorded(here)), here.base, slug):
            # The record is written as the start begins. The run it names is waited for with the queue away, too.
            rc = (yield Run((*asked, *until, "--now"))).code
            rc = NOT_WAITING if rc == SSH_LOST else rc
        else:
            rc = yield from asked_until_it_answers("the queue", until, lambda left: Run((*asked, *left)))
        if rc not in (0, NOT_WAITING, NO_QUEUE):
            return rc
        options = with_deadline_less(options, int((datetime.fromisoformat((yield Now())) - began).total_seconds()))
    host = yield from ticket_host(here, slug)
    yield from said_tried(slug, (yield from tried_before(here, slug)))  # what a start from the queue said went to the queue's log
    return (yield from registered(here, host, "wait", slug, asked_until_it_answers(host, options, lambda left: on_host(
        here, host, "bash", f"{scratch_dir(here, host)}/dispatch-ctl", "wait", slug, *left))))


def asked_until_it_answers(host: str, options: Sequence[str], waiting: Callable[[Sequence[str]], Run]) -> Steps[int]:
    """The exit status of <waiting>, asked again while its connection is lost, with what is left of the --deadline in <options>."""
    began, lost = datetime.fromisoformat((yield Now())), 0
    while lost < 8:  # a lost connection is retried for two minutes
        asked = datetime.fromisoformat((yield Now()))
        rc = (yield waiting(with_deadline_less(options, int((asked - began).total_seconds())))).code
        if rc != SSH_LOST:
            return rc
        # A wait lasts hours, and one connection that held says the host was there: only what failed since then counts.
        held = datetime.fromisoformat((yield Now())) - asked
        lost = 1 if held.total_seconds() >= 60 else lost + 1
        yield Wait(15, "retry", f"no connection to {host} (attempt {lost} of 8); retrying in 15s")
    raise Died(f"{host} unreachable for two minutes; probe it when it is back and arm a new wait")


def with_deadline_less(args: Sequence[str], spent: int) -> list[str]:
    """A wait's arguments with the seconds it has already taken off its --deadline."""
    return [str(max(0, int(one) - spent)) if before == "--deadline" and one.isdecimal() else one for before, one in zip(["", *args], args)]


def fetch(args: list[str], caller: Caller) -> Steps[int]:
    here = yield from locate(caller)
    ticket = one_ticket((yield from tracked(args[0])), args[0])
    yield from fetch_round(here, (yield from ticket_host(here, args[0])), ticket)
    return 0


def review(args: list[str], caller: Caller) -> Steps[int]:
    slug, rest = args[0], args[1:]
    if rest not in ([], ["--merge"]) and (rest[:2] != ["--merge", "--verify"] or len(rest) > 3):
        raise Died("review takes --merge, then --verify <cmd>, after the slug, or nothing")
    verify = rest[2] if len(rest) > 2 else ""
    if rest[:2] == ["--merge", "--verify"] and not verify:
        raise Died("--verify takes the command that checks a merge")
    here = yield from locate(caller)
    read = yield from tracked(slug)
    listed = Listed(here, one_ticket(read, slug)["parent"])
    if rest:
        yield from merge_ticket(here, read, slug, verify, listed)
    return (yield from landed_round(here, read, slug, ["land", slug, *rest[:1]], "review", listed))


def accept(args: list[str], caller: Caller) -> Steps[int]:
    """`tracker accept` on the ticket, then retires its trees and each child's run. A childless
    ticket goes through `merge_ticket` and `landed_round`; a parent's squashed or rebased PRs are
    recorded first (`land_on_github`)."""
    slug, rest = args[0], args[1:]
    if rest and (rest[0] != "--verify" or len(rest) > 2):
        raise Died("accept takes --verify <cmd> after the slug, or nothing")
    verify = rest[1] if len(rest) > 1 else ""
    if rest and not verify:
        raise Died("--verify takes the command that checks a merge")
    here = yield from locate(caller)
    read = yield from tracked()
    parent = one_ticket(read, slug)["parent"]
    listed = Listed(here, parent)
    if not [one for one in read["tickets"] if one["parent"] == slug]:
        yield from merge_ticket(here, read, slug, verify, listed)
        return (yield from landed_round(here, read, slug, ["accept", slug], "accept", listed))
    ok = True
    named = any(one["repos"] for one in read["tickets"] if slug in (one["slug"], one["parent"]))
    if named:
        unmerged = unmerged_in((yield from listed.repos()), f"refs/heads/{slug}")
        if unmerged:
            ok = yield from land_on_github(here, read, slug, unmerged, listed)
    # Each child's listed branches merged into this ticket's branch, where retire checks them.
    listed = Listed(here, slug)
    if named:
        yield from listed.repos()
    said = yield Tracker(("accept", slug), write=True)
    if said is None:
        raise Died()
    yield from retire_trees()
    yield DrawBoard(here)
    # Each child's run is recorded under the parent's branch.
    for child in (one for one in json.loads(said)["tickets"] if one["slug"] != slug):
        try:
            ok &= yield from retire(replace(here, base=slug), child["slug"], child["repos"], listed)
        except Died as died:
            yield from told(died)
            ok = False
    return 0 if ok else 1


def told(died: Died) -> Steps[None]:
    if died.said:
        yield Say(died.said)


# ---- where a command runs --------------------------------------------------


@dataclass(frozen=True)
class Caller:
    """Who runs a command: this machine as the run record and the placer name a host, whose commands
    run here rather than over ssh, and whose ticket branches are cut from the checkouts here rather
    than pushed to bare repos; the home and environment it runs in, and dispatch's own process."""

    me: str
    home: Path
    env: Mapping[str, str]
    skill: Path  # where dispatch's scripts are
    session: str = ""  # the id of the agent's session that runs it, empty for a person's shell
    pid: int = 0
    runner: str = ""  # DISPATCH_RUNNER's file, absolute


@dataclass(frozen=True)
class Here:
    """The checkout a command runs in: the code repo's root and the branch it has out, the
    tracker's root, and the agent repo and its branch; the project's name and its dispatch state."""

    caller: Caller
    root: Path
    base: str
    tickets: Path
    agent: Path
    agent_base: str
    repo: str
    state: Path  # the run record and the staged messages, beside the history

    @property
    def me(self) -> str:
        return self.caller.me

    def on_me(self, host: str) -> bool:
        return host == self.me

    @property
    def runs(self) -> Path:
        return self.state / "runs"

    @property
    def prompts(self) -> Path:
        return self.state / "prompts" / self.base

    @property
    def diffviews(self) -> Path:
        return self.agent / "diffviews"


def locate(caller: Caller) -> Steps[Here]:
    """The repos, branches and paths every command works with, from the checkout it runs in, which
    becomes the working directory the tracker reads from."""
    top = yield from git_said(Path(), "rev-parse", "--show-toplevel")
    if top is None:
        raise Died("not in a git worktree")
    root = Path(top)
    yield Enter(root)
    base = yield from git_said(root, "branch", "--show-current")
    if not base:
        raise Died("detached HEAD; run this on the branch the ticket branches cut from")
    said = yield Tracker(("root",))
    if said is None:
        raise Died()
    tickets = Path(said.strip())
    agent = tickets.parent
    if (yield from git_said(agent, "rev-parse", "--show-toplevel")) != str(agent):
        raise Died(f"{agent} is no git repo of its own, so this project is not two repos yet; /mx:project-setup splits it out")
    # The agent repo's base is the branch its main checkout has out, where ticket files are written.
    agent_base = yield from git_said(agent, "branch", "--show-current")
    if not agent_base:
        raise Died(f"{agent} is on a detached HEAD; ticket files are written on the branch it has out")
    # Its git directory with every link resolved, so each checkout finds one record of runs.
    gitdir = yield from git_said(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    # The repo's name, off <repo>/.git in a checkout or <repo>.git in a bare repo.
    here = Here(caller, root, base, tickets, agent, agent_base, os.path.basename(gitdir.removesuffix(".git").rstrip("/")),
                Path(gitdir) / "dispatch")
    yield from adopt_local(here.runs, here.me)
    return here


def scratch_dir(here: Here, host: str) -> str:
    """One per repo and branch, so a dispatcher on another branch, maybe on another plugin version,
    never replaces the scripts this one's workers run."""
    at = f"{STATE_ROOT}/{here.repo}-{here.base}"
    return f"{here.caller.home}/{at}" if here.on_me(host) else at


# ---- the tracker -----------------------------------------------------------


def tracker_wrote(*args: str, refused: str = "") -> Steps[None]:
    """A tracker write, its output shown; one it refuses stops the command, saying <refused>."""
    said = yield Tracker(args, write=True)
    if said is None:
        raise Died(refused)
    if said:
        yield Print(said.removesuffix("\n"))


def tracked(slug: str = "") -> Steps[dict]:
    """`tracker data` of the ticket, or of every ticket, each of which has to read: what dispatch does with
    them all takes a ticket that is missing for one that is gone."""
    said = yield Tracker(("data", *([slug] if slug else [])))
    if said is None:
        raise Died()
    if (read := json.loads(said)).get("unread"):
        raise Died(f"this needs every ticket to read, and does not go on without {', '.join(one['slug'] for one in read['unread'])}")
    return read


def one_ticket(read: dict, slug: str) -> dict:
    found = next((one for one in read["tickets"] if one["slug"] == slug), None)
    if found is None:
        raise Died(f"no ticket {slug} in the tracker at {read['root']}")
    return found


def retire_trees() -> Steps[None]:
    """`tracker retire` after a committed `done`; a refusal is said, and the `done` stands."""
    try:
        yield from tracker_wrote("retire", refused="the done is committed, and `tracker retire` refused; run it again once that is fixed")
    except Died as died:
        yield from told(died)


# ---- the repos -------------------------------------------------------------


@dataclass(frozen=True)
class Repo:
    """A repo a round lands in, by its checkout, and the branches its ticket branch merges into:
    a listed repo's are local and origin's trunk where both exist, as a local merge lands on one
    and a PR's on the other."""

    top: Path
    onto: tuple[str, ...]
    into: str  # the local branch a merge made here lands on
    history: History = field(repr=False)
    check: str = ""  # what that merge has to pass, as the repo list names it
    setup: str = ""  # what sets that merge's worktree up first, as the repo list names it

    def tip(self, ref: str) -> str | None:
        return self.history.refs().at.get(ref)

    def holds(self, tip: str) -> bool:
        """Whether <tip> has merged into one of the branches its ticket branch merges into."""
        return any(reached(self.history, tip, onto) for onto in self.onto)


@dataclass
class Listed:
    """The repos `tracker repos` lists, read on first use, each based on the parent ticket's
    branch where it has one, else on its trunk."""

    here: Here
    parent: str | None
    read: dict[str, Repo] | None = field(default=None, repr=False)

    def repos(self) -> Steps[dict[str, Repo]]:
        if self.read is None:
            said = yield Tracker(("repos",))
            if said is None:
                raise Died()
            read = {}
            for line in said.splitlines():
                name, path, integration, check, setup = line.split("\t")
                history = yield HistoryOf(Path(path))
                if self.parent and f"refs/heads/{self.parent}" in history.refs().at:
                    read[name] = Repo(Path(path), (self.parent,), self.parent, history, check, setup)
                    continue
                onto = tuple(ref for ref in (integration, f"origin/{integration}") if commit_of(history, ref))
                read[name] = Repo(Path(path), onto, integration, history, check, setup)
            self.read = read
        return self.read

    def loaded(self) -> dict[str, Repo]:
        """The repos read so far: none where nothing asked for them."""
        return self.read or {}

    def all(self) -> Steps[dict[str, Repo]]:
        """Every repo a round may land in, the code and agent repos first, the listed ones as read so far."""
        return {**(yield from own_repos(self.here)), **self.loaded()}


def own_repos(here: Here) -> Steps[dict[str, Repo]]:
    """The code and agent repos."""
    return {"code": Repo(here.root, (here.base,), here.base, (yield HistoryOf(here.root))),
            "agent": Repo(here.agent, (here.agent_base,), here.agent_base, (yield HistoryOf(here.agent)))}


def tops_of(repos: Mapping[str, Repo]) -> dict[str, str]:
    return {name: str(repo.top) for name, repo in repos.items()}


def histories_of(repos: Mapping[str, Repo]) -> dict[str, History]:
    return {name: repo.history for name, repo in repos.items()}


def unmerged_in(repos: Mapping[str, Repo], ref: str) -> list[str]:
    return [name for name, repo in repos.items() if (tip := repo.tip(ref)) and not repo.holds(tip)]


@dataclass(frozen=True)
class TicketRepos:
    """The listed repos a ticket's `repos:` names, and the ref each ticket branch cuts from: of local
    and origin's trunk, the one ahead, the local one where they have diverged."""

    repos: Mapping[str, Repo]
    cut_from: Mapping[str, str]
    listed: Listed


def ticket_listed(here: Here, ticket: dict) -> Steps[TicketRepos]:
    """The list is read only where the ticket names a repo."""
    listed = Listed(here, ticket["parent"])
    repos = named_in((yield from listed.repos()), ticket) if ticket["repos"] else {}
    return TicketRepos(repos, {name: cut_from(repo) for name, repo in repos.items()}, listed)


def named_in(repos: Mapping[str, Repo], ticket: dict) -> dict[str, Repo]:
    """The repos the ticket's `repos:` names."""
    for name in ticket["repos"]:
        if name not in repos:
            raise Died(f"{ticket['slug']}'s repos: names {name}, which `tracker repos` does not list")
    return {name: repos[name] for name in ticket["repos"]}


def cut_from(repo: Repo) -> str:
    if len(repo.onto) > 1 and reached(repo.history, repo.onto[0], repo.onto[1]):
        return repo.onto[1]
    return repo.onto[0] if repo.onto else ""


def remote_of(here: Here, repo: str, host: str) -> str:
    """The remote for <host> in a repo here. A listed repo's carries the project's name, since that
    repo may be another project's code repo with a remote of its own for the host."""
    remote = re.sub(r"[@.]", "-", host)
    return remote if repo in ("code", "agent") else f"{remote}-{here.repo}"


def git_said(top: Path, *args: str) -> Steps[str | None]:
    """A git read's output, stripped; None where it failed."""
    said = yield Run(("git", "-C", str(top), *args), "read")
    return said.out.strip() if said.code == 0 else None


# ---- the run record ----------------------------------------------------------
# base TAB slug TAB host, a line per run; the newest line of a slug wins.


def recorded(here: Here) -> Steps[str]:
    return (yield Read(here.runs)) or ""


def run_lines(record: str) -> list[tuple[str, str, str]]:
    return [(cells[0], cells[1], cells[2]) for line in record.splitlines() if len(cells := line.split("\t", 2)) == 3]


def host_of(record: str, base: str, name: str) -> str:
    """The host <name> last ran on from <base>; empty when it never has."""
    return next((host for at, slug, host in reversed(run_lines(record)) if (at, slug) == (base, name)), "")


def runs_on(record: str, base: str, host: str) -> list[str]:
    """Every ticket <base> has a run of there."""
    last = {slug: on for at, slug, on in run_lines(record) if at == base}
    return [slug for slug, on in last.items() if on == host]


def hosts_used(record: str, base: str) -> list[str]:
    """Every host <base> has had a run on, once each."""
    return list(dict.fromkeys(host for at, _, host in run_lines(record) if at == base))


def adopt_local(record: Path, me: str) -> Steps[None]:
    """Renames `local` in a run record to this machine's name, which it was recorded under before it
    was named like any other host, so a run started then is still found."""
    if "\tlocal\n" in ((yield Read(record)) or ""):
        yield Edit(record, lambda text: re.sub(r"\tlocal$", f"\t{me}", text, flags=re.M))


def forget_run(here: Here, name: str) -> Steps[None]:
    """Drops <name>'s lines for this branch, once its run is cleaned up."""
    if (yield Read(here.runs)) is not None:
        yield Edit(here.runs, lambda record: forgotten(record, here.base, name))
    register = here.caller.home / REGISTER
    if (yield Read(register)) is not None:
        yield Edit(register, lambda text: "".join(f"{line}\n" for line in text.splitlines() if not of_run(line, here, name)))


def forgotten(record: str, base: str, name: str) -> str:
    return "".join(f"{line}\n" for line in record.splitlines() if line.split("\t")[:2] != [base, name])


# ---- the register of sessions ------------------------------------------------
# session TAB last TAB at TAB host TAB dispatch state dir TAB base TAB slug, a line for each session that started, resumed
# or waited on a run from this machine, the newest last. `last` is what it did last, or `ended` once it saw the run end;
# the session is `-` for a person's shell. One file for every repo here, so a session is found from anywhere.

REGISTER = f"{STATE_ROOT}/sessions"
LAST = {"spawn": "started", "resume": "resumed", "wait": "waited"}


def registered(here: Here, host: str, sub: str, name: str, command: Steps[int]) -> Steps[int]:
    """<command>, which runs dispatch-ctl's <sub> on <host>, with what it makes known of <name>'s run on the register: a
    start once it took, a wait as it begins, and the end that a wait or a stop saw."""
    def note(last: str) -> Steps[None]:
        at = yield Now()

        def noted(text: str) -> str:
            theirs = here.caller.session or "-"
            kept = [line for line in text.splitlines() if not (of_run(line, here, name) and line.startswith(f"{theirs}\t"))]
            return "".join(f"{line}\n" for line in [*kept, "\t".join((theirs, last, at, host, str(here.state), here.base, name))])
        yield Edit(here.caller.home / REGISTER, noted)

    if sub == "wait":
        yield from note(LAST[sub])
    rc = yield from command
    if rc == 0 and sub in ("spawn", "resume"):
        yield from note(LAST[sub])
    if (sub, rc) in (("wait", 0), ("wait", 1), ("stop", 0)):  # a wait's 1 is a run that is gone
        yield from note("ended")
    return rc


def of_run(line: str, here: Here, name: str) -> bool:
    return line.split("\t")[4:] == [str(here.state), here.base, name]


def runs_of(register: str, sessions: Sequence[str]) -> list[list[str]]:
    """The host, base, slug, last and at of each run one of <sessions> is on the register for, the newest first; what any
    session did last to a run says how it stands."""
    lines = [line.split("\t") for line in register.splitlines()]
    theirs = {tuple(run) for session, _, _, _, *run in lines if session in sessions}
    newest = {tuple(run): (at, last, host) for _, last, at, host, *run in lines}  # the file's order is that of time
    return [[host, *run[1:], last, at] for run, (at, last, host) in sorted(newest.items(), key=lambda one: one[1], reverse=True) if run in theirs]


def ticket_host(here: Here, slug: str) -> Steps[str]:
    host = host_of((yield from recorded(here)), here.base, slug)
    if not host:
        raise Died(f"no run of {slug} recorded here; spawn it: dispatch ctl spawn {slug} <model>")
    return host


# ---- the hosts -------------------------------------------------------------


def on_host(here: Here, host: str, *command: str, shown: bool = False, **options: Any) -> Run:
    """A command on a worker host, run here for this machine."""
    return Run(reaching(here.me, host, command), echo=("on_host", host, *command) if shown else (), **options)


def look(me: str, host: str, *command: str, **options: Any) -> Run:
    """A command on a host, against its default tmux server, whichever server the caller is in."""
    return Run(reaching(me, host, ("env", "-u", "TMUX", *command) if host == me else command), **options)


def reaching(me: str, host: str, command: Sequence[str]) -> tuple[str, ...]:
    return tuple(command) if host == me else ("ssh", *SSH_OPTIONS, host, remote_line(command))


def remote_line(words: Sequence[str]) -> str:
    """Each word quoted for the remote login shell, which ssh hands one joined line; a leading `=`
    is escaped too, since zsh reads `=ls` as the path of ls."""
    quoted = (shlex.quote(word) for word in words)
    return " ".join("\\" + one if one.startswith("=") else one for one in quoted)


def copy_to(here: Here, host: str, files: Mapping[str, Path]) -> Steps[None]:
    """Each file into <host>'s scratch dir under the name given, through a side directory and a
    rename, never in place: bash reads a running runner by offset, so new bytes under it would run
    from the middle. The side directory carries this pid, so two dispatchers staging one scratch dir
    never publish each other's files."""
    into = scratch_dir(here, host)
    staging = f"{into}/.staging.{here.caller.pid}"
    sources = [str(path) for path in files.values()]
    copying = run("cp", *sources, f"{staging}/") if here.on_me(host) else run("scp", *SSH_OPTIONS, "-q", *sources, f"{host}:{staging}/")
    for step in (on_host(here, host, "mkdir", "-p", staging, shown=True), copying,
                 *(on_host(here, host, "mv", f"{staging}/{path.name}", f"{into}/{name}", shown=True) for name, path in files.items()),
                 on_host(here, host, "rmdir", staging)):
        if (yield step).code != 0:
            raise Died(f"copying {', '.join(files)} to {host}:{into} failed")


def stage(here: Here, host: str, setup: str) -> Steps[None]:
    """The git remotes here, then dispatch-ctl and what it runs copied to the host's scratch dir and
    `dispatch-ctl init`, skipped where its `stamp`, their digest, already matches. <setup> is staged
    as `setup`, which every later spawn there runs until another --setup-cmd."""
    scratch = scratch_dir(here, host)
    stamp, files = yield Staged(setup)
    # Before the stamp check: the remotes are this machine's, the stamp the host's.
    if not here.on_me(host):
        remote = remote_of(here, "code", host)
        for top, bare in ((here.root, f"{here.repo}.git"), (here.agent, f"{here.repo}-agent.git")):
            if not (yield from host_remote(top, remote, f"{host}:repos/dispatch/{bare}")):
                raise Died(f"staging {host} stopped at its git remotes; the line above says why")
    if (yield on_host(here, host, "cat", f"{scratch}/stamp", out="read")).out.strip() == stamp:
        # A new --setup-cmd is all a staged host still takes.
        if setup:
            yield from copy_to(here, host, {"setup": files[-1]})
        return
    # A locked host fails here, before anything is written: its login lands in `/`.
    if (yield on_host(here, host, "mkdir", "-p", scratch, shown=True)).code != 0:
        raise Died(f"{host}: {locked_said(host)}" if (yield host_gap(here, host)).code == LOCKED else f"cannot reach {host}")
    yield from copy_to(here, host, {path.name: path for path in files})
    if not here.on_me(host):
        for top, bare in ((here.root, f"{here.repo}.git"), (here.agent, f"{here.repo}-agent.git")):
            if not (yield BareRepo(host, top, f"repos/dispatch/{bare}")):
                raise Died(f"staging {host} stopped at its bare repos; the line above says why")
    # This machine's checkouts are its own; the empty three take a remote host's defaults for its
    # bare repos and worktree dir.
    checkouts = (str(here.root), str(here.root.parent), str(here.agent)) if here.on_me(host) else ("", "", "")
    if (yield on_host(here, host, "bash", f"{scratch}/dispatch-ctl", "init", here.repo, here.base, *checkouts, here.agent_base,
                      shown=True)).code != 0:
        raise Died(f"init on {host} failed")
    # Last, so a staging that broke halfway is redone.
    yield on_host(here, host, "tee", f"{scratch}/stamp", input=f"{stamp}\n", out="kept")


def host_remote(top: Path, remote: str, url: str) -> Steps[bool]:
    """Adds <remote> for <url> in <top> where missing. One at another of the host's dispatch repos
    (the project was renamed) is repointed; one anywhere else is somebody else's, and fails."""
    at = yield from git_said(top, "remote", "get-url", remote)
    if at == url:
        return True
    if at is not None and not (at.startswith(url.split(":")[0] + ":repos/dispatch/") and at.endswith(".git")):
        yield Say(f"remote {remote} at {top} names {at}, not {url}, the host's bare repo, so nothing is pushed there")
        return False
    return (yield run("git", "-C", str(top), "remote", "add" if at is None else "set-url", remote, url)).code == 0


def bring_bases(here: Here, host: str, name: str, started: str) -> Steps[TicketRepos]:
    """This branch and the bases of the listed repos the ticket names, on <host>; answered with those
    repos. One the host does not take stops the round, which is then not <started>."""
    if not (yield from push_to(here, host)):
        raise Died(f"{name} is not {started}: {host} did not take this branch's tip, as the lines above say")
    listed = yield from ticket_listed(here, one_ticket((yield from tracked(name)), name))
    if not here.on_me(host) and not (yield from push_listed(here, host, listed)):
        raise Died(f"{name} is not {started}: {host} did not take the base of a listed repo, as the lines above say")
    return listed


def push_to(here: Here, host: str) -> Steps[bool]:
    """This branch of the code and agent repos to <host>; this machine cuts ticket branches from
    these checkouts."""
    if here.on_me(host):
        return True
    ok = True
    for name, top, base in (("agent", here.agent, here.agent_base), ("code", here.root, here.base)):
        ok &= yield from push_named(host, f"{base} of the {name} repo", top, remote_of(here, name, host), base)
    return ok


def push_listed(here: Here, host: str, listed: TicketRepos) -> Steps[bool]:
    """Each listed base the ticket names to its bare repo on <host>, origin/<trunk> arriving as <trunk>."""
    ok = True
    for name, repo in listed.repos.items():
        remote, bare = remote_of(here, name, host), f"repos/dispatch/{here.repo}-{name}.git"
        if not ((yield from host_remote(repo.top, remote, f"{host}:{bare}")) and (yield BareRepo(host, repo.top, bare))):
            ok = False
            continue
        # Forced: the host's copy is dispatch's own, and the base may switch between local and origin's.
        base = listed.cut_from[name]
        ok &= yield from push_named(host, f"{base} of {name}", repo.top, remote, f"+{base}:refs/heads/{base.removeprefix('origin/')}")
    return ok


def push_named(host: str, what: str, top: Path, remote: str, refspec: str, into_worktree: bool = False) -> Steps[bool]:
    """Pushes <refspec> from <top> to <remote>, git's lines shown as they come; a refusal is named
    with the reason the host's git gave."""
    pushed = yield run(*shared.push(top, remote, refspec, into_worktree=into_worktree), out="relayed")
    if pushed.code != 0:
        yield Say(f"pushing {what} to {host} failed: {refused_for(pushed.out) or 'the lines above say why'}")
    return pushed.code == 0


def refused_for(said: str) -> str:
    """The reason in a refused push's ` ! [remote rejected] main -> main (branch is currently checked out)`."""
    return next((found[1] for line in said.splitlines() if (found := re.match(r"^ ! \[[^]]*\] .* \((.*)\)$", line))), "")


def push_branches(here: Here, host: str, slug: str, listed: TicketRepos) -> Steps[bool]:
    """Each ticket/<slug> branch this machine holds, in the code, agent and listed repos, to <host>,
    so a spawn there starts on it. The push moves the remote-tracking ref, which a fetch reads as the
    tip last fetched (`fetched_over`). Never forced: a host whose branch is ahead, or out in a
    worktree there at another tip, refuses."""
    if here.on_me(host):
        return True
    branch = f"ticket/{slug}"
    for name, repo in {**(yield from own_repos(here)), **listed.repos}.items():
        if not repo.tip(f"refs/heads/{branch}"):
            continue
        if not (yield from push_named(host, f"{branch} of the {name} repo", repo.top, remote_of(here, name, host), f"{branch}:refs/heads/{branch}")):
            yield Say(f"a host whose branch is ahead wants `dispatch fetch {slug}` first. One with it out in a worktree at another tip wants `dispatch push`, once its run has ended.")
            return False
    return True


def push_moved(here: Here, host: str, slug: str, listed: TicketRepos) -> Steps[bool]:
    """Each ticket/<slug> branch moved here since its last fetch or push, to <host> and into the worktree
    of its ended run. git refuses one whose branch or files hold what this machine lacks."""
    branch, ok = f"ticket/{slug}", True
    for name, repo in {**(yield from own_repos(here)), **listed.repos}.items():
        remote, tip = remote_of(here, name, host), repo.tip(f"refs/heads/{branch}")
        if tip and tip != repo.tip(f"refs/remotes/{remote}/{branch}"):
            ok &= yield from push_named(host, f"{branch} of the {name} repo", repo.top, remote, f"{branch}:refs/heads/{branch}", into_worktree=True)
    if not ok:
        yield Say(f"where the host's branch has commits this one lacks, `dispatch fetch {slug}` brings them or says how to keep both. One whose worktree has uncommitted changes wants its worker resumed "
                  f"to commit them (`dispatch ctl resume {slug} <model> --because unblocked`), then `dispatch push` once that has ended.")
    return ok


def spawn_repos(here: Here, host: str, slug: str, listed: TicketRepos) -> tuple[list[str], str]:
    """A spawn's --repo group per listed repo the ticket names, and the worker's lines for them. A
    listed repo inside the project sits at its path there in the worktree; one outside it beside the
    worktree, at `../<name>-<slug>`."""
    if not listed.repos:
        return [], ""
    lines = [f"The listed repos your ticket names are each on `ticket/{slug}`, cut from the branch named here, at the path given; that branch is yours as the other two are, and your work in that repo is committed on it:"]
    groups: list[str] = []
    project = here.agent.parent
    for name, repo in listed.repos.items():
        place = str(repo.top.relative_to(project)) if project in repo.top.parents else ""
        # The base by its name on the host, where origin/<trunk> is <trunk>.
        base = listed.cut_from[name] if here.on_me(host) else listed.cut_from[name].removeprefix("origin/")
        groups += ["--repo", name, base, place, str(repo.top) if here.on_me(host) else ""]
        lines.append(f"- {name}: `{place}/` in your worktree, from `{base}`" if place
                     else f"- {name}: `../{name}-{slug}`, beside your worktree, from `{base}`")
    return groups, "\n".join(lines)


def host_gap(here: Here, host: str) -> Run:
    """Exits on why a host that answers ssh has no probe to give: LOCKED, its home is not there, which
    is how a host whose /home stays encrypted after a boot reads until it is unlocked; UNSTAGED, its
    scratch dir holds no dispatch-ctl, its home emptied or lost since the run was spawned; 0 neither,
    the probe itself failed. Anything else is ssh's own exit."""
    return on_host(here, host, "sh", "-c", f'test -d "$HOME" || exit {LOCKED}; test -f "$1" || exit {UNSTAGED}', "sh",
                   f"{scratch_dir(here, host)}/dispatch-ctl")


def locked_said(host: str) -> str:
    return f"its /home is locked: `hosts unlock {host.split('@', 1)[-1]}` opens it, and nothing is spawned or resumed there till then"


def pull_runs(here: Here, host: str) -> Steps[None]:
    """Appends a remote host's new model-runs lines here; a run on this machine already writes its own."""
    if not here.on_me(host) and (yield run("bash", str(here.caller.skill.parent / "model-runs" / "model-runs"), "pull", host)).code != 0:
        yield Say(f"the model-runs log on {host} could not be pulled; model-runs pull {host} tries again")


def probe_all(here: Here) -> Steps[int]:
    """The probe of every host this branch has a run on (`probed`), after the sweep, whose lines go
    to stderr. A host that does not answer is said there too. First, each worker asked for from here that has
    not started yet."""
    yield OnStderr(sweep(here))
    record = yield from recorded(here)
    hosts = hosts_used(record, here.base)
    queued = yield from still_queued(here)
    for line in queued:
        yield Print(line)
    if queued and not hosts:
        return 0
    if not hosts:
        raise Died(f"no run recorded for {here.base}; nothing has been spawned from here")
    ok = True
    for host in hosts:
        said = yield on_host(here, host, "bash", f"{scratch_dir(here, host)}/dispatch-ctl", "probe", out="both")
        gap = (yield host_gap(here, host)).code if said.code not in (0, SSH_LOST) else 0
        lines = probed(host, here.repo, runs_on(record, here.base, host), said, gap)
        if lines is None:
            yield Say(f"{host}  unreachable, or dispatch-ctl failed there: {said.out.rstrip()}", "")
            ok = False
        for line in lines or ():
            yield Print(line)
    return 0 if ok else 1


def still_queued(here: Here) -> Steps[list[str]]:
    """A line for each worker of this checkout that waits in the queue."""
    said = (yield Run(("queue", "--json"), "kept")) if (yield Installed("queue")) else Done(NO_QUEUE)
    return [f"queue  {one['name']} waits  ({one['why']})" for one in (json.loads(said.out)["waiting"] if said.code == 0 else ())
            if one["source"] == here.me and Path(one["at"]).is_relative_to(here.root)]


def probed(host: str, repo: str, slugs: Sequence[str], said: Done, gap: int) -> list[str] | None:
    """What a probe of <host> prints, each line prefixed with its host: dispatch-ctl's own lines,
    then `gone` for each run of <slugs>, the ones the record names there, that the host holds no
    trace of; `locked` for each on a host whose home is. None where the host did not answer."""
    if gap == LOCKED:
        return [f"{host}  dispatch-{repo}-{slug} locked  ({locked_said(host)})" for slug in slugs]
    if said.code != 0 and gap != UNSTAGED:
        return None
    lines = said.out.splitlines() if said.code == 0 else []
    return [*(f"{host}  {line}" for line in lines),
            *(f"{host}  dispatch-{repo}-{slug} gone  ({host} holds no trace of the run: its home was emptied or lost)"
              for slug in slugs if not any(line.startswith(f"dispatch-{repo}-{slug} ") for line in lines))]


# ---- a round's prompt --------------------------------------------------------


def round_files(sub: str, context: str, message: str, listed: str, last: str | None) -> tuple[str, str]:
    """What the worker is sent, and the file its context is read from: `tracker context` with the
    message and the listed repos' lines under it. A spawn is sent that whole, a resume the message,
    flagged where the context differs from <last>, the last round's (None where no record of it is)."""
    listed = listed.rstrip("\n")
    whole = f"{context}\n## this round's message\n\n{message}" + (f"\n{listed}\n" if listed else "")
    if sub == "spawn":
        return whole, whole
    if last == context:
        return message, whole
    changed = "may have changed" if last is None else "changed"
    return f"Your ticket's context {changed} since your last round: read `$DISPATCH_CONTEXT` again, whole, before you act on the message under this line.\n\n{message}", whole


# ---- a fetch ---------------------------------------------------------------


def fetch_round(here: Here, host: str, ticket: dict) -> Steps[None]:
    """Fetches every ticket/<slug> branch of the run on <host>, moving each local one to the host's
    tip, rebased or not, unless that drops a commit made here since the last fetch (`fetched_over`),
    when none moves."""
    slug = ticket["slug"]
    branch = f"ticket/{slug}"
    listed = yield from ticket_listed(here, ticket)
    repos = {**(yield from own_repos(here)), **listed.repos}
    if here.on_me(host):
        for repo in repos.values():
            if not repo.tip(f"refs/heads/{branch}"):
                raise Died(f"no branch {branch} in {repo.top}")
        yield Print(f"{host}: {branch} is already here, in every repo")
    else:
        # Also each listed repo the host still holds for the ticket that its repos: no longer
        # names, whose branch the host's cleanup would delete.
        for name in (yield from held_listed(here, host, slug)):
            if name in repos:
                continue
            if name not in (known := (yield from listed.listed.repos())):
                raise Died(f"{host} holds {branch} of {name} for {slug}, which `tracker repos` does not list")
            yield Say(f"{slug}'s repos: no longer names {name}, whose {branch} {host} still holds, so it is fetched too")
            repos[name] = known[name]
        yield from fetched_over(here, host, branch, repos)
    yield from pull_runs(here, host)


def held_listed(here: Here, host: str, slug: str) -> Steps[list[str]]:
    """The listed repos <host> holds ticket/<slug> of, as its spawn recorded them."""
    said = yield on_host(here, host, "sh", "-c", 'test -d "$HOME" && { test ! -e "$1" || cat "$1"; }', "sh", f"{scratch_dir(here, host)}/repos-{slug}", out="read")
    if said.code != 0:
        raise Died(f"the listed repos {host} holds ticket/{slug} of could not be read there; run this again once it answers")
    return [line.split("\t")[0] for line in said.out.splitlines() if line]


def fetched_over(here: Here, host: str, branch: str, repos: Mapping[str, Repo]) -> Steps[None]:
    """The fetch of <branch> from <host> into each of <repos>. The host's tip lands at the
    remote-tracking ref, which records the tip last fetched (or pushed, `push_branches`), and each
    local branch moves where `landing.fetch_of` says. Where it names commits made here that a move
    would drop: every ref is put back, the commits named, and the command stops."""
    marks = {name: f"refs/remotes/{remote_of(here, name, host)}/{branch}" for name in repos}
    fetching: dict[str, dict] = {}
    moved: dict[str, str | None] = {}

    def stopped(why: str) -> Steps[None]:
        """Every remote-tracking ref and local branch as it was, then the refusal."""
        for name, one in fetching.items():
            yield from git_said(repos[name].top, "update-ref", *((marks[name], one["last"]) if one["last"] else ("-d", marks[name])))
        for name, had in moved.items():
            yield from git_said(repos[name].top, "branch", "-q", *(("-f", branch, had) if had else ("-D", branch)))
        raise Died(why)

    for name, repo in repos.items():
        # Before any ref moves, as `git branch -f` cannot move a branch out in a worktree.
        if f"branch refs/heads/{branch}" in ((yield from git_said(repo.top, "worktree", "list", "--porcelain")) or "").splitlines():
            yield from stopped(f"{branch} is out in a worktree of {repo.top} here, so no branch was fetched; `git worktree list` there names it")
        last = repo.tip(marks[name])
        if (yield run("git", "-C", str(repo.top), "fetch", "-q", remote_of(here, name, host), f"+{branch}:{marks[name]}")).code != 0:
            yield from stopped(f"fetching {branch} from {host} into {repo.top} failed")
        fetching[name] = {"fetched": repo.tip(marks[name]), "last": last}
    plan = landing.fetch_of(branch, fetching, histories_of(repos))
    for name in plan["ahead"]:
        yield Say(f"{branch} in {repos[name].top} is ahead of {host}'s, which lacks what was committed here, so it stays; `dispatch push` takes it there once the run has ended")
    if plan["lost"]:
        lost = "".join(f"  in {repos[name].top}, whose branch on {host} is at {short_of(repos[name], fetching[name]['fetched'])}:\n"
                       + "".join(f"    {one}\n" for one in made) for name, made in plan["lost"].items())
        yield from stopped(f"{branch} on {host} lacks commits made here since its last fetch, so no branch moved:\n{lost}"
                           f"keep them by merging the host's tip into {branch} here, then `dispatch ctl cleanup` there and a spawn, which pushes it; "
                           f"or let them go with `git branch -f {branch} <the host's tip>` in that repo")
    for name, move in plan["moves"].items():
        if (yield run("git", "-C", str(repos[name].top), "branch", "-q", "-f", branch, move["to"])).code != 0:
            yield from stopped(f"moving {branch} in {repos[name].top} to {move['to']} failed, so every branch and ref is back where it was")
        moved[name] = move["had"]


def short_of(repo: Repo, sha: str) -> str:
    return repo.history.messages([sha])[sha].short


# ---- a landing ---------------------------------------------------------------


def landed_round(here: Here, read: dict, slug: str, landing_args: list[str], cmd: str, listed: Listed) -> Steps[int]:
    """Lands the ticket's round with the tracker command given (`land`, or `accept` for a childless
    ticket), then renders its page, updates the board, and retires the run on a `done`."""
    ticket = one_ticket(read, slug)
    # The list is read only where a listed repo is named, so one missing here stops no other review.
    if ticket["repos"] or any(not re.match(r"^((code|agent)@|[0-9a-f]+\.\.|$)", one) for one in ticket["diff"]):
        yield from listed.repos()
    # An unmerged listed branch may have landed as a squashed or rebased PR (`land_on_github`).
    # `shown` keeps the specs before that, which the page may be replaced over.
    unmerged = unmerged_in(named_in(listed.loaded(), ticket), f"refs/heads/ticket/{slug}")
    shown: list[dict] = []
    asked = False
    if unmerged:
        # No --merge, which an unmerged branch would refuse.
        before, written = yield from round_read("land", slug, "--dry-run")
        shown = landing.page_specs(slug, one_ticket(before, slug), written, tops_of((yield from listed.all())))
        asked = not (yield from land_on_github(here, read, slug, unmerged, listed))
    after, written = yield from round_read(*landing_args)
    # A round with no commit on any branch has nothing to render.
    if not written:
        return 1 if asked else 0
    retiring = after["merged"] and after["tickets"][0]["status"] == "done"
    # Read after the write above, so the round that just landed is in the list once.
    kept = yield from render_page(here, slug, one_ticket(after, slug), written, shown, cmd, listed)
    if retiring:
        yield from retire_trees()
    yield DrawBoard(here)
    # Last: the page above is rendered from SHAs, which outlive the branches this deletes.
    if retiring and not (yield from retire(here, slug, ticket["repos"], listed)):
        return 1
    return 0 if not kept and not asked else 1


def round_read(*args: str) -> Steps[tuple[dict, list[str]]]:
    """`tracker land` or `accept` on the round: the ticket it leaves, and the round's
    `<repo>@<range>`s, one per branch that committed something."""
    said = yield Tracker(args, write=True)
    if said is None:
        raise Died()
    read = json.loads(said)
    return read, [one["range"] for one in read.get("round", []) if one.get("range")]


def render_page(here: Here, slug: str, ticket: dict, written: list[str], shown: list[dict], cmd: str, listed: Listed) -> Steps[bool]:
    """Renders and serves agent/diffviews/<slug>.html over the ticket's ranges, unless
    `landing.page_of` keeps the page already there; True where it is kept."""
    out = here.diffviews / slug
    page, notes = Path(f"{out}.html"), Path(f"{out}.notes.json")
    sources = None
    if (yield IsFile(page)):
        said = yield Run(("diffview", "--sources-of", str(page)), "kept")
        sources = said.out.split() if said.code == 0 else []
    repos = yield from listed.all()
    plan = landing.page_of(slug, ticket, written, shown, sources, tops_of(repos), list(listed.loaded()), histories_of(repos))
    if plan["render"] == "none":
        yield Say(f"no round of {slug} carries code, so it gets no review page; its artefacts are on the board")
        return False
    if plan["render"] == "keep":
        yield Say(f"{page} shows sources `dispatch {cmd} {slug}` does not render, so it leaves that page as it is; move it aside and run `dispatch {cmd} {slug}` again for its page")
        return True
    yield Write(notes, json.dumps(plan["notes"], indent=2) + "\n")
    yield run("diffview", *(one["spec"] for one in plan["specs"]), "--notes", str(notes), "-o", str(page))
    yield run("diffview", "--serve", str(here.diffviews))
    return False


def merge_ticket(here: Here, read: dict, slug: str, verify: str, listed: Listed) -> Steps[None]:
    """Lands each ticket branch `landing.merges_of` names through `mq`, on its repo's own base whatever
    the checkout there has out. The merge commit has the ticket's H1 as its subject and a `Ticket: <slug>`
    trailer, by which the tracker finds the merge once the branch is gone. The code repo's check is
    <verify>, a listed repo's check and setup are what the repo list names, and mq's default stands in
    for each one not named. A conflict or a red check stops there and names the repos already merged,
    which a second run leaves as they are."""
    ticket = one_ticket(read, slug)
    if ticket["repos"]:
        yield from listed.repos()
    repos = yield from listed.all()
    merging = landing.merges_of(slug, ticket, list(listed.loaded()), repos, histories_of(repos))
    for at, name in enumerate(merging):
        repo = repos[name]
        check = verify if name == "code" else repo.check
        out = repo.history.refs().out
        merged = yield run(str(here.caller.skill.parent / "mq" / "mq.py"), "merge", f"ticket/{slug}", "--into", repo.into,
                           *(["--check", check] if check else []), *(["--setup", repo.setup] if repo.setup else []), cwd=repo.top, input=f"{ticket['title']}\n\nTicket: {slug}\n")
        if merged.code:
            raise Died(unmerged_said(slug, name, repo.into, merged.code, merging[:at]))
        if out == repo.into and repo.history.refs().out != repo.into:
            raise Died(f"ticket/{slug} is merged into {repo.into} in {name}, whose checkout could not follow, as mq says above: catch it up, then run this again")


def unmerged_said(slug: str, name: str, into: str, code: int, merged: Sequence[str]) -> str:
    """Why mq, ending with <code>, did not merge the ticket in <name>, and what stands of the repos before it."""
    so = f"it is merged in {' '.join(merged)} alone, where `git revert -m 1` undoes it" if merged else "nothing is merged"
    if code == CONFLICT:
        return f"ticket/{slug} does not merge cleanly into {into} in {name}, so {so}: `dispatch push`, then resume the worker with \"the branch moved: rebase onto it, resolve, re-verify, report again\""
    if code == RED:
        return f"the check went red on ticket/{slug} merged into {into} in {name}, so {so}: fix it on the ticket's branch, by a resume of its worker"
    return f"mq refused ticket/{slug} into {into} in {name}, so {so}"


def land_on_github(here: Here, read: dict, slug: str, unmerged: list[str], listed: Listed) -> Steps[bool]:
    """For the ticket's `gh:` PRs in the unmerged listed repos, merged by squash or rebase: records
    what landed in place of each branch's range and deletes the branches the PR carried, as
    `landing.on_github` decides. False for a PR it could not read or a branch with commits it lacked."""
    if not one_ticket(read, slug)["gh"]:
        return True
    # The whole tracker: a parent's PR carries its descendants' work, so theirs is recorded too.
    whole = yield from tracked()
    plan = yield PullRequests(slug, whole["tickets"], list(listed.loaded()), unmerged, tops_of((yield from listed.all())))
    for one, ranges in plan.diffs.items():
        yield from tracker_wrote("set", one, f"diff=[{', '.join(ranges)}]", "--message", f"{one}: the ranges that landed on GitHub")
    ok = not plan.failed
    for name, branch in plan.drops:
        ok &= yield from dropped(listed.loaded()[name], branch)
    return ok


def dropped(repo: Repo, branch: str) -> Steps[bool]:
    """-D, since `-d` would check the merge against whatever branch is out."""
    return (yield run("git", "-C", str(repo.top), "branch", "-q", "-D", branch)).code == 0


def retire(here: Here, slug: str, named: Sequence[str], listed: Listed) -> Steps[bool]:
    """Removes a done ticket's run under `here.base`: `ctl cleanup` on its host, held back by a
    listed branch there that repos: no longer names and is missing or unmerged here; then each merged
    ticket/<slug> branch here, stopping at an unmerged code or agent one, keeping and naming an
    unmerged listed one."""
    branch = f"ticket/{slug}"
    host = host_of((yield from recorded(here)), here.base, slug)
    if host:
        failed = Say(f"{slug} is done, and its cleanup on {host} failed; `dispatch ctl cleanup {slug}` from {here.base} tries again")
        try:
            held = yield from held_listed(here, host, slug)
        except Died as died:
            yield from told(died)
            yield failed
            return False
        # The host's cleanup deletes every listed branch it holds; one repos: no longer names was
        # in no round, so it must be here and merged first.
        for name in held:
            if name in named:
                continue
            repo = (yield from listed.repos()).get(name)
            tip = repo.tip(f"refs/heads/{branch}") if repo else None
            if repo and not tip and here.on_me(host):  # cut in that checkout, and deleted from it since
                continue
            if not repo or not tip:
                yield Say(f"{slug} is done, and {branch} in {name}, which {host} holds, is not here, so its run stays; `dispatch fetch {slug}` brings it")
                return False
            if not repo.holds(tip):
                yield Say(f"{slug} is done, and {branch} in {name} is not merged into {' or '.join(repo.onto)}, so its run on {host} stays; `dispatch ctl cleanup {slug}` retires it once that work is merged or let go")
                return False
        if (yield on_host(here, host, "bash", f"{scratch_dir(here, host)}/dispatch-ctl", "cleanup", slug, shown=True)).code != 0:
            yield failed
            return False
        yield from pull_runs(here, host)
        yield from forget_run(here, slug)
    for name, repo in (yield from own_repos(here)).items():
        if not (tip := repo.tip(f"refs/heads/{branch}")):
            continue
        if not landing.landed(name, tip, repo.onto, repo.history):
            yield Say(f"{branch} in the {name} repo is merged into neither {repo.into} nor the branch out here, so it stays")
            return False
        if not (yield from dropped(repo, branch)):
            return False
    # Every listed repo read, as the ticket file may be retired by now.
    ok = True
    for name, repo in listed.loaded().items():
        if not (tip := repo.tip(f"refs/heads/{branch}")):
            continue
        if repo.holds(tip):
            ok &= yield from dropped(repo, branch)
        else:
            yield Say(f"{branch} in {name} is not merged into {' or '.join(repo.onto)}, so it stays")
            ok = False
    return ok


def sweep(here: Here) -> Steps[None]:
    """Retires the run of every ticket `done` or gone from the tracker, from any branch, where
    `retirable` allows; each run that stays says why. One probe per scratch dir; a host that does
    not answer is asked nothing more."""
    if (record := (yield Read(here.runs))) is None:
        return
    try:
        whole = {one["slug"]: one for one in (yield from tracked())["tickets"]}
    except Died:
        yield Say("the tracker did not read, so no run of a done ticket was retired")
        return
    probes: dict[tuple[str, str], str | None] = {}
    down: set[str] = set()
    for (base, slug), host in {(base, slug): host for base, slug, host in run_lines(record)}.items():
        if (slug in whole and whole[slug]["status"] != "done") or host in down:
            continue
        # The run's own branch, so one that stays stops no other.
        there = replace(here, base=base)
        if (base, host) not in probes:
            said = yield on_host(there, host, "bash", f"{scratch_dir(there, host)}/dispatch-ctl", "probe", out="read")
            if said.code == SSH_LOST:
                down.add(host)
                yield Say(f"{host} did not answer, so its runs of tickets done or out of the tracker stay")
                continue
            lost = said.code != 0 and (yield host_gap(there, host)).code != UNSTAGED
            probes[base, host] = None if lost else said.out
            if lost:
                yield Say(f"the probe of {base}'s runs on {host} failed, so those of tickets done or out of the tracker stay")
        if (probe := probes[base, host]) is None:
            continue
        try:
            yield from retire_swept(there, slug, host, whole.get(slug), probe)
        except Died as died:
            yield from told(died)


def retire_swept(here: Here, slug: str, host: str, ticket: dict | None, probe: str) -> Steps[None]:
    left = "done"
    if ticket is None:
        left = "gone from the tracker"
        # A ticket retired from under a parent still open is read from history, where `data` finds
        # it; one dropped is not, and its parent and repos are then nobody's.
        said = yield Tracker(("data", slug), quiet=True)
        ticket = json.loads(said)["tickets"][0] if said else {"slug": slug, "parent": None, "repos": []}
    listed = Listed(here, ticket["parent"])
    why = yield from retirable(here, slug, host, probe, listed)
    if why:
        yield Say(f"{slug} is {left}, and its run on {host} stays: {why}")
    else:
        yield from retire(here, slug, ticket["repos"], listed)


def retirable(here: Here, slug: str, host: str, probe: str, listed: Listed) -> Steps[str]:
    """Why <slug>'s run on <host> may not go yet: its worker runs, or a branch the host holds for
    it has a tip this machine lacks or that has not `landed`, or a read fails; empty where it may."""
    if any(line.split()[:2] == [f"dispatch-{here.repo}-{slug}", "running"] for line in probe.splitlines()):
        return "its worker is still running"
    own = yield from own_repos(here)
    for name in [*own, *(yield from held_listed(here, host, slug))]:
        repo = own.get(name) or (yield from listed.repos()).get(name)
        if repo is None:
            return f"{host} holds its branch in {name}, which `tracker repos` does not list"
        if here.on_me(host):
            tip = repo.tip(f"refs/heads/ticket/{slug}")
        else:
            heads = yield from git_said(repo.top, "ls-remote", "--heads", remote_of(here, name, host), f"refs/heads/ticket/{slug}")
            if heads is None:
                return f"ticket/{slug} in {name} could not be read on {host}"
            tip = heads.partition("\t")[0]
        if not tip:
            continue
        if not commit_of(repo.history, tip):
            return f"ticket/{slug} in {name} holds commits this machine lacks; fetch them, or let them go with `dispatch ctl cleanup {slug}` from {here.base}"
        if not landing.landed(name, tip, repo.onto, repo.history):
            return f"ticket/{slug} in {name} has not merged into {' or '.join(repo.onto)} here; `dispatch ctl cleanup {slug}` from {here.base} retires it once that work is merged or let go"
    return ""


# ---- ps, attach and peek; dispatch-ps is the part that runs on each host ----


def ps(args: list[str], caller: Caller) -> Steps[int]:
    """A row per worker, then a count per state; what went unread is an `unreachable`,
    `unreadable` or `incomplete` row. In color on a terminal or with --color, unless NO_COLOR.
    With --session, what the register here says, which no host is asked for."""
    if args[:1] == ["--session"]:
        if not args[1:]:
            raise Died("--session takes the ids of one or more sessions")
        for row in [["HOST", "BASE", "TICKET", "LAST", "AT"], *runs_of((yield Read(caller.home / REGISTER)) or "", args[1:])]:
            yield Print("\t".join(row))
        return 0
    if set(args) - {"--color", "--follow"}:
        raise Died("ps takes --color and --follow, or --session and ids, and nothing else")
    terminal = yield Terminal()
    color = (terminal is not None or "--color" in args) and not caller.env.get("NO_COLOR")
    if "--follow" in args:
        yield Follow(caller, color)
    rows, missing = yield from gather(caller)
    yield Print(table(rows, size(terminal, caller.env)[0], color))
    return 1 if missing else 0


def fleet_hosts(caller: Caller, quiet: bool = False) -> Steps[tuple[list[str], list[str], list[str]]]:
    """Every host the register publishes and this repo's runs name, once each, with the rows and the
    unread things that start a table off: the register's failure, if it failed. <quiet> drops what
    the register says on stderr."""
    published = Done(0)
    if (yield Installed("hosts")):
        published = yield Run(("hosts", "targets"), "read" if quiet else "kept")
    common = yield from git_said(Path(), "rev-parse", "--path-format=absolute", "--git-common-dir")
    record = ""
    if common is not None:
        runs = Path(common) / "dispatch" / "runs"
        yield from adopt_local(runs, caller.me)
        record = (yield Read(runs)) or ""
    targets = sorted({host for host in [*published.out.splitlines(), *(host for _, _, host in run_lines(record))] if host})
    failed = f"`hosts targets` failed (exit {published.code}): the hosts listed are only the ones this repo has run on" if published.code else ""
    if not targets:
        raise Died(f"{failed}, and it has run on none" if failed else "no worker host: `hosts targets` publishes none and this repo has run on none")
    return targets, *(([host_row("`hosts targets`", "incomplete", failed)], ["`hosts targets`"]) if failed else ([], []))


def gather(caller: Caller) -> Steps[tuple[list[str], list[str]]]:
    """dispatch-ps's row per worker with its host in front, and what went unread, over every
    scratch dir of every repo and branch on every host. Every host at once, so one that is off costs
    only its own timeout."""
    targets, rows, missing = yield from fleet_hosts(caller)
    script = yield Read(caller.skill / "dispatch-ps")
    # The root travels relative, so the home it is under is the host's.
    asked = Together(tuple(look(caller.me, host, "bash", "-s", STATE_ROOT, input=script, out="kept") for host in targets))
    for host, said in zip(targets, (yield asked)):
        more, unread = answered(host, *said)
        rows, missing = rows + more, missing + unread
    return rows, missing


def resolve(args: list[str], cmd: str, caller: Caller) -> Steps[tuple[str, str]]:
    """The host and session of the one worker the command names."""
    if not args:
        raise Died(f"{cmd} takes a worker: a ticket's slug, as `dispatch ps` lists them")
    host, base, ticket, state, _, _, session, _, _ = worker_named(args[0], cmd, *(yield from gather(caller)))
    yield Say(f"{host}  {base}  {ticket}  {state}  {session}", "")
    return host, session


def attach(args: list[str], caller: Caller) -> Steps[None]:
    """Opens the pane. What is typed into it while the runner runs, its shell runs once the runner exits."""
    host, session = yield from resolve(args, "attach", caller)
    yield Say("nested in your own session: detach with your prefix twice, then d" if caller.env.get("TMUX")
              else "detach with your prefix, then d", "")
    # `=name:` is the session by its exact name: a bare one also matches a longer name by prefix.
    opened = ("tmux", "attach", "-t", f"={session}:")
    yield Become(opened, without="TMUX") if host == caller.me else Become(("ssh", "-t", host, remote_line(opened)))


def peek(args: list[str], caller: Caller) -> Steps[int]:
    lines = args[1] if len(args) > 1 else "100"
    if not re.fullmatch(r"[0-9]+", lines):
        raise Died(f"peek takes a number of lines, not `{lines}`")
    host, session = yield from resolve(args, "peek", caller)
    # The capture is the history plus the screen; taken before a line is printed, so a failure is
    # not an empty pane.
    pane = yield look(caller.me, host, "tmux", "capture-pane", "-p", "-J", "-t", f"={session}:", "-S", f"-{lines}", out="kept")
    if pane.code != 0:
        raise Died(f"could not read the pane of {session} on {host}")
    for line in last_lines(pane.out, int(lines)):
        yield Print(line)
    return 0


# None from a command that became another: its process is gone.
COMMANDS: dict[str, Callable[[list[str], Caller], Steps[int | None]]] = {
    "claim": claim, "push": push, "prompt": prompt, "ctl": ctl, "wait": wait, "fetch": fetch, "review": review,
    "accept": accept, "ps": ps, "attach": attach, "peek": peek}


def dispatched(command: str, args: list[str], caller: Caller) -> Steps[int | None]:
    if command not in COMMANDS:
        raise Died(f"unknown command: {command}")
    if command in ("claim", "prompt", "wait", "fetch", "review", "accept") and not args:
        raise Died(f"{command} takes a ticket's slug")
    return (yield from COMMANDS[command](args, caller))
