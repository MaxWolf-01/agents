#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro"]
# ///
"""Run a command on a commit of this repo, on a machine that offers what it needs, and exit with its status.

    run-checks [options] <command> [args...]

The options end at the command's first word, or at `--`. `hosts place` picks the machine, this one among them, and says what a need may be: one that would start the command at once, else the one with the shortest line, a laptop on battery last. The command starts there once that machine has room for it (`room run`), and while it waits, another that has room first gets it instead. Where no other machine answers, it runs on this one. A machine is asked first whether it takes a heavy run of an agent's (`room may`), as a laptop does only while no other machine answers; where it does not, the command waits for another, or ends with the reason where no other could run it. This one is asked only where an agent makes the call, which ROOM_MAY=1 in the environment says: what a person types here starts here. Where this one lacks something it needs, a machine is waited for, for an hour. A call of which a run has failed waits for none. With `--here` it runs on this one without looking for another, and ends with the reason where this one takes none of an agent's; with `--here-first` it goes to another only then, or where this one lacks a need or gives no result. Where no machine takes the command, stderr names each with its reason.

The command runs in a fresh clone of the commit there, with every branch and tag of this repo and none of its uncommitted or ignored files, in that user's login environment, and in this one's where the machine is this one. Where the commit has a `flake.nix` with a dev shell, any machine with nix will do, and the command runs in the flake's default shell (`nix develop`), so nothing that brings has to be named as a need; a flake whose shells all have other names gives it none. What it prints is printed here as it comes. It has a TMPDIR of its own, and what it left running is ended with it. A run placed for `gpu` goes through that machine's `gpu-run`; one placed for `mem=<N>G` asks its machine for that much.

A line that drops, or this machine asleep, costs nothing: the run goes on there, and this goes on waiting. So it does after SIGHUP, SIGKILL or a power cut here: the same call on the same commit waits for the same run. Once a machine has not answered for about three minutes, the command starts on another as well, from its beginning, and what it prints there is printed here. The first of them to end gives the result; the other is ended and removed once its machine answers, by a process that outlives this one. A run that was cut off, as by a reboot, starts on another machine at once. SIGINT and SIGTERM end every run. So the command has to be one that may run twice. Where no machine is left to start it on, a silent one is waited for, and after an hour this exits 125; the same call later goes on. Nothing stays on a machine but a copy of the repo's commits, which the next run is sent from.

A pytest test says what it needs with `@pytest.mark.needs("gpu")`, and `-m gpu` selects it; run-checks loads the mark's plugin itself. The tests that need what the first machine did not offer run next, alone, by the same command, on a machine that offers it, and ask for the memory that they need themselves, not for what the whole command did. Those that no other machine could run go to this one whatever `room may` says. A test that needs `gpu` is always one of them, unless the command was placed for it. The end says which tests went where, and names each that skipped itself, with its reason. A test that no machine could run fails the call, by name. Another test runner takes part through CHECK_OFFERS, CHECK_REPORT and CHECK_ONLY, as check_needs.py beside this script describes.

ROOM_WAITS in the environment names FIFOs, as `room --help` has it: this holds them open for as long as the command runs on no machine, whether it waits for room on one or for one that takes it. ROOM_LANDING=1 there reaches the `room run` of each machine, which puts the run before those that wait (`room --help`).

Exit codes: the command's own; where every run passed and a test found no machine, 1; 125 where there is no result, as after a wrong option, which stderr explains.

Examples:

    run-checks make check test test-full-path
    run-checks --needs gpu --eta 5m uv run pytest -m gpu
    run-checks --needs mem=12G --bring coverage.xml make coverage
"""

from __future__ import annotations

import fcntl
import hashlib
import itertools
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field, replace
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from queue import Empty, SimpleQueue
from types import ModuleType
from typing import Annotated, Literal, NoReturn, TextIO

import tyro
from tyro.conf import FlagCreatePairsOff, UseAppendAction, arg

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "adapters")]
import base_harness  # noqa: E402
import on_host  # noqa: E402
from outlives import outliving  # noqa: E402
from check_runs import (HEAVY, NO_RESULT, Next, Run, Needing, Try, beaten, chosen, counted, held_to, lives, named, next_run, next_silence,  # noqa: E402
                        offered, reported, summary, verdict, wanted)

HOSTS, ROOM = (str(HERE.parents[1] / "bin" / name) for name in ("hosts", "room"))
STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "run-checks"
LEFT = STATE / "left"  # a file for each run still to be ended on a machine that did not answer, named by its tree and holding the host
LOG_DAYS = 30
# `nix develop` makes a TMPDIR inside the one it is given, too long a path for the sockets that tests put in it, and a shell
# with a Python replaces PYTHONPATH, where the mark's plugin is. Without a default shell it fails, or enters the build of the
# default package. A flake that cannot be read goes to it as well, for its error.
DEV_SHELL = ("sh", "-c", r"""has_default=$(nix --extra-experimental-features 'nix-command flakes' eval --impure --expr '
    let flake = builtins.getFlake "git+file://${toString ./.}"; system = builtins.currentSystem;
    in flake ? devShells.${system}.default || flake ? devShell.${system}' 2> /dev/null)
[ "$has_default" != false ] || { echo "run-checks: flake.nix has no default dev shell, so the command runs without one" >&2; exec "$@"; }
exec nix --extra-experimental-features 'nix-command flakes' develop --command env TMPDIR="$TMPDIR" \
    sh -c 'exec env PYTHONPATH="$0${PYTHONPATH:+:$PYTHONPATH}" "$@"' "${CHECK_REPORT%/report}/plugin" "$@"
""", "sh")
LOOK = 30  # seconds between two looks for a machine that has room, which has no way to say so
REST = 300  # seconds at most between two tries to end what is left on a silent machine
REFUSED = 3  # `room may`'s exit, and that of a `room run --may`, on a machine that takes no check of an agent's now
UNPLACED, WAITS = 1, 3  # `hosts place`'s exits where no machine ever could, and where one may later
STARTS = "run-checks: the command starts\n"  # in a run's log, after what its machine said while it had no room for it
# Runs the command once the machine has room for it, given the memory it asks for, its estimate for the GPU's queue, what to
# call it there, the worker it belongs to, what the machine offers it, whether it need not ask if the machine takes
# checks at all, and 1 for a landing. A `room` without --may knows no such question. `stop` ends what is left of it, for this script and
# for `on_host.remove`. Only `room` is told the worker: whose runs are held there is said by worker.
SCRIPT = r"""mem=$1 eta=$2 as=$3 worker=$4 CHECK_OFFERS=$5 starts=$6 at=$7 unasked=$8 landing=$9; shift 9
tree=$PWD unit=mx-$(basename "$PWD") held=()
TMPDIR=$(mktemp -d /tmp/mx-XXXXXX) || exit 125
export TMPDIR CHECK_OFFERS CHECK_REPORT=$tree/report
echo "systemctl --user stop $unit.scope 2> /dev/null; chmod -R u+rwX $TMPDIR 2> /dev/null; rm -rf $TMPDIR" > stop  # a test may leave a directory nobody may write in
: > report
if [ -e only ]; then export CHECK_ONLY=$tree/only; else unset CHECK_ONLY; fi
unset PYTEST_CURRENT_TEST  # a call made by a test is no part of that test's run
export PYTHONPATH=$tree/plugin${PYTHONPATH:+:$PYTHONPATH} PYTEST_ADDOPTS="-p check_needs${PYTEST_ADDOPTS:+ $PYTEST_ADDOPTS}"
room=() may=()
if command -v room > /dev/null; then
    if [ -n "$unasked" ]; then export ROOM_MAY=0
    elif room run --help 2> /dev/null | grep -q -e --may; then may=(--may); fi
    if room list > /dev/null 2>&1; then room=(env "MX_RUN=$worker" "ROOM_LANDING=$landing" room run "${may[@]}" --needs "${mem:-HEAVYG}" --as "$as" --) mem=
    elif [ ${#may[@]} != 0 ]; then room may --as "$as" || { bash stop; exit REFUSED; }; fi
fi
if systemctl --user show-environment > /dev/null 2>&1; then
    held=(systemd-run --user --scope --quiet --collect --expand-environment=no --unit="$unit" -p TimeoutStopSec=10)
    [ -z "$mem" ] || held+=(-p "MemoryMax=$mem" -p MemorySwapMax=0)
elif [ -n "$mem" ]; then
    echo "run-checks: no room and no user systemd manager here, either of which would hold the run to $mem" >&2; exit 125
fi
[ -z "$eta" ] || ! command -v gpu-run > /dev/null || held+=(gpu-run --eta "$eta" --name run-checks --)
(cd "$at" && exec "${held[@]}" "${room[@]}" env -u MX_RUN -u ROOM_MAY -u ROOM_LANDING bash -c 'printf %s "$0"; exec "$@"' "$starts" "$@")
status=$?
bash stop
exit $status
""".replace("HEAVY", str(HEAVY)).replace("REFUSED", str(REFUSED))


@dataclass(frozen=True)
class Options:
    needs: Annotated[tuple[str, ...], UseAppendAction, arg(metavar="NEED")] = ()
    """What the command needs of its machine: a word as `hosts place --help` lists them, or mem=<N>G. Repeatable."""

    commit: str = "HEAD"
    """The commit to run on."""

    bring: Annotated[tuple[str, ...], UseAppendAction, arg(metavar="PATH")] = ()
    """A file or directory the command writes, by its path in the repo, copied to the same path here afterwards; a later run's, for the tests the first machine left, to that path with the run's number after it, `.2` for the second. Repeatable."""

    here: FlagCreatePairsOff[bool] = False
    """Run on this machine. A test that needs what it lacks still goes to one that has it."""

    here_first: FlagCreatePairsOff[bool] = False
    """Run on this machine, and on another only where this one does not take the command, lacks a need or gives no result."""

    label: Annotated[str, arg(name="as")] = ""
    """What a machine's list of heavy runs calls it (`room list`), and what it knows it by when it asks for memory; the command itself unless given."""

    account: str = ""
    """The account a machine's agent has to run on: its worker's login is what a check that calls a model finds there, and only its worker gets the repo. If not given: DISPATCH_ACCOUNT, else this session's, else personal."""

    eta: str = "10m"
    """How long a run placed for `gpu` expects to hold the GPU, as `gpu-run --eta` takes it."""


def main() -> int:
    on_host.leave_uvs_environment(os.environ)
    # Told by this call alone: a run that waits here may have another beside it that goes on elsewhere.
    told = os.environ.pop("ROOM_WAITS", "").splitlines()
    if sys.argv[1:] == ["__end-what-is-left"]:
        return end_what_is_left()
    given, command = split(sys.argv[1:])
    try:
        options = tyro.cli(Options, args=given, description=__doc__, prog="run-checks")
    except SystemExit as shown:  # 2 for a wrong option, which would read as the command's own
        sys.exit(shown.code and NO_RESULT)
    if wrong := [need for need in options.needs if need.startswith("mem") and not re.fullmatch(r"mem=\d+G", need)]:
        sys.exit(f"--needs takes memory as mem=<N>G, not {wrong[0]}")
    if not command:
        sys.exit("a command to run comes after the options; --help shows some")
    # A git hook or alias exports the checkout it runs in, and every git here would act on that one.
    for name in on_host.git(Path.cwd(), "rev-parse", "--local-env-vars").split():
        if not name.startswith("GIT_CONFIG"):
            os.environ.pop(name, None)
    if outside := [path for path in options.bring if Path(path).is_absolute() or ".." in Path(path).parts]:
        sys.exit(f"--bring takes a path inside the repo, not {outside[0]}")
    top = Path(on_host.git(Path.cwd(), "rev-parse", "--show-toplevel").strip())
    commit = on_host.git(top, "rev-parse", "--verify", f"{options.commit}^{{commit}}").strip()
    changed = on_host.git(top, "status", "--porcelain").splitlines() if options.commit == "HEAD" else []
    if changed:
        say(f"{len(changed)} uncommitted changes here are not in {commit[:12]}, which this runs on")
    in_shell = on_host.has_dev_shell(top, commit)
    asked = Asked(on_host.home_of(top), commit, (*(DEV_SHELL if in_shell else ()), *command), (*options.needs, *(("nix",) if in_shell else ())), options.bring, "only" if options.here else "first" if options.here_first else "", options.label or " ".join(command),
                  options.account or os.environ.get("DISPATCH_ACCOUNT") or base_harness.session_account() or "personal", options.eta)
    runs = carried_out(asked, top, Wait(told))
    print("\n".join(f"run-checks: {line}" for line in summary(runs)), file=sys.stderr)
    return verdict(runs)


def split(words: Sequence[str]) -> tuple[list[str], list[str]]:
    """The options, most of which take a value, and the command."""
    at = 0
    while at < len(words) and words[at].startswith("-") and words[at] != "--":
        at += 1 if "=" in words[at] or words[at] in ("-h", "--help", "--here", "--here-first") else 2
    return list(words[:at]), list(words[at + 1:] if words[at:at + 1] == ["--"] else words[at:])


@dataclass(frozen=True)
class Asked:
    """What tells one call from another: the same again goes on with what the first one started."""

    repo: Path
    commit: str
    command: tuple[str, ...]
    needs: tuple[str, ...]
    bring: tuple[str, ...]
    here: Literal["only", "first", ""]
    label: str
    account: str
    eta: str

    @property
    def key(self) -> str:
        return hashlib.sha256(json.dumps(asdict(self), default=str).encode()).hexdigest()[:12]


class Stopped(BaseException):
    pass


def stop(number: int, _: object) -> None:
    """A second signal, or the same one through `uv run`, leaves the end of the run there to finish."""
    on_a_stop(signal.SIG_IGN)
    raise Stopped(number)


def on_a_stop(do: Callable[[int, object], None] | signal.Handlers) -> None:
    for ending in (signal.SIGINT, signal.SIGTERM):
        signal.signal(ending, do)


# ---- the runs of a call ------------------------------------------------------


@dataclass
class State:
    """What a later call needs to go on: the runs that ended, and where the one still out is tried."""

    path: Path
    runs: list[Run]
    out: list[dict] = field(default_factory=list)

    @classmethod
    def at(cls, path: Path) -> State:
        if not path.exists():
            return cls(path, [])
        kept = json.loads(path.read_text())
        return cls(path, [run_of(one) for one in kept["runs"]], kept["out"])

    def keep(self) -> None:
        aside = self.path.with_suffix(".tmp")
        aside.write_text(json.dumps({"runs": [asdict(run) for run in self.runs], "out": self.out}))
        aside.replace(self.path)


def tests_of(kept: Sequence[dict]) -> tuple[Needing, ...]:
    return tuple(Needing(one["id"], tuple(one["needs"])) for one in kept)


def run_of(kept: dict) -> Run:
    return Run(**kept | {name: tests_of(kept[name]) for name in ("only", "here", "left")}
               | {"ran": tuple(kept["ran"]), "skipped": tuple(map(tuple, kept["skipped"]))})


def carried_out(asked: Asked, top: Path, wait: Wait) -> list[Run]:
    """Every run of the call, those an earlier one of the same started included."""
    home = STATE / asked.key
    forget_old_logs()
    have_ended_what_is_left()  # by a call that was killed as it ended a run
    home.mkdir(parents=True, exist_ok=True)
    with open(home / "lock", "a") as lock:
        if not taken(lock):
            sys.exit("another call is waiting for this command on this commit already")
        state = State.at(home / "state.json")
        out = None
        try:
            on_a_stop(stop)
            while upcoming := next_run(asked.needs, state.runs):
                out = Out(asked, top, state, upcoming, wait)
                state.runs.append(out.result())
                state.keep()
            on_a_stop(signal.SIG_IGN)  # the result is there, and only to be told
            state.path.unlink(missing_ok=True)
        except Stopped as stopped:
            left = out.end_all() if out else []
            for one in state.out:  # as an earlier call left it, where this one was stopped before it went on
                leave(one["host"], one["tree"])
            state.path.unlink(missing_ok=True)
            # Last: whoever stopped this may have closed stderr.
            say("stopped, and the run with it" if not left else f"stopped; {' and '.join(left)} does not answer, and the run there is ended once it does")
            sys.exit(128 + stopped.args[0])
        except SystemExit:
            on_a_stop(signal.SIG_IGN)
            if not state.out:  # nothing for the same call to go on with
                state.path.unlink(missing_ok=True)
            raise
        finally:
            on_host.hang_up()
            have_ended_what_is_left()
        return state.runs


def forget_old_logs() -> None:
    for old in STATE.glob("*"):
        if old.is_dir() and time.time() - old.stat().st_mtime > LOG_DAYS * 86400 and not (old / "state.json").exists():
            shutil.rmtree(old, ignore_errors=True)


class Tried:
    """A run on one machine: a thread sends it there and follows it, and says what happens as events, in `news`."""

    def __init__(self, asked: Asked, top: Path, upcoming: Next, machine: dict | None, kept: dict, news: SimpleQueue) -> None:
        self.asked, self.top, self.upcoming, self.machine, self.kept, self.news = asked, top, upcoming, machine, kept, news
        self.host, self.tree, self.log = kept["host"], kept["tree"], Path(kept["log"])
        self.now = Try(self.host, "waits" if kept["sent"] else "sent")
        self.log.touch()
        self.reader, self.unread = self.log.open("rb"), b""
        self.making, self.over = threading.RLock(), False  # taken again by a stop that came while this thread held it
        news.put((self, "printed", None))  # what an earlier call left in the log
        self.follow()

    def follow(self) -> None:
        threading.Thread(target=self.carry, daemon=True).start()

    def carry(self) -> None:
        try:
            if not self.kept["sent"]:
                self.send()
                self.news.put((self, "sent", None))
            with self.log.open("ab") as mirror:
                while (status := on_host.followed(self.host, self.tree, mirror, lambda _: self.news.put((self, "printed", None)))) is None:
                    self.news.put((self, "silent", None))
                    pause = 1
                    while not on_host.answers(self.host):
                        time.sleep(pause)
                        pause = min(2 * pause, on_host.RETRY)
                    self.news.put((self, "answers", None))
            self.news.put((self, "ended", status))
        except SystemExit as failed:
            self.news.put((self, "failed", str(failed.code)))
        except Exception as failed:  # of this machine's, as a full disk: the call would wait for this thread for good
            self.news.put((self, "failed", f"following the run on {self.host} failed: {failed!r}"))

    def send(self) -> None:
        asked, host, tree = self.asked, self.host, self.tree
        with self.making:
            if self.over:
                sys.exit("not wanted any more")
            on_host.make(host, tree)
        sent = [on_host.Sent(self.top, asked.repo.name, asked.commit)]
        say(f"sending {on_host.lacking(host, tree, sent)[0] / 1e6:.1f} MB of commits to {host}")
        on_host.send(host, tree, sent)
        on_host.write(host, tree, "plugin/check_needs.py", (HERE / "check_needs.py").read_text())
        needs, only = self.upcoming.needs, self.upcoming.only
        if only:
            on_host.write(host, tree, "only", "".join(f"{test.id}\n" for test in only))
        held, most = held_to(needs), (self.machine["for_one_kb"] or 0) // 1048576
        # The tests left ask for little, so one that needs more is left again and asks for that. Their label is their own,
        # since `room` takes what a run of that name held for what the next one needs.
        label, most = (f"{asked.label}, the tests left", min(most, HEAVY)) if only else (asked.label, most)
        unasked = self.machine["exempt"] or host == on_host.this_host() and not of_an_agent()
        on_host.start(host, tree, SCRIPT, f"{held}G" if held else "", asked.eta if "gpu" in needs else "", label, os.environ.get("MX_RUN", ""),
                      " ".join(offered(needs, self.machine["offers"], most)), STARTS, asked.repo.name, "unasked" if unasked else "", os.environ.get("ROOM_LANDING", ""), *asked.command, as_worker=False)

    def look_whether_it_started(self) -> None:
        """Until the command starts, the log holds what its machine says meanwhile, which goes to stderr."""
        self.unread += self.reader.read()
        said, starts, printed = self.unread.partition(STARTS.encode())
        if starts:
            self.now = replace(self.now, phase="runs")
        elif not self.unread.endswith(b"\n"):  # the line may be the one that says it starts, half here
            return
        self.unread = printed
        sys.stderr.write(said.decode(errors="replace"))
        sys.stderr.flush()

    def printed(self) -> bytes:
        """What the command printed since this was last asked."""
        new, self.unread = self.unread + self.reader.read(), b""
        return new

    def end(self) -> bool:
        """Ends the run and removes its tree, or leaves that to be done once its machine answers; whether it is done."""
        with self.making:
            self.over = True
        if self.now.silent is None and ended_on(self.host, self.tree):
            return True
        leave(self.host, self.tree)
        have_ended_what_is_left()
        return False


class Wait:
    """What tells the readers of `fifos` (ROOM_WAITS, `room --help`) of the time in which the command runs nowhere."""

    def __init__(self, fifos: Sequence[str]) -> None:
        self.fifos, self.held = fifos, []

    def goes_on(self, waits: bool) -> None:
        if waits and not self.held and self.fifos:
            self.held = room_itself().told_of_a_wait(self.fifos)
        elif not waits:
            while self.held:
                os.close(self.held.pop())


class Out:
    """The run that is out, on as many machines as it is tried on."""

    def __init__(self, asked: Asked, top: Path, state: State, upcoming: Next, wait: Wait) -> None:
        self.asked, self.top, self.state, self.upcoming, self.wait = asked, top, state, upcoming, wait
        self.patient = not any(run.status for run in state.runs)
        self.news: SimpleQueue = SimpleQueue()
        self.failed: dict[str, str] = {}
        """The machines that gave no result, each with why."""
        self.shown: Tried | None = None
        """The one whose output is printed here."""
        self.reasons: dict[str, str] = {}
        """Why each machine did not take it, as of the last look."""
        self.said: set[str] = set()
        kept, state.out = state.out, [one for one in state.out if one["sent"]]
        for one in kept:
            if one not in state.out:
                ended_on(one["host"], one["tree"])
        for one in state.out:
            say(f"going on with the run on {one['host']}")
        self.tries = [Tried(asked, top, upcoming, None, one, self.news) for one in state.out]
        for one in self.tries:  # all of them, before the first is compared with one that seems to wait
            one.look_whether_it_started()
        self.logs = {one["log"] for one in state.out}
        self.dropped = time.monotonic()
        """When the last machine that had it was given up, or else when it came up."""

    def result(self) -> Run:
        """The run as the first machine to end it gives it, or as no machine took it."""
        looked = -LOOK
        while True:
            now, tries = time.monotonic(), [one.now for one in self.tries]
            self.wait.goes_on(not any(one.phase == "runs" and lives(one, now) for one in tries))
            want = wanted(tries, now)
            if want and now - looked >= LOOK:
                looked = now
                if self.tried_on_another(want):
                    continue
                waited = now - max([self.dropped, *(one.silent for one in tries if one.silent is not None)])
                if not tries and (not self.more or not self.patient or waited > on_host.GIVE_UP):
                    if self.failed:
                        sys.exit(f"no machine took it: {self.why_none()}")
                    say(f"no machine took it: {self.why_none()}")
                    return Run("", only=self.upcoming.only)
                if want == "any" and waited > on_host.GIVE_UP:
                    sys.exit(f"{tries[0].host} has not answered for {on_host.GIVE_UP // 60} minutes, or its home is locked; the same call again goes on with the run there")
                if want == "any":
                    self.say_once(f"no other machine that could run it takes it; looking again every {LOOK} s. {self.why_none()}", "looking again")
            waits = [next_silence(tries, now), looked + LOOK - now if want else None]
            try:
                one, what, said = self.news.get(timeout=min((seconds for seconds in waits if seconds is not None), default=None))
            except Empty:
                continue
            if one in self.tries and (run := self.hear(one, what, said)):
                return run
            if one not in self.tries:
                looked = -LOOK

    def hear(self, one: Tried, what: str, said: str | None) -> Run | None:
        """What an event of a machine changes; the run, where it is its result."""
        if what == "sent":
            one.kept["sent"] = True
            if one.now.phase == "sent":  # an event before this one may have shown that it runs
                one.now = replace(one.now, phase="waits")
            self.state.keep()
        elif what == "silent":
            one.now = replace(one.now, silent=time.monotonic())
            say(f"no connection to {one.host}; the run goes on there")
        elif what == "answers":
            one.now = replace(one.now, silent=None)
        elif what == "failed":
            if one.now.phase == "sent" and not on_host.answers(one.host):  # as one that did not answer in the first place
                say(f"{said}; {one.host} may be tried again once it answers")
                self.drop(one)
                return None
            self.failed[one.host] = said
        if one.now.phase != "runs":
            one.look_whether_it_started()
        shown_lives = self.shown in self.tries and lives(self.shown.now, time.monotonic())
        if one.now.phase == "runs" and not shown_lives:
            self.show_from_now_on(one)
        if self.shown is one:
            show(one.printed())
        for beaten_one in beaten([other.now for other in self.tries], time.monotonic()):
            self.drop(next(other for other in self.tries if other.now is beaten_one))
        run = self.ended(one, said) if what == "ended" else None
        if one.host in self.failed:
            say(f"{self.failed[one.host]}; its run is over")
            self.drop(one)
        return run

    def ended(self, one: Tried, status: str) -> Run | None:
        if status in ("", on_host.GONE):
            self.failed[one.host] = f"the run on {one.host} was cut off, as by a reboot there"
        elif one.now.phase != "runs" and status == str(REFUSED):
            say(f"{one.host} takes the check no longer, so it goes back")
            self.drop(one)  # and may be tried again, should no other machine answer by then
        elif one.now.phase != "runs":
            self.failed[one.host] = f"{one.host} did not start it: {last_line(one.log)}"
        else:
            try:
                run = self.taken_in(one, int(status))
            except SystemExit as lost:
                if on_host.answers(one.host):
                    self.failed[one.host] = str(lost.code)
                else:  # its run stays there with the result, which comes again once it answers
                    one.follow()
                return None
            self.show_from_now_on(one)
            show(one.printed())
            self.end_all()
            return run
        return None

    def show_from_now_on(self, one: Tried) -> None:
        if self.shown not in (None, one):
            say(f"what follows is what {one.host} prints, in place of {self.shown.host}")
        self.shown = one

    def tried_on_another(self, want: Literal["any", "at once"]) -> bool:
        tried = {*self.failed, *(one.host for one in self.tries)}
        machine = self.placed(tried, want)
        if machine:
            self.try_on(machine)
        return machine is not None

    def try_on(self, machine: dict) -> None:
        if machine["exempt"]:  # and with them none that another machine may offer everything for
            self.upcoming = replace(self.upcoming, only=tuple(test for test in self.upcoming.only if {*self.upcoming.only[0].needs} <= {*test.needs}))
        host, tree = machine["target"], f"checks-{self.asked.key[:8]}-{uuid.uuid4().hex[:12]}"
        only = self.upcoming.only
        what = f" for {counted(len(only))}: {', '.join(map(named, only))}" if only else ""
        say(f"{self.asked.commit[:12]} goes to {host}{what}" + (f", and waits there: {machine['refusal']}" if machine["refusal"] else ""))
        number = len(self.state.runs) + 1
        names = (str(self.state.path.parent / f"{number}{f'-{nth}' if nth > 1 else ''}.log") for nth in itertools.count(1))
        kept = {"host": host, "tree": tree, "sent": False, "log": next(name for name in names if name not in self.logs)}
        self.logs.add(kept["log"])
        Path(kept["log"]).write_bytes(b"")
        # Kept first, so that a later call finds the tree, and one stopped here removes it.
        self.state.out.append(kept)
        self.state.keep()
        self.tries.append(Tried(self.asked, self.top, self.upcoming, machine, kept, self.news))

    def drop(self, one: Tried) -> bool:
        ended = one.end()
        self.tries.remove(one)
        self.state.out.remove(one.kept)
        self.state.keep()
        if one.kept["sent"]:
            self.dropped = time.monotonic()
        return ended

    def end_all(self) -> list[str]:
        """The hosts that did not answer, whose runs are left to be ended."""
        return [one.host for one in list(self.tries) if not self.drop(one)]

    def taken_in(self, one: Tried, status: int) -> Run:
        report = on_host.on(one.host, "read the run's report", f'cat ~/{on_host.RUNS}/"$1"/report', one.tree)
        bring(self.asked, self.top, one.host, one.tree, len(self.state.runs) + 1)
        return Run(one.host, status, str(one.log), self.upcoming.only, **reported(report, self.upcoming.only))

    def placed(self, tried: set[str], want: Literal["any", "at once"]) -> dict | None:
        """The reading (`hosts place --json`) of the machine to try the run on now, and whether the run is `exempt`
        from the question whether that machine takes checks; without one, `more` says whether one may come."""
        needs, here, self.more, self.reasons = self.upcoming.needs, on_host.this_host(), False, {}
        if self.asked.here and not self.upcoming.only:
            if here not in tried:
                why = refusal_here(self.asked.label)
                if why and self.asked.here == "only":
                    sys.exit(why)
                if why:
                    self.reasons[here] = why
                    self.say_once(why)
                elif this := self.this_machine():
                    return this | {"exempt": False}
            if self.asked.here == "only" or any(one.host == here for one in self.tries):
                return None
            tried = tried | {here}
        answer = hosts("place", self.asked.account, "--json", "--heavy", str(held_to(needs) or HEAVY), *(word for need in needs for word in ("--needs", need)))
        if answer.returncode not in (0, UNPLACED, WAITS) or not answer.stdout:  # as for an account no machine is on
            sys.exit(f"`hosts place` failed: {answer.stderr.strip()}")
        readings = json.loads(answer.stdout)
        self.reasons |= {one["target"]: why for one in readings if (why := one["never"] or one["closed"] or one["refusal"])}
        machines = [one for one in readings if not one["never"]]
        others = [one for one in machines if one["target"] != here]
        # A closed laptop takes a check only while no other machine answers, and these tests would then never run: nothing
        # else, known or silent, could offer what they need. They are a few, and max ruled that they run there (2026-12-30).
        exempt = bool(self.upcoming.only) and not others
        now = want if self.patient else "at once"
        takes = [one for one in machines if one["target"] == here or not one["closed"]]  # `room may` answers for this one
        machine, last_resort = chosen(takes, tried, now), False
        if not machine and want == "any" and not chosen(takes, tried, "any") and here not in tried and len(others) == len(machines):
            machine, last_resort = self.this_machine(), True
        if machine and machine["target"] == here and not exempt and (why := refusal_here(self.asked.label)):
            self.say_once(why)
            self.reasons.setdefault(here, why)
            machines, machine = others, chosen([one for one in takes if one["target"] != here], tried, now)
        self.more = any(one["target"] not in tried for one in machines)
        if machine and last_resort:
            say("no other machine that could run it answers, so it goes to this one")
        return machine and machine | {"exempt": exempt}

    def this_machine(self) -> dict | None:
        if not (this := this_machine(self.upcoming.needs)):
            self.reasons[on_host.this_host()] = why = f"this machine does not offer {' '.join(self.upcoming.needs)}"
            self.say_once(why)
        return this

    def why_none(self) -> str:
        return "; ".join(f"{host}: {why}" for host, why in (self.reasons | self.failed).items())

    def say_once(self, line: str, about: str = "") -> None:
        """`about` stands for a line whose wording changes from one look to the next."""
        if (about or line) not in self.said:
            self.said.add(about or line)
            say(line)


def last_line(log: Path) -> str:
    return next((line for line in reversed(log.read_text(errors="replace").splitlines()) if line.strip()), "it said nothing")


# ---- what is left on a machine that did not answer ---------------------------


def leave(host: str, tree: str) -> None:
    LEFT.mkdir(parents=True, exist_ok=True)
    (LEFT / tree).write_text(host)


def ended_on(host: str, tree: str) -> bool:
    """Whether the run is ended and its tree gone. It is left to be ended until then, so that a call killed meanwhile forgets nothing."""
    LEFT.mkdir(parents=True, exist_ok=True)
    with open(LEFT / tree, "w") as note:
        fcntl.flock(note, fcntl.LOCK_EX)
        note.write(host)
        note.flush()
        if done := on_host.remove(host, tree):
            (LEFT / tree).unlink(missing_ok=True)
        return done


def have_ended_what_is_left() -> None:
    """Leaves it to a process of its own, which goes on once this call is over, and the systemd unit it is in."""
    if LEFT.is_dir() and any(LEFT.iterdir()):
        subprocess.Popen(outliving([sys.executable, os.path.realpath(__file__), "__end-what-is-left"]), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, cwd="/")


def end_what_is_left() -> int:
    while any(LEFT.iterdir()):  # looked at again without the lock, on which another one that came meanwhile gave up
        with open(STATE / "left.lock", "a") as lock:
            if not taken(lock):  # another is at it
                return 0
            pause = 1
            while left := sorted(LEFT.iterdir()):
                if any([ended_later(one) for one in left]):
                    pause = 1
                if any(LEFT.iterdir()):
                    time.sleep(pause)
                    pause = min(2 * pause, REST)
    return 0


def ended_later(one: Path) -> bool:
    """Whether the run is off the list: ended, or out of reach for so long that its tree goes with a later run there (`on_host.MAKE`)."""
    try:
        note = open(one)
    except FileNotFoundError:
        return True
    with note:
        if not taken(note) or not (host := note.read()):  # its call is at it
            return False
        if done := time.time() - os.fstat(note.fileno()).st_mtime > on_host.IDLE_DAYS * 86400 or on_host.remove(host, one.name):
            one.unlink(missing_ok=True)
        return done


def taken(lock: TextIO) -> bool:
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


# ---- a machine ---------------------------------------------------------------


def bring(asked: Asked, top: Path, host: str, tree: str, number: int) -> None:
    for path in asked.bring:
        at = f"{on_host.RUNS}/{tree}/{asked.repo.name}/{path.rstrip('/')}"
        kind = on_host.on(host, f"look for {path}", '[ -d ~/"$1" ] && echo directory || { [ -e ~/"$1" ] && echo file; } || echo none', at).strip()
        if kind == "none":
            say(f"the command left no {path} on {host}, so none is brought")
            continue
        to = top / (path.rstrip("/") + (f".{number}" if number > 1 else ""))
        to.parent.mkdir(parents=True, exist_ok=True)
        slash = "/" if kind == "directory" else ""
        # Another machine's files are data for reading, so no link or device of theirs lands here.
        try:
            on_host.copy(f"bring {path} from {host}", "--no-links", "--no-D", "--no-perms", on_host.address(host, at) + slash, f"{to}{slash}")
        except SystemExit as failed:
            if not on_host.answers(host):
                raise
            say(str(failed.code))
        else:
            say(f"brought {to}")


def this_machine(needs: Sequence[str]) -> dict | None:
    """This machine, as `hosts place --json` would give it, if it offers `needs`."""
    answer = hosts("offers", *(need for need in needs if "=" not in need))
    if answer.returncode:
        sys.exit(f"`hosts offers` failed: {answer.stderr.strip()}")
    offers = answer.stdout.split()
    most = max((int(word[4:-1]) for word in offers if word.startswith("mem=")), default=0)
    if held_to(needs) > most or any(need not in offers for need in needs if "=" not in need):
        return None
    return {"target": on_host.this_host(), "offers": [word for word in offers if "=" not in word], "for_one_kb": most * 1048576, "refusal": None}


def of_an_agent() -> bool:
    """Whether an agent made this call. What a person types is not asked about on the machine they type it on."""
    return os.environ.get("ROOM_MAY") == "1"


def refusal_here(label: str) -> str:
    """Why this machine takes no check of an agent's now, empty where it does or has a `room` that knows no such question."""
    if not of_an_agent() or "--may" not in room("run", "--help").stdout:
        return ""
    answer = room("may", "--as", label)
    return "" if answer.returncode == 0 else answer.stderr.strip() or f"this machine takes no check now: `room may` exited {answer.returncode}"


def hosts(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([HOSTS, *args], capture_output=True, text=True)


def room(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([shutil.which("room") or ROOM, *args], capture_output=True, text=True)


def room_itself() -> ModuleType:
    """`room` as a module, for the one way there is to tell of a wait."""
    sys.dont_write_bytecode = True  # its directory is on PATH
    loader = SourceFileLoader("room", ROOM)
    module = module_from_spec(spec_from_loader("room", loader))
    sys.modules["room"] = module  # where its dataclasses look themselves up
    loader.exec_module(module)
    return module


def show(new: bytes) -> None:
    sys.stdout.buffer.write(new)
    sys.stdout.buffer.flush()


def say(line: str) -> None:
    print(f"run-checks: {line}", file=sys.stderr, flush=True)


def ended(code: int | str | None) -> NoReturn:
    """Why there is no result goes to stderr, with the exit that tells it from the command's own."""
    if isinstance(code, str):
        say(code)
        code = NO_RESULT
    sys.exit(code)


if __name__ == "__main__":
    try:
        ended(main())
    except SystemExit as refused:
        ended(refused.code)
