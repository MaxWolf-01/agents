#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro"]
# ///
"""Run a command on a commit of this repo, on a machine that offers what it needs, and exit with its status.

    run-checks [options] <command> [args...]

The options end at the command's first word, or at `--`. `hosts place` picks the machine, this one among them, and says what a need may be; while each that offers it is full or down, it is asked again for an hour, or not at all once a run of the call has failed. With `--or-here` this machine is not kept waiting for another: where none is free or answers, the command runs on this one, if it offers what is needed, however many of its slots are held. With `--here` it runs on this one without looking for another. Without a machines list (`hosts --help`) this machine is the only one.

The command runs in a fresh clone of the commit there, with every branch and tag of this repo and none of its uncommitted or ignored files, in that user's login environment, and in this one's where the machine is this one. Where the commit has a `flake.nix` with a dev shell, the command runs in that (`nix develop`), and any machine with nix will do: nothing the flake brings has to be named as a need. What it prints is printed here as it comes. It has a TMPDIR of its own, and what it left running is ended with it. A run placed for `gpu` goes through that machine's `gpu-run`; one placed for `mem=<N>G` may use that much memory and no more.

A line that drops, or this machine asleep, costs nothing: the run goes on there, and this goes on waiting. So it does after SIGHUP, SIGKILL or a power cut here: the same call on the same commit waits for the same run. SIGINT and SIGTERM end the run. Once a machine has not answered for an hour, this exits 125, and the same call later goes on. Nothing stays on the machine but a copy of the repo's commits, which the next run is sent from.

A pytest test says what it needs with `@pytest.mark.needs("gpu")`, and `-m gpu` selects it; run-checks loads the mark's plugin itself. The tests whose need the first machine did not offer run next, alone, by the same command, on a machine that offers it; a test needing `gpu` is one of them wherever the command was not placed for it. The end says which tests went where. It fails, naming them, where no machine has what one needs, and names each test that skipped itself, with its reason. Another test runner takes part through CHECK_OFFERS, CHECK_REPORT and CHECK_ONLY, as check_needs.py beside this script describes.

Exit codes: the command's own; where every run passed and a test found no machine, 1; 125 where there is no result, which stderr explains.

Examples:

    run-checks make check test test-full-path
    run-checks --needs gpu --eta 5m uv run pytest -m gpu
    run-checks --needs mem=12G --bring coverage.xml make coverage
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Annotated, NoReturn

import tyro
from tyro.conf import FlagCreatePairsOff, UseAppendAction, arg

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "adapters")]
import base_harness  # noqa: E402
import on_host  # noqa: E402
from check_runs import NO_RESULT, Next, Run, Needing, counted, held_to, named, next_run, offered, reported, summary, verdict  # noqa: E402

HOSTS = str(HERE.parents[1] / "bin" / "hosts")
STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "run-checks"
LOG_DAYS = 30
DEV_SHELL = ("nix", "--extra-experimental-features", "nix-command flakes", "develop", "--command")
SLOT_WAIT = 60  # seconds between two looks for a free machine, which has no way to say it became one
UNPLACED, WAITS = 1, 3  # `hosts place`'s exits where no machine ever could, and where one may later
NO_LIST = 2  # `hosts`' exit without a machines list
# Runs the command, given the memory it may use, its estimate for the GPU's queue, and what the machine offers it.
# `stop` ends what is left of it, for this script and for `on_host.remove`.
SCRIPT = r"""mem=$1 eta=$2 CHECK_OFFERS=$3; shift 3
tree=$PWD unit=mx-$(basename "$PWD") held=()
TMPDIR=$(mktemp -d /tmp/mx-XXXXXX) || exit 125
export TMPDIR CHECK_OFFERS CHECK_REPORT=$tree/report
echo "systemctl --user stop $unit.scope 2> /dev/null; rm -rf $TMPDIR" > stop
: > report
if [ -e only ]; then export CHECK_ONLY=$tree/only; else unset CHECK_ONLY; fi
unset PYTEST_CURRENT_TEST  # a call made by a test is no part of that test's run
export PYTHONPATH=$tree/plugin${PYTHONPATH:+:$PYTHONPATH} PYTEST_ADDOPTS="-p check_needs${PYTEST_ADDOPTS:+ $PYTEST_ADDOPTS}"
if systemctl --user show-environment > /dev/null 2>&1; then
    held=(systemd-run --user --scope --quiet --collect --unit="$unit" -p TimeoutStopSec=10)
    [ -z "$mem" ] || held+=(-p "MemoryMax=$mem" -p MemorySwapMax=0)
elif [ -n "$mem" ]; then
    echo "run-checks: no user systemd manager here, which would hold the run to $mem" >&2; exit 125
fi
[ -z "$eta" ] || ! command -v gpu-run > /dev/null || held+=(gpu-run --eta "$eta" --name run-checks --)
(cd src && exec "${held[@]}" "$@")
status=$?
bash stop
exit $status
"""


@dataclass(frozen=True)
class Options:
    needs: Annotated[tuple[str, ...], UseAppendAction, arg(metavar="CAPABILITY")] = ()
    """What the command needs of its machine: a capability as `hosts place --help` lists them, or mem=<N>G. Repeatable."""

    commit: str = "HEAD"
    """The commit to run on."""

    bring: Annotated[tuple[str, ...], UseAppendAction, arg(metavar="PATH")] = ()
    """A file or directory the command writes, by its path in the repo, copied to the same path here afterwards; a later run's, for the tests the first machine left, to that path with the run's number after it, `.2` for the second. Repeatable."""

    or_here: FlagCreatePairsOff[bool] = False
    """Where no machine is free or answers, run on this one, if it offers what is needed, and wait for none."""

    here: FlagCreatePairsOff[bool] = False
    """Run on this machine, however many of its slots are held. A test that needs what it lacks still goes to one that has it."""

    account: str = ""
    """The account a machine's agent has to run on: its worker's login is what a check that calls a model finds there, and only its worker gets the repo. If not given: DISPATCH_ACCOUNT, else this session's, else personal."""

    eta: str = "10m"
    """How long a run placed for `gpu` expects to hold the GPU, as `gpu-run --eta` takes it."""


def main() -> int:
    on_host.leave_uvs_environment(os.environ)
    given, command = split(sys.argv[1:])
    options = tyro.cli(Options, args=given, description=__doc__, prog="run-checks")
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
    asked = Asked(on_host.home_of(top), commit, (*(DEV_SHELL if in_shell else ()), *command), (*options.needs, *(("nix",) if in_shell else ())), options.bring, options.or_here, options.here,
                  options.account or os.environ.get("DISPATCH_ACCOUNT") or base_harness.session_account() or "personal", options.eta)
    for ending in (signal.SIGINT, signal.SIGTERM):
        signal.signal(ending, stop)
    runs = carried_out(asked, top)
    print("\n".join(f"run-checks: {line}" for line in summary(runs)), file=sys.stderr)
    return verdict(runs)


def split(words: Sequence[str]) -> tuple[list[str], list[str]]:
    """The options, most of which take a value, and the command."""
    at = 0
    while at < len(words) and words[at].startswith("-") and words[at] != "--":
        at += 1 if "=" in words[at] or words[at] in ("-h", "--help", "--or-here", "--here") else 2
    return list(words[:at]), list(words[at + 1:] if words[at:at + 1] == ["--"] else words[at:])


@dataclass(frozen=True)
class Asked:
    """What tells one call from another: the same again goes on with what the first one started."""

    repo: Path
    commit: str
    command: tuple[str, ...]
    needs: tuple[str, ...]
    bring: tuple[str, ...]
    or_here: bool
    here: bool
    account: str
    eta: str

    @property
    def key(self) -> str:
        return hashlib.sha256(json.dumps(asdict(self), default=str).encode()).hexdigest()[:12]


class Stopped(BaseException):
    pass


def stop(number: int, _: object) -> None:
    """A second signal, or the same one through `uv run`, leaves the end of the run there to finish."""
    for ending in (signal.SIGINT, signal.SIGTERM):
        signal.signal(ending, signal.SIG_IGN)
    raise Stopped(number)


# ---- the runs of a call ------------------------------------------------------


@dataclass
class State:
    """What a later call needs to go on: the runs that ended, and the one still out."""

    path: Path
    runs: list[Run]
    out: dict | None = None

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


def carried_out(asked: Asked, top: Path) -> list[Run]:
    """Every run of the call, those an earlier one of the same started included."""
    home = STATE / asked.key
    forget_old_logs()
    home.mkdir(parents=True, exist_ok=True)
    with open(home / "lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit("another call is waiting for this command on this commit already")
        state = State.at(home / "state.json")
        try:
            while (upcoming := next_run(asked.needs, state.runs)) or state.out:
                if state.out:
                    say(f"going on with the run on {state.out['host']}")
                elif not start(asked, top, upcoming, state):
                    state.runs.append(Run("", only=upcoming.only))
                    continue
                follow(asked, top, state)
        except Stopped as stopped:
            ended = not state.out or on_host.remove(state.out["host"], state.out["tree"])
            if ended:
                state.path.unlink(missing_ok=True)
            # Last: whoever stopped this may have closed stderr.
            say("stopped, and the run with it" if ended else
                f"stopped, but {state.out['host']} does not answer and the run goes on there; the same call again goes on with it, and can end it")
            sys.exit(128 + stopped.args[0])
        state.path.unlink(missing_ok=True)
        return state.runs


def forget_old_logs() -> None:
    for old in STATE.glob("*"):
        if time.time() - old.stat().st_mtime > LOG_DAYS * 86400 and not (old / "state.json").exists():
            shutil.rmtree(old, ignore_errors=True)


def start(asked: Asked, top: Path, upcoming: Next, state: State) -> bool:
    """Start the run on the machine placed for it, `state.out` naming it; False where none takes it."""
    if not (machine := placed(asked, upcoming, patient=not any(run.status for run in state.runs))):
        return False
    try:
        send(asked, top, upcoming, state, machine)
    except SystemExit as failed:
        if not asked.or_here or machine["target"] == on_host.this_host() or not (this := this_machine(asked, upcoming.needs)):
            raise
        say(f"{failed}; running on this machine instead")
        send(asked, top, upcoming, state, this)
    return True


def send(asked: Asked, top: Path, upcoming: Next, state: State, machine: dict) -> None:
    host, tree = machine["target"], f"checks-{asked.key[:8]}-{time.time_ns() // 1_000_000}"
    say(f"{asked.commit[:12]} goes to {host}" + (f" for {counted(len(upcoming.only))}: {', '.join(map(named, upcoming.only))}" if upcoming.only else ""))
    log = state.path.parent / f"{len(state.runs) + 1}.log"
    log.write_bytes(b"")
    # Kept first, so that a later call finds the tree, and one stopped here removes it.
    state.out = {"host": host, "tree": tree, "only": [asdict(test) for test in upcoming.only], "log": str(log)}
    state.keep()
    try:
        on_host.make(host, tree)
        sent = [on_host.Sent(top, "src", asked.commit)]
        say(f"sending {on_host.lacking(host, tree, sent)[0] / 1e6:.1f} MB of commits")
        on_host.send(host, tree, sent)
        on_host.write(host, tree, "plugin/check_needs.py", (HERE / "check_needs.py").read_text())
        if upcoming.only:
            on_host.write(host, tree, "only", "".join(f"{test.id}\n" for test in upcoming.only))
        held = held_to(upcoming.needs)
        on_host.start(host, tree, SCRIPT, f"{held}G" if held else "", asked.eta if "gpu" in upcoming.needs else "",
                      " ".join(offered(upcoming.needs, machine["offers"], machine["most_kb"] and machine["most_kb"] // 1048576)), *asked.command,
                      slot=machine.get("slot", True))
    except SystemExit:  # a step failed, so nothing runs there for a later call to find
        on_host.remove(host, tree)
        state.out = None
        state.keep()
        raise


def follow(asked: Asked, top: Path, state: State) -> None:
    """Wait for the run that is out, and take in what it left."""
    host, tree, only, log = state.out["host"], state.out["tree"], tests_of(state.out["only"]), Path(state.out["log"])
    show(log.read_bytes())
    with log.open("ab") as mirror:
        status = on_host.wait(host, tree, mirror, show)
    if status is None:
        sys.exit(f"{host} has not answered for {on_host.GIVE_UP // 60} minutes, or its home is locked; the same call again goes on with the run there")
    if status == on_host.FULL:
        say(f"{host} had no slot after all; looking for a machine again")
    elif status in ("", on_host.GONE):
        on_host.remove(host, tree)
        state.path.unlink()
        sys.exit(f"the run on {host} was cut off, as by a reboot there; the same call again starts it anew")
    else:
        report = on_host.on(host, "read the run's report", f'cat ~/{on_host.RUNS}/"$1"/report', tree)
        bring(asked, top, host, tree, len(state.runs) + 1)
        state.runs.append(Run(host, int(status), str(log), only, **reported(report, only)))
    state.out = None
    state.keep()
    on_host.remove(host, tree)


def bring(asked: Asked, top: Path, host: str, tree: str, number: int) -> None:
    for path in asked.bring:
        at = f"{on_host.RUNS}/{tree}/src/{path.rstrip('/')}"
        kind = on_host.on(host, f"look for {path}", '[ -d ~/"$1" ] && echo directory || { [ -e ~/"$1" ] && echo file; } || echo none', at).strip()
        if kind == "none":
            say(f"the command left no {path} on {host}, so none is brought")
            continue
        to = top / (path.rstrip("/") + (f".{number}" if number > 1 else ""))
        to.parent.mkdir(parents=True, exist_ok=True)
        slash = "/" if kind == "directory" else ""
        # Another machine's files are data for reading, so no link or device of theirs lands here.
        on_host.copy(f"bring {path} from {host}", "--no-links", "--no-D", "--no-perms", on_host.address(host, at) + slash, f"{to}{slash}")
        say(f"brought {to}")


# ---- where a run goes --------------------------------------------------------


def placed(asked: Asked, upcoming: Next, patient: bool) -> dict | None:
    """The reading (`hosts place --json`) of the machine the run goes to; None where none takes it, now or, if `patient`, within the hour."""
    if asked.here and not upcoming.only:
        return this_machine(asked, upcoming.needs)
    since, asking = time.monotonic(), ["place", asked.account, "--json", *(word for need in upcoming.needs for word in ("--needs", need))]
    while True:
        answer = hosts(*asking)
        if answer.returncode == 0:
            return json.loads(answer.stdout)[0]
        if answer.returncode == NO_LIST and hosts("targets").returncode == NO_LIST:
            return this_machine(asked, upcoming.needs)
        if answer.returncode not in (UNPLACED, WAITS):
            sys.exit(f"`hosts place` failed: {answer.stderr.strip()}")
        if asked.or_here and (this := this_machine(asked, upcoming.needs)):
            say("no machine that offers what it needs is free or answers, so it runs on this one")
            return this
        if answer.returncode == UNPLACED or not patient or time.monotonic() - since > on_host.GIVE_UP:
            print(answer.stderr, end="", file=sys.stderr)
            return None
        say(f"no machine that offers {' '.join(upcoming.needs) or 'a slot'} is free; looking again in {SLOT_WAIT}s")
        time.sleep(SLOT_WAIT)


def this_machine(asked: Asked, needs: Sequence[str]) -> dict | None:
    """This machine, if it offers `needs`; `--or-here` and `--here` take it however many of its slots are held."""
    answer = hosts("offers", *(need for need in needs if "=" not in need))
    if answer.returncode:
        sys.exit(f"`hosts offers` failed: {answer.stderr.strip()}")
    offers = answer.stdout.split()
    most = max((int(word[4:-1]) for word in offers if word.startswith("mem=")), default=0)
    if held_to(needs) > most or any(need not in offers for need in needs if "=" not in need):
        say(f"this machine does not offer {' '.join(needs)}")
        return None
    return {"target": on_host.this_host(), "offers": [word for word in offers if "=" not in word], "most_kb": most * 1048576, "slot": not (asked.or_here or asked.here)}


def hosts(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([HOSTS, *args], capture_output=True, text=True)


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
