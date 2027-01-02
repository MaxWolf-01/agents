# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "hypothesis", "tyro", "pyyaml"]
# ///
"""Checks for what `dispatch` and `dispatch-ctl` read and write on a ticket. Run: pytest test_dispatch.py

One seam: the two scripts' command lines, run as subprocesses over a toy project whose worker is a
stub on the `DISPATCH_RUNNER` seam dispatch-ctl documents, so what runs is dispatch and dispatch-ctl
themselves. The toy is a project in the layout every project has: a code repo, and its `agent/` a
git repo of its own inside it that the code repo ignores. The oracles are
`agent/tickets/ticket-file-contract.md` (P4, that a worker's prompt is the ticket's body with every
ancestor's, assembled by the one function; P7, that a worker writes no ticket file and reports
instead; `needs-user` as the one field that keeps a ticket from a worker) and `/mx:tracker`'s Ticket
state (a claim is taken from the frontier, and a claimed ticket is in somebody's hands). A ticket's
ranges are read back through the tracker module, as `tracker data` prints them (`ranges_of`): the
read is the oracle's, not the seam's, and in process it costs no tracker launch per check.
What a command does and where it stops is test_dispatch_steps.py's, and what a round landed as
test_landing.py's; the checks that drive `dispatch` here hold that a command's parts are joined: git,
the tracker, mq, diffview and `dispatch-ctl` do what its steps ask of them.

A second seam is `dispatch.act`, which performs one step. The placer and the slots are the worker
hosts' own (`hosts place`, checked by tests/hosts/, and the dotfiles' `host-slots`); here they are
stand-ins.
"""

import contextlib
import fcntl
import hashlib
import io
import json
import os
import pty
import pwd
import re
import resource
import select
import selectors
import shutil
import signal
import struct
import subprocess
import tarfile
import termios
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import NamedTuple, TypeVar

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

import dispatch
import dispatch_steps
import forked
import real_gemini
import ticket_files
import tracker

# This machine as dispatch names it, `id -un`@`uname -n`, as it names every other host.
HERE = f"{pwd.getpwuid(os.getuid()).pw_name}@{os.uname().nodename}"
from dispatch_checks import Clock, mx, stage_runner

SKILL = Path(__file__).parent
T = TypeVar("T")
DISPATCH = SKILL / "dispatch.py"

# Git with no configuration of the machine's, for the commits a check makes and the ones dispatch makes in
# it: a hook or a setting of whoever runs the checks would write into the toy's history, which the board reads.
HERMETIC_GIT = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "maintenance.auto", "GIT_CONFIG_VALUE_0": "false"}
# Read before any check moves HOME: uv keeps its cache and its Pythons under HOME unless told
# otherwise. A fresh cache puts a full dependency install in front of every tracker and board a
# check runs; and where uv may use only its own Pythons (UV_PYTHON_PREFERENCE=only-managed), each
# home gets a Python of its own, and checks running at once rebuild the one environment the cache
# keeps for the tracker under each other's feet.
UV_CACHE = subprocess.run(["uv", "cache", "dir"], capture_output=True, text=True, check=True).stdout.strip()
UV_PYTHONS = subprocess.run(["uv", "python", "dir"], capture_output=True, text=True, check=True).stdout.strip()

# A worker as dispatch-ctl leaves the seam for one: argv and the log-then-status contract are the
# real runner's, and it keeps the prompt it was sent and the context file its worker would read, so
# the check can read what a round carried. Past its status line it signals `ran` (`ended`).
RUNNER = """#!/usr/bin/env bash
set -eu
message=$1 slug=$2 run_id=$4
state=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
cp "$message" "$state/$run_id.prompt"
cp "$DISPATCH_CONTEXT" "$state/$run_id.context"
printf 'stub: built %s\\n' "$slug" >> "$state/$run_id.log"
tmux wait-for -S "$run_id"
printf 'attempts=1 exit=0 report=no session=stub\\n' > "$state/$run_id.status"
tmux wait-for -S ran
"""

# The same stub with something to show and nothing to review: the commits a worker makes in the two
# repos it holds, and no report, which is what a run that stopped short leaves.
STOPPED_SHORT = RUNNER.replace(
    "printf 'attempts=1 exit=0 report=no",
    """git() { command git -c user.email=stub@toy -c user.name=stub -c commit.gpgsign=false "$@"; }
printf 'the lamp, half warm\\n' > lamp.txt
git add lamp.txt
git commit -q -m "$slug: as far as it got"
printf 'attempts=1 exit=1 report=no""",
)

# The same stub finishing: its code on the code repo's ticket branch, and its report on
# the agent repo's, which is the worktree at `agent` inside the one it was started in. The report
# being committed there is what says the worker finished.
BUILDING = RUNNER.replace(
    "printf 'attempts=1 exit=0 report=no",
    """git() { command git -c user.email=stub@toy -c user.name=stub -c commit.gpgsign=false "$@"; }
printf 'the lamp, warm\\n' > lamp.txt
git add lamp.txt
git commit -q -m "$slug: the warm preset"
mkdir -p "agent/show/$slug"
cat > "agent/show/$slug/report.md" <<'REPORT'
## Comments

The warm preset lands, unmerged, with one question under it. It meets the ticket's one acceptance
criterion.

- [D1] **Assumptions**
  - A1 `lamp.txt:1`: 2700K, since the bulb box says so.
  - A2 `agent/show/warm-preset/report.md:1`: the report itself, anchored from the worktree root.

## Questions

- [D2] **Warm at what temperature?** 2700K reads amber; 3000K is closer to the old bulb.
REPORT
git -C agent add -A
git -C agent commit -q -m "$slug: the report"
printf 'attempts=1 exit=0 report=yes""",
)

# ssh as the real one behaves: every argument after the host joined with spaces into one line for
# the remote shell, run in the remote user's home, or in `/` where that home is not there, without
# the settings dispatch forwards on that line, which the caller's environment never carries across.
# scp copies into that home the same way.
# A host's login shell may be zsh, which reads some words apart from bash (`remote_line`), so where
# zsh is installed a line the two read as different words is refused, as one of the two hosts would
# fail it; where zsh is not, `test_a_remote_line_reaches_the_command_as_the_words_sent` says so.
FAKE_SSH = """#!/usr/bin/env bash
while [[ ${1:-} == -* ]]; do case $1 in -o|-p|-i|-l) shift 2 ;; *) shift ;; esac; done
shift
unset DISPATCH_EFFORT DISPATCH_PERMISSION_MODE DISPATCH_RUNNER AGENT_FILE_LIMIT
words() { "$@" "printf '%s\\0' $line" 2>&1 < /dev/null; }
line=$*
if command -v zsh > /dev/null && ! cmp -s <(words bash -c) <(words zsh -f -c); then
    echo "ssh: a zsh login shell reads this line as other words than bash does: $line" >&2
    exit 255
fi
cd "$REMOTE_HOME" 2> /dev/null || cd /
# A push hands its ssh none of git's own variables, and the repo it reaches would be tidied up in the background.
export GIT_CONFIG_COUNT=${GIT_CONFIG_COUNT:-1} GIT_CONFIG_KEY_0=maintenance.auto GIT_CONFIG_VALUE_0=false
HOME=$REMOTE_HOME exec bash -c "$*"
"""
FAKE_SCP = """#!/usr/bin/env bash
while [[ ${1:-} == -* ]]; do case $1 in -o) shift 2 ;; *) shift ;; esac; done
files=("$@")
dest=${files[-1]#*:}; [[ $dest == /* ]] || dest=$REMOTE_HOME/$dest
cp "${files[@]:0:${#files[@]}-1}" "$dest"
"""

# `host-slots` as a spawn meets it: every slot held while the file `slots-full` is in the home, a
# failure while `slots-broken` is, and otherwise the slot is taken or handed. Each call goes to
# `host-slots.calls`, saying whether the pid it names carries the word it gives.
FAKE_HOST_SLOTS = r"""#!/bin/sh
case $1 in take) pid=$2 word=$3 ;; hand) pid=$3 word=$4 ;; *) echo "0 1"; exit 0 ;; esac
if [ "$1" = take ] && [ -e "$HOME/slots-broken" ]; then
    echo "host-slots: cannot open /run/host-slots/lock" >&2
    exit 2
fi
if [ "$1" = take ] && [ -e "$HOME/slots-full" ]; then
    echo "take full" >> "$HOME/host-slots.calls"
    echo "host-slots: no slot free on this machine: 1 of 1 held" >&2
    exit 3
fi
tr '\0' ' ' < "/proc/$pid/cmdline" | grep -qF -- "$word" && how=carried || how="lacks $word"
echo "$1 $how" >> "$HOME/host-slots.calls"
"""

# The host's claude as a spawn meets it: it records what it was asked, starts on 2.1.243 and its
# updater takes it to 2.1.283, or fails when CLAUDE_UPDATE_FAILS is set. Plugin commands succeed
# and do nothing.
FAKE_CLAUDE = """#!/bin/sh
printf '%s\\n' "$*" >> CALLS
case $1 in
    --version) echo "$(cat CALLS.version 2>/dev/null || echo 2.1.243) (Claude Code)" ;;
    update) [ -z "${CLAUDE_UPDATE_FAILS:-}" ] || { echo "update: network unreachable" >&2; exit 1; }
            echo 2.1.283 > CALLS.version ;;
esac
"""


def git(at: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(at), "-c", "user.email=toy@toy", "-c", "user.name=toy",
         "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
        capture_output=True, text=True, env=HERMETIC_GIT,
    )
    assert done.returncode == 0, f"git {' '.join(args)}: {done.stderr}"
    return done.stdout


def ticket(root: Path, slug: str, status: str = "open", parent: str = "", needs_user: bool = False,
           brief: str = "What it is, cold.", blocked_by: str = "") -> Path:
    front = ["---", f"status: {status}"]
    front += [f"parent: {parent}"] if parent else []
    front += [f"blocked-by: [{blocked_by}]"] if blocked_by else []
    front += ["needs-user: true"] if needs_user else []
    front += ["priority: 1", "size: S", "---"]
    path = root / f"{slug}.md"
    path.write_text("\n".join(front) + f"\n\n# {slug.replace('-', ' ').capitalize()}\n\n## Brief\n\n{brief}\n")
    return path


def tmux_dir(toy: Path) -> Path:
    """The socket directory of this check's own tmux server. A worker's session is named after the
    repo and the slug, the same in every check, so each check runs a server no other check or user
    shares. Keyed on the check's temp dir, which holds the toy and every worktree beside it, so a
    command run in a worktree lands on the server the toy's teardown takes down. Under /tmp and
    short, since a socket path over about a hundred bytes is refused."""
    return Path("/tmp") / f"dispatch-check-{hashlib.sha1(str(toy.parent).encode()).hexdigest()[:12]}"


@pytest.fixture
def toy(tmp_path: Path, awaited: Callable[..., None]) -> Iterator[Path]:
    """A project on `main`: a code repo, its `agent/` a repo of its own inside it that the code repo
    ignores, and a tree of two tickets in it. Answers the code repo's root, and takes down the tmux
    server its workers ran on once the board renders dispatch started on its tracker are done."""
    yield from project(tmp_path / "lamp", awaited)


@pytest.fixture
def dotted(tmp_path: Path, awaited: Callable[..., None]) -> Iterator[Path]:
    """The toy under a name with a dot in it, as the dotfiles repo has."""
    yield from project(tmp_path / ".lamp", awaited)


def project(repo: Path, awaited: Callable[..., None]) -> Iterator[Path]:
    tmp_path = repo.parent
    (repo / "agent" / "tickets").mkdir(parents=True)
    for at in (repo, repo / "agent"):
        git(tmp_path, "init", "-q", "-b", "main", str(at))
        with (at / ".git" / "config").open("a") as config:
            config.write("[user]\n\temail = toy@toy\n\tname = toy\n[commit]\n\tgpgsign = false\n")
    (repo / ".gitignore").write_text("/agent/\n")
    (repo / "lamp.txt").write_text("the lamp\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the lamp")

    root = repo / "agent" / "tickets"
    ticket(root, "lamp-ui", brief="The whole of giving the lamp presets.")
    ticket(root, "warm-preset", parent="lamp-ui", brief="One preset, warm.")
    ticket(root, "name-the-presets", needs_user=True, brief="Naming them is a conversation.")
    git(repo / "agent", "add", "-A")
    git(repo / "agent", "commit", "-q", "-m", "the tracker")
    yield repo
    awaited(str(tracked(repo)))
    socket = tmux_dir(repo) / f"tmux-{os.getuid()}" / "default"
    # Named by its socket and run outside the check's environment: a tmux guard that reads
    # TMUX_TMPDIR takes the default socket under it for the user's own server and refuses.
    server = subprocess.run(["tmux", "-S", str(socket), "display-message", "-p", "#{pid}"],
                            capture_output=True, text=True).stdout.strip() if socket.exists() else ""
    if server:
        panes = subprocess.run(["tmux", "-S", str(socket), "list-panes", "-a", "-F", "#{pane_pid}"],
                               capture_output=True, text=True).stdout.split()
        # A pane's shell leads a session of its own.
        # It and what it runs, a job's runner say, end on the hangup their server's end sends, after the server.
        held = subprocess.run(["ps", "-o", "pid=", "-s", ",".join(panes)], capture_output=True, text=True).stdout.split()
        alive = os.pidfd_open(int(server))
        ending = [alive]
        for pid in held:
            with contextlib.suppress(ProcessLookupError):
                ending.append(os.pidfd_open(int(pid)))
        subprocess.run(["tmux", "-S", str(socket), "kill-server"], capture_output=True)
        waiting, deadline = list(ending), time.monotonic() + 120
        while waiting and (ended := select.select(waiting, [], [], max(0, deadline - time.monotonic()))[0]):
            waiting = [one for one in waiting if one not in ended]
        for one in ending:
            os.close(one)
        if alive in waiting:
            # The socket stays, since it is the only handle left on that server.
            pytest.fail(f"the check's tmux server outlived its kill-server: tmux -S {socket} kill-server")
    shutil.rmtree(tmux_dir(repo), ignore_errors=True)


def tracked(toy: Path) -> Path:
    """Where this project's ticket files are: the agent repo's, in its main checkout."""
    return toy / "agent" / "tickets"


def environment(toy: Path, **extra: str) -> dict[str, str]:
    """What every command here runs in: a HOME of its own, a `diffview` that records the
    arguments `dispatch review` hands it, since the review page is diffview's and the ranges are
    what dispatch has to get right, and DISPATCH_PLUGIN_DIR at an mx directory of its own, which a
    spawn hands its runner in place of the one the host's claude lists. The page it writes carries
    each source's spec with both ends pinned to short SHAs, as diffview's does, and its
    --sources-of reads them back off a page."""
    bin_dir = toy.parent / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "diffview").write_text(
        '#!/bin/sh\n'
        '[ "$1" = --sources-of ] && { grep -o \'"spec": "[^"]*"\' "$2" | sed \'s/^"spec": "//; s/"$//\'; exit 0; }\n'
        f'printf "%s\\n" "$*" >> "{bin_dir / "diffview.args"}"\n'
        'echo "diffview: serving $2 at http://127.0.0.1:1/"\n'
        '[ "$1" = --serve ] && exit 0\n'
        'out=; page=\n'
        'while [ $# -gt 0 ]; do case $1 in -o) out=$2; shift 2 ;; --notes) shift 2 ;;'
        ' *) r=${1##*@}; page="$page{\\"spec\\": \\"${1%@*}@$(printf %.7s "${r%%..*}")..$(printf %.7s "${r#*..}")\\"}, "; shift ;;'
        ' esac; done\n'
        'printf \'{"sources": [%s]}\\n\' "$page" > "$out"\n')
    (bin_dir / "diffview").chmod(0o755)
    (bin_dir / "claude").write_text(FAKE_CLAUDE.replace("CALLS", str(bin_dir / "claude.calls")))
    (bin_dir / "claude").chmod(0o755)
    # The commit hook dispatch installs runs whichever `tracker` is on PATH and passes where there is
    # none, so every host runs the checks against this repo's own. Written once: a write fails while a worker starts it.
    if not (bin_dir / "tracker").exists():
        (bin_dir / "tracker").write_text(f'#!/bin/sh\nexec "{SKILL.parent / "tracker" / "tracker.py"}" "$@"\n')
        (bin_dir / "tracker").chmod(0o755)
    # A board that draws nothing and keeps what it was asked to draw (`boards`), since no check reads
    # the page, unless the check put the real one there (`on_github`).
    if not (bin_dir / "board").exists():
        (bin_dir / "board").write_text(f'#!/bin/sh\necho "$*" >> "{bin_dir / "board.calls"}"\n')
        (bin_dir / "board").chmod(0o755)
    # A register that publishes no host, so no check reads the machine's own, unless the check put
    # one there (`placer`).
    if not (bin_dir / "hosts").exists():
        (bin_dir / "hosts").write_text("#!/bin/sh\nexit 0\n")
        (bin_dir / "hosts").chmod(0o755)
    # No machine keeps an order of workers (`queue`'s exit 4), so no check puts one in the machine's own queue, whose worker would
    # then start for real, unless the check put a queue there.
    if not (bin_dir / "queue").exists():
        (bin_dir / "queue").write_text("#!/bin/sh\nexit 4\n")
        (bin_dir / "queue").chmod(0o755)
    # The machine's slots are the check's own, never this machine's: a take is refused while
    # $HOME/slots-full exists, and each call is kept in $HOME/host-slots.calls with whether the
    # process it names carries its word, which is how the real one tells a live holder.
    (bin_dir / "host-slots").write_text(FAKE_HOST_SLOTS)
    (bin_dir / "host-slots").chmod(0o755)
    (toy.parent / "home").mkdir(exist_ok=True)
    # Nor does it keep a list of what it has room for, unless the check put one there.
    (toy.parent / "room").mkdir(exist_ok=True)
    # An interactive zsh with no .zshrc in ZDOTDIR starts its new-user wizard in the pane. Without GLOBAL_RCS it skips
    # the machine's /etc/zshrc, whose compinit takes a home it has not seen over a second of CPU on NixOS.
    (toy.parent / "home" / ".zshrc").touch()
    (toy.parent / "home" / ".zshenv").write_text("unsetopt GLOBAL_RCS\n")
    plugin = mx(toy.parent)
    tmux_dir(toy).mkdir(exist_ok=True)
    (toy.parent / "tmp").mkdir(exist_ok=True)
    env = {**HERMETIC_GIT, "HOME": str(toy.parent / "home"), "TMPDIR": str(toy.parent / "tmp"), "UV_CACHE_DIR": UV_CACHE,
           "UV_PYTHON_INSTALL_DIR": UV_PYTHONS,
           "JOB_STATE_DIR": str(toy.parent / "jobs"), "TMUX_TMPDIR": str(tmux_dir(toy)),
           "PATH": f"{bin_dir}:{os.environ['PATH']}",
           # zsh reads its config from ZDOTDIR before HOME, so the toy home holds it, empty
           # (test_dispatch_ps.py's tmux fixture says what the user's own config does to a check)
           "ZDOTDIR": str(toy.parent / "home"), "ROOM_DIR": str(toy.parent / "room"),
           "DISPATCH_PLUGIN_DIR": str(plugin), **extra}
    env.pop("DISPATCH_PERMISSION_MODE", None)
    env.pop("DISPATCH_EFFORT", None)
    env.pop("AGENT_FILE_LIMIT", None)
    # The dispatcher's own .envrc may set it; a check that wants an account passes one.
    if "DISPATCH_ACCOUNT" not in extra:
        env.pop("DISPATCH_ACCOUNT", None)
    # Each names the server of the pane pytest runs in, and beats TMUX_TMPDIR: tmux's, and a worker's `job`'s.
    env.pop("TMUX", None)
    env.pop("JOB_TMUX_SOCKET", None)
    return env


def run(toy: Path, *args: str, **extra: str) -> subprocess.CompletedProcess:
    return forked.run([str(DISPATCH), *args], cwd=toy, env=environment(toy, **extra))


def waited(toy: Path, state: Path | None = None) -> Path:
    """The status line the runner's last act writes, once it is there: a check that carried on
    without it would read a worker that timed out or died as one that finished. `state` is the
    scratch dir, this machine's unless given."""
    state = state or toy.parent / "home" / ".local" / "state" / "dispatch" / "lamp-main"
    return ended(toy, lambda: next(iter(state.glob("*.status")), None))


def ended(toy: Path, done: Callable[[], T | None]) -> T:
    """What `done()` answers once it answers something, read again each time a stub runner signals
    `ran` past its status line. tmux keeps a signal no client waited on until one does, so one sent
    before this waits is not lost; one left over from an earlier run is a wake that reads `done()`
    again and waits on."""
    env = environment(toy)
    while (found := done()) is None:
        try:
            woke = subprocess.run(["tmux", "wait-for", "ran"], capture_output=True, text=True, env=env, timeout=120)
        except subprocess.TimeoutExpired:
            woke = None
        assert woke and woke.returncode == 0, "no runner ended within 120s: " + subprocess.run(
            ["tmux", "capture-pane", "-p", "-J", "-t", f"=dispatch-{toy.name}-warm-preset:"],
            capture_output=True, text=True, env=env).stdout + (woke.stderr if woke else "")
    return found


def status_of(toy: Path, slug: str) -> str:
    """The ticket's status, read from history once `tracker retire` has taken it out."""
    return tracker.tracker_of(tracker.tracker_root(toy)).found(slug).status


def ranges_of(toy: Path, slug: str) -> list[str]:
    """The ticket's `diff:` ranges, as `tracker data` prints them."""
    read = tracker.tracker_of(tracker.tracker_root(toy))
    return tracker.as_data(read.found(slug), read)["diff"]


def rule_open(toy: Path, slug: str, env: dict[str, str] | None = None) -> None:
    """Every question the ticket holds open, ruled as the user's accept answers it: a `done` waits
    for that, and the checks that reach one are about something else."""
    tracker_py = str(SKILL.parent / "tracker" / "tracker.py")
    read = tracker.tracker_of(tracker.tracker_root(toy))
    for asked in (one for one in read.ticket(slug).questions if not one.ruled):
        forked.run([tracker_py, "rule", slug, asked.tag, "accepted"], cwd=toy, check=True, env=env or environment(toy))


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_parent_tickets_worktree_finds_the_tracker_and_writes_where_it_is(toy: Path) -> None:
    """The tree flow: the orchestrator holds the branch its child tickets merge into, in a worktree
    of the code repo that has no `agent/` in it at all, and the agent repo keeps the branch it has
    out. Every ticket change still goes to the agent repo's main checkout."""
    worktree = toy.parent / "lamp-lamp-ui"
    git(toy, "worktree", "add", "-q", str(worktree), "-b", "lamp-ui")
    assert not (worktree / "agent").exists(), "the code repo ignores it and holds none of it"

    claimed = run(worktree, "claim", "warm-preset")
    assert claimed.returncode == 0, claimed.stderr
    assert status_of(toy, "warm-preset") == "claimed"
    assert "claim warm-preset" in git(toy / "agent", "log", "-1", "--format=%s")
    assert git(toy / "agent", "branch", "--show-current").strip() == "main", "on the branch it had out"


@pytest.fixture
def runner(tmp_path: Path) -> Path:
    """The shipped runner staged in a state dir, the message a spawn hands it, and an empty bin dir
    for the `claude` a check stubs. Answers the state dir; `run_worker` starts what it staged."""
    state = tmp_path / "state"
    state.mkdir()
    stage_runner(state)
    (tmp_path / "message.md").write_text("Work it.\n")
    (tmp_path / "bin").mkdir()
    return state


# The model a check's worker runs on, per base harness; the runner reads its harness off
# DISPATCH_HARNESS, as dispatch-ctl hands it over.
MODELS = {"claude": "opus", "agy": "gemini-4-neon"}

# agy as a worker's attempt meets it: the check's stub runs first, on the command line and the
# stream-json message model-runs writes to stdin, and an attempt it let through ends as agy 1.5.29
# ends a turn, its conversation the one --conversation named, else `conv-new`.
AGY = """#!/bin/sh
case $1 in --version) echo 1.5.29; exit 0 ;; login) exit 0 ;; esac
conv=conv-new prev=
for a; do [ "$prev" = --conversation ] && conv=$a; prev=$a; done
"STUB" "$@" || exit $?
printf '%s\\n' '{"event": "init", "conversation_id": "'$conv'", "init": {"model": "gemini-4-neon-high"}}' \\
    '{"event": "step_update", "step_update": {"conversation_id": "'$conv'", "step_index": 1, "step_type": "agent_response", "usage": {"input_tokens": 3, "output_tokens": 2, "cache_read_tokens": 0}}}' \\
    '{"event": "result", "result": {"conversation_id": "'$conv'", "status": "SUCCESS", "response": "done"}}'
"""


# The result of a run whose prompt a hook refused.
REFUSED = {
    "claude": '{"type": "result", "subtype": "success", "is_error": false, "prompt_ending": {"kind": "blocked_by_hook"}}',
    "agy": '{"event": "result", "result": {"status": "ERROR", "finished_reason": "error", "error": "Not answered: session k7m4 is open in another window"}}',
}


def run_worker(state: Path, *args: str, claude: str = "", run_id: str = "run-1", model: str = "",
               cwd: Path | None = None, harness: str = "claude", soft_fsize: int | None = None, unlimited: bool = False,
               **env: str | None) -> subprocess.CompletedProcess:
    """The runner `runner` staged, started on its message as a spawn starts it, for warm-preset, with
    `args` after the run id, on `harness`. `claude` is the stub put first on PATH as that harness's
    program, FAKE_CLAUDE recording to `bin/<harness>.calls` unless given. HOME is the check's temp
    dir, DISPATCH_PLUGIN_DIR a fresh mx install and DISPATCH_EFFORT unset, and an agy worker's
    host is an isolated one with the permission mode that gives, unless `env` says otherwise; a None in it
    unsets the variable. `soft_fsize` starts the runner under that soft file-size limit, in bytes, below its hard one,
    and `unlimited` in a service, under none."""
    tmp_path = state.parent
    bin_dir = tmp_path / "bin"
    stub = bin_dir / f"{harness}-stub"
    stub.write_text(claude or FAKE_CLAUDE.replace("CALLS", str(bin_dir / f"{harness}.calls")))
    stub.chmod(0o755)
    # A model run that exits 0 has ended its turn, which a real claude reports as a result event;
    # without one, model-runs takes the run for one that never answered.
    (bin_dir / harness).write_text(AGY.replace("STUB", str(stub)) if harness == "agy" else
        f'#!/bin/sh\n"{stub}" "$@" || exit $?\n'
        'case " $* " in *" -p "*) echo \'{"type": "result", "subtype": "success"}\' ;; esac\n')
    (bin_dir / harness).chmod(0o755)
    environ = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path),
               "DISPATCH_HARNESS": harness}
    environ.pop("DISPATCH_EFFORT", None)  # whatever the shell running these checks carries
    environ.pop("DISPATCH_PERMISSION_MODE", None)
    if harness == "agy":
        environ["DISPATCH_PERMISSION_MODE"] = "skip"
        (tmp_path / "HOST.md").write_text("---\nisolated: true\n---\n")
    environ.pop("TMUX", None)  # the server of the pane pytest runs in, where the runner would signal its start
    environ["TMUX_TMPDIR"] = str(tmp_path)  # with none, the runner leaves its directory in the host's /tmp
    if "DISPATCH_PLUGIN_DIR" not in env:
        environ["DISPATCH_PLUGIN_DIR"] = str(mx(tmp_path))
    for key, value in env.items():
        if value is None:
            environ.pop(key, None)
        else:
            environ[key] = value
    service = ["systemd-run", "--user", "--pipe", "--wait", "--quiet", "--collect", f"--working-directory={cwd or tmp_path}",
               *(f"--setenv={key}={value}" for key, value in environ.items())]
    return subprocess.run(
        [*(service if unlimited else ()), "bash", str(state / "run-worker.sh"), str(tmp_path / "message.md"), "warm-preset", model or MODELS[harness], run_id, *args],
        cwd=cwd or tmp_path, capture_output=True, text=True, timeout=120, env=environ,
        preexec_fn=None if soft_fsize is None else lambda: resource.setrlimit(
            resource.RLIMIT_FSIZE, (soft_fsize, resource.getrlimit(resource.RLIMIT_FSIZE)[1])))


@pytest.fixture
def staged(toy: Path) -> Path:
    """The toy with a stub runner staged in the skill copy dispatch sends to a host."""
    return skill_copy(toy)


def skill_copy(toy: Path) -> Path:
    if not shutil.which("tmux"):
        pytest.skip("no tmux here, and a spawn types its runner into a tmux pane")
    skill = toy.parent / "skills"
    shutil.copytree(SKILL, skill / "dispatch", ignore=shutil.ignore_patterns("test_*", "__pycache__", "dispatch.py"))
    # A link, so the copy stages the scripts beside it and coverage reads the run as this repo's file.
    (skill / "dispatch" / "dispatch.py").symlink_to(DISPATCH)
    # The tracker dispatch imports, and the commit hook it stages, are this repo's own.
    (skill / "tracker").symlink_to(SKILL.parent / "tracker")
    (skill / "run-checks").symlink_to(SKILL.parent / "run-checks")
    (skill / "model-runs").mkdir()
    shutil.copy(SKILL.parent / "model-runs" / "model-runs", skill / "model-runs" / "model-runs")
    (skill / "model-runs" / "trial.py").symlink_to(SKILL.parent / "model-runs" / "trial.py")
    (toy.parent / "bin").mkdir(exist_ok=True)
    for command in ("job", "room"):
        (toy.parent / "bin" / command).symlink_to(SKILL.resolve().parents[1] / "bin" / command)
    (skill / "dispatch" / "run-worker.sh").write_text(RUNNER)
    for part in ("adapters", "unfinished"):
        if not (toy.parent / part).exists():
            (toy.parent / part).symlink_to(SKILL.resolve().parents[1] / part)
    return skill / "dispatch" / "dispatch.py"


def spawn(toy: Path, staged: Path, slug: str, message: str, host: str | None = HERE,
          env: dict[str, str] | None = None, cwd: Path | None = None, ctl_args: Sequence[str] = (),
          spawn_args: Sequence[str] = (), model: str = "sonnet") -> subprocess.CompletedProcess:
    """`dispatch ctl ... spawn` on `message`; with no `host` the spawn is placed. `ctl_args` go
    before the subcommand, `spawn_args` after its model."""
    env = env or environment(toy)
    forked.run([str(staged), "prompt", slug], cwd=toy, input=message, check=True, env=env)
    where = ["--host", host] if host else []
    return forked.run([str(staged), "ctl", *where, *ctl_args, "--setup-cmd", "true", "spawn", slug, model,
                       *spawn_args], cwd=cwd or toy, env=env)


def fake_remote(toy: Path, **extra: str) -> tuple[Path, dict[str, str]]:
    """A remote host `agent@far` behind the fake ssh and scp, with a `claude` that
    fails whatever it is asked: its home, and the environment a command reaches it in."""
    remote = toy.parent / "remote"
    remote.mkdir()
    fakes = toy.parent / "fakes"
    fakes.mkdir()
    for name, body in (("ssh", FAKE_SSH), ("scp", FAKE_SCP), ("claude", "#!/bin/sh\nexit 1\n")):
        (fakes / name).write_text(body)
        (fakes / name).chmod(0o755)
    env = environment(toy, REMOTE_HOME=str(remote), **extra)
    env["PATH"] = f"{fakes}:{env['PATH']}"
    return remote, env


def context_of(toy: Path, slug: str) -> str:
    """`tracker context <slug>` as the orchestrator's tracker prints it now: what
    `rounds-read-a-staged-context` holds a round's worker and reviewer to, byte for byte."""
    return forked.run([SKILL.parent / "tracker" / "tracker.py", "context", slug], cwd=toy, env=environment(toy), check=True).stdout


def resume(toy: Path, staged: Path, slug: str, message: str, resume_args: Sequence[str] = ()) -> Path:
    """`message` written as the guidance and the run resumed on this machine, `resume_args` after its
    model: the new run's id, once its status line is there."""
    state = toy.parent / "home" / ".local" / "state" / "dispatch" / "lamp-main"
    before = set(state.glob("*.status"))
    forked.run([str(staged), "prompt", slug], cwd=toy, input=message, check=True, env=environment(toy))
    resumed = forked.run([str(staged), "ctl", "resume", slug, "sonnet", "--because", "comments", *resume_args], cwd=toy, env=environment(toy))
    assert resumed.returncode == 0, resumed.stderr
    return state / ended(toy, lambda: next(iter(set(state.glob("*.status")) - before), None)).stem


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_spawn_starts_the_worker_on_its_tickets_context_with_the_orchestrators_message_under_it(
    toy: Path, staged: Path
) -> None:
    """`ticket-file-contract#P4`'s worker half: what the worker reads is the ticket's body and every
    ancestor's, as `tracker context` assembles them, then the round's message, and the first round
    opens on that file."""
    run(toy, "claim", "warm-preset")
    said = spawn(toy, staged, "warm-preset", "Work the ticket warm-preset.\n")
    assert said.returncode == 0, said.stderr
    run_id = waited(toy).with_suffix("")
    read = run_id.with_suffix(".context").read_text()
    assert read == context_of(toy, "warm-preset") + "\n## this round's message\n\nWork the ticket warm-preset.\n"
    assert read.index("One preset, warm.") < read.index("The whole of giving the lamp presets.") < read.index("Work the ticket")
    assert run_id.with_suffix(".prompt").read_text() == read


def test_what_a_queue_says_of_one_spawn_reaches_nothing_the_spawn_starts(monkeypatch: pytest.MonkeyPatch) -> None:
    callers = []

    def steps_of(command: str, args: list[str], caller: dispatch_steps.Caller) -> Iterator:
        callers.append(caller)
        return 0
        yield
    monkeypatch.setattr(dispatch_steps, "dispatched", steps_of)
    monkeypatch.setenv("DISPATCH_SESSION", "s1")
    monkeypatch.setenv("DISPATCH_QUEUED", "main")
    monkeypatch.setenv("QUEUE_START", "me 7 5")
    assert dispatch.main(["ps"]) == 0
    assert (callers[0].session, callers[0].env["DISPATCH_QUEUED"]) == ("s1", "main")
    assert callers[0].env["QUEUE_START"] == "me 7 5" and not {"DISPATCH_SESSION", "DISPATCH_QUEUED", "QUEUE_START"} & os.environ.keys()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_run_takes_the_next_second_no_run_of_its_ticket_holds(toy: Path, staged: Path) -> None:
    """A run id is the second its run started in, as dispatch-ps reads its age off it; a run of the
    same ticket already holding that second, as a resume straight after a run's end does, moves it
    to the next free one and leaves that run's files as they were."""
    state = toy.parent / "home" / ".local" / "state" / "dispatch" / "lamp-main"
    state.mkdir(parents=True)
    now = int(time.time())
    # Longer than any spawn takes to reach the second it starts in; a run that died left its log alone.
    held = [state / f"dispatch-lamp-warm-preset-{now + n}.{('log', 'status')[n % 2]}" for n in range(300)]
    for one in held:
        one.write_text("an earlier run's\n")
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n").returncode == 0
    assert int(waited_for(toy, state, held).stem.rsplit("-", 1)[1]) == now + 300
    assert all(one.read_text() == "an earlier run's\n" for one in held)


def waited_for(toy: Path, state: Path, held: list[Path]) -> Path:
    return ended(toy, lambda: next(iter(set(state.glob("*.status")) - set(held)), None))


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_resumed_worker_reads_its_ticket_as_amended_since_its_last_round(toy: Path, staged: Path) -> None:
    """`rounds-read-a-staged-context`: a ticket amended between rounds reaches the resumed worker
    with no push and no pasted text. Its message says so at the top while the context is new to
    it, and is the guidance alone once it is not."""
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work the ticket warm-preset.\n").returncode == 0
    waited(toy)
    amended = tracked(toy) / "warm-preset.md"
    amended.write_text(amended.read_text().replace("One preset, warm.", "One preset, warm, at 2700K."))
    git(toy / "agent", "commit", "-q", "-am", "warm-preset: the temperature, ruled")

    changed = resume(toy, staged, "warm-preset", "continue\n")

    read = changed.with_suffix(".context").read_text()
    assert read == context_of(toy, "warm-preset") + "\n## this round's message\n\ncontinue\n"
    assert "at 2700K" in read
    sent = changed.with_suffix(".prompt").read_text()
    assert sent.startswith("Your ticket's context changed since your last round") and sent.endswith("\n\ncontinue\n")

    unchanged = resume(toy, staged, "warm-preset", "continue\n")
    assert unchanged.with_suffix(".prompt").read_text() == "continue\n"
    assert unchanged.with_suffix(".context").read_text() == read

    # A run staged by a dispatch that kept no record of the context it was given.
    (toy / ".git" / "dispatch" / "prompts" / "main" / "round" / "ticket-warm-preset.md").unlink()
    unrecorded = resume(toy, staged, "warm-preset", "continue\n").with_suffix(".prompt").read_text()
    assert unrecorded.startswith("Your ticket's context may have changed since your last round")
    assert unrecorded.endswith("\n\ncontinue\n")


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_resume_stages_a_host_another_plugin_version_staged(toy: Path, staged: Path) -> None:
    """A resumed round runs on the contract and the dispatch-ctl of the orchestrator resuming it, as
    a spawned one does: an older contract would point the worker at no context file."""
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n").returncode == 0
    scratch = waited(toy).parent
    adapters = toy.parent / "adapters"
    adapters.unlink()
    shutil.copytree(SKILL.resolve().parents[1] / "adapters", adapters)
    (adapters / "unattended.py").write_text("a newer version's\n")
    (scratch / "worker-prompt.md").write_text("An older contract, which names no context file.\n")

    resume(toy, staged, "warm-preset", "continue\n")

    assert (scratch / "worker-prompt.md").read_text() == (staged.parent / "worker-prompt.md").read_text()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_resumed_rounds_context_names_the_listed_repos_its_spawn_cut(toy: Path, staged: Path) -> None:
    """The worker is sent back to its context file whole, so a resumed round's file says where its
    listed repos are as the spawn's did."""
    staged_listed(toy)
    assert spawn(toy, staged, "warm-preset", "Work it.\n").returncode == 0
    waited(toy)

    read = resume(toy, staged, "warm-preset", "continue\n").with_suffix(".context").read_text()

    assert read.startswith(context_of(toy, "warm-preset") + "\n## this round's message\n\ncontinue\n")
    assert "- Backend: `Backend/` in your worktree, from `development`" in read
    assert "- jarvis: `../jarvis-warm-preset`, beside your worktree" in read


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("fails", [False, True])
def test_a_spawn_brings_claude_current_before_the_worker_starts(toy: Path, staged: Path, fails: bool) -> None:
    """`worker-hosts-run-the-current-claude`: a model alias is whatever the host's claude resolves
    it to, so the updater runs before every worker, and one that fails is said out loud while the
    worker starts on the version the host has, which the spawn names either way."""
    calls = toy.parent / "bin" / "claude.calls"
    (staged.parent / "run-worker.sh").write_text(RUNNER.replace(
        "set -eu\n", f"set -eu\nprintf 'worker starts\\n' >> {calls}\n"))
    run(toy, "claim", "warm-preset")

    said = spawn(toy, staged, "warm-preset", "Work it.\n",
                 env=environment(toy, **({"CLAUDE_UPDATE_FAILS": "1"} if fails else {})))
    waited(toy)

    assert said.returncode == 0, said.stderr
    asked = calls.read_text().splitlines()
    assert asked.index("update") < asked.index("worker starts")
    assert f"claude={'2.1.243' if fails else '2.1.283'}" in said.stdout, said.stdout
    assert ("claude update failed" in said.stderr) == fails, said.stderr


@pytest.mark.starts_process
@pytest.mark.full_path
def test_the_effort_a_spawn_names_reaches_the_runner_medium_unless_given(toy: Path, staged: Path) -> None:
    """`model-effort-defaults`: the worker's effort is set where its model is, at the spawn, `medium`
    when the orchestrator says nothing, and it reaches the runner with the permission mode."""
    state = toy.parent / "home" / ".local" / "state" / "dispatch" / "lamp-main"
    def logs() -> str:
        return "".join(p.read_text() for p in state.glob("*.log"))
    (staged.parent / "run-worker.sh").write_text(RUNNER.replace(
        "printf 'stub: built %s\\n' \"$slug\"", "printf 'stub: built %s at %s\\n' \"$slug\" \"${DISPATCH_EFFORT:-unset}\""))
    run(toy, "claim", "warm-preset")
    env = environment(toy)
    forked.run([str(staged), "prompt", "warm-preset"], cwd=toy, input="Work it.\n", check=True, env=env)

    said = forked.run([str(staged), "ctl", "--host", HERE, "--setup-cmd", "true", "spawn", "warm-preset", "sonnet"],
                      cwd=toy, env=env)
    waited(toy)
    assert said.returncode == 0, said.stderr
    assert "model=sonnet  effort=medium" in said.stdout, said.stdout
    assert "stub: built warm-preset at medium" in logs()

    said = forked.run([str(staged), "ctl", "spawn", "warm-preset", "sonnet", "--effort", "low"], cwd=toy, env=env)
    ended(toy, lambda: True if "at low" in logs() else None)
    assert said.returncode == 0, said.stderr
    assert "effort=low" in said.stdout, said.stdout
    assert "stub: built warm-preset at low" in logs()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_the_effort_set_in_the_orchestrators_environment_reaches_a_remote_host(toy: Path, staged: Path) -> None:
    """`dispatch-forwards-effort`: `DISPATCH_EFFORT=medium dispatch ctl spawn` started five workers at
    high, since ssh carries none of the caller's environment to the host."""
    (staged.parent / "run-worker.sh").write_text(RUNNER.replace(
        "printf 'stub: built %s\\n' \"$slug\"", "printf 'stub: built %s at %s\\n' \"$slug\" \"${DISPATCH_EFFORT:-unset}\""))
    remote, env = fake_remote(toy)
    run(toy, "claim", "warm-preset")
    said = spawn(toy, staged, "warm-preset", "Work it.\n", host="agent@far", env={**env, "DISPATCH_EFFORT": "low"})
    state = waited(toy, remote / ".local" / "state" / "dispatch" / "lamp-main").parent
    assert said.returncode == 0, said.stderr
    assert "effort=low" in said.stdout, said.stdout
    assert "stub: built warm-preset at low" in "".join(p.read_text() for p in state.glob("*.log"))


@pytest.mark.starts_process
@pytest.mark.full_path
def test_the_file_limit_set_in_the_orchestrators_environment_reaches_a_remote_hosts_runner(
        toy: Path, staged: Path) -> None:
    """`agent-sessions-write-no-file-past-50-gib`: AGENT_FILE_LIMIT names a worker's limit as it names
    a session's, though ssh and the runner's tmux pane carry none of the caller's environment."""
    (staged.parent / "run-worker.sh").write_text(RUNNER.replace(
        "printf 'stub: built %s\\n' \"$slug\"", "printf 'stub: built %s under %s\\n' \"$slug\" \"${AGENT_FILE_LIMIT:-unset}\""))
    remote, env = fake_remote(toy)
    # The host's tmux server, up before the spawn and so without the variable, as a real host's is.
    subprocess.run(["tmux", "start-server", ";", "set-option", "-g", "exit-empty", "off"], env=env, check=True)
    run(toy, "claim", "warm-preset")
    said = spawn(toy, staged, "warm-preset", "Work it.\n", host="agent@far", env={**env, "AGENT_FILE_LIMIT": "1G"})
    state = waited(toy, remote / ".local" / "state" / "dispatch" / "lamp-main").parent
    assert said.returncode == 0, said.stderr
    assert "stub: built warm-preset under 1G" in "".join(p.read_text() for p in state.glob("*.log"))


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_resume_runs_at_the_effort_its_spawn_ran_at_unless_given_one(toy: Path, staged: Path) -> None:
    """D1, ruled: a worker sent back resumes with what it was started with, or with what it is
    explicitly resumed with. Every resume once fell back to `medium`. What the run is for is kept the same way, and why
    it was started is said anew."""
    (staged.parent / "run-worker.sh").write_text(RUNNER.replace(
        "printf 'stub: built %s\\n' \"$slug\"", "echo \"$DISPATCH_KIND ${DISPATCH_BECAUSE:-unsaid}\" >> \"$(dirname \"$0\")/said\"; "
        "printf 'stub: built %s at %s\\n' \"$slug\" \"${DISPATCH_EFFORT:-unset}\""))
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n", spawn_args=["--effort", "high", "--kind", "understand"]).returncode == 0
    waited(toy)

    kept = resume(toy, staged, "warm-preset", "continue\n")
    assert kept.with_suffix(".log").read_text() == "stub: built warm-preset at high\n"

    given = resume(toy, staged, "warm-preset", "continue\n", resume_args=["--effort", "low"])
    assert given.with_suffix(".log").read_text() == "stub: built warm-preset at low\n"

    # The run resumed is the last one, at low now.
    again = resume(toy, staged, "warm-preset", "continue\n")
    assert again.with_suffix(".log").read_text() == "stub: built warm-preset at low\n"
    assert (again.parent / "said").read_text().splitlines() == ["understand unsaid", *["understand comments"] * 3]


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_spawn_hands_the_runner_the_hosts_mx_install(toy: Path, staged: Path) -> None:
    """`unattended-launch`: a worker reads no user settings, so the mx its contract names skills from
    reaches it by path, and the path travels on the line the spawn types into the pane. The spawn
    names the install it gave: Claude Code's user-scope one, brought current first, and an update that fails is
    said and leaves the worker the one there. An agy on the host is not updated."""
    state = toy.parent / "home" / ".local" / "state" / "dispatch" / "lamp-main"
    (staged.parent / "run-worker.sh").write_text(RUNNER.replace(
        "printf 'stub: built %s\\n' \"$slug\"", "printf 'stub: built %s with %s\\n' \"$slug\" \"${DISPATCH_PLUGIN_DIR:-unset}\""))
    run(toy, "claim", "warm-preset")
    plugin, calls = mx(toy.parent), toy.parent / "bin" / "claude.calls"
    env = environment(toy)
    env.pop("DISPATCH_PLUGIN_DIR")
    listed = json.dumps([{"id": "mx@MaxWolf-01", "scope": "project", "installPath": str(toy)},
                         {"id": "mx@MaxWolf-01", "scope": "user", "version": "1", "installPath": str(plugin)}])
    (toy.parent / "bin" / "claude").write_text(FAKE_CLAUDE.replace("CALLS", str(calls)).replace(
        "esac", f"    plugin) case $2 in list) echo '{listed}' ;; update) exit 1 ;; esac ;;\nesac"))

    (toy.parent / "bin" / "agy").write_text("#!/bin/sh\n")
    (toy.parent / "bin" / "agy").chmod(0o755)

    said = spawn(toy, staged, "warm-preset", "Work it.\n", env=env)
    waited(toy)

    assert said.returncode == 0, said.stderr
    assert "~/.claude  " in said.stderr and "~/.gemini" not in said.stderr, said.stderr
    asked = [call for call in calls.read_text().splitlines() if call.startswith("plugin")]
    assert asked.count("plugin update mx@MaxWolf-01") == 1 and asked[-1] == "plugin list --json", asked
    assert "the mx update on claude failed" in said.stderr, said.stderr
    assert f"mx={plugin.name}" in said.stdout, said.stdout
    assert f"stub: built warm-preset with {plugin}\n" in "".join(p.read_text() for p in state.glob("*.log"))


@pytest.mark.starts_process
def test_a_host_whose_claude_lists_no_mx_starts_no_worker(toy: Path, staged: Path) -> None:
    """Without the plugin a worker has none of the skills its contract names, so a spawn on a host
    whose claude lists no user-scope mx stops before the pane, once, rather than in every run."""
    state = toy.parent / "home" / ".local" / "state" / "dispatch" / "lamp-main"
    run(toy, "claim", "warm-preset")
    env = environment(toy)
    env.pop("DISPATCH_PLUGIN_DIR")

    said = spawn(toy, staged, "warm-preset", "Work it.\n", env=env)

    assert said.returncode != 0
    assert "no mx plugin for dispatch-lamp-warm-preset" in said.stderr, said.stderr
    assert not list(state.glob("dispatch-lamp-warm-preset-*.log")), "a worker started without the plugin"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_worker_reports_and_the_orchestrator_writes_the_ticket(toy: Path, staged: Path) -> None:
    """One ticket end to end: claim, spawn, the report, the import, a question ruled before the
    merge, and the landing with the range the ticket keeps.

    `ticket-file-contract#P7`: nothing the worker did touched a ticket file, and every word it wrote
    for the user is in the tracker's own copy by the time the build waits for a ruling."""
    tracker = SKILL.parent / "tracker" / "tracker.py"
    agent = toy / "agent"
    (staged.parent / "run-worker.sh").write_text(BUILDING)
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work the ticket warm-preset.\n").returncode == 0
    assert "report=yes" in waited(toy).read_text(), "the runner reads the report it committed"
    assert git(toy, "diff", "--name-only", "main", "ticket/warm-preset").split() == ["lamp.txt"]
    assert git(agent, "diff", "--name-only", "main", "ticket/warm-preset").split() == [
        "show/warm-preset/report.md"], "the agent branch carries the report, and no ticket file"

    assert run(toy, "fetch", "warm-preset").returncode == 0
    said = run(toy, "review", "warm-preset")
    assert said.returncode == 0, said.stderr

    written = (tracked(toy) / "warm-preset.md").read_text()
    assert status_of(toy, "warm-preset") == "review"
    assert "The warm preset lands, unmerged" in written and "**Warm at what temperature?**" in written
    assert "warm-preset for review" in git(agent, "log", "-1", "--format=%s")
    notes = json.loads((agent / "diffviews" / "warm-preset.notes.json").read_text())
    # the page shows code alone, so an assumption anchored on the report stays on the ticket
    assert [(one["id"], one["path"], one["line"]) for one in notes["notes"]] == [(1, "lamp.txt", 1)]

    # the ruling, before the merge: the question is in the tracker's copy from the import
    ruled = subprocess.run([str(tracker), "rule", "warm-preset", "D2", "2700K"], cwd=toy,
                           capture_output=True, text=True, env=environment(toy))
    assert ruled.returncode == 0, ruled.stderr
    assert not git(agent, "status", "--porcelain", "--", "tickets"), "the ruling is committed"

    # the stub makes one commit in each repo, so its parent is what that branch was cut from; read
    # from git rather than from the ranges under test
    cut, tip = {}, {}
    for at, top in (("code", toy), ("agent", agent)):
        cut[at] = git(top, "rev-parse", "ticket/warm-preset~1").strip()
        tip[at] = git(top, "rev-parse", "ticket/warm-preset").strip()
    # the user's accept: the code merged by hand, and the rest in one command
    git(toy, "merge", "-q", "--no-ff", "-m", "warm-preset: landed", "ticket/warm-preset")
    landed = run(toy, "accept", "warm-preset")
    assert landed.returncode == 0, landed.stderr
    assert status_of(toy, "warm-preset") == "done"
    merge = git(agent, "log", "-1", "--merges", "--format=%H %P").split()
    assert merge[2] == tip["agent"], "the agent branch merged by the accept"
    assert git(agent, "log", "--reverse", "--format=%s", f"{merge[0]}..main").splitlines()[-1] == "retire warm-preset: finished", \
        "then its done, and the retire that takes it out from under its parent ticket, still open"
    got = subprocess.run([str(tracker), "get", "warm-preset", "diff"], cwd=toy, capture_output=True, text=True)
    assert got.stdout.split() == [f"code@{cut['code']}..{tip['code']}", f"agent@{cut['agent']}..{tip['agent']}"], got.stdout

    # one page, over the code range alone: the report reaches the user through the ticket
    handed = (toy.parent / "bin" / "diffview.args").read_text().splitlines()
    pages = [line for line in handed if not line.startswith("--serve")]
    assert pages and all(line.startswith(f"{toy}@{cut['code']}..{tip['code']} --notes ") for line in pages), handed

    # the `done` retires the run: both worktrees and both branches go, and so does the record of it
    assert not (toy.parent / "lamp-warm-preset").exists()
    for at in (toy, agent):
        assert not git(at, "branch", "--list", "ticket/warm-preset")
    probed = forked.run([str(staged), "ctl", "probe"], cwd=toy, env=environment(toy))
    assert "no run recorded" in probed.stderr, probed.stderr


# The building stub as a tree's children run it: each commits a file of its own, so a child built on
# a sibling's merge carries that sibling's file and adds its own beside it. preset-format's holds its run
# open until a `wait` for it is looking.
BUILDING_ITS_OWN = BUILDING.replace(
    "printf 'attempts=1", """[ "$slug" != preset-format ] || until pgrep -f -- "--status .*$run_id.status" > /dev/null; do sleep 0.1; done
printf 'attempts=1""",
).replace(
    "printf 'the lamp, warm\\n' > lamp.txt\ngit add lamp.txt",
    "printf '%s\\n' \"$slug\" > \"$slug.txt\"\ngit add \"$slug.txt\"",
)


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_parent_ruled_whole_lands_its_tree_on_its_accept(toy: Path, staged: Path) -> None:
    """`speculative-first`'s review unit through the toy: three child tickets in a chain, each built
    on the one before while that one waits unruled in its parent's branch, and the parent's accept
    writing `done` on all four. `speculative-first#P1`: nothing reaches `main`
    before the parent's accept."""
    tickets, agent = tracked(toy), toy / "agent"
    ticket(tickets, "preset-format", parent="lamp-ui", brief="The shape every preset is stored in.")
    ticket(tickets, "cool-preset", parent="lamp-ui", blocked_by="warm-preset", brief="One preset, cool.")
    ticket(tickets, "warm-preset", parent="lamp-ui", blocked_by="preset-format", brief="One preset, warm.")
    git(agent, "add", "-A")
    git(agent, "commit", "-q", "-m", "the tree")
    (staged.parent / "run-worker.sh").write_text(BUILDING_ITS_OWN)
    worktree = toy.parent / "lamp-lamp-ui"
    git(toy, "worktree", "add", "-q", str(worktree), "-b", "lamp-ui")
    assert run(worktree, "claim", "lamp-ui").returncode == 0
    main = git(toy, "rev-parse", "main").strip()
    env = environment(toy)
    def frontier(held: bool = False) -> str:
        """The frontier's ready lines, or with `held` its waiting ones."""
        said = subprocess.run([str(staged.parent.parent / "tracker" / "tracker.py"), "frontier"], cwd=worktree,
                              capture_output=True, text=True, env=env)
        assert said.returncode == 0, said.stderr
        return said.stdout.partition("waiting\n")[2 if held else 0]

    def built(slug: str) -> None:
        assert run(worktree, "claim", slug).returncode == 0
        forked.run([str(staged), "prompt", slug], cwd=worktree, input=f"Work {slug}.\n", check=True, env=env)
        spawned = forked.run([str(staged), "ctl", "--host", HERE, "--setup-cmd", "true", "spawn", slug, "sonnet"],
                             cwd=worktree, env=env)
        assert spawned.returncode == 0, spawned.stderr
        if slug != "preset-format":  # a wait looks every 10 s, so one waits on a run still going and the others on one that ended
            state = toy.parent / "home" / ".local" / "state" / "dispatch" / "lamp-lamp-ui"
            ended(toy, lambda: next(iter(state.glob(f"dispatch-lamp-{slug}-*.status")), None))
        assert run(worktree, "wait", slug, "--deadline", "60", CLAUDE_CODE_SESSION_ID="orchestrator-1").returncode == 0
        [theirs] = [line for line in run(worktree, "ps", "--session", "orchestrator-1").stdout.splitlines() if f"\t{slug}\t" in line]
        assert "\tended\t" in theirs, "the session is the one the environment names"
        assert run(worktree, "fetch", slug).returncode == 0
        said = run(worktree, "review", slug)
        assert said.returncode == 0, said.stderr
        assert status_of(toy, slug) == "review"

    def merged(slug: str) -> None:
        """The orchestrator's read passed it: its code merged by hand, and the review merges its agent branch."""
        git(worktree, "merge", "-q", "--no-ff", "-m", f"{slug}: merged", f"ticket/{slug}")
        said = run(worktree, "review", slug)
        assert said.returncode == 0, said.stderr
        assert git(agent, "merge-base", "--is-ancestor", f"ticket/{slug}", "main") == ""

    assert "warm-preset" not in frontier()
    built("preset-format")
    assert "warm-preset" not in frontier(), "unmerged, the shape holds what builds on it"
    assert "on preset-format (review)" in frontier(held=True)
    merged("preset-format")  # the orchestrator's read passed it: the shape every preset reads waits for its parent's ruling too
    assert status_of(toy, "preset-format") == "review", "no child is ruled alone"

    assert "warm-preset" in frontier()
    built("warm-preset")
    assert "cool-preset" not in frontier(), "unmerged, the leaf holds its sibling"
    merged("warm-preset")  # the orchestrator's read passed it, and the user has not ruled
    assert status_of(toy, "warm-preset") == "review", "ruled with its parent, not alone"
    assert (toy.parent / "lamp-warm-preset").exists(), "kept for a resume until the ruling"
    assert "diff: [code@" in (tickets / "warm-preset.md").read_text(), "its ranges are final once merged"

    assert "cool-preset" in frontier(), "a merged leaf in review unblocks its sibling"
    built("cool-preset")
    assert git(toy, "show", "ticket/cool-preset:warm-preset.txt") == "warm-preset\n", "built on the unruled sibling"
    merged("cool-preset")
    assert status_of(toy, "cool-preset") == "review"
    assert git(toy, "rev-parse", "main").strip() == main, "nothing reached the branch above the parent"

    for slug in ("preset-format", "warm-preset", "cool-preset"):
        rule_open(toy, slug, env)
    early = run(toy, "accept", "lamp-ui")
    assert early.returncode != 0 and "not merged into main" in early.stderr, early.stderr
    subprocess.run([str(staged.parent.parent / "tracker" / "tracker.py"), "set", "lamp-ui", "status=review"],
                   cwd=toy, check=True, capture_output=True, env=env)  # its close-out: the whole tree waits for the ruling
    git(toy, "merge", "-q", "--no-ff", "-m", "lamp-ui: accepted whole", "lamp-ui")
    # a child in review the orchestrator never merged: the tracker refuses it, and none is written
    ticket(tickets, "dim-preset", status="review", parent="lamp-ui")
    git(agent, "add", "tickets/dim-preset.md")
    git(agent, "commit", "-q", "-m", "dim-preset for review")
    dim = git(toy, "commit-tree", "lamp-ui^{tree}", "-p", "lamp-ui", "-m", "dim-preset: built").strip()
    git(toy, "branch", "ticket/dim-preset", dim)
    before = {path.name: path.read_text() for path in tickets.glob("*.md")}
    partial = run(toy, "accept", "lamp-ui")
    assert partial.returncode != 0 and "dim-preset" in partial.stderr, partial.stderr
    assert {path.name: path.read_text() for path in tickets.glob("*.md")} == before
    assert not git(agent, "status", "--porcelain", "--", "tickets")
    git(agent, "rm", "-q", "tickets/dim-preset.md")
    git(agent, "commit", "-q", "-m", "dim-preset dropped")

    accepted = run(toy, "accept", "lamp-ui")
    assert accepted.returncode == 0, accepted.stderr
    # one commit carries the tree's `done`, and the next retires the tree it finished
    assert git(agent, "log", "-2", "--format=%s").splitlines() == ["retire lamp-ui: finished", "lamp-ui landed, ruled whole"]
    landed = lambda slug: git(agent, "show", f"HEAD~1:tickets/{slug}.md")  # noqa: E731
    assert f"code@{main}..{git(toy, 'rev-parse', 'lamp-ui').strip()}" in landed("lamp-ui"), "the parent's range"
    for slug in ("lamp-ui", "preset-format", "warm-preset", "cool-preset"):
        assert "status: done" in landed(slug), slug
        assert not (tickets / f"{slug}.md").exists(), f"{slug} retired"
    assert not git(agent, "status", "--porcelain", "--", "tickets")
    for slug in ("preset-format", "warm-preset", "cool-preset"):
        assert not (toy.parent / f"lamp-{slug}").exists(), f"the accept retires {slug}'s run"
        for at in (toy, agent):
            assert not git(at, "branch", "--list", f"ticket/{slug}")


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_run_that_left_no_report_is_said_and_imported_from_nowhere(toy: Path, staged: Path) -> None:
    """The other half of the finished signal: a worker that stopped short leaves no report, the
    fetch says so and exits 0, and the review that follows writes nothing of a worker's into the
    ticket."""
    (staged.parent / "run-worker.sh").write_text(STOPPED_SHORT)
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n").returncode == 0
    waited(toy)

    fetched = run(toy, "fetch", "warm-preset")
    assert fetched.returncode == 0, fetched.stderr
    said = run(toy, "review", "warm-preset")
    assert said.returncode == 0, said.stderr
    assert "left nothing to review" in said.stderr, said.stderr
    assert status_of(toy, "warm-preset") == "review", "the branches are there to rule on either way"
    assert "## Questions" not in (tracked(toy) / "warm-preset.md").read_text()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_resumed_round_that_wrote_no_report_imports_the_round_before_it_nowhere(
    toy: Path, staged: Path
) -> None:
    """Every round after the first starts with the round before it still committed on the agent
    branch. What is imported is the report a round wrote, so a resume that left none brings nothing
    in: the first round's closing comment would otherwise land under `## Comments` twice, and its
    question's tag be refused as taken."""
    (staged.parent / "run-worker.sh").write_text(BUILDING)
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work the ticket warm-preset.\n").returncode == 0
    assert "report=yes" in waited(toy).read_text()
    assert run(toy, "fetch", "warm-preset").returncode == 0
    assert run(toy, "review", "warm-preset").returncode == 0
    once = (tracked(toy) / "warm-preset.md").read_text()
    assert once.count("The warm preset lands, unmerged") == 1
    state = toy.parent / "home" / ".local" / "state" / "dispatch" / "lamp-main"
    before = set(state.glob("*.status"))

    # the round the user sent back, resumed on a worker that stops before writing one of its own,
    # from a runner outside the scratch dir: the resume copies it in, beside the log and status
    # line a run writes.
    quiet = toy.parent / "quiet-runner.sh"
    quiet.write_text(RUNNER)
    resumed = forked.run([str(staged), "ctl", "--host", HERE, "resume", "warm-preset", "sonnet", "--because", "comments"],
                         cwd=toy, env=environment(toy, DISPATCH_RUNNER=str(quiet)))
    assert resumed.returncode == 0, resumed.stderr
    assert status_of(toy, "warm-preset") == "claimed", "a resumed build holds its ticket again"
    ended(toy, lambda: set(state.glob("*.status")) - before or None)

    assert run(toy, "fetch", "warm-preset").returncode == 0
    said = run(toy, "review", "warm-preset")
    assert said.returncode == 0, said.stderr
    assert "left none of its own to import" in said.stderr, said.stderr
    assert (tracked(toy) / "warm-preset.md").read_text() == once, "nothing of the first round said twice"


# The building stub's next round, resumed: more code, and a report of its own that numbers its
# tags from D1 again, as a worker reading a stale ticket would.
SECOND_ROUND = BUILDING.replace("the lamp, warm\\n", "the lamp, warm and dim\\n").replace(
    "The warm preset lands, unmerged, with one question under it.", "The preset dims too, on the same branch.").replace(
    "**Warm at what temperature?**", "**Dim to what?**")


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_round_sent_back_before_its_review_keeps_its_report_beside_the_next(toy: Path, staged: Path) -> None:
    """`land-takes-a-round-whole`'s first two criteria through dispatch: the orchestrator's read sends
    round one back unreviewed, the resume brings its report in before the worker can write over it,
    and round two's lands beside it, its tags numbered past round one's."""
    (staged.parent / "run-worker.sh").write_text(BUILDING)
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work the ticket warm-preset.\n").returncode == 0
    assert "report=yes" in waited(toy).read_text()

    (staged.parent / "run-worker.sh").write_text(SECOND_ROUND)
    resumed = resume(toy, staged, "warm-preset", "A test belongs under tests/properties/ no more: move it.\n")
    assert status_of(toy, "warm-preset") == "claimed", "the resumed build holds its ticket again"
    sent = resumed.with_suffix(".context").read_text()
    assert "The warm preset lands, unmerged" in sent, "round one reached the ticket the resumed round reads"
    ended(toy, lambda: True if resumed.with_suffix(".status").exists() else None)

    assert run(toy, "fetch", "warm-preset").returncode == 0
    said = run(toy, "review", "warm-preset")
    assert said.returncode == 0, said.stderr
    written = (tracked(toy) / "warm-preset.md").read_text()
    assert written.count("The warm preset lands, unmerged") == 1 and written.count("The preset dims too") == 1
    read = tracker.tracker_of(tracker.tracker_root(toy)).ticket("warm-preset")
    assert [(one.tag, one.headline) for one in read.questions] == [("D2", "Warm at what temperature?"), ("D4", "Dim to what?")]
    assert [one.id for one in read.assumptions] == [1, 2, 3, 4]
    assert len(read.meta["reports"]) == 2 and status_of(toy, "warm-preset") == "review"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_review_after_the_ticket_branches_were_deleted_lands_from_their_merges(toy: Path, staged: Path) -> None:
    """`land-takes-a-round-whole`'s fifth criterion: merged by hand, the run cleaned up and its
    branches gone with it, `dispatch review` reads each repo's tip off the merge that names it."""
    (staged.parent / "run-worker.sh").write_text(BUILDING)
    agent = toy / "agent"
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work the ticket warm-preset.\n").returncode == 0
    waited(toy)
    assert run(toy, "fetch", "warm-preset").returncode == 0
    assert run(toy, "review", "warm-preset").returncode == 0
    rule_open(toy, "warm-preset")
    tips = {}
    for at, top in (("code", toy), ("agent", agent)):
        tips[at] = (git(top, "rev-parse", "ticket/warm-preset~1").strip(), git(top, "rev-parse", "ticket/warm-preset").strip())
        git(top, "merge", "-q", "--no-ff", "--no-edit", "ticket/warm-preset")
    assert run(toy, "ctl", "cleanup", "warm-preset").returncode == 0
    for top in (toy, agent):
        git(top, "branch", "-q", "-D", "ticket/warm-preset") if git(top, "branch", "--list", "ticket/warm-preset") else None

    said = run(toy, "review", "warm-preset")
    assert said.returncode == 0, said.stderr
    assert status_of(toy, "warm-preset") == "done"
    assert ranges_of(toy, "warm-preset") == [f"{at}@{cut}..{tip}" for at, (cut, tip) in tips.items()]


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_ticket_file_written_on_an_agent_branch_stops_the_import(toy: Path, staged: Path) -> None:
    """`ticket-file-contract#P7` where the orchestrator reads the branch: a worker that wrote a
    ticket file wrote a second copy of one, and nothing of that round is imported. That read is the
    line for an agent repo whose commit hook is its owner's; the tracker's own hook refuses the
    commit first (`test_tracker.py`, `test_a_ticket_branch_is_refused_the_ticket_file_it_staged`)."""
    (toy / "agent" / ".git" / "hooks" / "pre-commit").write_text("#!/bin/sh\nexit 0\n")
    (toy / "agent" / ".git" / "hooks" / "pre-commit").chmod(0o755)
    (staged.parent / "run-worker.sh").write_text(BUILDING.replace(
        "git -C agent add -A",
        'printf "\\nWhat it built, written where no worker writes.\\n" >> "agent/tickets/$slug.md"\n'
        "git -C agent add -A"))
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n").returncode == 0
    waited(toy)

    assert run(toy, "fetch", "warm-preset").returncode == 0
    said = run(toy, "review", "warm-preset")
    assert said.returncode != 0
    assert "writes a ticket file" in said.stderr and "tickets/warm-preset.md" in said.stderr, said.stderr
    assert status_of(toy, "warm-preset") == "claimed", "nothing of that round is in the ticket"


@pytest.mark.starts_process
@pytest.mark.parametrize("already, wrote, exits, says", [
    (False, True, 1, "attempts=1 exit=1 report=yes"),
    (False, False, 0, "attempts=2 exit=0 report=no"),
    (True, False, 0, "attempts=2 exit=0 report=no"),
    (True, True, 0, "attempts=1 exit=0 report=yes"),
    (False, False, "refused", "attempts=1 exit=5 report=no"),
])
@pytest.mark.parametrize("harness", ["claude", "agy"])
def test_the_runner_reads_the_report_as_the_run_leaving_something_to_review(
    tmp_path: Path, runner: Path, already: bool, wrote: bool, exits: int | str, says: str, harness: str
) -> None:
    """The shipped runner, with `claude` stubbed rather than the runner itself: a run whose worker
    committed its report in the agent repo is finished whatever it exited with, one that committed
    none says so on its status line. A clean exit with no report is an early stop, resumed once on
    the budget a crash spends; a second is the worker's own stop, as a blocker's is. A refused
    prompt, `model-runs`' 5, would be refused again.

    A resumed round starts with the round before it still committed there, so what the status line
    reads is whether this run wrote that file, never whether the file is there."""
    worktree = tmp_path / "lamp-warm-preset"
    (worktree / "agent").mkdir(parents=True)
    git(worktree / "agent", "init", "-q", "-b", "ticket/warm-preset", ".")
    (worktree / "agent" / "README.md").write_text("the agent repo\n")
    git(worktree / "agent", "add", "-A")
    git(worktree / "agent", "commit", "-q", "-m", "the agent repo")
    if already:
        (worktree / "agent" / "show" / "warm-preset").mkdir(parents=True)
        (worktree / "agent" / "show" / "warm-preset" / "report.md").write_text(
            "## Comments\n\nthe round before, which the user sent back.\n")
        git(worktree / "agent", "add", "-A")
        git(worktree / "agent", "commit", "-q", "-m", "the round before's report")

    committing = (
        'mkdir -p agent/show/warm-preset\n'
        'printf "## Comments\\n\\nit lands.\\n" > agent/show/warm-preset/report.md\n'
        'git -C agent -c user.email=t@t -c user.name=t -c commit.gpgsign=false add -A\n'
        'git -C agent -c user.email=t@t -c user.name=t -c commit.gpgsign=false commit -q -m report\n'
    )
    ending = f"echo '{REFUSED[harness]}'\nexit 3\n" if exits == "refused" else f"exit {exits}\n"
    claude = '#!/bin/sh\n[ "$1" = --version ] && exit 0\n' + (committing if wrote else "") + ending

    done = run_worker(runner, claude=claude, cwd=worktree, harness=harness)
    assert done.returncode == 0, done.stderr
    assert (runner / "run-1.status").read_text().startswith(says), (runner / "run-1.status").read_text()
    assert "runner: started warm-preset" in (runner / "run-1.log").read_text()


@pytest.mark.starts_process
def test_a_worker_that_stops_early_is_resumed_until_it_reports(tmp_path: Path, runner: Path) -> None:
    """`runner-resumes-early-stops`: a worker that ended its turn to wait on its own background work
    exits 0 with no report. The runner resumes that session, telling it why, on one attempt of its
    budget, and the worklog names the stop for what it was."""
    worktree = tmp_path / "lamp-warm-preset"
    (worktree / "agent").mkdir(parents=True)
    git(worktree / "agent", "init", "-q", "-b", "ticket/warm-preset", ".")
    git(worktree / "agent", "commit", "-q", "--allow-empty", "-m", "the agent repo")
    said = tmp_path / "said"
    claude = (
        '#!/bin/sh\n[ "$1" = --version ] && exit 0\n'
        f'n=$(ls {tmp_path} | grep -c "^said"); printf "%s\\n" "$*" > {said}$((n + 1))\n'
        '[ "$n" -lt 1 ] && exit 0\n'
        'mkdir -p agent/show/warm-preset\n'
        'printf "## Comments\\n\\nit lands.\\n" > agent/show/warm-preset/report.md\n'
        'git -C agent -c user.email=t@t -c user.name=t -c commit.gpgsign=false add -A\n'
        'git -C agent -c user.email=t@t -c user.name=t -c commit.gpgsign=false commit -q -m report\n'
    )

    done = run_worker(runner, claude=claude, model="sonnet", cwd=worktree, DISPATCH_KIND="check", DISPATCH_BECAUSE="findings")
    assert done.returncode == 0, done.stderr
    status = (runner / "run-1.status").read_text()
    assert status.startswith("attempts=2 exit=0 report=yes"), status
    session = status.split("session=")[1].split()[0]
    first, resumed = (tmp_path / "said1").read_text(), (tmp_path / "said2").read_text()
    assert "report was committed" not in first, first
    assert f"--resume {session} " in resumed and " -- Your session ended before this round's report was committed" in resumed, resumed
    assert "attempt 1 exited 0 with no report, an early stop; resuming" in (runner / "run-1.log").read_text()
    assert [(line["kind"], line["because"]) for line in logged_runs(tmp_path)] == [("check", "findings"), ("check", "cut-off")]


def logged_runs(home: Path) -> list[dict]:
    return [json.loads(line) for line in (home / "logs" / "agent" / "runs.jsonl").read_text().splitlines()]


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_worker_that_deletes_the_handoff_it_took_over_has_left_none(tmp_path: Path, runner: Path) -> None:
    """Retired as `/mx:pickup` retires one, then the turn ended early: a run to resume, which `handoff=yes` would end."""
    worktree = tmp_path / "lamp-warm-preset"
    (worktree / "agent" / "show" / "warm-preset").mkdir(parents=True)
    git(worktree / "agent", "init", "-q", "-b", "ticket/warm-preset", ".")
    (worktree / "agent" / "show" / "warm-preset" / "handoff.md").write_text("# the worker before\n")
    git(worktree / "agent", "add", "-A")
    git(worktree / "agent", "commit", "-q", "-m", "the worker before's handoff")
    claude = ('#!/bin/sh\n[ "$1" = --version ] && exit 0\n'
              'git -C agent rm -q show/warm-preset/handoff.md 2>/dev/null || exit 0\n'
              'git -C agent -c user.email=t@t -c user.name=t -c commit.gpgsign=false commit -q -m "picked up"\n')

    run_worker(runner, claude=claude, cwd=worktree)
    status = (runner / "run-1.status").read_text()
    assert status.startswith("attempts=2 exit=0 report=no handoff=no"), status


@pytest.mark.starts_process
@pytest.mark.parametrize("taken_over, writes, says", [
    (False, "handoff", "attempts=1 exit=0 report=no handoff=yes"),
    (True, "report", "attempts=1 exit=0 report=yes handoff=no"),
])
@pytest.mark.parametrize("harness", ["claude", "agy"])
def test_a_worker_that_hands_off_is_finished_for_the_round_and_said_so(
    tmp_path: Path, runner: Path, taken_over: bool, writes: str, says: str, harness: str
) -> None:
    """`tickets-cut-by-independent-context`: a worker past its context mark commits a handoff and
    stops, and the runner leaves it stopped rather than resuming it as an early stop; the status
    line says which of the two it left. A worker that took over starts with the handoff before it
    on the branch, which is no handoff of its round."""
    worktree = tmp_path / "lamp-warm-preset"
    (worktree / "agent" / "show" / "warm-preset").mkdir(parents=True)
    git(worktree / "agent", "init", "-q", "-b", "ticket/warm-preset", ".")
    git(worktree / "agent", "commit", "-q", "--allow-empty", "-m", "the agent repo")
    if taken_over:
        (worktree / "agent" / "show" / "warm-preset" / "handoff.md").write_text("# the worker before\n")
        git(worktree / "agent", "add", "-A")
        git(worktree / "agent", "commit", "-q", "-m", "the worker before's handoff")
    committing = {
        "handoff": 'printf "# Handoff\\n" > agent/show/warm-preset/handoff.md\n',
        "report": 'printf "## Comments\\n\\nit lands.\\n" > agent/show/warm-preset/report.md\n',
    }[writes]
    claude = ('#!/bin/sh\n[ "$1" = --version ] && exit 0\n' + committing
              + 'git -C agent -c user.email=t@t -c user.name=t -c commit.gpgsign=false add -A\n'
              'git -C agent -c user.email=t@t -c user.name=t -c commit.gpgsign=false commit -q -m round\n')

    done = run_worker(runner, claude=claude, cwd=worktree, harness=harness)
    assert done.returncode == 0, done.stderr
    assert (runner / "run-1.status").read_text().startswith(says), (runner / "run-1.status").read_text()
    assert logged_runs(tmp_path)[0]["because"] == ("handoff" if taken_over else "first")


@pytest.mark.starts_process
@pytest.mark.parametrize("given", ["", "low"])
@pytest.mark.parametrize("harness", ["claude", "agy"])
def test_the_runner_passes_an_effort_to_every_attempt_medium_unless_told(
    tmp_path: Path, runner: Path, given: str, harness: str
) -> None:
    """`model-effort-defaults`: every `claude` or `agy` a worker runs on names its effort, so no
    worker runs at whatever the host's settings say; DISPATCH_EFFORT is how the spawn sets it."""
    model, plugin = MODELS[harness], mx(tmp_path)
    (plugin / ".claude-plugin").mkdir(exist_ok=True)
    (plugin / ".claude-plugin" / "plugin.json").write_text('{"version": "9.8.7"}')
    run_worker(runner, harness=harness, DISPATCH_EFFORT=given or None, DISPATCH_PLUGIN_DIR=str(plugin))

    attempts = [line for line in (tmp_path / "bin" / f"{harness}.calls").read_text().splitlines() if "--model" in line]
    assert attempts and all(f"--model {model} --effort {given or 'medium'} " in line for line in attempts), attempts
    assert f"on {model} at {given or 'medium'} effort" in (runner / "run-1.log").read_text().splitlines()[0]
    # `run-log`: the attempt left its line, in the log this HOME defaults to
    (logged,) = [json.loads(l) for l in (tmp_path / "logs" / "agent" / "runs.jsonl").read_text().splitlines()]
    assert (logged["site"], logged["ticket"], logged["attempt"], logged["model"], logged["effort"]) == \
        ("worker", "warm-preset", 1, model, given or "medium")
    assert logged["mx"]["version"] == "9.8.7", "the mx it was started with"


@pytest.mark.starts_process
def test_a_worker_inherits_the_projects_settings_and_the_hosts_mx_and_nothing_else(tmp_path: Path, runner: Path) -> None:
    """`unattended-launch`, as ruled on 2026-09-26: a worker keeps the project's settings and
    AGENTS.md or CLAUDE.md and the mx plugin the host's claude has installed, and none of the
    user's settings, CLAUDE.md, output style or hooks, no MCP server, and no auto memory. The
    worklog's first line names the mx install it runs."""
    plugin = mx(tmp_path)

    run_worker(runner)

    attempts = [line for line in (tmp_path / "bin" / "claude.calls").read_text().splitlines() if line.startswith("-p ")]
    inherits = ("--setting-sources project", "--strict-mcp-config", f"--plugin-dir {runner / 'run-1.plugin'}",
                f'--settings {{"autoMemoryEnabled": false, "claudeMdExcludes": ["{tmp_path}/.claude/CLAUDE.md"]}}')
    assert attempts and all(flag in line for line in attempts for flag in inherits), attempts
    assert not any("outputStyle" in line for line in attempts), attempts
    assert f" and mx {plugin.name} (run-1)" in (runner / "run-1.log").read_text().splitlines()[0]


# Records, for each attempt, the files the install it is given by --plugin-dir holds, as paths
# relative to it, and the text of each SKILL.md among them.
VIEWING_CLAUDE = """#!/bin/sh
while [ $# -gt 0 ]; do [ "$1" = --plugin-dir ] && { view=$2; break; }; shift; done
[ -n "${view:-}" ] || exit 0
cd "$view" && find -L . -type f | sort > "OUT"
for f in $(grep '/SKILL.md$' "OUT"); do printf '%s: %s\\n' "$f" "$(cat "$f")"; done >> "OUT"
"""


@pytest.mark.starts_process
def test_a_worker_lists_only_the_skills_worker_skills_names_and_reaches_every_file(tmp_path: Path, runner: Path) -> None:
    """`workers-load-only-the-skills-a-worker-uses`: the worker loads the install less the SKILL.md
    of every skill its worker-skills does not name, a skill added to mx included, while every other
    file of the install, a dropped skill's own included, stays where its path says."""
    plugin = mx(tmp_path)
    (plugin / ".claude-plugin").mkdir()
    (plugin / ".claude-plugin" / "plugin.json").write_text('{"name": "mx"}')
    # `test` and `kept` match a line of worker-skills only in part.
    for name in ("testing", "grilling", "added-since", "test", "kept"):
        (plugin / "skills" / name).mkdir()
        (plugin / "skills" / name / "SKILL.md").write_text(f"the {name} skill")
    (plugin / "skills" / "grilling" / "DESIGN.md").write_text("design")
    (plugin / "skills" / "dispatch" / "worker-skills").write_text("# kept\ntesting\n")
    viewed = tmp_path / "viewed"

    run_worker(runner, claude=VIEWING_CLAUDE.replace("OUT", str(viewed)), DISPATCH_PLUGIN_DIR=str(plugin))

    assert viewed.read_text().splitlines() == [
        "./.claude-plugin/plugin.json", "./skills/dispatch/worker-skills", "./skills/grilling/DESIGN.md",
        "./skills/session-page/RULES.md", "./skills/testing/SKILL.md", "./skills/testing/SKILL.md: the testing skill"]
    assert not (runner / "run-1.plugin").exists(), "the worker's view of the install outlived its run"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_worker_under_a_trial_reads_its_text_and_is_told_of_no_trial(tmp_path: Path, runner: Path) -> None:
    """The text stands where the skill's own did, the skill's other files beside it, and the run's line names the side."""
    plugin = mx(tmp_path)
    (plugin / "skills" / "testing").mkdir()
    for name in ("SKILL.md", "DEEPER.md"):
        (plugin / "skills" / "testing" / name).write_text(f"the installed {name}")
    (plugin / "skills" / "dispatch" / "worker-skills").write_text("testing\n")
    (runner / "skill-warm-preset").write_text("the text on trial")
    (runner / "tried-warm-preset").write_text(json.dumps({"trial": "terse", "side": "short", "changes": "skills/testing/SKILL.md", "value": "short.md"}))
    viewed, seen = tmp_path / "viewed", tmp_path / "seen"
    claude = VIEWING_CLAUDE.replace("OUT", str(viewed)).replace("#!/bin/sh\n", f"#!/bin/sh\nenv | grep terse >> {seen}\n", 1)
    log = tmp_path / "runs.jsonl"
    run_worker(runner, claude=claude, DISPATCH_PLUGIN_DIR=str(plugin), MODEL_RUNS_LOG=str(log))
    assert "./skills/testing/SKILL.md: the text on trial" in viewed.read_text() and "./skills/testing/DEEPER.md" in viewed.read_text()
    assert (plugin / "skills" / "testing" / "SKILL.md").read_text() == "the installed SKILL.md"
    assert {json.dumps(json.loads(line)["tried"]) for line in log.read_text().splitlines()} == {'{"terse": "short"}'} and seen.read_text() == ""


@pytest.mark.starts_process
def test_a_runner_whose_install_names_no_worker_skills_starts_no_worker(tmp_path: Path, runner: Path) -> None:
    """Without the list the worker would load every skill or none, so the status line says the
    install is older than the dispatcher's instead."""
    plugin = mx(tmp_path)
    (plugin / "skills" / "dispatch" / "worker-skills").unlink()

    done = run_worker(runner, DISPATCH_PLUGIN_DIR=str(plugin))

    assert done.returncode == 1
    assert (runner / "run-1.status").read_text().startswith(
        f"attempts=0 exit=1 report=no handoff=no session=- error=no {plugin}/skills/dispatch/worker-skills;")
    assert not (tmp_path / "bin" / "claude.calls").exists(), "claude ran"


def worker_skills() -> set[str]:
    return {line for line in (SKILL / "worker-skills").read_text().splitlines() if not line.startswith("#")}


def test_worker_skills_names_only_skills_a_worker_can_load() -> None:
    """A name with no SKILL.md behind it, or one that only the user can type, leaves nothing on the
    worker's listing."""
    unloadable = {name for name in worker_skills() if not (SKILL.parent / name / "SKILL.md").is_file()
                  or "disable-model-invocation: true" in (SKILL.parent / name / "SKILL.md").read_text()}
    assert not unloadable, unloadable


def test_the_worker_prompt_names_only_skills_on_the_workers_listing() -> None:
    """A skill the prompt names that the worker cannot load sends it looking for one, and the
    section of RULES.md the runner appends to the prompt counts as the prompt."""
    rules = (SKILL.parent / "session-page" / "RULES.md").read_text()
    prompt = (SKILL / "worker-prompt.md").read_text() + rules[rules.index("## What the user decides"):]
    named = set(re.findall(r"(?<![\w-])mx:([a-z-]+)", prompt))
    assert named and named <= worker_skills(), named - worker_skills()


@pytest.mark.starts_process
def test_a_runner_given_no_plugin_dir_starts_no_worker(tmp_path: Path, runner: Path) -> None:
    """A worker without the plugin has none of the skills its contract names, so a runner started
    without DISPATCH_PLUGIN_DIR says so on the status line rather than start one."""
    done = run_worker(runner, DISPATCH_PLUGIN_DIR=None)

    assert done.returncode == 1
    assert (runner / "run-1.status").read_text().startswith(
        "attempts=0 exit=1 report=no handoff=no session=- error=DISPATCH_PLUGIN_DIR unset")
    assert not (tmp_path / "bin" / "claude.calls").exists(), "claude ran"


@pytest.mark.starts_process
def test_a_worker_is_told_the_asking_rule_from_its_one_home(tmp_path: Path, runner: Path) -> None:
    """`asking-rule-has-one-home`: worker-prompt.md names the asking rule as appended below it, so
    the runner appends that section of the install's RULES.md, and the prompt carries no copy."""
    rules = (SKILL.parent / "session-page" / "RULES.md").read_text()
    section = re.split(r"\n#{1,2} ", rules[rules.index("## What the user decides"):])[0].strip()
    prompt = (SKILL / "worker-prompt.md").read_text()

    run_worker(runner)

    told = (tmp_path / "bin" / "claude.calls").read_text()
    assert section in told and "`allow_large: true`" in told
    assert not [clause for clause in re.split(r"[.:;]", section.splitlines()[-1]) if len(clause) > 20 and clause.strip() in prompt]


@pytest.mark.starts_process
def test_a_runner_whose_install_lacks_the_asking_rule_starts_no_worker(tmp_path: Path, runner: Path) -> None:
    """A worker told the rule is appended below its prompt, with nothing there, would ask the user
    by no rule at all; the status line names the section that is missing."""
    plugin = mx(tmp_path)
    rules = plugin / "skills" / "session-page" / "RULES.md"
    rules.write_text(rules.read_text().replace("## What the user decides", "## Something else"))

    done = run_worker(runner, DISPATCH_PLUGIN_DIR=str(plugin))

    assert done.returncode == 1
    assert (runner / "run-1.status").read_text().startswith(
        "attempts=0 exit=1 report=no handoff=no session=- error=no '## What the user decides' section in")
    assert "older than" in (runner / "run-1.status").read_text()
    assert not (tmp_path / "bin" / "claude.calls").exists(), "claude ran"


@pytest.mark.starts_process
@pytest.mark.parametrize("harness", ["claude", "agy"])
def test_a_worker_runs_under_its_run_id_whatever_run_spawned_it(tmp_path: Path, runner: Path, harness: str) -> None:
    """`browsers-a-worker-can-kill`: MX_RUN is what the browsers a worker's checks launch are
    tagged with, so it names this run and not the one the orchestrator's shell was in."""
    seen = tmp_path / "mx-run"

    run_worker(runner, claude=f'#!/bin/sh\n[ "$1" = --version ] && exit 0\necho "$MX_RUN" >> {seen}\n',
               run_id="run-7", harness=harness, MX_RUN="the-orchestrators")

    assert seen.read_text().splitlines() == ["run-7"]


@pytest.mark.starts_process
@pytest.mark.parametrize("harness", ["claude", "agy"])
def test_a_worker_is_marked_as_spawned(tmp_path: Path, runner: Path, harness: str) -> None:
    """MX_SPAWNED keeps a worker's long shell calls blocking (dotfiles' bin/claude-shell), since nothing wakes a `-p`
    session once its turn ends.
    On Claude Code it waits out an outage too."""
    seen = tmp_path / "spawned"

    run_worker(runner, claude=f'#!/bin/sh\n[ "$1" = --version ] && exit 0\necho "$MX_SPAWNED,$CLAUDE_CODE_RETRY_WATCHDOG" >> {seen}\n',
               harness=harness, MX_SPAWNED=None, CLAUDE_CODE_RETRY_WATCHDOG=None)

    spawned, retries = seen.read_text().strip().split(",")
    assert spawned == "1"
    assert harness != "claude" or retries == "1", "it waits out an outage"


@pytest.mark.starts_process
@pytest.mark.parametrize("resumed", [False, True])
def test_the_status_line_names_the_models_the_worker_ran_on(tmp_path: Path, runner: Path, resumed: bool) -> None:
    """`worker-hosts-run-the-current-claude`: `opus` on the command line says nothing about what
    answered, so the status line reads it off the session's transcript: the models this round's
    assistant turns carry, none of the rounds' before it on a resumed session, and none of the
    strings a turn merely mentions (an Agent call's `model` input) or claude's own `<synthetic>`
    error turns. The worklog's first line names the launcher's version."""
    session = "5e55-10n"
    project = tmp_path / "profile" / "projects" / "-toy"
    project.mkdir(parents=True)
    if resumed:
        (project / f"{session}.jsonl").write_text(
            json.dumps({"type": "assistant", "message": {"model": "claude-opus-5", "content": "a round"}}) + "\n")
    turns = [
        {"type": "user", "message": {"role": "user", "content": "Work it."}},
        {"type": "assistant", "message": {"model": "claude-opus-5-5", "content": [
            {"type": "tool_use", "name": "Agent", "input": {"model": "sonnet", "prompt": "review"}}]}},
        {"type": "assistant", "message": {"model": "<synthetic>", "content": "API Error"}},
        {"type": "assistant", "message": {"model": "claude-sonnet-5", "content": "done"}},
    ]
    transcript = "\n".join(json.dumps(turn) for turn in turns)
    claude = ('#!/usr/bin/env bash\n[ "$1" = --version ] && { echo "2.1.283 (Claude Code)"; exit 0; }\n'
              'while [ "$1" != --session-id ] && [ "$1" != --resume ]; do shift; done\n'
              f'cat >> "{project}/$2.jsonl" <<\'T\'\n{transcript}\nT\n')

    run_worker(runner, *([session] if resumed else []), claude=claude, CLAUDE_CONFIG_DIR=str(tmp_path / "profile"))
    status = (runner / "run-1.status").read_text()
    assert status.split()[-1] == "models=claude-opus-5-5,claude-sonnet-5", status
    assert "on opus at medium effort with claude 2.1.283" in (runner / "run-1.log").read_text().splitlines()[0]


def agent_repo(worktree: Path) -> None:
    (worktree / "agent").mkdir(parents=True)
    git(worktree / "agent", "init", "-q", "-b", "ticket/warm-preset", ".")
    git(worktree / "agent", "commit", "-q", "--allow-empty", "-m", "the agent repo")


# What a stub worker runs to commit this round's report.
REPORTING = (
    'mkdir -p agent/show/warm-preset\n'
    'printf "## Comments\\n\\nit lands.\\n" > agent/show/warm-preset/report.md\n'
    'git -C agent -c user.email=t@t -c user.name=t -c commit.gpgsign=false add -A\n'
    'git -C agent -c user.email=t@t -c user.name=t -c commit.gpgsign=false commit -q -m report\n'
)


@pytest.mark.starts_process
def test_an_agy_worker_that_stops_early_is_resumed_in_its_conversation(tmp_path: Path, runner: Path) -> None:
    """agy picks a new conversation's id itself, so the runner reads it off the attempt that ran and
    resumes that conversation, telling it why on stdin, which is agy's prompt; the status line
    carries the id a later `dispatch-ctl resume` needs and the model agy answered in."""
    worktree = tmp_path / "lamp-warm-preset"
    agent_repo(worktree)
    agy = ('#!/bin/sh\n'
           f'n=$(ls {tmp_path} | grep -c "^said"); {{ printf "%s\\n" "$*"; cat; }} > {tmp_path}/said$((n + 1))\n'
           '[ "$n" -lt 1 ] && exit 0\n' + REPORTING)

    done = run_worker(runner, claude=agy, cwd=worktree, harness="agy")

    assert done.returncode == 0, done.stderr
    status = (runner / "run-1.status").read_text()
    assert status.startswith("attempts=2 exit=0 report=yes"), status
    assert "session=conv-new models=gemini-4-neon-high" in status, status
    first, resumed = (tmp_path / "said1").read_text(), (tmp_path / "said2").read_text()
    assert "--conversation" not in first and "Work it." in first, first
    assert "--conversation conv-new" in resumed and "Your session ended before this round's report" in resumed, resumed


@pytest.mark.starts_process
def test_an_agy_attempt_cut_off_before_it_named_a_conversation_starts_one_again(tmp_path: Path, runner: Path) -> None:
    """An attempt agy ended before its first event names no conversation to resume, so the next
    starts afresh on the round's message. The pause before it is a stand-in `sleep`'s."""
    worktree = tmp_path / "lamp-warm-preset"
    agent_repo(worktree)
    (tmp_path / "bin" / "sleep").write_text(f'#!/bin/sh\necho "$1" >> {tmp_path}/paused\n')
    (tmp_path / "bin" / "sleep").chmod(0o755)
    agy = ('#!/bin/sh\n'
           f'n=$(ls {tmp_path} | grep -c "^said"); {{ printf "%s\\n" "$*"; cat; }} > {tmp_path}/said$((n + 1))\n'
           '[ "$n" -lt 1 ] && exit 1\n' + REPORTING)

    run_worker(runner, claude=agy, cwd=worktree, harness="agy")

    retried = (tmp_path / "said2").read_text()
    assert "--conversation" not in retried and "Work it." in retried, retried
    assert (tmp_path / "paused").read_text() == "30\n"
    assert (runner / "run-1.status").read_text().startswith("attempts=2 exit=0 report=yes")


@pytest.mark.starts_process
def test_an_agy_worker_resumed_by_id_continues_that_conversation(tmp_path: Path, runner: Path) -> None:
    """`dispatch-ctl resume` hands the runner the status line's session id; the round's message is
    the guidance, and the status line names only this round's models."""
    worktree = tmp_path / "lamp-warm-preset"
    agent_repo(worktree)
    agy = f'#!/bin/sh\n{{ printf "%s\\n" "$*"; cat; }} > {tmp_path}/said\n' + REPORTING
    (tmp_path / "logs" / "agent").mkdir(parents=True)
    (tmp_path / "logs" / "agent" / "runs.jsonl").write_text(json.dumps(
        {"site": "worker", "ticket": "warm-preset", "session": "conv-old", "ran": ["gemini-3-old"]}) + "\n")

    run_worker(runner, "conv-7", claude=agy, cwd=worktree, harness="agy")

    said = (tmp_path / "said").read_text()
    assert "--conversation conv-7" in said and "Work it." in said, said
    assert (runner / "run-1.status").read_text().split()[-2:] == ["session=conv-7", "models=gemini-4-neon-high"]


@pytest.mark.full_path
@pytest.mark.starts_process
def test_an_agy_worker_finds_mx_to_name_the_session_its_commits_are_made_in(tmp_path: Path, runner: Path) -> None:
    """The commit hook asks mx's `live-sessions`, and agy puts nothing of a plugin on PATH."""
    metadata = json.dumps({"rootConversationId": "conv-9"})
    agy = (f"#!/bin/sh\nunset CLAUDECODE CLAUDE_CODE_SESSION_ID CLAUDE_PID\nexport ANTIGRAVITY_CONVERSATION_ID=a-subagents ANTIGRAVITY_SOURCE_METADATA='{metadata}'\n"
           f'python3 "$MX_ADAPTERS/live-sessions" --here > {tmp_path}/here\n')
    run_worker(runner, claude=agy, harness="agy", DISPATCH_PLUGIN_DIR=str(SKILL.parents[1]))
    assert [session["id"] for session in json.loads((tmp_path / "here").read_text())] == ["conv-9"]


@pytest.mark.starts_process
def test_an_agy_worker_can_run_commands_and_write_files(tmp_path: Path, runner: Path) -> None:
    """agy gives an agent file without a tools list no shell and no file writes, so the worker's names them; agy's own
    subagents, messages, tasks and schedules stay out, since mx's primitives do that work."""
    seen = tmp_path / "seen"
    agy = f'#!/bin/sh\ngrep "^tools:" "$HOME/.gemini/config/agents/dispatch-worker.md" > {seen} || true\n'
    run_worker(runner, claude=agy, harness="agy")
    tools = seen.read_text().removeprefix("tools: [").strip().removesuffix("]").split(", ")
    assert set(tools) == {"read_file", "write_file", "edit_file", "run_command", "search_web"}


@pytest.mark.starts_process
def test_an_agy_worker_gets_the_worker_prompt_and_mx_and_none_of_the_users_rules(tmp_path: Path, runner: Path) -> None:
    """The worker reads the worker prompt and the asking rule as its system prompt, the skills
    worker-skills names and none other, and nothing of the user's agy config (their rules, plugins
    and hooks), while its shell still finds the user's home with default SIGHUP and without
    MODEL_RUNS_LOG (even when the runner inherited it) and its own runs are still logged; what the
    run built for it goes with the run, and the user's own files stay."""
    home = tmp_path
    config = home / ".gemini" / "config"
    (config / "rules").mkdir(parents=True)
    (config / "AGENTS.md").write_text("max's own rules\n")
    (config / "rules" / "10-max.md").write_text("max's own rule\n")
    (config / "plugins" / "decoy").mkdir(parents=True)
    (config / "hooks.json").write_text('{"own": "max\'s own hook"}')
    (home / ".gemini" / "GEMINI.md").write_text("max's own rules\n")
    (home / ".gemini" / "AGENTS.md").write_text("max's own rules\n")
    (home / ".gemini" / "antigravity-cli").mkdir()
    (home / ".gemini" / "antigravity-cli" / "login").write_text("the account\n")
    (home / "HOST.md").write_text("---\nisolated: true\n---\n")
    plugin = mx(tmp_path)
    for name in ("testing", "grilling"):
        (plugin / "skills" / name).mkdir()
        (plugin / "skills" / name / "SKILL.md").write_text(f"the {name} skill")
    seen = tmp_path / "seen"
    agy = ('#!/bin/sh\nexec > ' + str(seen) + '\necho "args: $*"\n'
           'echo "gemini: $(ls -A "$HOME/.gemini" | paste -sd" ")"\n'
           'echo "config: $(ls -A "$HOME/.gemini/config" | paste -sd" ")"\n'
           'echo "plugins: $(ls -A "$HOME/.gemini/config/plugins" | paste -sd" ")"\n'
           'echo "skills: $(cd "$HOME/.gemini/config/plugins/mx/skills" && ls */SKILL.md | paste -sd" ")"\n'
           'echo "host: $(sed -n 2p "$HOME/HOST.md")"\n'
           'echo "login: $(cat "$HOME/.gemini/antigravity-cli/login")"\n'
           'echo "model_runs_log: ${MODEL_RUNS_LOG-unset}"\n'
           'trap "" HUP\n'
           'bash -c \'echo "sigign: $(awk "/^SigIgn:/ {print \\$2}" /proc/self/status)"; echo "which_bash: $(command -v bash)"\'\n'
           'cat "$HOME/.gemini/config/agents/dispatch-worker.md" "$HOME/.gemini/config/hooks.json"\n')

    run_worker(runner, claude=agy, harness="agy", DISPATCH_PLUGIN_DIR=str(plugin), MODEL_RUNS_LOG=None)

    said = seen.read_text()
    lines = dict(line.split(": ", 1) for line in said.splitlines()[:10])
    assert "--dangerously-skip-permissions" in lines["args"] and "--agent dispatch-worker" in lines["args"], lines
    assert lines["gemini"] == "antigravity-cli config", lines
    assert lines["config"] == "agents hooks.json plugins" and lines["plugins"] == "mx", lines
    assert lines["skills"] == "testing/SKILL.md", lines
    assert (lines["host"], lines["login"]) == ("isolated: true", "the account"), lines
    assert lines["model_runs_log"] == "unset", lines
    assert int(lines["sigign"], 16) & 1 == 0, lines
    assert lines["which_bash"] == shutil.which("bash"), lines
    logged = [json.loads(line) for line in (home / "logs/agent/runs.jsonl").read_text().splitlines()]
    assert any(line["site"] == "worker" and line["ticket"] == "warm-preset" for line in logged), logged
    rules = (SKILL.parent / "session-page" / "RULES.md").read_text()
    asking = re.split(r"\n#{1,2} ", rules[rules.index("## What the user decides"):])[0].strip()
    assert (SKILL / "worker-prompt.md").read_text().strip() in said and asking in said
    assert "max's own" not in said
    assert not (runner / "run-1.home").exists() and not (runner / "run-1.plugin").exists()
    assert (config / "AGENTS.md").read_text() == "max's own rules\n"
    assert (home / ".gemini" / "antigravity-cli" / "login").exists()
    # Even when the runner itself inherited MODEL_RUNS_LOG, the worker sees it unset while its run still logs there.
    custom_log = tmp_path / "custom-runs.jsonl"
    run_worker(runner, claude=agy, run_id="run-2", harness="agy", DISPATCH_PLUGIN_DIR=str(plugin), MODEL_RUNS_LOG=str(custom_log))
    lines2 = dict(line.split(": ", 1) for line in seen.read_text().splitlines()[:10])
    assert lines2["model_runs_log"] == "unset", lines2
    logged2 = [json.loads(line) for line in custom_log.read_text().splitlines()]
    assert any(line["site"] == "worker" and line["ticket"] == "warm-preset" for line in logged2), logged2


@pytest.mark.full_path
@pytest.mark.starts_process
@pytest.mark.needs("agy", "agy-login")
def test_a_real_agy_workers_shell_has_default_sighup_and_no_model_runs_log(tmp_path: Path, runner: Path) -> None:
    """In a real Antigravity worker, SIGHUP is not ignored and MODEL_RUNS_LOG is unset, while the
    worker's own run is still logged."""
    signed_in = real_gemini.signed_in()
    env = dict(signed_in)
    home = tmp_path / "home"
    (home / ".gemini").mkdir(parents=True)
    (home / "HOST.md").write_text("---\nisolated: true\n---\n")
    for entry in (Path.home() / ".gemini").iterdir():
        if entry.name not in ("config", "GEMINI.md", "AGENTS.md"):
            (home / ".gemini" / entry.name).symlink_to(entry)
    seen = tmp_path / "seen"
    message = tmp_path / "message.md"
    message.write_text(
        "This is an environment check, not a ticket. Do not read any files or commit anything.\n"
        "Run this exact shell command once and reply done:\n"
        f'{{ grep SigIgn /proc/self/status; printf "MODEL_RUNS_LOG=%s\\n" "${{MODEL_RUNS_LOG-unset}}"; }} > {seen}\n'
    )
    for var in ("MODEL_RUNS_LOG", "TMUX", "TMUX_PANE", "DISPATCH_CONTEXT", "DISPATCH_WORKLOG"):
        env.pop(var, None)
    env |= {
        "HOME": str(home),
        "TMUX_TMPDIR": str(tmp_path),
        "DISPATCH_HARNESS": "agy",
        "DISPATCH_PERMISSION_MODE": "skip",
        "DISPATCH_EFFORT": "low",
        "DISPATCH_PLUGIN_DIR": str(mx(tmp_path)),
    }
    work = tmp_path / "work"
    work.mkdir()
    done = subprocess.run(
        ["bash", str(runner / "run-worker.sh"), str(message), "warm-preset", "gemini-4-neon", "run-1"],
        cwd=work, capture_output=True, text=True, timeout=400, env=env,  # a refused run waits 30 s and 60 s before its next attempts
    )
    real_gemini.answered(seen.exists(), done.stderr + done.stdout, signed_in)
    lines = seen.read_text().splitlines()
    sigign = next(line.split()[-1] for line in lines if line.startswith("SigIgn:"))
    assert int(sigign, 16) & 1 == 0, lines
    assert "MODEL_RUNS_LOG=unset" in lines, lines
    logged = [json.loads(line) for line in (home / "logs/agent/runs.jsonl").read_text().splitlines()]
    assert any(line["site"] == "worker" and line["ticket"] == "warm-preset" for line in logged), logged


def path_without(program: str, links: Path) -> str:
    """This machine's PATH less `program`: a directory that holds it, and often what dispatch needs beside it, is
    stood in for by one under `links` that links to everything else in it."""
    def less(directory: Path, number: int) -> Path:
        if not (directory / program).exists():
            return directory
        stand_in = links / str(number)
        stand_in.mkdir(parents=True)
        for other in directory.iterdir():
            if other.name != program:
                (stand_in / other.name).symlink_to(other)
        return stand_in

    return ":".join(str(less(Path(d), number)) for number, d in enumerate(os.environ["PATH"].split(":")) if d)


@pytest.mark.starts_process
@pytest.mark.parametrize("isolated, mode, agy, says", [
    (False, "", "signed-in", "~/HOST.md does not say isolated: true"),
    (True, "auto", "signed-in", "a worker on agy runs with its permissions skipped, and this spawn's DISPATCH_PERMISSION_MODE is auto"),
    (True, "", None, "no agy on PATH"),
    (True, "", "signed-out", "agy is not signed in"),
])
def test_a_gemini_spawn_on_a_host_that_cannot_run_agy_says_which_and_starts_nothing(
    toy: Path, staged: Path, isolated: bool, mode: str, agy: str | None, says: str
) -> None:
    """P3: agy's default permission mode runs commands outside its sandbox unasked, so a worker on
    agy runs with its permissions skipped, on an isolated host and nowhere else."""
    state = toy.parent / "home" / ".local" / "state" / "dispatch" / "lamp-main"
    run(toy, "claim", "warm-preset")
    env = environment(toy)
    if mode:
        env["DISPATCH_PERMISSION_MODE"] = mode
    env["PATH"] = f"{toy.parent / 'bin'}:{path_without('agy', toy.parent / 'path')}"
    if isolated:
        (toy.parent / "home" / "HOST.md").write_text("---\nhost: toy\nisolated: true\n---\n")
    if agy:
        (toy.parent / "bin" / "agy").write_text(f"#!/bin/sh\nexit {0 if agy == 'signed-in' else 1}\n")
        (toy.parent / "bin" / "agy").chmod(0o755)

    said = spawn(toy, staged, "warm-preset", "Work it.\n", env=env, model="gemini-4-neon")

    assert said.returncode == 1, said.stderr
    assert f"dispatch-lamp-warm-preset cannot run on gemini-4-neon here: {says}" in said.stderr, said.stderr
    assert not list(state.glob("dispatch-lamp-warm-preset-*.log")), "a worker started"


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("model, harness", [("sonnet", "claude"), ("gemini-4-neon", "agy"), ("agy/claude-opus-5-5", "agy")])
def test_the_models_name_picks_the_harness_the_runner_is_handed(toy: Path, staged: Path, model: str, harness: str) -> None:
    """A gemini-* model and one named `agy/` run on agy and any other on Claude Code, which is unchanged: no agy command
    runs for it, and claude is brought current as before. For one on agy no claude command runs, and agy, the
    host's package, is never updated."""
    state = toy.parent / "home" / ".local" / "state" / "dispatch" / "lamp-main"
    bin_dir = toy.parent / "bin"
    (staged.parent / "run-worker.sh").write_text(RUNNER.replace(
        "printf 'stub: built %s\\n' \"$slug\"", "printf 'stub: built %s on %s as %s\\nprofile %s\\n' \"$slug\" \"${DISPATCH_HARNESS:-unset}\" \"$3\" \"${CLAUDE_CONFIG_DIR:-}\""))
    env = environment(toy, CLAUDE_CONFIG_DIR=str(toy.parent / "profile"))
    (toy.parent / "home" / "HOST.md").write_text("---\nhost: toy\nisolated: true\n---\n")
    (bin_dir / "agy").write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{bin_dir / "agy.calls"}"\n'
                                 '[ "$1" = --version ] && echo 1.5.29\nexit 0\n')
    (bin_dir / "agy").chmod(0o755)
    run(toy, "claim", "warm-preset")

    said = spawn(toy, staged, "warm-preset", "Work it.\n", env=env, model=model)
    waited(toy)

    assert said.returncode == 0, said.stderr
    assert f"stub: built warm-preset on {harness} as {model}\n" in "".join(p.read_text() for p in state.glob("*.log"))
    if harness == "claude":
        claude_calls = (bin_dir / "claude.calls").read_text().splitlines()
        assert f"profile {toy.parent / 'profile'}\n" in "".join(p.read_text() for p in state.glob("*.log"))
        assert not (bin_dir / "agy.calls").exists(), (bin_dir / "agy.calls").read_text()
        assert "update" in claude_calls and "claude=2.1.283" in said.stdout, said.stdout
    else:
        assert (bin_dir / "agy.calls").read_text().splitlines() == ["login --status", "--version"]
        assert not (bin_dir / "claude.calls").exists() and "agy=1.5.29" in said.stdout, said.stdout


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_worker_on_agy_starts_where_there_is_no_claude_on_the_mx_agy_has(toy: Path, staged: Path) -> None:
    """agy's own mx is what the worker loads. The first spawn after a staging installs the released one, here from a
    repo standing in for GitHub's; a later round of that staging leaves it, and the next staging's install leaves what
    a running worker loaded as it was."""
    home, bin_dir = toy.parent / "home", toy.parent / "bin"
    state = home / ".local" / "state" / "dispatch" / "lamp-main"
    run(toy, "claim", "warm-preset")
    released = toy.parent / "released-agents"
    (released / "mx" / ".antigravity-plugin").mkdir(parents=True)
    git(released, "init", "-q")

    def release(version: str) -> None:
        (released / "mx" / ".antigravity-plugin" / "plugin.json").write_text(json.dumps({"version": version}))
        git(released, "add", "-A")
        git(released, "commit", "-q", "-m", f"mx v{version}")

    release("7.8.9")
    (staged.parent / "run-worker.sh").write_text(RUNNER.replace(
        "printf 'stub: built %s\\n' \"$slug\"", "printf 'stub: built %s with %s\\n' \"$slug\" \"$DISPATCH_PLUGIN_DIR\""))
    env = environment(toy, GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_1=f"url.file://{released}.insteadOf",
                      GIT_CONFIG_VALUE_1="https://github.com/MaxWolf-01/agents.git")
    env.pop("DISPATCH_PLUGIN_DIR")
    (bin_dir / "claude").unlink()
    env["PATH"] = f"{bin_dir}:{path_without('claude', toy.parent / 'path')}"
    assert not shutil.which("claude", path=env["PATH"])
    installed = home / ".gemini" / "config" / "plugins" / "mx"
    home.mkdir(exist_ok=True)
    (home / "HOST.md").write_text("---\nhost: toy\nisolated: true\n---\n")
    (bin_dir / "agy").write_text(f"""#!/bin/sh
printf '%s\\n' "$*" >> "{bin_dir}/agy.calls"
case "$1 $2" in
    "--version ") echo 1.5.29 ;;
    "plugin install") rm -rf "{installed}" && mkdir -p "{installed.parent}" && cp -r "$3" "{installed}" ;;
    "plugin list") if [ -d "{installed}" ]; then echo "[{{\\"name\\": \\"mx\\", \\"version\\": \\"$(jq -r .version "{installed}/.antigravity-plugin/plugin.json")\\", \\"path\\": \\"{installed}\\"}}]"; else echo '[]'; fi ;;
esac
""")
    (bin_dir / "agy").chmod(0o755)

    said = spawn(toy, staged, "warm-preset", "Work it.\n", env=env, model="gemini-4-neon")

    assert said.returncode == 0, said.stderr
    assert "agy=1.5.29  mx=7.8.9" in said.stdout, said.stdout
    loaded = Path(waited(toy).with_suffix(".log").read_text().removeprefix("stub: built warm-preset with ").strip())
    assert json.loads((loaded / ".antigravity-plugin" / "plugin.json").read_text())["version"] == "7.8.9"
    release("7.9.0")

    def again() -> str:
        held = list(state.glob("*.status"))
        subprocess.run([str(staged), "prompt", "warm-preset"], cwd=toy, input="continue\n", text=True, check=True, env=env)
        resumed = subprocess.run([str(staged), "ctl", "resume", "warm-preset", "gemini-4-neon", "--because", "comments"],
                                 cwd=toy, capture_output=True, text=True, env=env, timeout=180)
        assert resumed.returncode == 0, resumed.stderr
        waited_for(toy, state, held)
        return resumed.stdout

    assert "mx=7.8.9" in again()
    (state / "mx-agy").write_text("another staging\n")
    assert "mx=7.9.0" in again()
    assert json.loads((loaded / ".antigravity-plugin" / "plugin.json").read_text())["version"] == "7.8.9"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_run_resumes_only_on_the_base_harness_it_ran_on(toy: Path, staged: Path) -> None:
    """A conversation's id is its harness's: agy's means nothing to claude, so a resume on a model
    of the other harness is refused by name, and one on its own goes ahead. A run recorded before dispatch
    named its harness ran on Claude Code."""
    bin_dir = toy.parent / "bin"
    state = toy.parent / "home" / ".local" / "state" / "dispatch" / "lamp-main"
    env = environment(toy)
    (toy.parent / "home" / "HOST.md").write_text("---\nhost: toy\nisolated: true\n---\n")
    (bin_dir / "agy").write_text('#!/bin/sh\n[ "$1" = --version ] && echo 1.5.29\nexit 0\n')
    (bin_dir / "agy").chmod(0o755)
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n", env=env, model="gemini-4-neon").returncode == 0
    ran = waited(toy)
    subprocess.run([str(staged), "prompt", "warm-preset"], cwd=toy, input="continue\n", text=True, check=True, env=env)

    refused = subprocess.run([str(staged), "ctl", "resume", "warm-preset", "opus", "--because", "comments"],
                             cwd=toy, capture_output=True, text=True, env=env, timeout=180)
    assert refused.returncode == 1, refused.stderr
    assert "ran on agy, whose conversation opus cannot resume" in refused.stderr, refused.stderr

    kept = subprocess.run([str(staged), "ctl", "resume", "warm-preset", "gemini-4-neon", "--because", "comments"],
                          cwd=toy, capture_output=True, text=True, env=env, timeout=180)
    assert kept.returncode == 0, kept.stderr

    waited_for(toy, state, [ran])
    manifest = state / "manifest"
    manifest.write_text("".join(line.rsplit("\t", 2)[0] + "\n" for line in manifest.read_text().splitlines()))
    unnamed = subprocess.run([str(staged), "ctl", "resume", "warm-preset", "gemini-4-neon", "--because", "comments"],
                             cwd=toy, capture_output=True, text=True, env=env, timeout=180)
    assert "ran on claude, whose conversation gemini-4-neon cannot resume" in unnamed.stderr, unnamed.stderr


def user_systemd() -> bool:
    """Whether this host has a user systemd manager that starts a scope, as the runner asks first."""
    return shutil.which("systemd-run") is not None and subprocess.run(
        ["systemd-run", "--user", "--scope", "--quiet", "--collect", "--", "true"], capture_output=True).returncode == 0


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.user_systemd
@pytest.mark.parametrize("harness", ["claude", "agy"])
def test_what_a_worker_leaves_running_ends_with_its_attempt(tmp_path: Path, runner: Path, harness: str) -> None:
    """A worker whose shell was killed before its cleanup line leaves its children behind, and a
    child that detached itself escapes even the process group `dispatch-ctl stop` signals. The
    runner's scope is what takes both down, on a host with a user systemd manager."""
    if not user_systemd():
        pytest.skip("no user systemd manager here, and the runner says so in the worklog instead")
    left = tmp_path / "left.pid"

    # The runner asks `claude --version` first, outside any attempt; only the attempt leaves a child.
    run_worker(runner, claude=f'#!/bin/sh\n[ "$1" = --version ] && exit 0\nsetsid sleep 3600 > /dev/null 2>&1 &\necho $! > {left}\nexit 0\n',
               run_id=f"check-{tmp_path.name}", harness=harness)
    pid = left.read_text().strip()
    try:
        alive = os.pidfd_open(int(pid))
    except ProcessLookupError:
        return
    if not select.select([alive], [], [], 60)[0]:
        subprocess.run(["kill", pid])
        pytest.fail(f"the worker's detached sleep (pid {pid}) outlived the run")
    os.close(alive)


# On each attempt, the soft and hard file-size limits it runs under, in bytes, then the size of a
# 2 MiB file it tries to write.
WRITING_CLAUDE = """#!/bin/sh
[ "$1" = --version ] && exit 0
grep '^Max file size' /proc/self/limits | awk '{ print $4, $5 }' > LIMITS
head -c 2097152 /dev/zero > WRITTEN 2> /dev/null
stat -c %s WRITTEN >> LIMITS
"""


def limits_of(tmp_path: Path, runner: Path, **env) -> list[str]:
    """What an attempt of a worker started under `env` reports by WRITING_CLAUDE. The runner starts
    under a soft limit of 64 KiB, below its hard one, so a limit it fails to set reads as 64 KiB."""
    run_worker(runner, claude=WRITING_CLAUDE.replace("LIMITS", str(tmp_path / "limits")).replace(
        "WRITTEN", str(tmp_path / "written")), **{"soft_fsize": 64 << 10, **env})
    return (tmp_path / "limits").read_text().split()


def hard_limit() -> str:
    """This check's own hard file-size limit, in bytes, as /proc says it."""
    hard = resource.getrlimit(resource.RLIMIT_FSIZE)[1]
    return "unlimited" if hard == resource.RLIM_INFINITY else str(hard)


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("scoped", [False, pytest.param(True, marks=pytest.mark.user_systemd)])
def test_a_worker_writes_no_file_past_agent_file_limit(tmp_path: Path, runner: Path, scoped: bool) -> None:
    """`agent-sessions-write-no-file-past-50-gib`: a command a worker's attempt runs is stopped at
    AGENT_FILE_LIMIT, in an attempt's systemd scope or without one, and keeps the hard limit it was
    started under, which is what lets it raise the soft one for itself."""
    if scoped and not user_systemd():
        pytest.skip("no user systemd manager here, so no attempt runs in a scope")
    assert limits_of(tmp_path, runner, AGENT_FILE_LIMIT="1M") == [str(1 << 20), hard_limit(), str(1 << 20)]


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize(("given", "bytes_"), [("4096K", "4194304"), ("1G", "1073741824"), ("3145728", "3145728"), ("unlimited", None)])
def test_agent_file_limit_names_the_limit_of_a_worker(tmp_path: Path, runner: Path, given: str, bytes_: str | None) -> None:
    assert limits_of(tmp_path, runner, AGENT_FILE_LIMIT=given)[0] == (bytes_ or hard_limit())


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.user_systemd
def test_a_worker_writes_no_file_past_50_gib_where_nothing_names_a_limit(tmp_path: Path, runner: Path) -> None:
    """Asked of a runner in a service of the user's systemd, which has no limit, whatever this check runs under."""
    if not user_systemd():
        pytest.skip("no user systemd manager here")
    assert limits_of(tmp_path, runner, AGENT_FILE_LIMIT=None, soft_fsize=None, unlimited=True)[:2] == ["53687091200", "unlimited"]


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("given", ["lots", "50GB", "512", "99999999999T"])
def test_a_runner_given_an_agent_file_limit_it_cannot_read_starts_no_worker(
        tmp_path: Path, runner: Path, given: str) -> None:
    """Neither a size of 1 KiB or more nor `unlimited`: a limit the runner cannot set as asked,
    which would start the worker under another (0 KiB for 512 bytes) or none."""
    done = run_worker(runner, AGENT_FILE_LIMIT=given)

    assert done.returncode == 1
    assert (runner / "run-1.status").read_text().startswith(
        f"attempts=0 exit=1 report=no handoff=no session=- error=AGENT_FILE_LIMIT='{given}' is neither a size")
    assert not (tmp_path / "bin" / "claude.calls").exists(), "claude ran"


@pytest.mark.starts_process
def test_a_worktree_with_no_agent_repo_says_so_in_the_worklog(runner: Path) -> None:
    """Without that repo the worker has nowhere to commit a report, so every attempt would end in
    `report=no` with nothing saying why."""
    run_worker(runner, claude="#!/bin/sh\nexit 0\n", model="sonnet")
    assert "no agent repo at" in (runner / "run-1.log").read_text()
    assert "report=no" in (runner / "run-1.status").read_text()


@pytest.mark.starts_process
@pytest.mark.parametrize("lost", ["model-runs", "adapters.tar"])
def test_a_runner_staged_without_model_runs_refuses_to_start(runner: Path, lost: str) -> None:
    """Every attempt runs through model-runs and its adapters, so a staging that lacks one is said on the status line
    rather than run unlogged."""
    (runner / lost).unlink()
    done = run_worker(runner, model="sonnet")
    assert done.returncode == 1
    assert (runner / "run-1.status").read_text().startswith(f"attempts=0 exit=1 report=no handoff=no session=- error=no {lost} beside run-worker.sh")


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_hosts_model_runs_lines_come_back_on_a_fetch_and_a_cleanup_and_a_local_host_has_none_to_pull(toy: Path, staged: Path) -> None:
    """`run-log`: a worker host's lines reach this machine's log when its ticket is fetched or
    cleaned up, each once; a pull that fails is said and stops nothing; a local host writes this
    machine's log itself."""
    remote, env = fake_remote(toy)
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n", host="agent@far", env=env).returncode == 0
    waited(toy, remote / ".local" / "state" / "dispatch" / "lamp-main")
    theirs = remote / "logs" / "agent" / "runs.jsonl"
    theirs.parent.mkdir(parents=True)
    theirs.write_text('{"id": "r1", "at": "2026-09-27T10:00:00Z", "site": "worker"}\n{"id": "r2", "at": "2026-09-27T10:05:00Z", "site": "review"}\n')
    mine = toy.parent / "home" / "logs" / "agent" / "runs.jsonl"

    fetched = forked.run([str(staged), "fetch", "warm-preset"], cwd=toy, env=env)
    assert fetched.returncode == 0, fetched.stderr
    assert "pulled 2 new run(s) from agent@far" in fetched.stdout
    assert [json.loads(l)["id"] for l in mine.read_text().splitlines()] == ["r1", "r2"]

    theirs.write_text(theirs.read_text() + '{"id": "r3", "at": "2026-09-27T10:09:00Z", "site": "worker"}\n')
    cleaned = forked.run([str(staged), "ctl", "cleanup", "warm-preset"], cwd=toy, env=env)
    assert cleaned.returncode == 0, cleaned.stderr
    assert "pulled 1 new run(s)" in cleaned.stdout
    assert [json.loads(l)["id"] for l in mine.read_text().splitlines()] == ["r1", "r2", "r3"]

    # the host's log unreadable: the fetch still lands, and says the pull is to try again
    assert spawn(toy, staged, "warm-preset", "Work it.\n", host="agent@far", env=env).returncode == 0
    waited(toy, remote / ".local" / "state" / "dispatch" / "lamp-main")
    theirs.unlink()
    theirs.mkdir()
    fetched = forked.run([str(staged), "fetch", "warm-preset"], cwd=toy, env=env)
    assert fetched.returncode == 0, fetched.stderr
    assert "could not be pulled; model-runs pull agent@far tries again" in fetched.stderr
    forked.run([str(staged), "ctl", "cleanup", "warm-preset"], cwd=toy, env=env)


def sessions_on(env: dict[str, str]) -> list[str]:
    """The live sessions' names. A pane's text is no witness: under load the shell echoes a
    typed line once more as it redraws it."""
    return subprocess.run(["tmux", "list-sessions", "-F", "#{session_name}"], capture_output=True, text=True, env=env).stdout.split()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_worker_of_a_repo_with_a_dot_in_its_name_is_found_by_its_session_name(dotted: Path) -> None:
    """tmux reads a `.` in a target as the window separator, so `.lamp`'s worker session is named
    whole only with a `:` after it: a respawn reuses it, a cleanup kills it, and the spawn after
    that starts in a fresh one."""
    staged = skill_copy(dotted)
    state = dotted.parent / "home" / ".local" / "state" / "dispatch" / ".lamp-main"
    env = environment(dotted)

    run(dotted, "claim", "warm-preset")
    for _ in range(2):
        said = spawn(dotted, staged, "warm-preset", "Work it.\n")
        assert said.returncode == 0, said.stderr
        waited(dotted, state)
    assert "+ tmux new-session" not in said.stderr, "the respawn found the session the spawn made: " + said.stderr
    assert sessions_on(env) == ["dispatch-.lamp-warm-preset"]

    cleaned = forked.run([str(staged), "ctl", "cleanup", "warm-preset"], cwd=dotted, env=env)
    assert cleaned.returncode == 0, cleaned.stderr
    assert "no session" not in cleaned.stderr, cleaned.stderr
    assert sessions_on(env) == []

    said = spawn(dotted, staged, "warm-preset", "Work it.\n")
    assert said.returncode == 0, said.stderr
    assert "+ tmux new-session" in said.stderr, "the spawn after a cleanup starts a fresh session: " + said.stderr
    assert sessions_on(env) == ["dispatch-.lamp-warm-preset"]


WORKER_SESSION = "dispatch-lamp-warm-preset"


def bystander(env: dict[str, str]) -> None:
    """A session with the worker's name that no spawn made, on the server `env` names; whatever is typed into its
    pane ends it."""
    subprocess.run(["tmux", "new-session", "-d", "-s", WORKER_SESSION, "read -r typed"], env=env, check=True)


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_respawn_and_a_cleanup_reach_the_spawns_own_session_from_another_tmux_server(
        toy: Path, staged: Path, awaited: Callable[..., None]) -> None:
    """A `job` that closed a session by its name closed 44 of max's on the server its environment named."""
    own = environment(toy)
    other_dir = tmux_dir(toy) / "other"
    other_dir.mkdir()
    other = {**own, "TMUX_TMPDIR": str(other_dir)}
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n", env=own).returncode == 0
    first = waited(toy)
    bystander(other)
    typed = toy.parent / "typed"
    subprocess.run(["tmux", "send-keys", "-t", f"={WORKER_SESSION}:", f"tmux wait-for -S occupied; cat > '{typed}'", "Enter"], env=own, check=True)
    subprocess.run(["tmux", "wait-for", "occupied"], env=own, check=True, timeout=60)
    try:
        said = spawn(toy, staged, "warm-preset", "Work it.\n", env=other)
        assert said.returncode == 0, said.stderr
        ended(toy, lambda: next(iter(set(first.parent.glob("*.status")) - {first}), None))
        assert sessions_on(own) == sessions_on(other) == [WORKER_SESSION]
        assert typed.read_text() == "", "typed into the program in the worker's first pane"
        # Someone attached split the worker's window and closed its first pane.
        subprocess.run(["tmux", "split-window", "-d", "-t", f"={WORKER_SESSION}:"], env=own, check=True)
        subprocess.run(["tmux", "kill-pane", "-t", f"={WORKER_SESSION}:"], env=own, check=True)

        cleaned = dispatched(toy, staged, other, "ctl", "cleanup", "warm-preset")

        assert cleaned.returncode == 0, cleaned.stderr
        assert sessions_on(own) == []
        assert sessions_on(other) == [WORKER_SESSION]
    finally:
        subprocess.run(["tmux", "-S", str(other_dir / f"tmux-{os.getuid()}" / "default"), "kill-server"], capture_output=True)
        awaited("read -r typed")


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_session_with_the_workers_name_on_a_restarted_server_is_neither_used_nor_closed(
        toy: Path, staged: Path, awaited: Callable[..., None]) -> None:
    """A tmux server started again on the same socket numbers its sessions and panes from 0 again."""
    env = environment(toy)
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n", env=env).returncode == 0
    waited(toy)
    subprocess.run(["tmux", "-S", str(tmux_dir(toy) / f"tmux-{os.getuid()}" / "default"), "kill-server"], check=True)
    awaited("tmux new-session")
    bystander(env)

    refused = spawn(toy, staged, "warm-preset", "Work it.\n", env=env)
    assert refused.returncode == 1
    assert f"a tmux session named {WORKER_SESSION} is up" in refused.stderr, refused.stderr
    cleaned = dispatched(toy, staged, env, "ctl", "cleanup", "warm-preset")

    assert cleaned.returncode == 0, cleaned.stderr
    assert f"a tmux session named {WORKER_SESSION} is up" in cleaned.stderr, cleaned.stderr
    assert sessions_on(env) == [WORKER_SESSION]


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_cleanup_removes_the_jobs_its_worker_left_in_its_worktree_and_no_others(
        toy: Path, staged: Path, awaited: Callable[..., None]) -> None:
    """Workers rarely `job rm` their builds and test runs, so the cleanup does: every job whose cwd
    is the ticket's worktree or under it, or that the worker's conversation started elsewhere, running or done.
    A sibling worktree whose name extends the slug and anyone else's job outside the worktrees stay."""
    job = shutil.which("job")
    if not job:
        pytest.skip("no `job` here, and a worker's jobs are what this cleans up")
    env = environment(toy)
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n").returncode == 0
    waited(toy).with_suffix(".session").write_text("worker-conversation\n")
    started_job({**env, "MX_ORIGIN_SESSION": "worker-conversation"}, "warm-scratch", toy.parent, "true")
    worktree = toy.parent / "lamp-warm-preset"
    places = {"warm-build": worktree, "warm-suite": worktree / "sub", "warm-more": toy.parent / "lamp-warm-preset-more",
              "elsewhere": toy}
    for name, cwd in places.items():
        cwd.mkdir(exist_ok=True)
        command = ["true"] if name == "warm-suite" else ["sleep", "600"]
        started = subprocess.run([job, "run", name, "--cwd", str(cwd), "--", *command],
                                 capture_output=True, text=True, env=env, timeout=120)
        assert started.returncode == 0, started.stderr
    assert subprocess.run([job, "wait", "warm-suite", "--deadline", "110"], capture_output=True, env=env, timeout=120).returncode == 0

    cleaned = forked.run([str(staged), "ctl", "cleanup", "warm-preset"], cwd=toy, env=env)
    assert cleaned.returncode == 0, cleaned.stderr
    assert {"removed warm-build", "removed warm-suite", "removed warm-scratch"} <= set(cleaned.stdout.splitlines()), cleaned.stdout
    left = sorted(p.name for p in (toy.parent / "jobs").iterdir() if not p.name.startswith("."))
    assert left == ["elsewhere", "warm-more"]
    assert sorted(s for s in sessions_on(env) if s.startswith("job-")) == ["job-elsewhere", "job-warm-more"]
    awaited("job __exec warm-build")  # the removed job's runner, which ends a moment after its session


# The stub runner as one that works until it is stopped.
UNTIL_STOPPED = RUNNER[:RUNNER.index("printf 'attempts=1")] + """echo worker-conversation > "$state/$run_id.session"
trap 'echo "attempts=1 exit=stopped report=no session=worker-conversation" > "$state/$run_id.status"; exit' TERM
tmux wait-for -S working
sleep 600 &
wait
"""


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_stop_ends_the_jobs_its_worker_runs_and_names_them_and_no_others(toy: Path, staged: Path) -> None:
    """A paused worker's test suite went on loading the host that a release had been held for."""
    staged_listed(toy)
    (staged.parent / "run-worker.sh").write_text(UNTIL_STOPPED)
    env = environment(toy)
    said = spawn(toy, staged, "warm-preset", "Work it.\n")
    assert said.returncode == 0, said.stderr
    subprocess.run(["tmux", "wait-for", "working"], env=env, check=True, timeout=120)
    worktree, listed, sibling = (toy.parent / name for name in ("lamp-warm-preset", "jarvis-warm-preset", "lamp-warm-preset-more"))
    sibling.mkdir()
    agents = toy.parent / "agents"
    agents.mkdir()
    (agents / "session-message").write_text("#!/bin/sh\n[ $1 != address ] || printf '%s\\n' worker '{\"session\": \"worker-conversation\"}'\n")
    (agents / "session-message").chmod(0o755)
    its_own = {**env, "PATH": f"{agents}:{env['PATH']}"}
    its_subagents = {**env, "MX_ORIGIN_SESSION": "worker-conversation"}
    for name, cwd, env_of in (("warm-suite", worktree, env), ("warm-listed", listed, env), ("warm-scratch", toy.parent, its_own),
                              ("warm-subagent", toy.parent, its_subagents), ("warm-more", sibling, env), ("elsewhere", toy, env)):
        started_job(env_of, name, cwd, "sleep", "600")
    started_job(env, "warm-done", worktree, "true")
    assert subprocess.run([JOB, "wait", "warm-done", "--deadline", "110"], capture_output=True, env=env, timeout=120).returncode == 0

    stopped = dispatched(toy, staged, env, "ctl", "stop", "warm-preset")

    assert stopped.returncode == 0, stopped.stderr
    line = stopped.stdout.splitlines()[-1]
    assert line.startswith("stopped dispatch-lamp-warm-preset  ") and "exit=stopped" in line, line
    assert sorted(line.partition("jobs ended: ")[2].split()) == ["warm-listed", "warm-scratch", "warm-subagent", "warm-suite"], line
    assert running_jobs(env) == ["elsewhere", "warm-more"]


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_stop_ends_the_jobs_of_a_worker_that_has_exited(toy: Path, staged: Path) -> None:
    env = environment(toy)
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n").returncode == 0
    waited(toy)
    started_job(env, "warm-suite", toy.parent / "lamp-warm-preset", "sleep", "600")

    stopped = dispatched(toy, staged, env, "ctl", "stop", "warm-preset")

    assert stopped.returncode == 0 and stopped.stdout.splitlines()[-1].endswith("jobs ended: warm-suite"), stopped.stderr
    assert running_jobs(env) == []
    again = dispatched(toy, staged, env, "ctl", "stop", "warm-preset")
    assert again.returncode == 1 and "is not running" in again.stderr, again.stderr


JOB = str(SKILL.parents[1] / "bin" / "job")


def started_job(env: dict[str, str], name: str, cwd: Path, *command: str) -> None:
    started = subprocess.run([JOB, "run", name, "--cwd", str(cwd), "--", *command], capture_output=True, text=True, env=env, timeout=120)
    assert started.returncode == 0, started.stderr


def running_jobs(env: dict[str, str]) -> list[str]:
    states = subprocess.run([JOB, "probe"], capture_output=True, text=True, env=env, timeout=120).stdout.splitlines()
    return sorted(line.split()[0] for line in states if line.split()[1] == "running")


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_cleanup_refuses_over_work_no_spawn_put_in_the_worktree_and_force_deletes_it(toy: Path, staged: Path) -> None:
    """A worker once made worktrees of a mirror on the host inside its ticket worktree, and the
    cleanup deleted them with everything in them. Such a worktree, and a change not committed, stop
    the cleanup before it touches anything, each named; what the setup left does not, a repo it
    checked out included, though a file written into a directory it left does; --force deletes the
    lot, and the mirror's branch and the ticket's branch here survive it."""
    env = environment(toy)
    run(toy, "claim", "warm-preset")
    forked.run([str(staged), "prompt", "warm-preset"], cwd=toy, input="Work it.\n", check=True, env=env)
    # Started by its path, since what `uv run --script` puts in the environment is what is left out below.
    spawned = subprocess.run([str(staged), "ctl", "--host", HERE, "--setup-cmd", "echo built > built.txt; mkdir out; touch out/a; git init -q deps/dep; "
                              f"echo ${{VIRTUAL_ENV-none}} ${{PATH%%:*}} > {toy.parent / 'setup-env'}",
                              "spawn", "warm-preset", "sonnet"], cwd=toy, capture_output=True, text=True, env=env, timeout=180)
    assert spawned.returncode == 0, spawned.stderr
    assert (toy.parent / "setup-env").read_text() == f"none {env['PATH'].split(':')[0]}\n", "a setup runs in dispatch's own environment"
    waited(toy)
    worktree = toy.parent / "lamp-warm-preset"
    mirror = toy.parent / "mirror.git"
    git(toy.parent, "clone", "-q", "--bare", str(toy), str(mirror))
    git(mirror, "worktree", "add", "-q", str(worktree / ".worktrees" / "pr-1"), "-b", "pr-1")
    (worktree / "notes.md").write_text("what the review found\n")
    (worktree / "out" / "notes.md").write_text("and what it found next\n")

    refused = forked.run([str(staged), "ctl", "cleanup", "warm-preset"], cwd=toy, env=env)
    assert refused.returncode == 1, refused.stderr
    assert f"a repo at {worktree / '.worktrees' / 'pr-1'}, a checkout of {mirror}" in refused.stderr, refused.stderr
    assert f"not committed in {worktree}: ?? notes.md" in refused.stderr, refused.stderr
    assert f"not committed in {worktree}: ?? out/notes.md" in refused.stderr, refused.stderr
    assert not [left for left in ("built.txt", "out/a", "deps/dep") if left in refused.stderr], refused.stderr
    assert (worktree / ".worktrees" / "pr-1" / "lamp.txt").exists()
    assert git(toy, "branch", "--list", "ticket/warm-preset")
    assert "warm-preset exited" in run(toy, "ctl", "probe").stdout

    forced = forked.run([str(staged), "ctl", "cleanup", "warm-preset", "--force"], cwd=toy, env=env)
    assert forced.returncode == 0, forced.stderr
    assert not worktree.exists()
    assert git(toy, "branch", "--list", "ticket/warm-preset"), "the ticket's branch here is its work"
    assert git(mirror, "branch", "--list", "pr-1")


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_done_on_a_remote_host_retires_its_run_there_and_here_and_one_that_fails_is_said(toy: Path, staged: Path) -> None:
    """A done ticket has nothing left to resume: its `done` takes the host's worktrees and branches,
    the run record, and the fetched branches here. A host that does not answer leaves the `done`
    standing and says what tries again; the next probe does, once `tracker retire` has taken the
    ticket out from under its parent ticket, which is still open."""
    (staged.parent / "run-worker.sh").write_text(BUILDING)
    remote, env = fake_remote(toy)
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n", host="agent@far", env=env).returncode == 0
    waited(toy, remote / ".local" / "state" / "dispatch" / "lamp-main")
    def review(env: dict[str, str]) -> subprocess.CompletedProcess:
        return forked.run([str(staged), "review", "warm-preset"], cwd=toy, env=env)
    assert forked.run([str(staged), "fetch", "warm-preset"], cwd=toy, env=env).returncode == 0
    assert review(env).returncode == 0
    rule_open(toy, "warm-preset", env)
    for top in (toy, toy / "agent"):
        git(top, "merge", "-q", "--no-ff", "-m", "warm-preset: landed", "ticket/warm-preset")

    gone = review({**env, "REMOTE_HOME": str(toy.parent / "nowhere")})
    assert gone.returncode != 0
    assert "warm-preset is done, and its cleanup on agent@far failed; `dispatch ctl cleanup warm-preset` from main tries again" in gone.stderr, gone.stderr
    assert status_of(toy, "warm-preset") == "done"
    assert git(toy, "branch", "--list", "ticket/warm-preset"), "kept until the host is clean"

    assert not (tracked(toy) / "warm-preset.md").exists(), "retired, its parent ticket still open"
    assert (remote / "repos" / "dispatch" / "lamp-warm-preset").exists(), "kept until the probe retries"
    probed = forked.run([str(staged), "ctl", "probe"], cwd=toy, env=env)
    assert "no run recorded" in probed.stderr, probed.stderr
    assert not (remote / "repos" / "dispatch" / "lamp-warm-preset").exists()
    for top in (remote / "repos" / "dispatch" / "lamp.git", toy, toy / "agent"):
        assert not git(top, "branch", "--list", "ticket/warm-preset"), top


def built_on_host(toy: Path, staged: Path, host: str) -> tuple[dict[str, str], Path]:
    """warm-preset claimed, spawned on `host` (this machine, or `agent@far` behind the fake ssh) and
    built by a worker that reported: the environment that reaches the host, and the ticket's
    worktree there."""
    (staged.parent / "run-worker.sh").write_text(BUILDING)
    if host == HERE:
        env, worktree, state = environment(toy), toy.parent / "lamp-warm-preset", None
    else:
        remote, env = fake_remote(toy)
        worktree, state = remote / "repos" / "dispatch" / "lamp-warm-preset", remote / ".local" / "state" / "dispatch" / "lamp-main"
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n", host=host, env=env).returncode == 0
    waited(toy, state)
    return env, worktree


def tracker_writes(toy: Path, env: dict[str, str], *args: str) -> None:
    """A session running `tracker` itself, outside dispatch, which commits what it wrote."""
    wrote = subprocess.run(["tracker", *args], cwd=toy, capture_output=True, text=True, env=env, timeout=180)
    assert wrote.returncode == 0, wrote.stdout + wrote.stderr
    assert not git(toy / "agent", "status", "--porcelain", "--", "tickets"), args


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("host", [HERE, "agent@far"])
@pytest.mark.parametrize("left", ["done", "retired"])
def test_a_run_whose_ticket_was_closed_outside_dispatch_leaves_its_host_at_the_next_probe(
        toy: Path, staged: Path, host: str, left: str) -> None:
    """The branches merged by hand and the `done` written by `tracker set`, as a bulk close-out
    writes it; or the tree then taken out of the tracker by `tracker retire`. The next probe retires
    the run as `review` would have: its worktree and branches on the host and here, its record."""
    env, worktree = built_on_host(toy, staged, host)
    fetched = forked.run([str(staged), "fetch", "warm-preset"], cwd=toy, env=env)
    assert fetched.returncode == 0, fetched.stderr
    for top in (toy, toy / "agent"):
        git(top, "merge", "-q", "--no-ff", "-m", "warm-preset: merged by hand", "ticket/warm-preset")
    for status in ("review", "done"):
        tracker_writes(toy, env, "set", "warm-preset", f"status={status}")
    if left == "retired":
        for status in ("claimed", "review", "done"):
            tracker_writes(toy, env, "set", "lamp-ui", f"status={status}")
        subprocess.run(["tracker", "retire"], cwd=toy, capture_output=True, env=env, check=True, timeout=180)
        assert not (tracked(toy) / "warm-preset.md").exists()
    assert worktree.is_dir(), "nothing has touched the run yet"

    probed = forked.run([str(staged), "ctl", "probe"], cwd=toy, env=env)
    assert "no run recorded for main" in probed.stderr, probed.stderr
    assert probed.stdout == "", "the sweep's lines are said on stderr, and only probe lines come on stdout"
    assert not worktree.exists()
    bare = [] if host == HERE else [worktree.parent / "lamp.git", worktree.parent / "lamp-agent.git"]
    for top in (toy, toy / "agent", *bare):
        assert not git(top, "branch", "--list", "ticket/warm-preset"), top
    sessions = subprocess.run(["tmux", "list-sessions", "-F", "#S"], capture_output=True, text=True, env=env).stdout
    assert "dispatch-lamp-warm-preset" not in sessions


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("host, why", [
    (HERE, "ticket/warm-preset in code has not merged into main here"),
    ("agent@far", "ticket/warm-preset in code holds commits this machine lacks"),
])
def test_a_run_of_a_ticket_gone_from_the_tracker_with_its_work_merged_nowhere_stays_and_says_why(
        toy: Path, staged: Path, host: str, why: str) -> None:
    """warm-preset dropped while its worker's commits sit on its branch alone: here and unmerged
    for a local host, on the host and never fetched for a remote one. The probe keeps the run, names
    it and says why, and lists it as before."""
    env, worktree = built_on_host(toy, staged, host)
    tracker_writes(toy, env, "drop", "warm-preset")

    probed = forked.run([str(staged), "ctl", "probe"], cwd=toy, env=env)
    assert probed.returncode == 0, probed.stderr
    assert f"warm-preset is gone from the tracker, and its run on {host} stays: {why}" in probed.stderr, probed.stderr
    assert "dispatch-lamp-warm-preset exited" in probed.stdout
    assert git(worktree, "log", "-1", "--format=%s").strip() == "warm-preset: the warm preset"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_run_of_a_ticket_gone_from_the_tracker_whose_worker_is_running_stays(toy: Path, staged: Path) -> None:
    """A worker still at it when its ticket left the tracker, its branch no further than main: the
    probe leaves it running in its worktree, and says why, though its worklog's last line ends inside
    a character."""
    (staged.parent / "run-worker.sh").write_text(RUNNER.replace(
        "printf 'attempts=1", 'tmux wait-for release\nprintf \'attempts=1'))
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n").returncode == 0
    tracker_writes(toy, environment(toy), "drop", "warm-preset")
    state = toy.parent / "home" / ".local" / "state" / "dispatch" / "lamp-main"
    run_id = (state / "manifest").read_text().split("\t")[1]
    (state / f"{run_id}.log").write_bytes(b"make test 45 passed \xe2\x80\n")

    probed = run(toy, "ctl", "probe")
    subprocess.run(["tmux", "wait-for", "-S", "release"], env=environment(toy), check=True)
    assert f"warm-preset is gone from the tracker, and its run on {HERE} stays: its worker is still running" in probed.stderr, probed.stderr
    assert "dispatch-lamp-warm-preset running" in probed.stdout
    assert (toy.parent / "lamp-warm-preset").is_dir()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_local_host_writes_this_machines_log_itself_so_a_fetch_pulls_nothing(toy: Path, staged: Path) -> None:
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n").returncode == 0
    waited(toy)
    fetched = forked.run([str(staged), "fetch", "warm-preset"], cwd=toy, env=environment(toy))
    assert fetched.returncode == 0, fetched.stderr
    assert "pulled" not in fetched.stdout + fetched.stderr


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_round_that_built_nothing_is_no_landing(toy: Path, staged: Path) -> None:
    """A worker that died before its first commit: both branches are the base, so there is no range,
    nothing to render and nothing to rule on, and the ticket keeps the claim it had."""
    (staged.parent / "run-worker.sh").write_text(RUNNER)  # starts, logs, leaves both repos untouched
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n").returncode == 0
    waited(toy)

    assert run(toy, "fetch", "warm-preset").returncode == 0
    said = run(toy, "review", "warm-preset")
    assert said.returncode == 0, said.stderr
    assert "built nothing to review" in said.stderr, said.stderr
    assert status_of(toy, "warm-preset") == "claimed"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_round_with_no_code_gets_no_review_page(toy: Path, staged: Path) -> None:
    """A research ticket's round: the agent branch carries the report and nothing in the code repo
    moved, so there is no diff of code to show and `review` says so rather than rendering one. A
    page already at the ticket's path, which a session rendered by hand, is left as it is."""
    (staged.parent / "run-worker.sh").write_text(BUILDING.replace(
        "printf 'the lamp, warm\\n' > lamp.txt\ngit add lamp.txt\ngit commit -q -m \"$slug: the warm preset\"\n", ""))
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n").returncode == 0
    waited(toy)
    assert not git(toy, "diff", "--name-only", "main", "ticket/warm-preset").split()
    by_hand = toy / "agent" / "diffviews" / "warm-preset.html"
    by_hand.parent.mkdir(parents=True, exist_ok=True)
    by_hand.write_text("the code in a repo dispatch does not read\n")

    assert run(toy, "fetch", "warm-preset").returncode == 0
    said = run(toy, "review", "warm-preset")
    assert said.returncode == 0, said.stderr
    assert "gets no review page" in said.stderr, said.stderr
    assert status_of(toy, "warm-preset") == "review"
    assert by_hand.read_text() == "the code in a repo dispatch does not read\n"
    assert not (toy.parent / "bin" / "diffview.args").exists()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_round_with_no_code_lands_on_a_review_told_to_merge_it(toy: Path) -> None:
    """A research ticket's round, its code branch empty: no code merge says its build was read, so a
    review leaves its agent branch unmerged, and `review --merge` merges it and writes `done`."""
    agent = toy / "agent"
    path = tracked(toy) / "warm-preset.md"
    path.write_text(path.read_text().replace("status: open", "status: review"))
    git(agent, "commit", "-q", "-am", "warm-preset for review")
    git(toy, "branch", "ticket/warm-preset")
    built_on(agent, "ticket/warm-preset", "main", "notes.md")
    tip = git(agent, "rev-parse", "ticket/warm-preset").strip()

    said = run(toy, "review", "warm-preset")
    assert said.returncode == 0, said.stderr
    assert status_of(toy, "warm-preset") == "review"
    merged = subprocess.run(["git", "-C", str(agent), "merge-base", "--is-ancestor", tip, "main"])
    assert merged.returncode == 1, "the agent branch waits for the word that its build was read"

    said = run(toy, "review", "warm-preset", "--merge")
    assert said.returncode == 0, said.stderr
    assert status_of(toy, "warm-preset") == "done"
    merge = git(agent, "log", "-1", "--merges", "--format=%H %P", "main").split()
    assert merge[2] == tip, "merged --no-ff"
    assert git(agent, "log", "--reverse", "--format=%s", f"{merge[0]}..main").splitlines()[-1] == "retire warm-preset: finished", \
        "then landed, and retired from under its parent ticket, still open"


# `tickets-land-in-listed-repos`: a ticket's round lands in the listed repos its `repos:` names
# beside the code repo and the agent repo. The oracle is each toy repo's own history, read with git:
# a round is one commit per branch, so a range is that commit's parent and the commit.


def listed_repo(at: Path, branch: str) -> Path:
    """A repo for the toy's repo list, with one commit on `branch`."""
    git(at.parent, "init", "-q", "-b", branch, str(at))
    (at / "README").write_text(f"{at.name}\n")
    git(at, "add", "-A")
    git(at, "commit", "-q", "-m", f"{at.name} begins")
    return at


def listing(toy: Path, slug: str, toml: str, repos: str) -> None:
    """The toy's repo list as `toml`, and `slug` claimed and naming `repos` in its `repos:`."""
    agent = toy / "agent"
    (agent / "repos.toml").write_text(toml)
    path = tracked(toy) / f"{slug}.md"
    path.write_text(path.read_text().replace("status: open", f"status: claimed\nrepos: [{repos}]", 1))
    git(agent, "add", "-A")
    git(agent, "commit", "-q", "-m", f"the repo list, and {slug} claimed")


def built_on(top: Path, branch: str, start: str, name: str) -> tuple[str, str]:
    """One commit on `branch` in `top`, cut from `start` unless it exists: (its parent, itself).
    `top` is left on the branch it had out."""
    had = git(top, "branch", "--show-current").strip()
    exists = subprocess.run(["git", "-C", str(top), "rev-parse", "-q", "--verify", f"refs/heads/{branch}"],
                            capture_output=True, env=HERMETIC_GIT).returncode == 0
    git(top, "switch", "-q", *([branch] if exists else ["-c", branch, start]))
    (top / name).write_text(f"{branch} in {top.name}\n")
    git(top, "add", name)
    git(top, "commit", "-q", "-m", f"{branch}: {name}")
    git(top, "switch", "-q", had)
    return git(top, "rev-parse", f"{branch}~1").strip(), git(top, "rev-parse", branch).strip()


def merged_in(top: Path, onto: str, branch: str) -> None:
    """`branch` merged --no-ff into `onto` in `top`, which is left on the branch it had out."""
    had = git(top, "branch", "--show-current").strip()
    git(top, "switch", "-q", onto)
    git(top, "merge", "-q", "--no-ff", "-m", f"{branch} merged", branch)
    git(top, "switch", "-q", had)


def board_lock(toy: Path) -> Path:
    """The lock dispatch hands each render it starts in the background, beside its run record."""
    return Path(git(toy, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()) / "dispatch" / "board.lock"


def board_drawn(toy: Path) -> None:
    """Returns once the render dispatch started in the background has let go of its lock."""
    if board_lock(toy).exists():
        subprocess.run(["flock", str(board_lock(toy)), "true"], check=True)


def boards(toy: Path) -> list[str]:
    """What dispatch asked the board to draw, once per run of it, read once its renders are done."""
    board_drawn(toy)
    calls = toy.parent / "bin" / "board.calls"
    return calls.read_text().splitlines() if calls.exists() else []


def pages(toy: Path) -> list[str]:
    """The specs of every page `dispatch review` asked diffview for, in order, one line each."""
    handed = (toy.parent / "bin" / "diffview.args").read_text().splitlines()
    return [line.partition(" --notes ")[0] for line in handed if not line.startswith("--serve")]


def reported(agent: Path, comment: str) -> tuple[str, str]:
    """warm-preset's round in the agent repo, its one commit the report with `comment`: (the commit it
    was cut from, itself)."""
    git(agent, "switch", "-q", "-c", "ticket/warm-preset", "main")
    (agent / "show" / "warm-preset").mkdir(parents=True)
    (agent / "show" / "warm-preset" / "report.md").write_text(f"## Comments\n\n{comment}")
    git(agent, "add", "show")
    git(agent, "commit", "-q", "-m", "warm-preset: the report")
    git(agent, "switch", "-q", "main")
    return git(agent, "rev-parse", "ticket/warm-preset~1").strip(), git(agent, "rev-parse", "ticket/warm-preset").strip()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_round_in_listed_repos_gets_one_page_and_names_each_range_before_and_after_its_merge(toy: Path) -> None:
    """`tickets-land-in-listed-repos#P4`: one page, a section per repo the round committed in: the
    code repo, `Backend` nested in the project, and `jarvis` beside it, whose PR merges at origin
    while its own `main` is behind. Each range names its repo, and is the same range before and
    after the merge. Each assumption the round's report anchors is a note in its own repo's section."""
    agent = toy / "agent"
    (toy / ".gitignore").write_text("/agent/\n/Backend/\n")
    git(toy, "commit", "-q", "-am", "Backend is a repo of its own")
    backend = listed_repo(toy / "Backend", "development").resolve()
    seed = listed_repo(toy.parent / "jarvis-seed", "main")
    git(toy.parent, "clone", "-q", "--bare", str(seed), str(toy.parent / "jarvis.git"))
    jarvis = toy.parent / "jarvis"
    git(toy.parent, "clone", "-q", str(toy.parent / "jarvis.git"), str(jarvis))
    jarvis = jarvis.resolve()
    # origin moves on after the clone, and the ticket branch is cut from there: a range against the
    # stale local `main` alone would start a commit early
    (seed / "later").write_text("later\n")
    git(seed, "add", "later")
    git(seed, "commit", "-q", "-m", "jarvis moves on")
    git(seed, "push", "-q", str(toy.parent / "jarvis.git"), "main")
    git(jarvis, "fetch", "-q")
    listing(toy, "warm-preset", f'[Backend]\npath = "Backend"\nintegration = "development"\n\n[jarvis]\npath = "{jarvis}"\n',
            "Backend, jarvis")

    rounds = {"code": built_on(toy, "ticket/warm-preset", "main", "warm.txt"),
              "agent": reported(agent, "Addressed: C1, C4\n\nIt lands in three repos.\n\n- [D1] **Assumptions**\n"
                                "  - A1 `warm.txt:1`: in the code repo.\n"
                                "  - A2 `Backend/warm.py:1`: in the repo inside the project.\n"
                                "  - A3 `../jarvis-warm-preset/warm.rs:1`: in the repo beside it.\n"),
              "Backend": built_on(backend, "ticket/warm-preset", "development", "warm.py"),
              "jarvis": built_on(jarvis, "ticket/warm-preset", "origin/main", "warm.rs")}
    assert rounds["jarvis"][0] != git(jarvis, "rev-parse", "main").strip()
    ranges = [f"{at}@{cut}..{tip}" for at, (cut, tip) in rounds.items()]
    page = (f"{toy}@{rounds['code'][0]}..{rounds['code'][1]} {backend}@{rounds['Backend'][0]}..{rounds['Backend'][1]} "
            f"{jarvis}@{rounds['jarvis'][0]}..{rounds['jarvis'][1]}")

    said = run(toy, "review", "warm-preset")
    assert said.returncode == 0, said.stderr
    assert status_of(toy, "warm-preset") == "review"
    assert pages(toy) == [page]
    notes = json.loads((agent / "diffviews" / "warm-preset.notes.json").read_text())
    assert [(one["path"], Path(one["source"]).resolve()) for one in notes["notes"]] == [
        ("warm.txt", toy.resolve()), ("warm.py", backend), ("warm.rs", jarvis)]
    assert notes["resolved"] == ["C1", "C4"]
    assert "-o " + str(agent / "diffviews" / "warm-preset.html") in (toy.parent / "bin" / "diffview.args").read_text()

    for top, onto in ((toy, "main"), (agent, "main"), (backend, "development")):
        merged_in(top, onto, "ticket/warm-preset")
    # the PR's merge, at origin, which `jarvis` has fetched and its own `main` has not taken in
    git(jarvis, "switch", "-q", "-c", "pr", "origin/main")
    git(jarvis, "merge", "-q", "--no-ff", "-m", "Merge pull request #1", "ticket/warm-preset")
    git(jarvis, "push", "-q", "origin", "pr:main")
    git(jarvis, "switch", "-q", "main")

    landed = run(toy, "review", "warm-preset")
    assert landed.returncode == 0, landed.stderr
    assert status_of(toy, "warm-preset") == "done"
    assert ranges_of(toy, "warm-preset") == ranges
    assert pages(toy) == [page, page], "the same sections, read off the recorded ranges"


def reviewed_unmerged(toy: Path, makefile: str = "") -> tuple[str, str]:
    """warm-preset claimed, built in both repos and in `review`, its code branch unmerged; `makefile`,
    where given, committed on main first. Answers main's tip and the code branch's."""
    if makefile:
        (toy / "Makefile").write_text(makefile)
        git(toy, "add", "Makefile")
        git(toy, "commit", "-q", "-m", "a check")
    assert run(toy, "claim", "warm-preset").returncode == 0
    _, tip = built_on(toy, "ticket/warm-preset", "main", "warm.txt")
    built_on(toy / "agent", "ticket/warm-preset", "main", "warm.md")
    said = run(toy, "review", "warm-preset")
    assert said.returncode == 0, said.stderr
    return git(toy, "rev-parse", "main").strip(), tip


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_childs_review_with_merge_merges_it_into_its_parents_branch_and_leaves_main(toy: Path) -> None:
    """`/mx:dispatch`'s TREE.md, Landing a child: its merge into the parent's branch and the
    check are `review --merge`'s own; the child waits in `review` for its parent's ruling, and
    nothing reaches main."""
    agent = toy / "agent"
    worktree = toy.parent / "lamp-lamp-ui"
    git(toy, "worktree", "add", "-q", str(worktree), "-b", "lamp-ui")
    (worktree / "Makefile").write_text(f"check:\n\ttouch {toy.parent}/checked\n")
    git(worktree, "add", "Makefile")
    git(worktree, "commit", "-q", "-m", "a check")
    assert run(worktree, "claim", "lamp-ui").returncode == 0
    assert run(worktree, "claim", "warm-preset").returncode == 0
    _, tip = built_on(toy, "ticket/warm-preset", "lamp-ui", "warm.txt")
    built_on(agent, "ticket/warm-preset", "main", "warm.md")
    assert run(worktree, "review", "warm-preset").returncode == 0
    parent, main = git(toy, "rev-parse", "lamp-ui").strip(), git(toy, "rev-parse", "main").strip()

    merged = run(worktree, "review", "warm-preset", "--merge", "--verify", f"test -f warm.txt && touch {toy.parent}/verified")

    assert merged.returncode == 0, merged.stderr
    assert (toy.parent / "verified").exists() and not (toy.parent / "checked").exists(), \
        "the command given checked the merge, in place of the Makefile's"
    assert (worktree / "warm.txt").exists(), "the parent's worktree followed its branch"
    assert git(toy, "log", "-1", "--format=%P", "lamp-ui").split() == [parent, tip]
    assert git(toy, "log", "-1", "--format=%s", "lamp-ui").strip() == "Warm preset", "the ticket's H1"
    assert git(toy, "rev-parse", "main").strip() == main
    assert git(agent, "merge-base", "--is-ancestor", "ticket/warm-preset", "main") == ""
    assert status_of(toy, "warm-preset") == "review"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_an_accept_merges_the_ticket_branch_after_its_check_goes_green(toy: Path) -> None:
    """`/mx:dispatch`, The ruling, Accept: the merge and its check are the accept's own, so neither
    is a step the orchestrator can skip or misread. The check runs on the merged tree, outside the
    checkout."""
    main, tip = reviewed_unmerged(toy, f"check:\n\ttest -f warm.txt && pwd > {toy.parent}/checked\n")

    accepted = run(toy, "accept", "warm-preset")

    assert accepted.returncode == 0, accepted.stderr
    assert Path((toy.parent / "checked").read_text().strip()) != toy, "the Makefile's check ran on the merge, in a tree of its own"
    assert (toy / "warm.txt").exists() and not git(toy, "status", "--porcelain", "--untracked-files=no"), "the checkout followed main"
    assert git(toy, "log", "-1", "--format=%P", "main").split() == [main, tip], "one --no-ff merge onto main"
    assert git(toy, "log", "-1", "--format=%s", "main").strip() == "Warm preset", "the ticket's H1"
    assert status_of(toy, "warm-preset") == "done"
    assert not git(toy, "branch", "--list", "ticket/warm-preset")
    assert tracker.merged_tip(ticket_files.git_at(toy), "warm-preset", ("main",)) == tip, "found by its merge, the branch gone"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_an_accept_that_leaves_the_checkout_behind_stops_there_and_a_second_run_finishes(toy: Path) -> None:
    """mq lands a merge past a checkout whose uncommitted change is in its way and takes that
    checkout off the branch; the accept says so before anything is written from a detached checkout."""
    _, tip = reviewed_unmerged(toy)
    (toy / "warm.txt").write_text("words nobody committed\n")

    accepted = run(toy, "accept", "warm-preset")

    assert accepted.returncode == 1
    assert "merged into main in code, whose checkout could not follow" in accepted.stderr
    assert git(toy, "rev-parse", "main^2").strip() == tip
    assert (toy / "warm.txt").read_text() == "words nobody committed\n"
    assert status_of(toy, "warm-preset") == "review"

    (toy / "warm.txt").unlink()
    git(toy, "checkout", "-q", "main")
    again = run(toy, "accept", "warm-preset")

    assert again.returncode == 0, again.stderr
    assert git(toy, "rev-list", "--count", "--merges", "main").strip() == "1"
    assert status_of(toy, "warm-preset") == "done"


def reviewed_in_backend(toy: Path, table: str = "") -> tuple[Path, str]:
    """warm-preset built in the code repo, the agent repo and `Backend`, a listed repo nested in the
    toy that integrates on `development`, and in `review`; `table` is what the repo list says of
    `Backend` past its path and trunk. Answers `Backend` and its ticket branch's tip."""
    (toy / ".gitignore").write_text("/agent/\n/Backend/\n")
    git(toy, "commit", "-q", "-am", "Backend is a repo of its own")
    backend = listed_repo(toy / "Backend", "development").resolve()
    git(backend, "config", "user.name", "the orchestrator")
    git(backend, "config", "user.email", "orchestrator@example.com")
    listing(toy, "warm-preset", f'[Backend]\npath = "Backend"\nintegration = "development"\n{table}', "Backend")
    built_on(toy, "ticket/warm-preset", "main", "warm.txt")
    built_on(toy / "agent", "ticket/warm-preset", "main", "warm.md")
    _, tip = built_on(backend, "ticket/warm-preset", "development", "warm.py")
    said = run(toy, "review", "warm-preset")
    assert said.returncode == 0, said.stderr
    return backend, tip


@pytest.mark.starts_process
@pytest.mark.full_path
def test_an_accept_merges_into_a_listed_repos_trunk_while_its_checkout_has_another_branch_out(toy: Path) -> None:
    """2026-12-02, dotfiles: a listed repo's main checkout is somebody's working tree, on whatever
    branch they have out. The merge lands on the repo's trunk and the checkout is as it was."""
    backend, tip = reviewed_in_backend(toy)
    development = git(backend, "rev-parse", "development").strip()
    git(backend, "switch", "-q", "-c", "somebody-elses")
    (backend / "README").write_text("words nobody committed\n")

    accepted = run(toy, "accept", "warm-preset")

    assert accepted.returncode == 0, accepted.stderr
    assert git(backend, "log", "-1", "--format=%P", "development").split() == [development, tip]
    assert git(backend, "branch", "--show-current").strip() == "somebody-elses"
    assert git(backend, "rev-parse", "HEAD").strip() == development
    assert git(backend, "status", "--porcelain") == " M README\n"
    assert status_of(toy, "warm-preset") == "done"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_tracker_write_is_committed_in_its_turn(toy: Path) -> None:
    """Two accepts at once each committed in the agent repo's one checkout, where git refuses a commit
    made during another. The commit's own hook finds the lock of the turn held."""
    lock, took = board_lock(toy).with_name("tracker.lock"), toy.parent / "took"
    lock.parent.mkdir(exist_ok=True)  # flock fails on a file it cannot create as it does on one held
    hook = toy / "agent" / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(f'#!/bin/sh\nif flock -n "{lock}" true; then echo free; else echo held; fi >> "{took}"\n')
    hook.chmod(0o755)
    said = run(toy, "claim", "warm-preset")
    assert said.returncode == 0, said.stderr
    assert took.read_text() == "held\n"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_two_accepts_at_once_in_one_checkout_land_each_ticket_under_its_own_merge(toy: Path) -> None:
    """2026-12-21, dotfiles: two accepts in one checkout each committed the merge the other had
    staged, so each ticket's title sat on the other's work. The first accept here is held in its
    check until the second has queued behind it."""
    go = toy.parent / "go"
    os.mkfifo(go)
    release = os.open(go, os.O_RDWR)  # open both ways, so neither end ever waits on the other
    ticket(tracked(toy), "cool-preset", brief="One preset, cool.")
    git(toy / "agent", "add", "-A")
    git(toy / "agent", "commit", "-q", "-m", "a second ticket")
    (toy / "Makefile").write_text(f"check:\n\thead -c1 {go} >/dev/null\n")
    git(toy, "add", "Makefile")
    git(toy, "commit", "-q", "-m", "a check that waits to be let go")
    tips = {}
    for slug, name in (("warm-preset", "warm"), ("cool-preset", "cool")):
        assert run(toy, "claim", slug).returncode == 0
        _, tips[slug] = built_on(toy, f"ticket/{slug}", "main", f"{name}.txt")
        built_on(toy / "agent", f"ticket/{slug}", "main", f"{name}.md")
        said = run(toy, "review", slug)
        assert said.returncode == 0, said.stderr

    accepts = [subprocess.Popen([str(DISPATCH), "accept", slug], cwd=toy, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                text=True, env=environment(toy)) for slug in tips]
    said = dict.fromkeys(accepts, "")
    try:
        with selectors.DefaultSelector() as told:
            for accept in accepts:
                told.register(accept.stderr, selectors.EVENT_READ, accept)
            while not any("queued into main at position 2" in text for text in said.values()):
                ready = told.select(timeout=120)  # a deadline: an accept that never queues says nothing more
                assert ready, f"neither accept queued behind the other: {list(said.values())}"
                for key, _ in ready:
                    line = key.fileobj.readline()
                    said[key.data] += line
                    if not line:
                        told.unregister(key.fileobj)
        os.write(release, b"gg")
        for accept in accepts:
            said[accept] += accept.communicate(timeout=120)[1]
    finally:
        for accept in accepts:
            accept.kill()
        os.close(release)

    assert [accept.returncode for accept in accepts] == [0, 0], list(said.values())
    merged = dict(line.split("\t") for line in git(toy, "log", "--merges", "--format=%s\t%P", "main").splitlines())
    assert {subject: parents.split()[1] for subject, parents in merged.items()} == \
        {"Warm preset": tips["warm-preset"], "Cool preset": tips["cool-preset"]}
    assert (toy / "warm.txt").exists() and (toy / "cool.txt").exists(), "the checkout followed both"
    assert status_of(toy, "warm-preset") == status_of(toy, "cool-preset") == "done"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_claim_in_a_project_kept_on_two_machines_is_pushed_and_its_integration_branch_is_not(toy: Path) -> None:
    """`two-main-checkouts-synced-by-git` in the dotfiles tracker: every commit in the agent repo
    goes to its upstream at once, and an integration branch is pushed by whoever merges into it,
    never by dispatch."""
    agent = toy / "agent"
    origin = toy.parent / "origin"
    for repo, at in (("code", toy), ("agent", agent)):
        git(toy.parent, "init", "-q", "--bare", "-b", "main", str(origin / f"{repo}.git"))
        git(at, "remote", "add", "origin", str(origin / f"{repo}.git"))
        git(at, "push", "-q", "-u", "origin", "main")
    hooked = subprocess.run([str(SKILL.parent / "tracker" / "tracker.py"), "hook"], cwd=agent,
                            capture_output=True, text=True, env=environment(toy))
    assert hooked.returncode == 0, hooked.stderr

    assert run(toy, "claim", "warm-preset").returncode == 0
    assert git(origin / "agent.git", "rev-parse", "main") == git(agent, "rev-parse", "main"), "the claim went at once"
    built_on(toy, "ticket/warm-preset", "main", "warm.txt")
    built_on(agent, "ticket/warm-preset", "main", "warm.md")
    said = run(toy, "review", "warm-preset")
    assert said.returncode == 0, said.stderr
    assert git(origin / "agent.git", "rev-parse", "main") == git(agent, "rev-parse", "main"), "the review went at once"
    before = git(origin / "code.git", "rev-parse", "main")
    merged_in(toy, "main", "ticket/warm-preset")  # the user's accept: the code merged by hand
    accepted = run(toy, "accept", "warm-preset")
    assert accepted.returncode == 0, accepted.stderr
    assert git(origin / "agent.git", "rev-parse", "main") == git(agent, "rev-parse", "main"), "the accept went at once"
    assert git(origin / "code.git", "rev-parse", "main") == before


def claimed_with_code(toy: Path) -> tuple[str, str]:
    """warm-preset claimed, its round one commit in the code repo and one in the agent repo: the
    code range's (start, end)."""
    agent = toy / "agent"
    path = tracked(toy) / "warm-preset.md"
    path.write_text(path.read_text().replace("status: open", "status: claimed", 1))
    git(agent, "commit", "-q", "-am", "warm-preset claimed")
    built_on(agent, "ticket/warm-preset", "main", "warm.md")
    return built_on(toy, "ticket/warm-preset", "main", "warm.txt")


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_review_writes_the_ticket_while_its_board_is_still_rendering(toy: Path, tmp_path: Path) -> None:
    """The board renders in the background: a review is done once the ticket file is, whatever the
    render takes. The board here waits on a lock the check holds."""
    claimed_with_code(toy)
    held = tmp_path / "board-waits-on-this"
    bin_dir = toy.parent / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "board").write_text(f'#!/bin/sh\nflock "{held}" true\necho "$*" >> "{bin_dir / "board.calls"}"\n')
    (bin_dir / "board").chmod(0o755)
    holder = subprocess.Popen(["flock", str(held), "cat"], stdin=subprocess.PIPE)
    try:
        said = run(toy, "review", "warm-preset")
        assert said.returncode == 0, said.stderr
        assert status_of(toy, "warm-preset") == "review"
        assert not (bin_dir / "board.calls").exists(), "the render is still waiting"
    finally:
        holder.stdin.close()
        holder.wait()
    assert boards(toy) == [f"{tracked(toy)} --no-watch --no-open"]


# The building stub in a worktree holding `Backend` nested in it and `jarvis` beside it, as a spawn
# of a ticket naming both places them: a commit in each, then the report.
BUILDING_LISTED = BUILDING.replace(
    'mkdir -p "agent/show/$slug"',
    """for at in Backend "../jarvis-$slug"; do
    printf 'warm\\n' > "$at/warm.txt"
    git -C "$at" add warm.txt
    git -C "$at" commit -q -m "$slug: warm in $at"
done
mkdir -p "agent/show/$slug\"""",
)


def staged_listed(toy: Path) -> dict[str, Path]:
    """The toy listing three repos, and warm-preset claimed naming two of them: `Backend` nested in
    the project, `jarvis` beside it, cloned from a bare origin that has moved on since its own
    `main` was last pulled, and `secrets`, which warm-preset does not name. Answers each repo's
    checkout here, and jarvis's origin and the repo that feeds it."""
    (toy / ".gitignore").write_text("/agent/\n/Backend/\n")
    git(toy, "commit", "-q", "-am", "Backend is a repo of its own")
    repos = {"Backend": listed_repo(toy / "Backend", "development").resolve(),
             "seed": listed_repo(toy.parent / "jarvis-seed", "main"),
             "secrets": listed_repo(toy.parent / "secrets", "main").resolve(),
             "origin": toy.parent / "jarvis.git"}
    git(toy.parent, "clone", "-q", "--bare", str(repos["seed"]), str(repos["origin"]))
    git(toy.parent, "clone", "-q", str(repos["origin"]), str(toy.parent / "jarvis"))
    repos["jarvis"] = (toy.parent / "jarvis").resolve()
    moved_on(repos)
    listing(toy, "warm-preset", '[Backend]\npath = "Backend"\nintegration = "development"\n\n'
            f'[jarvis]\npath = "{repos["jarvis"]}"\n\n[secrets]\npath = "{repos["secrets"]}"\nintegration = "main"\n', "Backend, jarvis")
    return repos


def moved_on(repos: dict[str, Path]) -> str:
    """jarvis's origin one commit further, fetched into the checkout here and not merged into its
    `main`: the new `origin/main`."""
    seed = repos["seed"]
    (seed / "later").write_text(git(seed, "rev-parse", "HEAD"))
    git(seed, "add", "later")
    git(seed, "commit", "-q", "-m", "jarvis moves on")
    git(seed, "push", "-q", str(repos["origin"]), "main")
    git(repos["jarvis"], "fetch", "-q")
    return git(repos["jarvis"], "rev-parse", "origin/main").strip()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_remote_host_receives_the_listed_repos_a_ticket_names_and_gives_their_branches_back(
        toy: Path, staged: Path) -> None:
    """`tickets-land-in-listed-repos#P5`: the host gets a bare repo for each repo warm-preset names
    and none for `secrets`, which the project lists and the ticket does not; the host's directory
    listing is the oracle. Each is cut where the prompt says, from its base: `Backend` inside the
    ticket worktree at the path the project keeps it at, from its trunk, and `jarvis`
    beside it, from origin's `main`, which is ahead of the local one. The fetch brings each branch
    back, `push` sends each base again once it moves, the cleanup takes each worktree and branch off
    the host, and the landing's `done` deletes the fetched branches here."""
    repos = staged_listed(toy)
    (staged.parent / "run-worker.sh").write_text(BUILDING_LISTED)
    remote, env = fake_remote(toy)
    hosted = remote / "repos" / "dispatch"
    state = remote / ".local" / "state" / "dispatch" / "lamp-main"
    jarvis_base = git(repos["jarvis"], "rev-parse", "origin/main").strip()
    assert jarvis_base != git(repos["jarvis"], "rev-parse", "main").strip()

    said = spawn(toy, staged, "warm-preset", "Work it.\n", host="agent@far", env=env)
    assert said.returncode == 0, said.stdout + said.stderr
    waited(toy, state)
    assert sorted(p.name for p in hosted.iterdir()) == [
        "jarvis-warm-preset", "lamp-Backend.git", "lamp-agent.git", "lamp-jarvis.git", "lamp-warm-preset", "lamp.git"]
    for at, cut in ((hosted / "lamp-warm-preset" / "Backend", git(repos["Backend"], "rev-parse", "development")),
                    (hosted / "jarvis-warm-preset", jarvis_base)):
        assert git(at, "branch", "--show-current").strip() == "ticket/warm-preset", at
        assert git(at, "rev-parse", "HEAD~1").strip() == cut.strip(), at
    (prompt,) = state.glob("*.prompt")
    assert "- Backend: `Backend/` in your worktree, from `development`" in prompt.read_text()
    assert "- jarvis: `../jarvis-warm-preset`, beside your worktree, from `main`" in prompt.read_text()

    fetched = forked.run([str(staged), "fetch", "warm-preset"], cwd=toy, env=env)
    assert fetched.returncode == 0, fetched.stderr
    for name in ("Backend", "jarvis"):
        assert git(repos[name], "log", "-1", "--format=%s", "ticket/warm-preset").strip().startswith("warm-preset: warm in"), name
    reviewed = forked.run([str(staged), "review", "warm-preset"], cwd=toy, env=env)
    assert reviewed.returncode == 0, reviewed.stderr
    assert [spec.partition("@")[0] for spec in pages(toy)[-1].split()] == [str(toy), str(repos["Backend"]), str(repos["jarvis"])]

    later = moved_on(repos)
    pushed = forked.run([str(staged), "push"], cwd=toy, env=env)
    assert pushed.returncode == 0, pushed.stderr
    assert git(hosted / "lamp-jarvis.git", "rev-parse", "main").strip() == later

    cleaned = forked.run([str(staged), "ctl", "cleanup", "warm-preset"], cwd=toy, env=env)
    assert cleaned.returncode == 0, cleaned.stderr
    assert sorted(p.name for p in hosted.iterdir()) == ["lamp-Backend.git", "lamp-agent.git", "lamp-jarvis.git", "lamp.git"]
    for bare in ("lamp-Backend.git", "lamp-jarvis.git"):
        assert not git(hosted / bare, "branch", "--list", "ticket/warm-preset"), bare

    # the landing: its `done` deletes the fetched branches here, each once it has merged
    rule_open(toy, "warm-preset", env)
    for top, onto in ((toy, "main"), (toy / "agent", "main"), (repos["Backend"], "development"), (repos["jarvis"], "main")):
        merged_in(top, onto, "ticket/warm-preset")
    landed = forked.run([str(staged), "review", "warm-preset"], cwd=toy, env=env)
    assert landed.returncode == 0, landed.stderr
    assert status_of(toy, "warm-preset") == "done"
    for name in ("Backend", "jarvis"):
        assert not git(repos[name], "branch", "--list", "ticket/warm-preset"), name


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_local_host_cuts_the_listed_repos_from_their_checkouts_here(toy: Path, staged: Path) -> None:
    """A child of lamp-ui, dispatched from lamp-ui's worktree onto this machine: `Backend` is cut
    from lamp-ui's branch there, which is ahead of its trunk, into the ticket worktree,
    and `jarvis` from origin's `main` beside it, each from the checkout the repo list names. The
    fetch finds every branch here already, and the cleanup takes the worktrees out of those
    checkouts and leaves their branches, the only copy of the round."""
    repos = staged_listed(toy)
    _, parents = built_on(repos["Backend"], "lamp-ui", "development", "ui.py")
    worktree = toy.parent / "lamp-lamp-ui"
    git(toy, "worktree", "add", "-q", str(worktree), "-b", "lamp-ui")
    (staged.parent / "run-worker.sh").write_text(BUILDING_LISTED)
    state = toy.parent / "home" / ".local" / "state" / "dispatch" / "lamp-lamp-ui"
    env = environment(toy)

    forked.run([str(staged), "prompt", "warm-preset"], cwd=worktree, input="Work it.\n", check=True, env=env)
    said = forked.run([str(staged), "ctl", "--host", HERE, "--setup-cmd", "true", "spawn", "warm-preset", "sonnet"],
                      cwd=worktree, env=env)
    assert said.returncode == 0, said.stdout + said.stderr
    waited(toy, state)
    held = {"Backend": toy.parent / "lamp-warm-preset" / "Backend", "jarvis": toy.parent / "jarvis-warm-preset"}
    for name, cut in (("Backend", parents), ("jarvis", git(repos["jarvis"], "rev-parse", "origin/main").strip())):
        assert git(held[name], "rev-parse", "--path-format=absolute", "--git-common-dir").strip() == str(repos[name] / ".git")
        assert git(repos[name], "rev-parse", "ticket/warm-preset~1").strip() == cut, name
    (prompt,) = state.glob("*.prompt")
    assert "- Backend: `Backend/` in your worktree, from `lamp-ui`" in prompt.read_text()

    fetched = forked.run([str(staged), "fetch", "warm-preset"], cwd=worktree, env=env)
    assert fetched.returncode == 0, fetched.stderr
    assert "already here, in every repo" in fetched.stdout

    cleaned = forked.run([str(staged), "ctl", "cleanup", "warm-preset"], cwd=worktree, env=env)
    assert cleaned.returncode == 0, cleaned.stderr
    assert not any(at.exists() for at in held.values())
    assert not (toy.parent / "lamp-warm-preset").exists()
    for name in ("Backend", "jarvis"):
        assert git(repos[name], "log", "-1", "--format=%s", "ticket/warm-preset").startswith("warm-preset: warm in"), name
    assert not git(repos["secrets"], "branch", "--list", "ticket/warm-preset")


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_respawn_holds_only_the_listed_repos_its_ticket_names_now(toy: Path, staged: Path) -> None:
    """`tickets-land-in-listed-repos#P5` across spawns: `jarvis` named by mistake and dropped from
    `repos:` leaves the worker's tree at the next spawn, worktree and branch, and the prompt stops
    naming it; while its worktree carries a commit the spawn stops instead, with that commit kept. A
    ticket that names none any more leaves the host holding no listed worktree, and
    that spawn makes no host call a ticket that never named a repo would not make."""
    repos = staged_listed(toy)
    remote, env = fake_remote(toy)
    hosted = remote / "repos" / "dispatch"
    state = remote / ".local" / "state" / "dispatch" / "lamp-main"
    path = tracked(toy) / "warm-preset.md"

    def respawn(names: str, refused: bool = False) -> subprocess.CompletedProcess:
        path.write_text(re.sub(r"repos: \[[^]]*\]\n", f"repos: [{names}]\n" if names else "", path.read_text()))
        git(toy / "agent", "commit", "-q", "--allow-empty", "-am", f"warm-preset names [{names}]")
        before = set(state.glob("*.status"))
        said = spawn(toy, staged, "warm-preset", "Work it.\n", host="agent@far", env=env)
        assert (said.returncode != 0) == refused, said.stdout + said.stderr
        if not refused:
            ended(toy, lambda: set(state.glob("*.status")) - before or None)
        return said

    respawn("Backend, jarvis")
    assert (hosted / "jarvis-warm-preset").is_dir()

    built_on(hosted / "jarvis-warm-preset", "ticket/warm-preset", "", "warm.rs")
    said = respawn("Backend", refused=True)
    assert "no longer names jarvis, whose worktree here carries work" in said.stderr, said.stderr
    assert git(hosted / "jarvis-warm-preset", "log", "-1", "--format=%s").strip() == "ticket/warm-preset: warm.rs"
    # Nor is it dropped where the host's repo lost the base that would say what is the ticket's.
    trunk = git(hosted / "lamp-jarvis.git", "rev-parse", "main").strip()
    git(hosted / "lamp-jarvis.git", "update-ref", "-d", "refs/heads/main")
    assert "jarvis, whose worktree here carries work" in respawn("Backend", refused=True).stderr
    git(hosted / "lamp-jarvis.git", "update-ref", "refs/heads/main", trunk)
    git(hosted / "jarvis-warm-preset", "reset", "-q", "--hard", "HEAD~1")  # fetched, and let go

    respawn("Backend")
    assert sorted(p.name for p in hosted.iterdir()) == [
        "lamp-Backend.git", "lamp-agent.git", "lamp-jarvis.git", "lamp-warm-preset", "lamp.git"]
    assert not git(hosted / "lamp-jarvis.git", "branch", "--list", "ticket/warm-preset")
    assert (hosted / "lamp-warm-preset" / "Backend").is_dir()
    newest = max(state.glob("*.prompt"), key=lambda prompt: prompt.stat().st_mtime_ns).read_text()
    assert "- Backend: `Backend/` in your worktree" in newest and "jarvis" not in newest

    said = respawn("")
    assert not (hosted / "lamp-warm-preset" / "Backend").exists()
    assert not git(hosted / "lamp-Backend.git", "branch", "--list", "ticket/warm-preset")
    calls = [line.split("dispatch-ctl ")[1] for line in said.stderr.splitlines()
             if line.startswith("+ on_host agent@far bash") or line.startswith("+ on_host agent@far env")]
    assert calls == ["spawn warm-preset sonnet"], said.stderr


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_spawn_that_finds_its_branch_in_a_listed_repo_starts_on_it_and_one_unwound_keeps_it(
        toy: Path, staged: Path) -> None:
    """On a local host a listed repo is the user's own checkout, and a `ticket/<slug>` there is the
    ticket's work, fetched from the host of an earlier round or committed here, and its only copy.
    A spawn whose setup fails unwinds its worktrees and keeps that branch with its commit; the next
    spawn starts the worker on it, and the cleanup after that run keeps it too."""
    repos = staged_listed(toy)
    _, theirs = built_on(repos["jarvis"], "ticket/warm-preset", "main", "theirs.rs")
    env = environment(toy)
    forked.run([str(staged), "prompt", "warm-preset"], cwd=toy, input="Work it.\n", check=True, env=env)

    failed = dispatched(toy, staged, env, "ctl", "--host", HERE, "--setup-cmd", "false", "spawn", "warm-preset", "sonnet")
    assert failed.returncode != 0
    assert "setup command failed" in failed.stderr, failed.stderr
    assert git(repos["jarvis"], "rev-parse", "ticket/warm-preset").strip() == theirs
    assert not (toy.parent / "lamp-warm-preset").exists()
    assert not (toy.parent / "jarvis-warm-preset").exists()

    again = spawn(toy, staged, "warm-preset", "Work it.\n")
    assert again.returncode == 0, again.stderr
    waited(toy)
    assert git(toy.parent / "jarvis-warm-preset", "rev-parse", "HEAD").strip() == theirs
    cleaned = dispatched(toy, staged, env, "ctl", "cleanup", "warm-preset")
    assert cleaned.returncode == 0, cleaned.stderr
    assert not (toy.parent / "jarvis-warm-preset").exists()
    assert git(repos["jarvis"], "rev-parse", "ticket/warm-preset").strip() == theirs


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_parents_accept_takes_a_tree_built_in_a_listed_repo_alone_with_the_parents_own_first_round(toy: Path) -> None:
    """lamp-ui and its child built in `Backend` alone, the code repo holding no branch of the tree,
    and lamp-ui's own first round, from before it had a child, on its agent branch: the accept is
    refused while lamp-ui's branch is short of Backend's trunk, and once it has merged there takes
    the tree and merges that round's agent branch."""
    tickets = tracked(toy)
    (toy / ".gitignore").write_text("/agent/\n/Backend/\n")
    git(toy, "commit", "-q", "-am", "Backend is a repo of its own")
    backend = listed_repo(toy / "Backend", "development").resolve()
    (toy / "agent" / "repos.toml").write_text('[Backend]\npath = "Backend"\nintegration = "development"\n')
    for slug, parent in (("lamp-ui", ""), ("warm-preset", "lamp-ui")):
        path = ticket(tickets, slug, status="review", parent=parent)
        if parent:
            path.write_text(path.read_text().replace("status: review", "status: review\nrepos: [Backend]", 1))
    git(toy / "agent", "add", "-A")
    git(toy / "agent", "commit", "-q", "-m", "the tree, for its ruling")
    built_on(backend, "lamp-ui", "development", "ui.py")
    built_on(backend, "ticket/warm-preset", "lamp-ui", "warm.py")
    merged_in(backend, "lamp-ui", "ticket/warm-preset")
    built_on(toy / "agent", "ticket/lamp-ui", "main", "first-round.md")

    refused = run(toy, "accept", "lamp-ui")
    assert refused.returncode != 0 and "lamp-ui is not merged into development in Backend" in refused.stderr, refused.stderr
    assert status_of(toy, "lamp-ui") == "review"
    merged_in(backend, "development", "lamp-ui")
    accepted = run(toy, "accept", "lamp-ui")
    assert accepted.returncode == 0, accepted.stderr
    landed = git(toy / "agent", "log", "-1", "--format=%H", "--grep=lamp-ui landed, ruled whole").strip()
    for slug in ("lamp-ui", "warm-preset"):
        assert "status: done" in git(toy / "agent", "show", f"{landed}:tickets/{slug}.md"), slug
    assert not git(backend, "branch", "--list", "ticket/warm-preset")
    assert git(toy / "agent", "merge-base", "--is-ancestor", "ticket/lamp-ui", "main") == ""


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_listed_repo_dropped_from_repos_after_the_spawn_is_fetched_and_its_run_kept_until_merged(
        toy: Path, staged: Path) -> None:
    """`jarvis` named at the spawn and dropped from `repos:` before the review: the fetch still
    brings its branch back from the host, which holds it, and the `done` the review writes leaves the
    run on the host while that branch is unmerged here, so its commit is in two places."""
    repos = staged_listed(toy)
    (staged.parent / "run-worker.sh").write_text(BUILDING_LISTED)
    remote, env = fake_remote(toy)
    hosted = remote / "repos" / "dispatch"
    state = remote / ".local" / "state" / "dispatch" / "lamp-main"
    assert spawn(toy, staged, "warm-preset", "Work it.\n", host="agent@far", env=env).returncode == 0
    waited(toy, state)
    path = tracked(toy) / "warm-preset.md"
    path.write_text(path.read_text().replace("repos: [Backend, jarvis]", "repos: [Backend]"))
    git(toy / "agent", "commit", "-q", "-am", "warm-preset names Backend alone")

    fetched = forked.run([str(staged), "fetch", "warm-preset"], cwd=toy, env=env)
    assert fetched.returncode == 0, fetched.stderr
    assert "no longer names jarvis" in fetched.stderr, fetched.stderr
    work = git(repos["jarvis"], "log", "-1", "--format=%s", "ticket/warm-preset").strip()
    assert work.startswith("warm-preset: warm in"), work

    reviewed = forked.run([str(staged), "review", "warm-preset"], cwd=toy, env=env)
    assert reviewed.returncode == 0, reviewed.stderr
    rule_open(toy, "warm-preset", env)
    for top, onto in ((toy, "main"), (toy / "agent", "main"), (repos["Backend"], "development")):
        merged_in(top, onto, "ticket/warm-preset")
    landed = forked.run([str(staged), "review", "warm-preset"], cwd=toy, env=env)
    assert landed.returncode != 0
    assert status_of(toy, "warm-preset") == "done"
    assert "ticket/warm-preset in jarvis is not merged" in landed.stderr, landed.stderr
    assert (hosted / "jarvis-warm-preset").is_dir()
    assert git(repos["jarvis"], "log", "-1", "--format=%s", "ticket/warm-preset").strip() == work


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_nested_repos_place_the_code_repo_already_fills_is_cut_there(toy: Path, staged: Path) -> None:
    """The code repo records `Backend` as a submodule, so its worktree comes with an empty `Backend/`:
    the spawn cuts Backend's ticket branch into it all the same, where the prompt says it is."""
    repos = staged_listed(toy)
    git(toy, "update-index", "--add", "--cacheinfo", f"160000,{git(repos['Backend'], 'rev-parse', 'HEAD').strip()},Backend")
    git(toy, "commit", "-q", "-m", "Backend as a submodule")
    said = spawn(toy, staged, "warm-preset", "Work it.\n")
    assert said.returncode == 0, said.stderr
    waited(toy)
    nested = toy.parent / "lamp-warm-preset" / "Backend"
    assert git(nested, "branch", "--show-current").strip() == "ticket/warm-preset"
    assert git(nested, "rev-parse", "--path-format=absolute", "--git-common-dir").strip() == str(repos["Backend"] / ".git")


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_hosts_remote_left_at_the_bare_repo_of_an_older_repo_name_is_repointed_and_the_branch_lands_where_the_host_cuts(
        toy: Path, staged: Path) -> None:
    """The helferline staging: earlier waves named the repo `workspace`, so both repos still carry
    the host's remote at `workspace.git`; the project is `lamp` now, and the spawn's push lands in
    the bare repos the host's init made for it."""
    remote, env = fake_remote(toy)
    hosted = remote / "repos" / "dispatch"
    for top, old in ((toy, "workspace.git"), (toy / "agent", "workspace-agent.git")):
        git(toy.parent, "init", "-q", "--bare", str(hosted / old))
        git(top, "remote", "add", "agent-far", f"agent@far:repos/dispatch/{old}")
    run(toy, "claim", "warm-preset")
    said = spawn(toy, staged, "warm-preset", "Work it.\n", host="agent@far", env=env)
    assert said.returncode == 0, said.stderr  # its pushes are done once it returns
    for top, bare, old in ((toy, "lamp.git", "workspace.git"), (toy / "agent", "lamp-agent.git", "workspace-agent.git")):
        assert git(top, "remote", "get-url", "agent-far").strip() == f"agent@far:repos/dispatch/{bare}"
        assert git(hosted / bare, "branch", "--list", "main"), bare
        assert not git(hosted / old, "for-each-ref"), old


@pytest.mark.starts_process
@pytest.mark.parametrize("project, given, says", [
    ({"flake.nix": "{}\n"}, [], "the default for a flake.nix: {state} has no `setup` (`dispatch ctl --setup-cmd` writes one)"),
    ({"Makefile": "install:\n\ttrue\n"}, [], "the default for a Makefile with install: {state} has no `setup` (`dispatch ctl --setup-cmd` writes one)"),
    ({"flake.nix": "{}\n"}, ["--setup-cmd", "true"], "{state}/setup"),
])
def test_a_spawn_says_where_its_setup_came_from(
        toy: Path, staged: Path, project: dict[str, str], given: list[str], says: str) -> None:
    """A scratch dir new to a host holds no `setup` an older one did, so the spawn names the
    default it fell back to and why, or the `setup` it was given. It says so before it reaches tmux,
    whose stand-in here fails."""
    for name, body in project.items():
        (toy / name).write_text(body)
    git(toy, "add", "-A")
    git(toy, "commit", "-q", "-m", "a setup")
    fakes = toy.parent / "fakes"
    fakes.mkdir()
    (fakes / "nix").write_text("#!/bin/sh\nexit 0\n")  # `nix develop -c` with nothing to build
    (fakes / "nix").chmod(0o755)
    (fakes / "tmux").write_text("#!/bin/sh\nexit 1\n")
    (fakes / "tmux").chmod(0o755)
    env = environment(toy)
    env["PATH"] = f"{fakes}:{env['PATH']}"
    run(toy, "claim", "warm-preset")
    forked.run([str(staged), "prompt", "warm-preset"], cwd=toy, input="Work it.\n", check=True, env=env)
    said = forked.run([str(staged), "ctl", "--host", HERE, *given, "spawn", "warm-preset", "sonnet"], cwd=toy, env=env)
    state = toy.parent / "home" / ".local" / "state" / "dispatch" / "lamp-main"
    assert "dispatch-ctl: setup from " + says.format(state=state) + "\n" in said.stderr, said.stderr


# `dispatch review` against GitHub as two fakes: `gh` answers `pr view` from a file per pull request
# and records every call, and the listed repo's origin is a bare repo here, which git reaches through
# the GitHub URL the repo names as its origin. The oracle is the history the check writes there as
# GitHub would: a squash or a merge commit on `development`, after a change of somebody else's. What
# each shape of merge lands as is test_landing.py's; these hold that `dispatch` asks, writes and
# deletes what that module decides.

FAKE_GH = """#!/bin/sh
printf '%s\\n' "$*" >> "$0.calls"
[ "$1 $2" = "pr view" ] || { echo "fake gh answers pr view alone" >&2; exit 1; }
number=$3 repo=
while [ $# -gt 0 ]; do [ "$1" = --repo ] && repo=$2; shift; done
cat "$0.answers/$(echo "$repo" | tr / _)_$number.json" 2>/dev/null || { echo "no pull requests found" >&2; exit 1; }
"""

# Hours apart, and days before any merge a check makes, as a pull request's commits are.
AUTHORED = ("2026-10-01T09:00:00Z", "2026-10-01T11:30:00Z")


def on_github(toy: Path) -> Path:
    """`Backend` nested in the toy, cloned from `Backend.git` here, whose URL git rewrites from
    GitHub's `helferline/Backend`; warm-preset in `review` naming it, with #7 in its `gh:`. Its round
    is a commit in the code repo and the agent repo, both merged into `main`, and two in Backend on
    `ticket/warm-preset`, authored at AUTHORED, pushed for its pull request. GitHub says #7 is open.
    Answers Backend."""
    gh, url = "helferline/Backend#7", "git@github.com:helferline/Backend.git"
    agent = toy / "agent"
    (toy / ".gitignore").write_text("/agent/\n/Backend/\n")
    git(toy, "commit", "-q", "-am", "Backend is a repo of its own")
    seed = listed_repo(toy.parent / "Backend-seed", "development")
    origin = toy.parent / "Backend.git"
    git(toy.parent, "clone", "-q", "--bare", str(seed), str(origin))
    git(toy.parent, "clone", "-q", "--config", f"url.{origin}.insteadOf={url}", url, str(toy / "Backend"))
    backend = (toy / "Backend").resolve()
    assert git(backend, "config", "--get", "remote.origin.url").strip() == url
    listing(toy, "warm-preset", '[Backend]\npath = "Backend"\nintegration = "development"\n', "Backend")
    path = tracked(toy) / "warm-preset.md"
    path.write_text(path.read_text().replace("repos: [Backend]", f"repos: [Backend]\ngh: [{gh}]", 1)
                    .replace("status: claimed", "status: review", 1))
    git(agent, "commit", "-q", "-am", "warm-preset's pull request, its build in review")
    for top in (toy, agent):
        built_on(top, "ticket/warm-preset", "main", "warm.txt")
        merged_in(top, "main", "ticket/warm-preset")
    git(backend, "switch", "-q", "-c", "ticket/warm-preset")
    for name, date in zip(("warm.py", "warmer.py"), AUTHORED):
        (backend / name).write_text(f"{name}\n")
        git(backend, "add", name)
        git(backend, "commit", "-q", "-m", f"warm-preset: {name}", f"--date={date}")
    git(backend, "push", "-q", "origin", "ticket/warm-preset")
    git(backend, "switch", "-q", "development")
    (toy.parent / "bin").mkdir(exist_ok=True)
    (toy.parent / "bin" / "gh").write_text(FAKE_GH)
    (toy.parent / "bin" / "gh").chmod(0o755)
    (toy.parent / "bin" / "gh.answers").mkdir()
    # This repo's board, whose query of GitHub is one of the calls `only_read` reads, keeping what it
    # was asked to draw as the stub does.
    (toy.parent / "bin" / "board").write_text(f'#!/bin/sh\necho "$*" >> "{toy.parent / "bin" / "board.calls"}"\n'
                                              f'exec "{SKILL.parent / "tracker" / "board.py"}" "$@"\n')
    (toy.parent / "bin" / "board").chmod(0o755)
    answer({"state": "OPEN", "baseRefName": "development", "mergeCommit": None, "commits": []}, backend)
    return backend


def squashed_on_github(backend: Path, number: int = 7, branch: str = "ticket/warm-preset") -> tuple[str, str]:
    """`branch`'s pull request squashed onto `development` at origin, after a change of
    somebody else's, and `gh pr view` answering for it. Answers (that change, the tip of
    `development`)."""
    commits = [line.split("\t") for line in
               git(backend, "log", "--reverse", "--format=%H\t%at\t%s", f"development..{branch}").splitlines()]
    git(backend, "switch", "-q", "-c", "github", "development")
    (backend / "theirs.py").write_text("theirs\n")
    git(backend, "add", "theirs.py")
    git(backend, "commit", "-q", "-m", "somebody else's change")
    theirs = git(backend, "rev-parse", "HEAD").strip()
    git(backend, "merge", "-q", "--squash", branch)
    git(backend, "commit", "-q", "-m", f"Warm preset (#{number})")
    seen = git(backend, "rev-parse", "origin/development").strip()
    git(backend, "push", "-q", "origin", "github:development")
    git(backend, "update-ref", "refs/remotes/origin/development", seen)  # what this clone saw before GitHub merged
    tip = git(backend, "rev-parse", "HEAD").strip()
    git(backend, "switch", "-q", "development")
    git(backend, "branch", "-q", "-D", "github")
    answer({"state": "MERGED", "baseRefName": "development", "mergeCommit": {"oid": tip},
            "commits": [{"oid": oid, "messageHeadline": subject, "authoredDate": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(at)))}
                        for oid, at, subject in commits]}, backend, number)
    return theirs, tip


def answer(said: dict, backend: Path, number: int = 7) -> None:
    """What the fake `gh pr view` says for helferline/Backend#<number>."""
    (backend.parent.parent / "bin" / "gh.answers" / f"helferline_Backend_{number}.json").write_text(json.dumps(said))


def only_read(toy: Path) -> None:
    """`tickets-land-in-listed-repos#P7`: every call of `gh` was a read: review's `pr view`, and the
    query of the board it renders."""
    board_drawn(toy)
    calls = (toy.parent / "bin" / "gh.calls").read_text().splitlines()
    assert any(call.startswith("pr view ") for call in calls), calls
    assert all(call.startswith(("pr view ", "api graphql -f query=query ")) for call in calls), calls


def round_ranges(toy: Path) -> list[str]:
    """warm-preset's code and agent ranges as `on_github` built them: each a commit on its ticket
    branch. Read before the review whose `done` deletes those branches."""
    return [f"{name}@{git(top, 'rev-parse', 'ticket/warm-preset~1').strip()}..{git(top, 'rev-parse', 'ticket/warm-preset').strip()}"
            for name, top in (("code", toy), ("agent", toy / "agent"))]


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("command", ["review", "accept"])
def test_a_squashed_pull_requests_commit_is_the_tickets_range_there_and_the_ticket_reaches_done(toy: Path, command: str) -> None:
    """The squash is one commit on `development`, and the ticket's two commits on no branch there:
    the review or the accept after it records `Backend@<merge>^..<merge>`, which no branch could
    give it, deletes the ticket branch the pull request carried, records the code and agent repos'
    ranges, writes `done`, which the tracker's done check allows, and renders the page over what
    landed in place of the one it rendered before. Origin's refs are as GitHub left them."""
    backend = on_github(toy)
    said = run(toy, "review", "warm-preset")
    assert said.returncode == 0, said.stderr
    assert status_of(toy, "warm-preset") == "review", "the pull request is open"
    assert "helferline/Backend#7 is open and not merged" in said.stderr, said.stderr
    code, agent = (git(top, "rev-parse", "ticket/warm-preset~1", "ticket/warm-preset").split() for top in (toy, toy / "agent"))
    fork = git(backend, "rev-parse", "development").strip()
    assert pages(toy) == [f"{toy}@{code[0]}..{code[1]} {backend}@{fork}..{git(backend, 'rev-parse', 'ticket/warm-preset').strip()}"]

    theirs, merge = squashed_on_github(backend)
    origin = git(toy.parent / "Backend.git", "for-each-ref")
    done = run(toy, command, "warm-preset")
    assert done.returncode == 0, done.stderr
    only_read(toy)
    assert git(toy.parent / "Backend.git", "for-each-ref") == origin
    assert status_of(toy, "warm-preset") == "done"
    assert ranges_of(toy, "warm-preset") == [f"Backend@{theirs}..{merge}", f"code@{code[0]}..{code[1]}",
                                            f"agent@{agent[0]}..{agent[1]}"]
    assert not git(backend, "branch", "--list", "ticket/warm-preset")
    assert pages(toy)[-1] == f"{backend}@{theirs}..{merge} {toy}@{code[0]}..{code[1]}"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_parents_squashed_pull_request_lands_it_and_the_tickets_under_it_on_its_accept(toy: Path) -> None:
    """lamp-ui is warm-preset's parent. warm-preset's Backend branch merged into lamp-ui's there, its
    range recorded as the review of that merge writes it, and lamp-ui's own branch, named by its
    slug as dispatch cuts a parent's, went to GitHub as #9 and was squashed. The parent's accept
    records the squash on both tickets, deletes both branches, which the done check reads, and writes
    both `done`s."""
    backend = on_github(toy)
    agent = toy / "agent"
    fork, tip = git(backend, "rev-parse", "development", "ticket/warm-preset").split()
    git(backend, "branch", "lamp-ui", "development")
    merged_in(backend, "lamp-ui", "ticket/warm-preset")
    for slug, front in (("warm-preset", f"status: review\ndiff: [Backend@{fork}..{tip}]"),
                        ("lamp-ui", "status: review\nrepos: [Backend]\ngh: [helferline/Backend#9]")):
        path = tracked(toy) / f"{slug}.md"
        path.write_text(re.sub(r"status: \w+", front, path.read_text(), count=1))
    git(agent, "commit", "-q", "-am", "the tree, for its ruling")
    theirs, merge = squashed_on_github(backend, 9, branch="lamp-ui")

    built_on(toy, "lamp-ui", "main", "ui.txt")
    merged_in(toy, "main", "lamp-ui")
    accepted = run(toy, "accept", "lamp-ui")
    assert accepted.returncode == 0, accepted.stderr
    only_read(toy)
    assert not git(backend, "branch", "--list", "lamp-ui", "ticket/warm-preset")
    landed = lambda slug: git(agent, "show", f"HEAD~1:tickets/{slug}.md")  # noqa: E731  # retired since
    for slug in ("lamp-ui", "warm-preset"):
        assert "status: done" in landed(slug), slug
        assert f"Backend@{theirs}..{merge}" in landed(slug), slug
    assert f"Backend@{fork}..{tip}" not in landed("warm-preset")


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_ticket_whose_branch_in_a_listed_repo_landed_as_a_squash_retires_its_run_on_the_host(
        toy: Path, staged: Path) -> None:
    """Backend's branch was squashed into `development` here and deleted, its range the squash,
    recorded by hand; the host still holds Backend for the ticket. The `done` retires the run all
    the same, since Backend is a repo the ticket names and its round has landed."""
    repos = staged_listed(toy)
    (staged.parent / "run-worker.sh").write_text(BUILDING_LISTED)
    remote, env = fake_remote(toy)
    hosted = remote / "repos" / "dispatch"
    state = remote / ".local" / "state" / "dispatch" / "lamp-main"
    assert spawn(toy, staged, "warm-preset", "Work it.\n", host="agent@far", env=env).returncode == 0
    waited(toy, state)
    for command in ("fetch", "review"):
        said = forked.run([str(staged), command, "warm-preset"], cwd=toy, env=env)
        assert said.returncode == 0, said.stderr
    for top in (toy, toy / "agent", repos["jarvis"]):
        merged_in(top, "main", "ticket/warm-preset")
    backend = repos["Backend"]
    fork = git(backend, "rev-parse", "development").strip()
    git(backend, "merge", "-q", "--squash", "ticket/warm-preset")
    git(backend, "commit", "-q", "-m", "Warm preset (#7)")
    git(backend, "branch", "-q", "-D", "ticket/warm-preset")
    squash = git(backend, "rev-parse", "HEAD").strip()
    subprocess.run([str(SKILL.parent / "tracker" / "tracker.py"), "set", "warm-preset", f"diff+=Backend@{fork}..{squash}"],
                   cwd=toy, check=True, capture_output=True, env=env)
    rule_open(toy, "warm-preset", env)
    (toy / "agent" / "diffviews" / "warm-preset.html").unlink()  # the page over what landed is a new one

    landed = forked.run([str(staged), "review", "warm-preset"], cwd=toy, env=env)
    assert landed.returncode == 0, landed.stderr
    assert status_of(toy, "warm-preset") == "done"
    assert not (hosted / "lamp-warm-preset").exists()
    assert not (hosted / "jarvis-warm-preset").exists()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_host_staged_before_the_agent_repo_says_so(toy: Path, staged: Path) -> None:
    """The version skew a host is left in when an older plugin staged it: its config carries no
    agent repo, and every command on that host says which one it is."""
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n").returncode == 0
    config = toy.parent / "home" / ".local" / "state" / "dispatch" / "lamp-main" / "config"
    config.write_text("".join(line for line in config.read_text().splitlines(keepends=True)
                              if not line.startswith("agent")))

    said = subprocess.run(["bash", str(config.parent / "dispatch-ctl"), "log", "warm-preset"],
                          capture_output=True, text=True, env=environment(toy))
    assert said.returncode != 0
    assert "predates the agent repo" in said.stderr, said.stderr


@pytest.mark.starts_process
@pytest.mark.full_path
def test_the_first_spawn_on_a_remote_host_stages_it_whole(toy: Path, staged: Path) -> None:
    """The first spawn on a remote host passes `dispatch-ctl init` empty arguments for the host's
    own defaults; each has to arrive as the argument it was, or the agent repo's branch lands in
    the code repo's slot and no ticket branch can be cut. The agent repo is on a branch of its own
    name, as a project's is."""
    git(toy / "agent", "branch", "-m", "plans")
    remote, env = fake_remote(toy)
    run(toy, "claim", "warm-preset")

    said = spawn(toy, staged, "warm-preset", "Work it.\n", host="agent@far", env=env)

    assert said.returncode == 0, said.stdout + said.stderr
    config = dict(line.split("=", 1) for line in
                  (remote / ".local" / "state" / "dispatch" / "lamp-main" / "config").read_text().splitlines())
    assert config["git"] == f"{remote}/repos/dispatch/lamp.git"
    assert config["agent"] == f"{remote}/repos/dispatch/lamp-agent.git"
    assert config["agentbase"] == "plans"
    with tarfile.open(remote / ".local" / "state" / "dispatch" / "lamp-main" / "adapters.tar") as adapters:
        assert "adapters/unattended.py" in adapters.getnames()
    staged_job = remote / ".local" / "state" / "dispatch" / "lamp-main" / "job"
    assert staged_job.read_text() == (SKILL.parents[1] / "bin" / "job").read_text()
    worktree = remote / "repos" / "dispatch" / "lamp-warm-preset"
    assert git(worktree, "branch", "--show-current").strip() == "ticket/warm-preset"
    assert git(worktree / "agent", "branch", "--show-current").strip() == "ticket/warm-preset"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_remote_hosts_agent_repo_gets_the_trackers_commit_hook(toy: Path, staged: Path) -> None:
    """`report-checked-before-commit`: a worker commits its report in the host's agent repo, and
    that repo's commit hook refuses a report the import would."""
    remote, env = fake_remote(toy)
    run(toy, "claim", "warm-preset")
    said = spawn(toy, staged, "warm-preset", "Work it.\n", host="agent@far", env=env)
    assert said.returncode == 0, said.stdout + said.stderr
    installed = remote / "repos" / "dispatch" / "lamp-agent.git" / "hooks" / "pre-commit"
    assert installed.read_text() == (SKILL.parent / "tracker" / "pre-commit").read_text()
    assert os.access(installed, os.X_OK)


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_commit_hook_the_agent_repo_already_has_is_its_owners(toy: Path, staged: Path) -> None:
    """On a local host the agent repo is the user's own checkout, and a hook in it stays as it was."""
    theirs = toy / "agent" / ".git" / "hooks" / "pre-commit"
    theirs.write_text("#!/bin/sh\nexit 0\n")
    run(toy, "claim", "warm-preset")
    said = spawn(toy, staged, "warm-preset", "Work it.\n")
    assert said.returncode == 0, said.stdout + said.stderr
    assert theirs.read_text() == "#!/bin/sh\nexit 0\n"
    assert "is not the tracker's" in said.stderr, said.stderr


STALE_JOB = "#!/bin/sh\necho stale\n"
CURRENT_JOB = "#!/bin/sh\nexit 5\n"  # as `job wait` ends at its deadline


def ctl_with_job(toy: Path, path: str, *args: str) -> subprocess.CompletedProcess:
    """`dispatch-ctl <args>` from a scratch dir that `init` has set up with CURRENT_JOB staged in it as `job`, `path` the host's PATH."""
    scratch, repos = toy.parent / "scratch", toy.parent / "repos"
    scratch.mkdir()
    shutil.copy(SKILL / "dispatch-ctl", scratch / "dispatch-ctl")
    shutil.copy(SKILL.parent / "tracker" / "pre-commit", scratch / "pre-commit")
    (scratch / "job").write_text(CURRENT_JOB)
    (scratch / "manifest").write_text("dispatch-lamp-warm-preset\trun-1\n")
    (scratch / "run-1.status").write_text("exit=0\n")
    ctl = ["bash", str(scratch / "dispatch-ctl")]
    for bare in ("lamp.git", "lamp-agent.git"):
        git(toy.parent, "init", "-q", "--bare", str(repos / bare))
    init = ["init", "lamp", "main", str(repos / "lamp.git"), str(repos), str(repos / "lamp-agent.git"), "main"]
    env = {**environment(toy), "PATH": path}
    said = subprocess.run([*ctl, *init], capture_output=True, text=True, env=env, timeout=120)
    assert said.returncode == 0, said.stderr
    return subprocess.run([*ctl, *args], capture_output=True, text=True, env=env, timeout=120)


def stale_job(at: Path) -> None:
    at.mkdir(parents=True)
    (at / "job").write_text(STALE_JOB)
    (at / "job").chmod(0o755)


def path_without_job(toy: Path) -> str:
    """The PATH of `environment`, each directory that holds a `job` or a `room` stood in for by links to the rest of it."""
    kept = []
    for n, at in enumerate(Path(one) for one in environment(toy)["PATH"].split(":")):
        if (at / "job").exists() or (at / "room").exists():
            links = toy.parent / f"path-{n}"
            links.mkdir()
            for tool in at.iterdir():
                if tool.name not in ("job", "room"):
                    (links / tool.name).symlink_to(tool)
            at = links
        kept.append(str(at))
    return ":".join(kept)


def spawned_with_mx(toy: Path, staged: Path, path: str) -> dict[str, str]:
    """A worker spawned on a host whose claude lists this checkout's mx, `path` its PATH; the environment it was spawned in."""
    run(toy, "claim", "warm-preset")
    env = environment(toy)
    env.pop("DISPATCH_PLUGIN_DIR")
    env["PATH"] = path
    listed = json.dumps([{"id": "mx@MaxWolf-01", "scope": "user", "version": "1", "installPath": str(SKILL.parents[1])}])
    (toy.parent / "bin" / "claude").write_text(FAKE_CLAUDE.replace("CALLS", str(toy.parent / "bin" / "claude.calls")).replace(
        "esac", f"    plugin) case $2 in list) echo '{listed}' ;; update) exit 1 ;; esac ;;\nesac"))
    said = spawn(toy, staged, "warm-preset", "Work it.\n", env=env)
    waited(toy)
    assert said.returncode == 0, said.stderr
    return env


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("before", ["none", "a copy", "a copy, another first on the spawn's PATH", "a link to an older mx"])
def test_a_worker_host_finds_the_job_and_the_room_of_its_mx(toy: Path, staged: Path, before: str) -> None:
    """Another machine that asks the host for a link gets one: `job` holds it by files beside it, which a copy of it alone lacks."""
    installed, older, login = toy.parent / "home" / ".local" / "bin", toy.parent / "older" / "bin", path_without_job(toy)
    stale_job(older)
    if before.startswith("a copy"):
        stale_job(installed)
    elif before != "none":
        installed.mkdir(parents=True)
        (installed / "job").symlink_to(older / "job")
    env = spawned_with_mx(toy, staged, f"{older}:{login}" if "first" in before else login)
    assert {p.name: p.resolve() for p in installed.iterdir()} == {name: SKILL.parents[1] / "bin" / name for name in ("job", "room")}
    asked = (SKILL.parents[1] / "job" / "there.sh").read_text() + 'exec "$job" __link serve "$1"'
    link = subprocess.run(["bash", "-c", asked, "job", "agent@away.invalid"], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          env={**env, "PATH": login}, timeout=60)
    assert link.returncode == 0, link.stderr
    assert '{"hello": {}}' in link.stdout.splitlines()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_job_elsewhere_on_path_stays(toy: Path, staged: Path) -> None:
    """home-manager's `job` on the orchestrator's machine is not dispatch's to replace."""
    elsewhere = toy.parent / "nix-profile" / "bin"
    stale_job(elsewhere)
    spawned_with_mx(toy, staged, f"{elsewhere}:{path_without_job(toy)}")
    assert (elsewhere / "job").read_text() == STALE_JOB
    assert not (toy.parent / "home" / ".local" / "bin" / "job").exists()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_dispatch_ctl_runs_the_staged_job(toy: Path) -> None:
    """A `job` elsewhere on PATH may be of another version."""
    elsewhere = toy.parent / "nix-profile" / "bin"
    stale_job(elsewhere)
    waited = ctl_with_job(toy, f"{elsewhere}:{os.environ['PATH']}", "wait", "warm-preset")
    assert waited.returncode == 5, waited.stderr


@pytest.mark.starts_process
def test_dispatch_ctl_help_needs_no_repo(tmp_path: Path) -> None:
    """`dispatch --help` names `dispatch ctl --help` as dispatch-ctl's reference, and the skill
    renders it on load wherever the session is."""
    first = (SKILL / "dispatch-ctl").read_text().splitlines()[1].removeprefix("# ")
    for args in (["ctl", "--help"], ["ctl"]):
        said = forked.run([str(DISPATCH), *args], cwd=tmp_path)
        assert said.returncode == 0, said.stderr
        assert said.stdout.startswith(first), said.stdout


@pytest.mark.starts_process
@pytest.mark.parametrize(("script", "budget"), [("dispatch.py", 600), ("dispatch-ctl", 410)])
def test_each_help_states_the_interface_within_its_budget(script: str, budget: int) -> None:
    """`/mx:dispatch` loads both helps into every dispatcher's context, so each holds what a
    dispatcher acts on, in at most `budget` words as `wc -w` counts them; the mechanism is in
    comments at the code."""
    said = subprocess.run([str(SKILL / script), "--help"], capture_output=True, text=True)
    assert said.returncode == 0, said.stderr
    words = subprocess.run(["wc", "-w"], input=said.stdout, capture_output=True, text=True, check=True)
    assert int(words.stdout) <= budget, f"{script} --help is {words.stdout.strip()} words"


WHY = "a resume says why with --because: findings, comments, checks, unblocked, handoff or cut-off"


@pytest.mark.full_path
@pytest.mark.starts_process
@pytest.mark.parametrize(("options", "says"), [
    ([], WHY),
    (["--because", "first"], WHY),
    (["--because", "coments"], "--because takes first, findings, comments, checks, unblocked, handoff or cut-off"),
    (["--because", "findings", "--kind", "chore"], "--kind takes understand, make, check or pass-on"),
    (["--because", "findings", "--repo", "a", "b", "c", "d"], "a resume keeps the listed repos its spawn recorded; --repo is a spawn's"),
])
def test_a_resume_with_an_option_dispatch_ctl_refuses_is_refused_before_a_project_is_read(tmp_path: Path, options: list[str], says: str) -> None:
    refused = subprocess.run([DISPATCH, "ctl", "resume", "warm-preset", "sonnet", *options], cwd=tmp_path, capture_output=True, text=True)
    assert (refused.returncode, refused.stderr) == (1, f"dispatch: {says}\n")


# `dispatch.act`, which performs each step a command yields.


@pytest.fixture
def shell() -> Iterator[dispatch.Shell]:
    with contextlib.ExitStack() as leaving:
        yield dispatch.Shell(dispatch.CLOCK, leaving)


SPEAKS = ("sh", "-c", r"printf 'out \342\200\n'; echo err >&2; cat; exit 3")


@pytest.mark.starts_process
@pytest.mark.parametrize("out, answered, stdout, stderr", [
    ("shown", "", "out \ufffd\nin", "err\n"), ("kept", "out \ufffd\nin", "", "err\n"), ("read", "out \ufffd\nin", "", ""),
    ("both", "out \ufffd\nerr\nin", "", "")])
def test_a_commands_output_goes_where_its_step_says(
        shell: dispatch.Shell, capfd: pytest.CaptureFixture[str], out: str, answered: str, stdout: str, stderr: str) -> None:
    """The bytes are a character cut short, as a worklog's last line may end in."""
    assert dispatch.act(dispatch_steps.Run(SPEAKS, out, input="in"), shell) == (3, answered)
    said = capfd.readouterr()
    assert (said.out, said.err) == (stdout, stderr)


@pytest.mark.starts_process
def test_a_relayed_commands_lines_are_shown_and_answered_and_its_echo_comes_first(shell: dispatch.Shell, capfd: pytest.CaptureFixture[str]) -> None:
    step = dispatch_steps.run("sh", "-c", "echo out; echo err >&2; exit 1", out="relayed")
    assert dispatch.act(step, shell) == (1, "out\nerr\n")
    assert capfd.readouterr().err == "+ sh -c echo out; echo err >&2; exit 1\nout\nerr\n"


@pytest.mark.starts_process
def test_commands_run_at_once_are_answered_in_the_order_asked(shell: dispatch.Shell, tmp_path: Path) -> None:
    """The first ends only once the second has started, over a pipe that only the directory the steps name holds."""
    os.mkfifo(tmp_path / "go")
    asked = tuple(dispatch_steps.Run(("sh", "-c", line), "kept", cwd=tmp_path)
                  for line in ("test -p go && timeout 60 cat go", "echo second; test -p go && echo first >go"))
    assert dispatch.act(dispatch_steps.Together(asked), shell) == [(0, "first\n"), (0, "second\n")]


def test_the_command_that_ends_first_is_answered_while_another_still_runs(shell: dispatch.Shell, monkeypatch: pytest.MonkeyPatch) -> None:
    release = threading.Event()

    def called(command: Sequence[str], **_: object) -> subprocess.CompletedProcess:
        assert command[0] == "answers" or release.wait(60), "the first answer was held up by the second"
        return subprocess.CompletedProcess(command, 0, command[0])

    monkeypatch.setattr(dispatch.landing, "called", called)
    ended = dispatch.act(dispatch_steps.AsTheyEnd(tuple(dispatch_steps.Run((one,), "both") for one in ("is off", "answers"))), shell)
    assert next(ended) == (1, (0, "answers"))
    release.set()
    assert list(ended) == [(0, (0, "is off"))]


@pytest.mark.starts_process
def test_what_steps_and_their_commands_print_aside_goes_to_stderr_and_stdout_is_back_after(
        shell: dispatch.Shell, capfd: pytest.CaptureFixture[str]) -> None:
    def aside() -> dispatch_steps.Steps[int]:
        yield dispatch_steps.Print("printed")
        yield dispatch_steps.Run(("echo", "ran"))
        return 5

    assert dispatch.act(dispatch_steps.OnStderr(aside()), shell) == 5
    dispatch.act(dispatch_steps.Print("after"), shell)
    assert sorted(capfd.readouterr().err.split()) == ["printed", "ran"]


def test_a_file_step_makes_its_directory_and_an_edit_of_none_starts_from_nothing(shell: dispatch.Shell, tmp_path: Path) -> None:
    runs = tmp_path / "dispatch" / "runs"
    assert dispatch.act(dispatch_steps.Read(runs), shell) is None and not dispatch.act(dispatch_steps.IsFile(runs), shell)
    dispatch.act(dispatch_steps.Edit(runs, lambda text: f"{text}one\n"), shell)
    dispatch.act(dispatch_steps.Edit(runs, lambda text: f"{text}two\n"), shell)
    assert dispatch.act(dispatch_steps.Read(runs), shell) == "one\ntwo\n"
    dispatch.act(dispatch_steps.Write(tmp_path / "prompts" / "main" / "p.md", "Work it.\n"), shell)
    assert (tmp_path / "prompts" / "main" / "p.md").read_text() == "Work it.\n"


def test_the_time_of_a_step_is_the_clocks_in_utc(shell: dispatch.Shell, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shell.clock, "now", lambda: 86400.5)
    assert dispatch.act(dispatch_steps.Now(), shell) == "1970-01-02T00:00:00+00:00"


def test_a_terminal_answers_its_size_and_a_file_none(shell: dispatch.Shell, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ours, theirs = pty.openpty()
    with open(ours, "rb"), open(theirs, "w") as screen, open(tmp_path / "out", "w") as file:
        fcntl.ioctl(theirs, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 90, 0, 0))
        monkeypatch.setattr("sys.stdout", screen)
        assert dispatch.act(dispatch_steps.Terminal(), shell) == (90, 24)
        monkeypatch.setattr("sys.stdout", file)
        assert dispatch.act(dispatch_steps.Terminal(), shell) is None


def test_a_terminal_that_does_not_say_its_size_is_one_of_size_0(shell: dispatch.Shell, monkeypatch: pytest.MonkeyPatch) -> None:
    ours, theirs = pty.openpty()
    with open(ours, "rb"), open(theirs, "w") as screen:
        monkeypatch.setattr("sys.stdout", screen)
        monkeypatch.setattr(os, "get_terminal_size", lambda _: (_ for _ in ()).throw(OSError("not a typewriter")))
        assert dispatch.act(dispatch_steps.Terminal(), shell) == (0, 0)


def test_a_wait_on_a_slot_is_said_and_ends_that_long_after_it_began(capsys: pytest.CaptureFixture[str]) -> None:
    waits = []

    class Stopped(dispatch.Clock):
        def now(self) -> float:
            return 1000

        def wait_until(self, deadline: float, stop: threading.Event | None = None, what: str = "") -> bool:
            waits.append((deadline, what, capsys.readouterr().err))
            return False

    dispatch.act(dispatch_steps.Wait(60, "slot", "no slot free"), dispatch.Shell(Stopped(), contextlib.ExitStack()))
    assert waits == [(1060, "slot", "dispatch: no slot free\n")]


@pytest.mark.parametrize(("refuses", "answered"), [(None, True), ("could not make repos/dispatch/toy.git on ada@lamp: disk full", False)])
def test_a_bare_repo_a_host_does_not_make_is_answered_as_missing_with_the_reason_said(
        shell: dispatch.Shell, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path, refuses: str | None, answered: bool) -> None:
    def ran(step: str, *_: object) -> str:
        if refuses:
            raise SystemExit(refuses)
        return ""

    monkeypatch.setattr(dispatch.on_host, "ran", ran)
    assert dispatch.act(dispatch_steps.BareRepo("ada@lamp", tmp_path, "repos/dispatch/toy.git"), shell) is answered
    assert ("disk full" in capsys.readouterr().err) is not answered


def test_a_stamp_is_of_what_dispatch_stages_and_a_setup_line_is_no_part_of_it(shell: dispatch.Shell) -> None:
    """Every scratch dir whose stamp matches keeps the setup it was given."""
    stamp, files = dispatch.act(dispatch_steps.Staged(""), shell)
    again, given = dispatch.act(dispatch_steps.Staged("make it"), shell)
    assert again == stamp and given[:-1] == files
    assert (given[-1].name, given[-1].read_text()) == ("setup", "make it\n")


def test_a_stamp_moves_with_what_the_adapters_say_and_not_with_when_they_were_written(shell: dispatch.Shell, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(dispatch, "ADAPTERS", tmp_path)
    (tmp_path / "unattended.py").write_text("one version\n")
    before, _ = dispatch.act(dispatch_steps.Staged(""), shell)
    os.utime(tmp_path / "unattended.py", (0, 0))
    assert dispatch.act(dispatch_steps.Staged(""), shell)[0] == before
    (tmp_path / "unattended.py").write_text("the next\n")
    after, _ = dispatch.act(dispatch_steps.Staged(""), shell)
    assert after != before


def test_a_command_reads_its_message_and_works_from_the_directory_it_enters(
        shell: dispatch.Shell, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / "lamp").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.stdin", io.StringIO("Work it.\n"))
    dispatch.act(dispatch_steps.Enter(tmp_path / "lamp"), shell)
    assert Path.cwd() == tmp_path / "lamp"
    assert dispatch.act(dispatch_steps.Stdin(), shell) == "Work it.\n"


def test_a_history_is_of_the_repo_its_step_names_and_not_of_the_directory_the_command_is_in(shell: dispatch.Shell, tmp_path: Path) -> None:
    assert dispatch.act(dispatch_steps.HistoryOf(tmp_path / "Backend"), shell).top == tmp_path / "Backend"


@pytest.mark.starts_process
def test_a_refusal_of_the_tracker_is_no_answer_and_is_said_unless_quiet(
        shell: dispatch.Shell, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    git(tmp_path, "init", "-q", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    assert dispatch.act(dispatch_steps.Tracker(("data", "warm-preset"), quiet=True), shell) is None
    assert capsys.readouterr().err == ""
    assert dispatch.act(dispatch_steps.Tracker(("set", "warm-preset", "status=done"), write=True), shell) is None
    echoed, *refused = capsys.readouterr().err.splitlines()
    assert echoed.endswith("tracker.py set warm-preset status=done") and refused


def test_a_step_that_becomes_a_command_is_replaced_by_it_without_the_variable_named(shell: dispatch.Shell, monkeypatch: pytest.MonkeyPatch) -> None:
    became = []
    monkeypatch.setenv("TMUX", "/tmp/tmux")
    monkeypatch.setattr(os, "execvp", lambda *command: became.append((*command, "TMUX" in os.environ)))
    dispatch.act(dispatch_steps.Become(("ssh", "agent@far")), shell)
    dispatch.act(dispatch_steps.Become(("tmux", "attach"), without="TMUX"), shell)
    assert became == [("ssh", ("ssh", "agent@far"), True), ("tmux", ("tmux", "attach"), False)]


@pytest.mark.parametrize("ends, code, says", [
    (dispatch_steps.Died("no host"), 1, "dispatch: no host\n"), (dispatch_steps.Died(), 1, ""), (KeyboardInterrupt(), 130, "")])
def test_a_command_that_stops_says_why_once_and_a_ctrl_c_ends_as_a_shell_reports_one(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], ends: BaseException, code: int, says: str) -> None:
    def stops(args: list[str], caller: dispatch_steps.Caller) -> dispatch_steps.Steps[int]:
        assert caller.me == HERE and caller.skill == SKILL
        yield dispatch_steps.Installed("sh")
        raise ends

    monkeypatch.setitem(dispatch_steps.COMMANDS, "ps", stops)
    assert (dispatch.main(["ps"]), capsys.readouterr().err) == (code, says)


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_remote_spawn_runs_the_runner_it_was_given(toy: Path, staged: Path) -> None:
    """DISPATCH_RUNNER set on the orchestrator reaches a remote host and is the one its worker runs.
    It is renamed after the ticket whatever its own name: this one is called `manifest`, the file
    on the host that records every run. Given relative to a subdirectory the spawn runs in, which
    dispatch leaves for the repo's root before it reads anything."""
    (toy / "docs").mkdir()
    (toy.parent / "runners").mkdir()
    (toy.parent / "runners" / "manifest").write_text(RUNNER.replace("stub: built", "replacement: built"))
    remote, env = fake_remote(toy, DISPATCH_RUNNER="../../runners/manifest")
    run(toy, "claim", "warm-preset")

    said = spawn(toy, staged, "warm-preset", "Work it.\n", host="agent@far", env=env, cwd=toy / "docs")

    assert said.returncode == 0, said.stdout + said.stderr
    state = remote / ".local" / "state" / "dispatch" / "lamp-main"
    waited(toy, state)
    (log,) = state.glob("dispatch-lamp-warm-preset-*.log")
    assert "replacement: built warm-preset" in log.read_text()
    record = (state / "manifest").read_text().split("\t")
    assert record[0] == "dispatch-lamp-warm-preset", record
    assert record[3] == f"{state}/runner-warm-preset", record


@pytest.mark.starts_process
@pytest.mark.full_path
def test_push_brings_both_repos_tips_to_the_host_a_run_is_on(toy: Path, staged: Path) -> None:
    """What a worker resumed to rebase is rebasing onto: this branch's tip in each repo, on its host."""
    remote, env = fake_remote(toy)
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n", host="agent@far", env=env).returncode == 0
    waited(toy, remote / ".local" / "state" / "dispatch" / "lamp-main")
    for at in (toy, toy / "agent"):
        (at / "moved.md").write_text("the branch moved\n")
        git(at, "add", "moved.md")
        git(at, "commit", "-q", "-m", "the branch moved")

    pushed = forked.run([str(staged), "push"], cwd=toy, env=env, timeout=120)

    assert pushed.returncode == 0, pushed.stderr
    bare = remote / "repos" / "dispatch"
    assert git(bare / "lamp.git", "rev-parse", "main") == git(toy, "rev-parse", "main")
    assert git(bare / "lamp-agent.git", "rev-parse", "main") == git(toy / "agent", "rev-parse", "main")


@pytest.mark.starts_process
@pytest.mark.full_path
def test_push_takes_a_ticket_branch_moved_here_into_the_worktree_of_its_ended_run(toy: Path, staged: Path) -> None:
    """A file left uncommitted in one repo's worktree keeps that one as it was."""
    env, worktree = built_on_host(toy, staged, "agent@far")
    assert dispatched(toy, staged, env, "fetch", "warm-preset").returncode == 0
    for at in (toy, toy / "agent"):
        git(at, "switch", "-q", "ticket/warm-preset")
        (at / "moved.md").write_text("moved here\n")
        git(at, "add", "moved.md")
        git(at, "commit", "-q", "-m", "moved here")
        git(at, "switch", "-q", "main")
    report = worktree / "agent" / "show" / "warm-preset" / "report.md"
    committed = report.read_text()
    report.write_text("half written\n")

    refused = dispatched(toy, staged, env, "push")

    assert refused.returncode == 1
    assert "pushing ticket/warm-preset of the agent repo to agent@far failed: Working directory has unstaged changes" in refused.stderr, refused.stderr
    assert (worktree / "moved.md").read_text() == "moved here\n" and git(worktree, "status", "--porcelain", "-uno") == ""
    assert report.read_text() == "half written\n" and not (worktree / "agent" / "moved.md").exists()

    report.write_text(committed)
    again = dispatched(toy, staged, env, "push")
    assert again.returncode == 0, again.stderr
    assert (worktree / "agent" / "moved.md").read_text() == "moved here\n"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_push_runs_no_pre_push_hook_of_the_repo_it_pushes_from(toy: Path, staged: Path) -> None:
    """A repo's pre-push hook acts on its pushes to its real remotes: the knowledge-base's publishes a site."""
    remote, env = fake_remote(toy)
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n", host="agent@far", env=env).returncode == 0
    waited(toy, remote / ".local" / "state" / "dispatch" / "lamp-main")
    ran = toy.parent / "pre-push-ran"
    hook = toy / ".git" / "hooks" / "pre-push"
    hook.write_text(f"#!/bin/sh\ntouch {ran}\n")
    hook.chmod(0o755)
    (toy / "moved.md").write_text("the branch moved\n")
    git(toy, "add", "moved.md")
    git(toy, "commit", "-q", "-m", "the branch moved")

    pushed = forked.run([str(staged), "push"], cwd=toy, env=env, timeout=120)

    assert pushed.returncode == 0, pushed.stderr
    assert git(remote / "repos" / "dispatch" / "lamp.git", "rev-parse", "main") == git(toy, "rev-parse", "main")
    assert not ran.exists(), "dispatch push ran the repo's pre-push hook"


def really_run(toy: Path, staged: Path, harness: str, stub: str) -> dict[str, str]:
    """The environment of a spawn that runs the shipped runner in place of the stub, its attempts on the shell line
    `stub` as `harness`'s program. The runner signals `ran` past its status line as the stub does. The agy here runs the
    hooks its worker's config registers for a conversation's start, as agy does in print mode, before `stub`."""
    (staged.parent / "run-worker.sh").write_text(
        (SKILL / "run-worker.sh").read_text() + 'tmux -S "$JOB_TMUX_SOCKET" wait-for -S ran\n')
    env = environment(toy)
    program = toy.parent / "real" / harness
    program.parent.mkdir()
    if harness == "agy":
        (toy.parent / "home" / "HOST.md").write_text("---\nisolated: true\n---\n")
        stub_file = program.with_name("agy-stub")
        stub_file.write_text("#!/usr/bin/env bash\ncat > /dev/null\n"
                             "jq -r '.[].PreInvocation[]?.command' ~/.gemini/config/hooks.json | while read -r hook; do\n"
                             "  echo '{\"conversationId\": \"conv-new\", \"rootConversationId\": \"conv-new\"}' | sh -c \"$hook\"\n"
                             "  echo '{\"conversationId\": \"a-subagents\", \"rootConversationId\": \"conv-new\"}' | sh -c \"$hook\"\n"
                             "done\n" + stub)
        stub_file.chmod(0o755)
        program.write_text(AGY.replace("STUB", str(stub_file)))
    else:
        program.write_text('#!/usr/bin/env bash\ncase " $* " in *" -p "*) ;; *) exit 0 ;; esac\n'
                           + stub + '\necho \'{"type": "result", "subtype": "success"}\'\n')
    program.chmod(0o755)
    return {**env, "PATH": f"{program.parent}:{env['PATH']}"}


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("harness", ["claude", "agy"])
def test_a_workers_bare_kill_server_leaves_the_server_it_runs_under_up(toy: Path, staged: Path, harness: str) -> None:
    """A worker's `tmux kill-server` once took down its host's default server and every worker on it.
    The one here names no socket, and runs from the real runner's attempt; its own session, another
    worker's and the job it started where `job` is told to stay up, on the server the user attaches to.
    Where a guard keeps the server up, the run's next attempt meets the sessions of the one before, hence `$$` in their names.
    Each server is killed once its pane runs: a pane still being forked has no terminal yet to be hung up with."""
    run(toy, "claim", "warm-preset")
    killed = toy.parent / "killed"
    env = really_run(
        toy, staged, harness,
        'tmux -S "$JOB_TMUX_SOCKET" new-session -d -s job-build "exec sleep 600"\n'
        f'tmux new-session -d -s its-own-$$ "tmux wait-for -S up; exec sleep 600"; tmux wait-for up; server=$(tmux display-message -p "#{{pid}}")\n'
        f'tmux kill-server > "{killed}" 2>&1; echo $? >> "{killed}"; grep -qx 0 "{killed}" && tail -s 0.1 --pid="$server" -f /dev/null\n'
        'tmux new-session -d -s left-behind-$$ "tmux wait-for -S up; exec sleep 600"; tmux wait-for up\n')
    subprocess.run(["tmux", "new-session", "-d", "-s", "another-worker", "exec sleep 600"], env=env, check=True)
    spawned = spawn(toy, staged, "warm-preset", "Work it.\n", env=env, model=MODELS[harness])
    assert spawned.returncode == 0, spawned.stderr
    waited(toy)

    said = killed.read_text()
    assert said.split()[-1] == "0" or "tmux guard" in said, "the worker's kill-server found a server to kill, or max's guard kept it: " + said
    sessions = subprocess.run(["tmux", "list-sessions", "-F", "#{session_name}"], capture_output=True, text=True, env=env)
    assert sorted(sessions.stdout.split()) == ["another-worker", "dispatch-lamp-warm-preset", "job-build"], sessions.stderr
    (own,) = tmux_dir(toy).glob("dispatch-*")
    left = subprocess.run(["tmux", "list-sessions"], capture_output=True, text=True, env={**env, "TMUX_TMPDIR": str(own)})
    assert left.returncode == 1, "the worker's own server went with its run: " + left.stdout


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("harness", ["claude", "agy"])
def test_a_resume_continues_the_conversation_of_a_run_whose_runner_died_without_a_status_line(
        toy: Path, staged: Path, harness: str) -> None:
    """A killed tmux server took four workers' runners with it, and each conversation had to be
    continued by hand from its transcript's file name. agy names a new conversation itself."""
    run(toy, "claim", "warm-preset")
    calls = toy.parent / "calls"
    env = really_run(
        toy, staged, harness, 'while [ $# -gt 0 ]; do case $1 in\n'
        f'  --resume | --conversation) echo "resumed $2" >> "{calls}"; break ;;\n'
        '  --session-id) started=$2 ;;\n'
        'esac; shift; done\n'
        f'[ $# -gt 0 ] || {{ echo "started ${{started:-conv-new}}" >> "{calls}"; tmux -S "$JOB_TMUX_SOCKET" wait-for -S ran; exec sleep 600; }}\n')
    spawned = spawn(toy, staged, "warm-preset", "Work it.\n", env=env, model=MODELS[harness])
    assert spawned.returncode == 0, spawned.stderr
    ended(toy, lambda: calls.exists() or None)
    runner = subprocess.run(["pgrep", "-f", f"^bash {toy.parent}.*/run-worker.sh "], capture_output=True, text=True, check=True)
    os.killpg(int(runner.stdout.split()[0]), signal.SIGKILL)  # the worker in it, as the killed server took both
    assert " gone  " in dispatched(toy, staged, env, "ctl", "probe").stdout

    resumed = dispatched(toy, staged, env, "ctl", "resume", "warm-preset", MODELS[harness], "--because", "comments", message=("warm-preset", "continue\n"))

    assert resumed.returncode == 0, resumed.stderr
    waited(toy)
    started, first, *_ = (line.split() for line in calls.read_text().splitlines())
    assert first == ["resumed", started[1]]


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_resume_given_no_runner_runs_the_one_the_run_was_spawned_on(toy: Path, staged: Path) -> None:
    """A resume hands the worker its old session id, which only the harness that made it knows."""
    replacement = toy.parent / "replacement.sh"
    replacement.write_text(RUNNER.replace("printf 'stub: built %s\\n' \"$slug\"", "printf 'replacement: built %s at %s\\n' \"$slug\" \"${DISPATCH_EFFORT:-unset}\""))
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n",
                 env=environment(toy, DISPATCH_RUNNER=str(replacement))).returncode == 0
    state = waited(toy).parent
    before = set(state.glob("*.log"))

    forked.run([str(staged), "prompt", "warm-preset"], cwd=toy, input="continue\n", check=True, env=environment(toy))
    resumed = forked.run([str(staged), "ctl", "--host", HERE, "resume", "warm-preset", "sonnet", "--because", "comments", "--effort", "low"],
                         cwd=toy, env=environment(toy))
    assert resumed.returncode == 0, resumed.stderr
    assert "effort=low" in resumed.stdout, resumed.stdout
    (log,) = set(state.glob("*.log")) - before
    ended(toy, lambda: True if "at low" in log.read_text() else None)
    assert "replacement: built warm-preset at low" in log.read_text(), "a resume takes --effort as a spawn does"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_push_that_a_host_refuses_for_one_repo_names_it_and_brings_the_other_there(toy: Path, staged: Path) -> None:
    """`dispatch push`'s exit 1: a host refused (named); the rest have it. The agent repo's bare
    repo on the host refuses every push, as a full disk or a hook there would."""
    remote, env = fake_remote(toy)
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n", host="agent@far", env=env).returncode == 0
    waited(toy, remote / ".local" / "state" / "dispatch" / "lamp-main")
    bare = remote / "repos" / "dispatch"
    hook = bare / "lamp-agent.git" / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho 'refused: the disk is full' >&2\nexit 1\n")
    hook.chmod(0o755)
    for at in (toy, toy / "agent"):
        (at / "moved.md").write_text("the branch moved\n")
        git(at, "add", "moved.md")
        git(at, "commit", "-q", "-m", "the branch moved")

    pushed = forked.run([str(staged), "push"], cwd=toy, env=env, timeout=120)

    assert pushed.returncode == 1, pushed.stderr
    assert "pushing main of the agent repo to agent@far failed: pre-receive hook declined" in pushed.stderr, pushed.stderr
    assert "refused: the disk is full" in pushed.stderr, "the host's own lines reach the orchestrator"
    assert "of the code repo" not in pushed.stderr, pushed.stderr
    assert git(bare / "lamp.git", "rev-parse", "main") == git(toy, "rev-parse", "main")
    assert git(bare / "lamp-agent.git", "rev-parse", "main") != git(toy / "agent", "rev-parse", "main")


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_spawn_on_a_host_whose_worker_checked_out_the_base_says_the_push_was_refused_for_it(
        toy: Path, staged: Path) -> None:
    """A worker on the host made a worktree of the bare code repo on `main` for a baseline run;
    the next spawn there finds `main` moved and its push refused, and says why, not that the
    host lacks `main`."""
    remote, env = fake_remote(toy)
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n", host="agent@far", env=env).returncode == 0
    waited(toy, remote / ".local" / "state" / "dispatch" / "lamp-main")
    git(remote / "repos" / "dispatch" / "lamp.git", "worktree", "add", "-q", str(remote / "baseline"), "main")
    agent = toy / "agent"
    ticket(agent / "tickets", "cool-preset", parent="lamp-ui")
    git(agent, "add", "tickets/cool-preset.md")
    git(agent, "commit", "-q", "-m", "cool-preset")
    run(toy, "claim", "cool-preset")
    git(toy, "commit", "-q", "--allow-empty", "-m", "the branch moved")

    said = spawn(toy, staged, "cool-preset", "Work it.\n", host="agent@far", env=env)

    assert said.returncode != 0
    assert "pushing main of the code repo to agent@far failed: branch is currently checked out" in said.stderr, said.stderr
    assert "has no main" not in said.stderr, said.stderr


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_fetch_whose_branch_one_of_the_hosts_repos_lacks_names_that_repo(toy: Path, staged: Path) -> None:
    """`dispatch fetch`'s exit 1: a branch did not come (named). The agent repo's ticket branch is
    gone from the host, as a cleanup run there by hand would leave it."""
    env, worktree = built_on_host(toy, staged, "agent@far")
    git(worktree.parent / "lamp-agent.git", "worktree", "remove", "--force", str(worktree / "agent"))
    git(worktree.parent / "lamp-agent.git", "branch", "-D", "ticket/warm-preset")

    fetched = forked.run([str(staged), "fetch", "warm-preset"], cwd=toy, env=env)

    assert fetched.returncode == 1, fetched.stderr
    assert f"fetching ticket/warm-preset from agent@far into {toy / 'agent'} failed" in fetched.stderr, fetched.stderr
    unmoved = subprocess.run(["git", "-C", str(toy), "rev-parse", "-q", "--verify", "refs/remotes/agent-far/ticket/warm-preset"],
                             capture_output=True, env=HERMETIC_GIT)
    assert unmoved.returncode == 1, "the code repo's fetch, which came, is put back with the one that did not"


def dispatched(toy: Path, staged: Path, env: dict[str, str], *args: str, message: tuple[str, str] | None = None
               ) -> subprocess.CompletedProcess:
    """`dispatch <args>` from the toy, the staged copy, in `env`; `message`, a slug and its text,
    first stored as that ticket's next round's (`dispatch prompt`)."""
    if message:
        forked.run([str(staged), "prompt", message[0]], cwd=toy, input=message[1], check=True, env=env)
    return forked.run([str(staged), *args], cwd=toy, env=env)


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_fetch_brings_a_workers_rebase_and_moves_no_branch_that_would_drop_a_commit_made_here(
        toy: Path, staged: Path) -> None:
    """The retro's A28: a fetch moves a local ticket branch to the host's tip wherever nothing was
    committed here since the last fetch, so a worker's rebase comes through, and leaves one alone
    that the host's tip is behind. One that would drop a commit made here names it and moves no
    branch, in any repo, and says the same at the next fetch, naming none of the host's own
    commits it rebased away; so does one whose branch is out in a worktree here, and one git will
    not move, every branch and ref put back."""
    env, worktree = built_on_host(toy, staged, "agent@far")
    assert dispatched(toy, staged, env, "fetch", "warm-preset").returncode == 0
    for at in (worktree, worktree / "agent"):
        git(at, "commit", "-q", "--amend", "-m", "warm-preset: rebased")
    # A branch git will not move, its ref held by another writer, puts every one back as it was.
    refs = {at: [git(at, "rev-parse", ref) for ref in ("ticket/warm-preset", "refs/remotes/agent-far/ticket/warm-preset")]
            for at in (toy, toy / "agent")}
    lock = toy / "agent" / ".git" / "refs" / "heads" / "ticket" / "warm-preset.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.touch()
    stuck = dispatched(toy, staged, env, "fetch", "warm-preset")
    lock.unlink()
    assert stuck.returncode == 1
    assert "every branch and ref is back where it was" in stuck.stderr, stuck.stderr
    assert {at: [git(at, "rev-parse", ref) for ref in ("ticket/warm-preset", "refs/remotes/agent-far/ticket/warm-preset")]
            for at in refs} == refs
    rebased = dispatched(toy, staged, env, "fetch", "warm-preset")
    assert rebased.returncode == 0, rebased.stderr
    for here, there in ((toy, worktree), (toy / "agent", worktree / "agent")):
        assert git(here, "rev-parse", "ticket/warm-preset") == git(there, "rev-parse", "HEAD"), here

    _, mine = built_on(toy, "ticket/warm-preset", "", "mine.txt")
    ahead = dispatched(toy, staged, env, "fetch", "warm-preset")
    assert ahead.returncode == 0, ahead.stderr
    assert git(toy, "rev-parse", "ticket/warm-preset").strip() == mine, "the host had nothing new"
    assert f"ticket/warm-preset in {toy} is ahead of agent@far's" in ahead.stderr, "a resumed worker would not see it"
    for at in (worktree, worktree / "agent"):
        git(at, "commit", "-q", "--amend", "-m", "warm-preset: rebased again")
    held = {at: git(at, "rev-parse", "ticket/warm-preset") for at in (toy, toy / "agent")}
    for _ in ("refused", "refused again"):
        refused = dispatched(toy, staged, env, "fetch", "warm-preset")
        assert refused.returncode == 1
        assert f"in {toy}, whose branch on agent@far is at" in refused.stderr, refused.stderr
        assert "ticket/warm-preset: mine.txt" in refused.stderr, refused.stderr
        assert "warm-preset: rebased\n" not in refused.stderr, refused.stderr
        assert {at: git(at, "rev-parse", "ticket/warm-preset") for at in held} == held

    # A branch out in a worktree here is refused before any ref has moved, the code repo's included.
    marked = git(toy, "rev-parse", "refs/remotes/agent-far/ticket/warm-preset")
    git(toy / "agent", "worktree", "add", "-q", str(toy.parent / "agent-out"), "ticket/warm-preset")
    out = dispatched(toy, staged, env, "fetch", "warm-preset")
    assert out.returncode == 1
    assert "ticket/warm-preset is out in a worktree of" in out.stderr, out.stderr
    assert git(toy, "rev-parse", "refs/remotes/agent-far/ticket/warm-preset") == marked


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_host_whose_home_is_locked_probes_each_run_locked_and_takes_no_round_until_unlocked(
        toy: Path, staged: Path) -> None:
    """xmg19 after a boot: its encrypted /home stays locked until `hosts unlock xmg19`, and a login
    lands in `/` with no home. Each run the record names there probes as `locked`, naming that
    command; a resume is refused in the same words before anything is written there. Unlocked, the
    run reads as it did before."""
    remote, env = fake_remote(toy)
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n", host="agent@far", env=env).returncode == 0
    waited(toy, remote / ".local" / "state" / "dispatch" / "lamp-main")
    unlocked = remote.rename(remote.with_name("unlocked"))

    probed = dispatched(toy, staged, env, "ctl", "probe")
    assert probed.returncode == 0, probed.stderr
    assert probed.stdout.startswith("agent@far  dispatch-lamp-warm-preset locked  ("), probed.stdout
    assert len(probed.stdout.splitlines()) == 1, "locked, and not gone besides: " + probed.stdout
    assert "`hosts unlock far`" in probed.stdout, probed.stdout
    resumed = dispatched(toy, staged, env, "ctl", "resume", "warm-preset", "sonnet", "--because", "comments", message=("warm-preset", "continue\n"))
    assert resumed.returncode == 1
    assert "`hosts unlock far`" in resumed.stderr, resumed.stderr
    assert not remote.exists(), "a locked host is written nothing"

    unlocked.rename(remote)
    probed = dispatched(toy, staged, env, "ctl", "probe")
    assert probed.stdout.startswith("agent@far  dispatch-lamp-warm-preset exited  "), probed.stdout


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_host_that_lost_its_home_probes_each_run_it_held_gone_until_a_cleanup_forgets_it(
        toy: Path, staged: Path) -> None:
    """The host's home emptied between a spawn and a probe, as a host reinstalled or lost outright
    leaves it: the run the record names there probes as `gone`, so the skill's way with a run that is
    gone applies. It still does once a resume, which starts nothing, has staged the scratch dir again
    with no run in it, as the resume after xmg19's reset did; and the cleanup that way runs forgets
    it."""
    remote, env = fake_remote(toy)
    run(toy, "claim", "warm-preset")
    assert spawn(toy, staged, "warm-preset", "Work it.\n", host="agent@far", env=env).returncode == 0
    waited(toy, remote / ".local" / "state" / "dispatch" / "lamp-main")
    shutil.rmtree(remote)
    remote.mkdir()

    for _ in ("lost", "staged again"):
        probed = dispatched(toy, staged, env, "ctl", "probe")
        assert probed.returncode == 0, probed.stderr
        assert probed.stdout.startswith("agent@far  dispatch-lamp-warm-preset gone  ("), probed.stdout + probed.stderr
        assert len(probed.stdout.splitlines()) == 1, probed.stdout
        resumed = dispatched(toy, staged, env, "ctl", "resume", "warm-preset", "sonnet", "--because", "comments", message=("warm-preset", "continue\n"))
        assert resumed.returncode == 1, "a run gone with its host's home is resumed nowhere"
        assert not (remote / "repos" / "dispatch" / "lamp-warm-preset").exists()
        assert not (remote / ".local" / "state" / "dispatch" / "lamp-main" / "manifest").exists()

    cleaned = dispatched(toy, staged, env, "ctl", "cleanup", "warm-preset")
    assert cleaned.returncode == 0, cleaned.stderr
    assert "no run recorded for main" in dispatched(toy, staged, env, "ctl", "probe").stderr


# A second round in every repo of a listed ticket: the commit each worktree was on when it started,
# a line per repo in `<run>.heads`, then a commit of its own on each.
ROUND_TWO = RUNNER.replace("printf 'stub: built", """git() { command git -c user.email=stub@toy -c user.name=stub -c commit.gpgsign=false "$@"; }
for at in . agent Backend "../jarvis-$slug"; do
    git -C "$at" rev-parse HEAD >> "$state/$run_id.heads"
    printf 'round two\\n' > "$at/two.txt"
    git -C "$at" add two.txt
    git -C "$at" commit -q -m "$slug: round two"
done
printf 'stub: built""")


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_respawn_onto_a_host_whose_branch_has_moved_past_this_machines_starts_no_worker(
        toy: Path, staged: Path) -> None:
    """The spawn's push of the ticket branches is never forced (A7): a host holding a commit this
    machine never fetched refuses it, and the respawn stops, naming the fetch, rather than starting
    a worker on a branch that is not this machine's. The host's commit stays."""
    env, worktree = built_on_host(toy, staged, "agent@far")
    assert dispatched(toy, staged, env, "fetch", "warm-preset").returncode == 0
    _, unfetched = built_on(worktree, "ticket/warm-preset", "", "later.txt")
    manifest = toy.parent / "remote" / ".local" / "state" / "dispatch" / "lamp-main" / "manifest"
    runs = manifest.read_text()

    said = spawn(toy, staged, "warm-preset", "Work it.\n", host="agent@far", env=env)

    assert said.returncode == 1
    assert "pushing ticket/warm-preset of the code repo to agent@far failed: " in said.stderr, said.stderr
    assert "`dispatch fetch warm-preset` first" in said.stderr, said.stderr
    assert manifest.read_text() == runs, "no run started"
    assert git(worktree, "rev-parse", "HEAD").strip() == unfetched


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("respawn", ["on the host that lost its home", "on another host"])
def test_a_respawn_starts_the_worker_on_the_tickets_branches_here_in_every_repo(
        toy: Path, staged: Path, respawn: str) -> None:
    """The ticket branches here are the truth and a host holds a cache of them. A round built on
    agent@far and fetched, with a commit of the orchestrator's on it here; then either far's home
    is emptied, its run read `gone` and cleaned up as the skill does with one, or the ticket moves to
    another host, as one did when agent@pc's login expired mid-wave. The respawn starts the worker on
    this machine's tips in the code, agent and listed repos, and the fetch after its round moves
    each branch to the host's tip, every commit made before it kept, even where the worker rewrote
    the one the spawn carried there."""
    repos = staged_listed(toy)
    (staged.parent / "run-worker.sh").write_text(BUILDING_LISTED)
    remote, env = fake_remote(toy)
    assert spawn(toy, staged, "warm-preset", "Work it.\n", host="agent@far", env=env).returncode == 0
    waited(toy, remote / ".local" / "state" / "dispatch" / "lamp-main")
    assert dispatched(toy, staged, env, "fetch", "warm-preset").returncode == 0
    built_on(toy, "ticket/warm-preset", "", "orchestrator.txt")
    tops = (toy, toy / "agent", repos["Backend"], repos["jarvis"])
    tips = [git(top, "rev-parse", "ticket/warm-preset").strip() for top in tops]

    host = "agent@far"
    close_session = ["tmux", "kill-session", "-t", f"={WORKER_SESSION}:"]
    if respawn == "on another host":
        host, remote = "agent@near", toy.parent / "near"
        remote.mkdir()
        # The two fake hosts share this check's tmux server, and near has no session of far's.
        subprocess.run(close_session, env=env, check=True)
        env = {**env, "REMOTE_HOME": str(remote)}
    else:
        shutil.rmtree(remote)
        remote.mkdir()
        assert " gone  " in dispatched(toy, staged, env, "ctl", "probe").stdout
        assert dispatched(toy, staged, env, "ctl", "cleanup", "warm-preset").returncode == 0
        # The record of the session went with the home, so it is nobody's until the user closes it.
        assert sessions_on(env) == [WORKER_SESSION]
        refused = spawn(toy, staged, "warm-preset", "Work it.\n", host=host, env=env)
        assert f"a tmux session named {WORKER_SESSION} is up" in refused.stderr, refused.stderr
        subprocess.run(close_session, env=env, check=True)
    (staged.parent / "run-worker.sh").write_text(ROUND_TWO)
    said = spawn(toy, staged, "warm-preset", "Work it.\n", host=host, env=env)
    assert said.returncode == 0, said.stdout + said.stderr
    waited(toy, remote / ".local" / "state" / "dispatch" / "lamp-main")
    (heads,) = (remote / ".local" / "state" / "dispatch" / "lamp-main").glob("*.heads")
    assert heads.read_text().split() == tips

    # The worker folds its round into the orchestrator's commit, which the spawn carried there.
    there = remote / "repos" / "dispatch" / "lamp-warm-preset"
    git(there, "reset", "-q", "--soft", "HEAD~2")
    git(there, "commit", "-q", "-m", "warm-preset: round two, over the orchestrator's")
    fetched = dispatched(toy, staged, env, "fetch", "warm-preset")
    assert fetched.returncode == 0, fetched.stderr
    assert git(toy, "rev-parse", "ticket/warm-preset") == git(there, "rev-parse", "HEAD")
    assert {"orchestrator.txt", "two.txt"} <= set(git(toy, "ls-tree", "--name-only", "ticket/warm-preset").split())
    for top, tip in zip(tops[1:], tips[1:]):
        assert git(top, "log", "-1", "--format=%s", "ticket/warm-preset").strip() == "warm-preset: round two", top
        assert git(top, "rev-parse", "ticket/warm-preset~1").strip() == tip, top


# A word as the shells read it: any text a C string holds, and the words the two read apart or treat
# as syntax, drawn often enough that every run meets them.
SHELL_WORD = st.one_of(
    st.text(st.characters(exclude_characters="\0", codec="utf-8")),
    st.sampled_from(["", "=", "=ls", "=tmux", "~", "~/x", "a b", "$HOME", "*", "!x", "^x", "#x",
                     "{a,b}", "x\ny", "'", '"', "\\", ";", "&&", "=dispatch-lamp-warm-preset:"]),
)


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("shell", ["bash", "zsh"])
@given(words=st.lists(SHELL_WORD, min_size=1, max_size=6))
@settings(max_examples=60, deadline=None)
@example(words=["tmux", "attach", "-t", "=dispatch-lamp-warm-preset:"])
def test_a_remote_line_reaches_the_command_as_the_words_sent(shell: str, words: list[str]) -> None:
    """`remote_line`: each word is quoted for the remote login shell, which may be bash or zsh, so
    an empty one, one with a space and one zsh reads as a command's path (`=ls`) all arrive whole."""
    login = shutil.which(shell)
    if login is None:
        pytest.skip(f"no {shell} here, so no remote line is read as {shell} reads it, here or in the fake ssh")
    flags = ["-f", "-c"] if shell == "zsh" else ["-c"]
    read = subprocess.run([login, *flags, f"printf '%s\\0' {dispatch_steps.remote_line(words)}"], capture_output=True, timeout=120)
    assert read.stdout == b"".join(word.encode() + b"\0" for word in words), read.stderr.decode()


def placer(toy: Path, *lines: str, rc: int = 0) -> None:
    """A `hosts` whose `place` puts a spawn on `lines`, `self` in one being this machine's
    user@host, after a line of readings on stderr, and exits `rc`, or 3 while the file `place-full`
    exists. Each call's arguments go to `placer.calls`."""
    bin_dir = toy.parent / "bin"
    bin_dir.mkdir(exist_ok=True)
    said = toy.parent / "placed"
    said.write_text("".join(line.replace("self", HERE) + "\n" for line in lines))
    (bin_dir / "hosts").write_text(
        f'#!/bin/sh\necho "$*" >> "{toy.parent / "placer.calls"}"\n[ "$1" = place ] || exit 0\n'
        'printf "hosts: placing from these readings:\\n  agent@far  0 of 8 slots held\\n" >&2\n'
        f'[ -e "{toy.parent / "place-full"}" ] && exit 3\ncat "{said}"\nexit {rc}\n')
    (bin_dir / "hosts").chmod(0o755)


def placer_calls(toy: Path) -> list[str]:
    """The arguments each call to `placer`'s `hosts` got, joined, in order."""
    return (toy.parent / "placer.calls").read_text().splitlines()


def slot_runner(toy: Path) -> Path:
    """A runner whose worker runs in the worktree until it is released (`release`), and which writes
    `started <worktree>` and `ended <worktree>` to `workers`, and the permission mode and CPU weight
    it was given to `modes` and `weights`, all of it but the end before the spawn returns."""
    (toy.parent / "released").mkdir()
    runner = toy.parent / "slot-runner"
    runner.write_text(f"""#!/usr/bin/env bash
run_id=$4
state=$(cd "$(dirname "${{BASH_SOURCE[0]}}")" && pwd)
echo "slot runner: started" >> "$state/$run_id.log"
echo "$DISPATCH_PERMISSION_MODE" >> {toy.parent / "modes"}
echo "$DISPATCH_CPU_WEIGHT" >> {toy.parent / "weights"}
echo "started ${{PWD##*/}}" >> {toy.parent / "workers"}
tmux wait-for -S "$run_id"
[ -e "{toy.parent}/released/${{PWD##*/}}" ] || tmux wait-for "released-${{PWD##*/}}"
echo "ended ${{PWD##*/}}" >> {toy.parent / "workers"}
printf 'attempts=1 exit=0 report=no session=stub\\n' > "$state/$run_id.status"
tmux wait-for -S ran
""")
    return runner


def release(toy: Path) -> None:
    """Lets the slot runner's worker in lamp-warm-preset end: at once if it has not started, and on
    the signal it waits on if it has."""
    (toy.parent / "released" / "lamp-warm-preset").touch()
    subprocess.run(["tmux", "wait-for", "-S", "released-lamp-warm-preset"], capture_output=True, env=environment(toy))


class Said:
    """What a command started in the background says on stderr, as it says it: a thread of its own
    reads the pipe and wakes `until` with each chunk."""

    def __init__(self, started: subprocess.Popen) -> None:
        self.started, self.text, self.heard = started, "", threading.Condition()
        self.listener = threading.Thread(target=self.listen, daemon=True)
        self.listener.start()

    def listen(self) -> None:
        for chunk in iter(lambda: os.read(self.started.stderr.fileno(), 4096), b""):
            with self.heard:
                self.text += chunk.decode()
                self.heard.notify_all()

    def read_text(self) -> str:
        """All it said so far, and all it ever said once it has exited."""
        if self.started.poll() is not None:
            self.listener.join(timeout=120)
        return self.text

    def until(self, what: Callable[[str], bool]) -> None:
        """Returns once `what` holds of what it said; fails with what it said after a minute."""
        with self.heard:
            assert self.heard.wait_for(lambda: what(self.text), timeout=120), self.text


def in_background(toy: Path, staged: Path, slug: str, message: str, env: dict[str, str], *args: str,
                  ) -> tuple[subprocess.Popen, Said]:
    """`dispatch ctl <args>` started on `message` in a session of its own, so `stopped` ends its
    `sleep` too, and what it says on stderr."""
    forked.run([str(staged), "prompt", slug], cwd=toy, input=message, check=True, env=env)
    started = subprocess.Popen([str(staged), "ctl", *args], cwd=toy, env=env, stdout=subprocess.DEVNULL,
                               stderr=subprocess.PIPE, start_new_session=True)
    return started, Said(started)


def stopped(started: subprocess.Popen) -> None:
    if started.poll() is None:
        os.killpg(started.pid, 9)
        started.wait(timeout=120)


def asked_again(err: Said, clock: Clock, full: str) -> None:
    """Returns once a spawn told <full> has waited a minute on <clock> and been told it again.
    It reads the second it waits until before it says so, so the clock moves only once it has."""
    began = clock.now
    err.until(lambda said: said.count(full) >= 1)
    clock.advance(60)
    err.until(lambda said: said.count(full) >= 2)
    assert clock.waits("slot")[0] == began + 60


def slots_said(toy: Path) -> list[str]:
    return (toy.parent / "home" / "host-slots.calls").read_text().splitlines()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_spawn_on_a_full_machine_waits_and_its_runner_holds_the_slot_it_takes(toy: Path, staged: Path) -> None:
    """dispatch-places-workers#P1 and #P3 at the host: a spawn that names its host is held to that
    machine's slots too. While `host-slots` says every slot is held the spawn waits, and once one
    frees it takes it for its own process and hands it to the worker's runner, by a word on each
    one's command line, so the slot stays held after the spawn returns, for as long as the run lasts."""
    full = toy.parent / "home" / "slots-full"
    full.parent.mkdir(exist_ok=True)
    full.touch()
    clock = Clock(toy.parent / "clock")
    env = environment(toy, DISPATCH_RUNNER=str(slot_runner(toy)), DISPATCH_CLOCK=str(clock.path))
    spawning, err = in_background(toy, staged, "warm-preset", "Work it.\n", env,
                                  "--host", HERE, "--setup-cmd", "true", "spawn", "warm-preset", "sonnet")
    try:
        asked_again(err, clock, f"no room on the machine of {HERE}")
        assert spawning.poll() is None, err.read_text()
        assert not (toy.parent / "workers").exists()

        full.unlink()
        clock.advance(dispatch_steps.SLOT_WAIT)
        assert spawning.wait(timeout=120) == 0, err.read_text()
        assert (toy.parent / "workers").exists(), err.read_text()
        assert slots_said(toy)[-2:] == ["take carried", "hand carried"], slots_said(toy)
        assert slots_said(toy)[:-2] and set(slots_said(toy)[:-2]) == {"take full"}, slots_said(toy)
    finally:
        release(toy)
        stopped(spawning)


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_spawn_on_a_machine_that_keeps_a_list_starts_by_its_word_and_takes_no_slot(toy: Path, staged: Path) -> None:
    room = toy.parent / "room"
    env = environment(toy, DISPATCH_RUNNER=str(slot_runner(toy)))
    (room / "lock").touch()
    held = room / f"{HERE.partition('@')[0]}.order"
    held.write_text(json.dumps({"first": [], "held": {"dispatch-lamp-warm-preset": "the training is over"}}))
    spawning, err = in_background(toy, staged, "warm-preset", "Work it.\n", env,
                                  "--host", HERE, "--setup-cmd", "true", "spawn", "warm-preset", "sonnet")
    try:
        err.until(lambda said: "no room for dispatch-lamp-warm-preset on" in said and "held until the training is over" in said)
        assert not (toy.parent / "workers").exists()
        stopped(spawning)
        held.unlink()
        assert spawn(toy, staged, "warm-preset", "Work it.\n", env=env).returncode == 0
        assert (toy.parent / "workers").exists() and not (toy.parent / "home/host-slots.calls").exists()
        assert len(list(room.glob("*.start"))) == 1
    finally:
        release(toy)
        stopped(spawning)


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_resume_on_a_full_machine_waits_and_takes_a_slot_as_a_spawn_does(toy: Path, staged: Path) -> None:
    """dispatch-places-workers#P1 for a sent-back ticket: its resume is held to the machine's slots
    as its spawn was, waiting while every slot is held and taking one, handed to its runner, once
    one frees."""
    assert spawn(toy, staged, "warm-preset", "Work it.\n").returncode == 0
    waited(toy)
    full = toy.parent / "home" / "slots-full"
    full.touch()
    clock = Clock(toy.parent / "clock")
    env = environment(toy, DISPATCH_RUNNER=str(slot_runner(toy)), DISPATCH_CLOCK=str(clock.path))
    resuming, err = in_background(toy, staged, "warm-preset", "Again.\n", env, "resume", "warm-preset", "sonnet", "--because", "comments")
    try:
        asked_again(err, clock, f"no room on the machine of {HERE}")
        assert resuming.poll() is None, err.read_text()

        full.unlink()
        clock.advance(dispatch_steps.SLOT_WAIT)
        assert resuming.wait(timeout=120) == 0, err.read_text()
        assert slots_said(toy)[-2:] == ["take carried", "hand carried"], slots_said(toy)
    finally:
        release(toy)
        stopped(resuming)


@pytest.mark.starts_process
def test_a_spawn_whose_slot_cannot_be_taken_starts_no_worker(toy: Path, staged: Path) -> None:
    """dispatch-places-workers#P1: a `host-slots` that fails says nothing about how full the machine
    is, so the spawn stops rather than start a worker no slot counts."""
    (toy.parent / "home").mkdir(exist_ok=True)
    (toy.parent / "home" / "slots-broken").touch()
    env = environment(toy, DISPATCH_RUNNER=str(slot_runner(toy)))

    spawned = spawn(toy, staged, "warm-preset", "Work it.\n", env=env)

    assert spawned.returncode == 1
    assert "`host-slots take` failed, so no slot was taken" in spawned.stderr, spawned.stderr
    assert not (toy.parent / "workers").exists()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_spawn_without_a_host_is_placed_and_prints_the_readings_it_chose_from(toy: Path, staged: Path) -> None:
    """dispatch-places-workers#P2 through `dispatch ctl spawn`: the spawn starts on the first host
    `hosts place` names, on the personal account unless told otherwise, and shows what the
    placer read."""
    placer(toy, "self\tisolated", "agent@far\tisolated")

    spawned = spawn(toy, staged, "warm-preset", "Work it.\n", host=None)

    assert spawned.returncode == 0, spawned.stderr
    assert f"placing warm-preset on {HERE}" in spawned.stderr
    assert "placing from these readings:\n  agent@far  0 of 8 slots held" in spawned.stderr
    assert placer_calls(toy) == ["place personal --harness claude"]
    waited(toy)
    assert run(toy, "ctl", "probe").stdout.startswith(f"{HERE}  dispatch-lamp-warm-preset exited")


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_spawn_handed_to_the_queue_starts_there_and_its_wait_sees_the_run_end(toy: Path, staged: Path) -> None:
    _, env = fake_remote(toy, MACHINES_FILE=str(toy.parent / "machines.json"), QUEUE_DIR=str(toy.parent / "queue"))
    user, _, machine = HERE.partition("@")
    queue, room = (toy.parent / "bin" / name for name in ("queue", "room"))
    queue.unlink()
    queue.symlink_to(SKILL.resolve().parents[1] / "bin" / "queue")
    # What this machine has free is no matter of the check's.
    room.unlink()
    room.write_text("""#!/bin/sh\n[ "$1" != list ] || echo '{"worker": null, "free": 8, "most": 8, "now": [], "next": [], "order": {"first": [], "held": {}}}'\n""")
    room.chmod(0o755)
    Path(env["MACHINES_FILE"]).write_text(json.dumps([{"name": machine, "ssh": "self", "queue": str(queue), "workers": [{"user": user, "account": "personal"}]}]))

    spawned = spawn(toy, staged, "warm-preset", "Work it.\n", host=None, env=env)
    assert spawned.returncode == 0 and "lamp-warm-preset is number 1 in the queue" in spawned.stdout, spawned.stderr
    waits = subprocess.Popen([str(staged), "wait", "warm-preset"], cwd=toy, env=env, stdout=subprocess.PIPE, text=True)
    ran = subprocess.run([queue, "run"], cwd="/", env=env, capture_output=True, text=True, timeout=90)
    assert ran.returncode == 0, ran.stderr
    said = waits.communicate(timeout=60)[0]
    assert waits.returncode == 0 and f"lamp-warm-preset started on {HERE}" in said and "dispatch-lamp-warm-preset exited" in said
    assert (Path(env["HOME"]) / ".local/state/mx/starts" / HERE).read_text().endswith(" begun\n"), "under the number the queue gave it"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_placed_spawn_its_best_machine_turns_away_goes_to_the_next(toy: Path, staged: Path) -> None:
    """dispatch-places-workers#P1 over #P2: a reading is a moment old, so the best machine may have
    filled since. Its spawn is turned away, and the worker starts on the next machine, which the run
    record then names."""
    remote, env = fake_remote(toy)
    placer(toy, "self\tisolated", "agent@far\tisolated")
    (toy.parent / "home").mkdir(exist_ok=True)
    (toy.parent / "home" / "slots-full").touch()

    spawned = spawn(toy, staged, "warm-preset", "Work it.\n", host=None, env=env)

    assert spawned.returncode == 0, spawned.stderr
    assert "no slot free on this machine" in spawned.stderr
    assert "placing warm-preset on agent@far" in spawned.stderr
    waited(toy, remote / ".local" / "state" / "dispatch" / "lamp-main")
    assert run(toy, "ctl", "probe", **{"REMOTE_HOME": str(remote), "PATH": env["PATH"]}).stdout.startswith(
        "agent@far  dispatch-lamp-warm-preset exited")


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize(("isolated", "given", "mode"), [
    ("true", None, "bypassPermissions"), ("true", "auto", "auto"), ("false", None, "auto"), (None, None, "auto")])
def test_a_worker_on_an_isolated_host_bypasses_permissions_unless_told_otherwise(
        toy: Path, staged: Path, isolated: str | None, given: str | None, mode: str) -> None:
    """A host whose record says isolated: true is itself the boundary around its worker, so the worker
    runs with bypassPermissions there unless DISPATCH_PERMISSION_MODE says otherwise; elsewhere, a
    host with no record included, the host's default holds."""
    (toy.parent / "home").mkdir(exist_ok=True)
    if isolated:
        (toy.parent / "home" / "HOST.md").write_text(f"---\nhost: this\nisolated: {isolated}\n---\n\n# This machine\n")
    env = environment(toy, DISPATCH_RUNNER=str(slot_runner(toy)))
    if given:
        env["DISPATCH_PERMISSION_MODE"] = given
    (toy.parent / "released" / "lamp-warm-preset").touch()

    assert spawn(toy, staged, "warm-preset", "Work it.\n", env=env).returncode == 0

    assert (toy.parent / "modes").read_text().split() == [mode]


@pytest.mark.starts_process
def test_a_spawn_option_dispatch_ctl_does_not_take_is_refused(toy: Path, staged: Path) -> None:
    """A placement flag typed after the subcommand reaches dispatch-ctl, which refuses it rather than
    read it as the session to resume."""
    spawned = spawn(toy, staged, "warm-preset", "Work it.\n", spawn_args=["--needs", "gpu"])

    assert spawned.returncode == 1
    assert "--needs is no option of dispatch-ctl" in spawned.stderr, spawned.stderr


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_placed_spawn_waits_while_no_machine_can_take_it(toy: Path, staged: Path) -> None:
    """dispatch-places-workers#D5: with every machine it may go to full, a placed spawn asks again
    after a while, and starts its worker once the placer names a machine."""
    full = toy.parent / "place-full"
    full.touch()
    placer(toy, "self\tisolated")
    clock = Clock(toy.parent / "clock")
    spawning, err = in_background(toy, staged, "warm-preset", "Work it.\n", environment(toy, DISPATCH_CLOCK=str(clock.path)),
                                  "--setup-cmd", "true", "spawn", "warm-preset", "sonnet")
    try:
        asked_again(err, clock, "no room on any machine warm-preset may go to")
        assert spawning.poll() is None, err.read_text()

        full.unlink()
        clock.advance(dispatch_steps.SLOT_WAIT)
        assert spawning.wait(timeout=120) == 0, err.read_text()
        assert f"placing warm-preset on {HERE}" in err.read_text()
        assert set(placer_calls(toy)) == {"place personal --harness claude"} and len(placer_calls(toy)) >= 3
        waited(toy)
    finally:
        stopped(spawning)


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize(("given", "weights"), [([], ["100"]), (["--cpu-weight", "400"], ["400"])])
def test_a_spawn_gives_its_worker_the_cpu_weight_it_asks_for(toy: Path, staged: Path, given: list[str],
                                                            weights: list[str]) -> None:
    """A time-critical spawn asks for more than the equal share of a busy machine, and its runner is
    given that weight; any other spawn's runner gets the equal share."""
    env = environment(toy, DISPATCH_RUNNER=str(slot_runner(toy)))
    (toy.parent / "released" / "lamp-warm-preset").touch()

    spawned = spawn(toy, staged, "warm-preset", "Work it.\n", env=env, spawn_args=given)

    assert spawned.returncode == 0, spawned.stderr
    assert (toy.parent / "weights").read_text().split() == weights


@pytest.mark.starts_process
@pytest.mark.parametrize("weight", ["50", "10001", "abc"])
def test_a_spawn_asking_a_weight_outside_100_to_10000_is_refused(toy: Path, staged: Path, weight: str) -> None:
    """--cpu-weight only raises a worker's share: a weight below 100, the equal share, is refused, as
    is one above the 10000 systemd takes."""
    spawned = spawn(toy, staged, "warm-preset", "Work it.\n", spawn_args=["--cpu-weight", weight])

    assert spawned.returncode == 1
    assert "--cpu-weight takes a weight from 100" in spawned.stderr, spawned.stderr


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.user_systemd
@pytest.mark.parametrize(("weight", "expected"), [(None, "100"), ("400", "400")])
def test_a_workers_attempt_carries_a_cpu_weight_and_no_cap(tmp_path: Path, runner: Path, weight: str | None,
                                                          expected: str) -> None:
    """Each attempt's scope shares a contended machine by its CPUWeight, equal by default and higher
    where the spawn asks, and caps no worker's CPU: a worker alone uses every core."""
    if not user_systemd():
        pytest.skip("no user systemd manager here, so an attempt runs in no scope")
    seen = tmp_path / "cpu"

    run_worker(runner, claude=f'#!/bin/sh\n[ "$1" = --version ] && exit 0\n'
                              f'cg=/sys/fs/cgroup$(cut -d: -f3 /proc/self/cgroup)\n'
                              f'cat "$cg/cpu.weight" "$cg/cpu.max" > {seen}\n',
               run_id=f"check-{tmp_path.name}", model="sonnet", DISPATCH_CPU_WEIGHT=weight)

    weight, quota = seen.read_text().split()[:2]
    assert (weight, quota) == (expected, "max")


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_spawn_that_ended_before_its_setup_was_through_starts_no_worker_in_that_tree_at_the_next(
        toy: Path, staged: Path) -> None:
    """A project with no setup command of any kind is refused at each spawn, and leaves no tree. A
    spawn killed in the middle of its setup, as by a reboot, leaves one: the next runs the setup in
    it before its worker starts."""
    env = environment(toy)
    tree = toy.parent / "lamp-warm-preset"
    forked.run([str(staged), "prompt", "warm-preset"], cwd=toy, input="Work it.\n", check=True, env=env)
    for _ in range(2):
        refused = dispatched(toy, staged, env, "ctl", "--host", HERE, "spawn", "warm-preset", "sonnet")
        assert refused.returncode == 1 and "no setup command for" in refused.stderr, refused.stderr
        assert not tree.exists()

    killed = ("p=$PPID; while tr '\\0' ' ' < /proc/$p/cmdline | grep -q dispatch-ctl; do "
              "up=$(ps -o ppid= -p $p | tr -d ' '); kill -9 $p; p=$up; done")
    died = dispatched(toy, staged, env, "ctl", "--host", HERE, "--setup-cmd", killed, "spawn", "warm-preset", "sonnet")
    assert died.returncode != 0 and tree.is_dir(), died.stderr
    again = dispatched(toy, staged, env, "ctl", "--host", HERE, "--setup-cmd", "touch set-up", "spawn", "warm-preset", "sonnet")
    assert again.returncode == 0, again.stderr
    assert (tree / "set-up").exists()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_spawn_that_died_as_git_wrote_the_files_is_gone_on_from_and_a_tree_made_by_hand_keeps_its_work(toy: Path, staged: Path) -> None:
    env, tree = environment(toy), toy.parent / "lamp-warm-preset"
    forked.run([str(staged), "prompt", "warm-preset"], cwd=toy, input="Work it.\n", check=True, env=env)
    git(toy, "worktree", "add", "--no-checkout", "--lock", str(tree), "-b", "ticket/warm-preset")
    Path(git(tree, "rev-parse", "--path-format=absolute", "--git-path", "index.lock")).touch()
    said = dispatched(toy, staged, env, "ctl", "--host", HERE, "--setup-cmd", "true", "spawn", "warm-preset", "sonnet")
    assert said.returncode == 0, said.stderr
    waited(toy)
    assert git(tree, "status", "--porcelain", "-uno") == ""

    assert dispatched(toy, staged, env, "ctl", "cleanup", "warm-preset", "--force").returncode == 0
    git(toy, "worktree", "add", str(tree), "ticket/warm-preset")
    (tree / "by-hand").write_text("an hour of work\n")
    failed = dispatched(toy, staged, env, "ctl", "--host", HERE, "--setup-cmd", "false", "spawn", "warm-preset", "sonnet")
    assert failed.returncode == 1 and (tree / "by-hand").exists(), failed.stderr


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_worker_starts_in_its_worktree_whatever_the_directories_above_it_are_called(
        tmp_path: Path, awaited: Callable[..., None]) -> None:
    """tmux reads a format in a session's directory, `#S` in `C#Sharp` the session's name."""
    (tmp_path / "C#Sharp").mkdir()
    for toy in project(tmp_path / "C#Sharp" / "lamp", awaited):
        staged = skill_copy(toy)
        (staged.parent / "run-worker.sh").write_text(RUNNER.replace("printf 'attempts", "pwd > \"$state/$run_id.pwd\"\nprintf 'attempts"))
        said = spawn(toy, staged, "warm-preset", "Work it.\n")
        assert said.returncode == 0, said.stderr
        state = waited(toy).parent
        assert [at.read_text().strip() for at in state.glob("*.pwd")] == [str(toy.parent / "lamp-warm-preset")]


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_model_named_with_brackets_reaches_the_runner_as_named(toy: Path, staged: Path) -> None:
    """Unquoted, `opus[1m]` is a pattern: zsh runs nothing where no file matches it, and any shell takes the file that does."""
    if not (zsh := shutil.which("zsh")):
        pytest.skip("no zsh here, whose panes the check is of")
    (staged.parent / "run-worker.sh").write_text(RUNNER.replace("printf 'stub: built %s\\n' \"$slug\"", "printf 'on %s\\n' \"$3\""))
    (toy / "opus1").touch()
    git(toy, "add", "opus1")
    git(toy, "commit", "-q", "-m", "a file the model's name matches")
    said = spawn(toy, staged, "warm-preset", "Work it.\n", env=environment(toy, SHELL=zsh), model="opus[1m]")
    assert said.returncode == 0, said.stderr
    assert waited(toy).with_suffix(".log").read_text() == "on opus[1m]\n"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_cleanup_deletes_what_a_build_left_read_only_and_fails_where_the_worktree_stays(toy: Path, staged: Path) -> None:
    """A Go module cache is read-only directories. A cleanup that said a worktree was gone would have the next spawn start
    its worker in what is left of it."""
    tree = toy.parent / "lamp-warm-preset"
    env = environment(toy)
    forked.run([str(staged), "prompt", "warm-preset"], cwd=toy, input="Work it.\n", check=True, env=env)
    leaves = "mkdir -p cache/module && touch cache/module/file && chmod 555 cache/module"
    spawned = dispatched(toy, staged, env, "ctl", "--host", HERE, "--setup-cmd", leaves, "spawn", "warm-preset", "sonnet")
    assert spawned.returncode == 0, spawned.stderr
    waited(toy)
    # A file of another user's, as a container leaves one: rm fails over it, and git too, which forgets the worktree then.
    held, real = toy.parent / "held", shutil.which("git")
    held.touch()
    (toy.parent / "bin" / "rm").write_text(f'#!/bin/sh\ncase "$*" in *"{tree}"*) [ ! -e "{held}" ] || exit 1 ;; esac\nexec {shutil.which("rm")} "$@"\n')
    (toy.parent / "bin" / "git").write_text(
        f'#!/bin/sh\ncase "$*" in *"worktree remove --force {tree}")\n'
        f'    [ ! -e "{held}" ] || {{ mv "{tree}" "{tree}.aside"; "{real}" "$@"; "{real}" -C "{toy}" worktree prune; mv "{tree}.aside" "{tree}"; exit 1; }} ;;\n'
        f'esac\nexec "{real}" "$@"\n')
    for stand_in in ("rm", "git"):
        (toy.parent / "bin" / stand_in).chmod(0o755)
    kept = dispatched(toy, staged, env, "ctl", "cleanup", "warm-preset", "--force")
    assert kept.returncode == 1 and f"{tree} could not be deleted whole" in kept.stderr, kept.stderr
    held.unlink()
    cleaned = dispatched(toy, staged, env, "ctl", "cleanup", "warm-preset", "--force")
    assert cleaned.returncode == 0 and not tree.exists(), cleaned.stderr


class Held(NamedTuple):
    """A login shell that is as long in coming up as one on a busy host: until it is let go."""

    shell: Path
    up: int
    go: int

    def let_go(self) -> None:
        os.write(self.go, b"\n")


@pytest.fixture
def held(toy: Path) -> Iterator[Held]:
    shell, up, go = (toy.parent / name for name in ("held-shell", "up", "go"))
    os.mkfifo(up)
    os.mkfifo(go)
    shell.write_text(f"#!/usr/bin/env bash\n[ \"$1\" != -lic ] || {{ echo > '{up}'; read -r _ < '{go}'; }}\nexec bash --norc --noprofile \"$@\"\n")
    shell.chmod(0o755)
    ends = [os.open(at, os.O_RDWR) for at in (up, go)]
    yield Held(shell, *ends)
    for one in ends:
        os.close(one)


def spawn_held(toy: Path, staged: Path, env: dict[str, str], held: Held) -> subprocess.Popen:
    """A spawn whose run has been given to its pane, where the shell is still coming up."""
    forked.run([str(staged), "prompt", "warm-preset"], cwd=toy, input="Work it.\n", check=True, env=env)
    spawning = subprocess.Popen([str(staged), "ctl", "--host", HERE, "--setup-cmd", "true", "spawn", "warm-preset", "sonnet"], cwd=toy, env=env,
                                start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    assert select.select([held.up], [], [], 60)[0], "the run was never given to its pane"
    return spawning


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("caller", ["waits", "is cut off"])
def test_a_slow_start_is_one_run_however_often_it_is_asked_for(toy: Path, staged: Path, held: Held, caller: str) -> None:
    """Four retries were typed into the pane of a worker that took 55 seconds to come up, and no manifest named it."""
    env = environment(toy, SHELL=str(held.shell))
    spawning = spawn_held(toy, staged, env, held)
    if caller == "is cut off":
        os.killpg(spawning.pid, signal.SIGKILL)
        spawning.wait()
    assert " running  " in dispatched(toy, staged, env, "ctl", "probe").stdout
    assert dispatched(toy, staged, env, "ctl", "wait", "warm-preset", "--deadline", "0").returncode == 5
    for again in (("spawn", "warm-preset", "sonnet"), ("resume", "warm-preset", "sonnet", "--because", "comments")):
        refused = dispatched(toy, staged, env, "ctl", *again, message=("warm-preset", "Work it.\n"))
        assert refused.returncode == 1 and "is still running" in refused.stderr, refused.stderr
    if caller == "waits":  # past the 15 seconds after which a spawn once gave up
        assert any("is still starting" in line for line in spawning.stderr), "the spawn ended"
    held.let_go()
    assert caller == "is cut off" or spawning.wait(timeout=120) == 0
    state = waited(toy).parent
    assert len(list(state.glob("*.prompt"))) == len((state / "manifest").read_text().splitlines()) == 1


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_start_is_stopped_before_its_runner_is_up(toy: Path, staged: Path, held: Held) -> None:
    env = environment(toy, SHELL=str(held.shell))
    spawning = spawn_held(toy, staged, env, held)
    stopped = dispatched(toy, staged, env, "ctl", "stop", "warm-preset")
    assert stopped.returncode == 0, stopped.stderr
    assert spawning.wait(timeout=60) == 1
    assert " gone  " in dispatched(toy, staged, env, "ctl", "probe").stdout


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_start_whose_shell_fails_ends_its_spawn_where_tmux_keeps_dead_panes(toy: Path, staged: Path) -> None:
    shell = toy.parent / "broken-shell"
    shell.write_text("#!/bin/sh\necho no shell today >&2\nexit 1\n")
    shell.chmod(0o755)
    env = environment(toy, SHELL=str(shell))
    (toy.parent / "home" / ".tmux.conf").write_text("set -g remain-on-exit on\n")
    failed = spawn(toy, staged, "warm-preset", "Work it.\n", env=env)
    assert failed.returncode == 1 and "no shell today" in failed.stderr, failed.stderr


@pytest.mark.starts_process
@pytest.mark.full_path
def test_two_spawns_at_once_start_one_worker(toy: Path, staged: Path) -> None:
    assert spawn(toy, staged, "warm-preset", "Work it.\n").returncode == 0
    manifest = waited(toy).parent / "manifest"
    env = environment(toy)
    # Both past the look at whether a worker runs, and held there.
    asked, granted = (toy.parent / name for name in ("asked", "granted"))
    os.mkfifo(asked)
    os.mkfifo(granted)
    asks, grants = (os.open(at, os.O_RDWR) for at in (asked, granted))
    (toy.parent / "bin" / "host-slots").write_text(f"#!/bin/sh\n[ $1 != take ] || {{ echo > '{asked}'; read -r _ < '{granted}'; }}\n")
    both = [subprocess.Popen([str(staged), "ctl", "--host", HERE, "spawn", "warm-preset", "sonnet"], cwd=toy, env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True) for _ in range(2)]
    for _ in both:
        assert select.select([asks], [], [], 60)[0], "a spawn never asked for its slot"
        os.read(asks, 1)
    os.write(grants, b"\n\n")
    said = [one.communicate(timeout=120)[1] for one in both]
    assert sorted(one.returncode for one in both) == [0, 1], said
    assert sum("another spawn of dispatch-lamp-warm-preset started" in one for one in said) == 1, said
    assert len(manifest.read_text().splitlines()) == 2


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_resume_that_fails_to_start_leaves_the_conversation_to_the_next(toy: Path, staged: Path) -> None:
    assert spawn(toy, staged, "warm-preset", "Work it.\n").returncode == 0
    waited(toy)
    runner = staged.parent / "run-worker.sh"
    runner.write_text("echo no worker today >&2; exit 1\n")
    failed = dispatched(toy, staged, environment(toy), "ctl", "resume", "warm-preset", "sonnet", "--because", "comments", message=("warm-preset", "On.\n"))
    assert failed.returncode == 1 and "no worker today" in failed.stderr and "did not start" in failed.stderr, failed.stderr
    runner.write_text(RUNNER.replace("stub: built %s\\n' \"$slug\"", "on %s\\n' \"$5\""))
    assert resume(toy, staged, "warm-preset", "On.\n").with_suffix(".log").read_text() == "on stub\n"


# A start that took no number is looked for among all this user's spawns, those of the checks beside this one too.
NAME_OF_NONE = "dispatch-lamp-none"


def start_numbers(staged: Path, env: Mapping[str, str], *args: str) -> str:
    return subprocess.run([staged.parent / "start-numbers", *args], env=env, capture_output=True, text=True, check=True).stdout


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_start_that_was_given_up_or_made_before_starts_no_worker(toy: Path, staged: Path) -> None:
    def numbered(number: int) -> subprocess.CompletedProcess:
        return spawn(toy, staged, "warm-preset", "Work it.\n", env=environment(toy, QUEUE_START=f"max@laptop {number} {number}"))
    assert start_numbers(staged, environment(toy), "ask", "max@laptop", "7", "7", NAME_OF_NONE, "60") == "answer=not\n"
    late = numbered(7)
    assert late.returncode == 1 and "start 7 of max@laptop was taken here before, or given up" in late.stderr
    assert not (toy.parent / "lamp-warm-preset").exists()
    made = numbered(8)
    assert made.returncode == 0, made.stderr
    waited(toy)
    again = numbered(8)
    assert again.returncode == 1 and "start 8 of max@laptop was taken" in again.stderr
    assert start_numbers(staged, environment(toy), "ask", "max@laptop", "8", "8", NAME_OF_NONE, "0") == "answer=started\n"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_start_is_numbered_by_the_python_uv_has_where_the_machines_own_is_older(toy: Path, staged: Path) -> None:
    older = toy.parent / "older"
    older.mkdir()
    (older / "python3").write_text("#!/bin/sh\nexit 1\n")
    (older / "python3").chmod(0o755)
    managed = subprocess.run(["uv", "python", "dir"], capture_output=True, text=True, check=True).stdout.strip()
    env = environment(toy, QUEUE_START="max@laptop 9 9", UV_PYTHON_INSTALL_DIR=managed)
    env["PATH"] = f"{older}:{env['PATH']}"
    made = spawn(toy, staged, "warm-preset", "Work it.\n", env=env)
    assert made.returncode == 0, made.stderr
    waited(toy)
    assert start_numbers(staged, environment(toy), "ask", "max@laptop", "9", "9", NAME_OF_NONE, "0") == "answer=started\n"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_start_given_up_while_its_shell_had_yet_to_come_up_starts_no_worker(toy: Path, staged: Path, held: Held) -> None:
    env = environment(toy, SHELL=str(held.shell), QUEUE_START="max@laptop 7 7")
    question = ("ask", "max@laptop", "7", "7", NAME_OF_NONE, "60")
    spawning = spawn_held(toy, staged, env, held)
    assert start_numbers(staged, env, *question) == "answer=starting\n"
    assert start_numbers(staged, env, "ask", "max@pc", "1", "0", "dispatch-lamp-warm-preset", "60") == "answer=starting\n", "by an mx that gives no number"
    os.killpg(spawning.pid, signal.SIGKILL)
    spawning.wait()
    assert start_numbers(staged, env, *question) == "answer=not\n"
    held.let_go()
    assert dispatched(toy, staged, env, "ctl", "wait", "warm-preset").returncode == 0
    pane = subprocess.run(["tmux", "capture-pane", "-p", "-J", "-t", f"={WORKER_SESSION}:"], env=env, capture_output=True, text=True, check=True)
    assert "start 7 of max@laptop was given up" in pane.stdout
    assert not list((Path(env["HOME"]) / ".local/state/dispatch").glob("*/dispatch-lamp-warm-preset-*.log"))


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
