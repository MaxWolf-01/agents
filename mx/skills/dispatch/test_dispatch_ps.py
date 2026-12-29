# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest"]
# ///
"""Checks for `dispatch ps`, `attach` and `peek`, and the host-side reader under them. Run: pytest test_dispatch_ps.py

The seam is the scripts as subprocesses, and beside it `dispatch.Clock` called directly, the clock
every other check stands in for. The table and how a worker is named are test_dispatch_table.py's. The
scripts run over scratch dirs laid out as `dispatch-ctl` leaves them, in a HOME of the check's own
and on a tmux server of its own. The adapters are a `hosts` and an `ssh` of the check's own on PATH,
which is how the real ones arrive too; a host the check's ssh has no answer for is a host that is
off. The oracle is `dispatch-ctl`'s probe contract (a status file is a finished run, a live runner
process a running one, neither is `gone`), and `agent/tickets/dispatch-ps.md` for the rest: P1 a
host that did not answer is a row and a nonzero exit; P2 a register that fails is an `incomplete`
row and a nonzero exit; P3 a worker resolves exactly, and a slug held twice resolves to nothing; P4
an empty worklog reads apart from an absent one; P5 a Ctrl-C in a worker's pane leaves the status
line a resume needs. `ps --follow` is held to `agent/tickets/dispatch-ps-follow.md`, cited as
dispatch-ps-follow P<n>: P1 one login per host plus one per reconnect; P2 a silent host holds up no
other; P3 what follow draws is what ps prints at that moment.
"""

import hashlib
import os
import pwd
import re
import select
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

import forked
from dispatch import Clock as MachineClock
from dispatch_checks import Clock, mx, stage_runner

SKILL = Path(__file__).parent
PS = SKILL / "dispatch-ps"
DISPATCH = SKILL / "dispatch.py"
ROOT = ".local/state/dispatch"
# This machine as a register names it, which `dispatch` reads locally under that name.
SELF = f"{pwd.getpwuid(os.getuid()).pw_name}@{os.uname().nodename}"

# ssh as a host that answers what the check put in ssh-answers/<host>, with the exit status in
# <host>.rc, and as a host that is off where it put nothing. Every call is recorded, host first.
FAKE_SSH = """#!/usr/bin/env bash
while [[ ${1:-} == -* ]]; do case $1 in -o) shift 2 ;; *) shift ;; esac; done
host=$1; shift
here=$(dirname "$0")
printf '%s\\t%s\\n' "$host" "$*" >> "$here/ssh.calls"
[ -f "$here/ssh-answers/$host" ] || { echo "ssh: Could not resolve hostname $host" >&2; exit 255; }
cat "$here/ssh-answers/$host"
exit "$(cat "$here/ssh-answers/$host.rc" 2>/dev/null || echo 0)"
"""


@pytest.fixture
def tmux(tmp_path: Path, awaited: Callable[..., None]) -> Iterator[dict[str, str]]:
    """The environment every command here runs in: a tmux server of its own.

    $TMUX names the server of the pane the checks run in, and beats TMUX_TMPDIR, so it goes. The
    socket directory is short and under /tmp, since a socket path over about a hundred bytes is
    refused.

    ZDOTDIR is an empty directory: tmux runs a pane's command, and the fake ssh its remote one,
    through `$SHELL -c`, and a zsh reading the user's own config can put that user's PATH and
    TMUX_TMPDIR back (Home Manager's session variables do, in a shell started before the last
    switch), so the pane runs the real claude and talks to the user's tmux server.
    """
    sockets = Path("/tmp") / f"dispatch-ps-check-{hashlib.sha1(str(tmp_path).encode()).hexdigest()[:12]}"
    sockets.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE", "JOB_TMUX_SOCKET")}
    env["TMUX_TMPDIR"] = str(sockets)
    env["JOB_STATE_DIR"] = str(tmp_path / "jobs")
    (tmp_path / "zdotdir").mkdir()
    # An interactive zsh with no .zshrc in ZDOTDIR starts its new-user wizard in the pane.
    (tmp_path / "zdotdir" / ".zshrc").touch()
    (tmp_path / "zdotdir" / ".zshenv").write_text("unsetopt GLOBAL_RCS\n")  # nor the machine's, slow in a new home
    env["ZDOTDIR"] = str(tmp_path / "zdotdir")
    yield env
    if (socket := sockets / f"tmux-{os.getuid()}" / "default").exists():
        subprocess.run(["tmux", "-S", str(socket), "kill-server"], capture_output=True)
    awaited("tmux", kill=True, within=10)  # the server and its panes, which end on its kill but after it returns
    shutil.rmtree(sockets, ignore_errors=True)


def session(env: dict[str, str], name: str, command: str = "sleep 30") -> None:
    subprocess.run(["tmux", "new-session", "-d", "-s", name, command], env=env, check=True)


def signalled(env: dict[str, str], channel: str) -> None:
    """Returns once a pane has run `tmux wait-for -S <channel>`, before this wait or during it."""
    subprocess.run(["tmux", "wait-for", channel], env=env, check=True, timeout=60)


def scratch(root: Path, repo: str, base: str) -> Path:
    """A scratch dir as `dispatch-ctl init` leaves it, with that version's dispatch-ctl in it."""
    d = root / f"{repo}-{base}"
    d.mkdir(parents=True)
    (d / "config").write_text(
        f"repo={repo}\nbase={base}\ngit=/nowhere.git\nagent=/nowhere-agent.git\nagentbase=main\nworktrees=/nowhere\n")
    (d / "manifest").touch()
    shutil.copy(SKILL / "dispatch-ctl", d / "dispatch-ctl")
    return d


def spawned(d: Path, slug: str, *, at: int | None = None) -> str:
    """A run in the manifest, as `dispatch-ctl spawn` leaves it: name, run id, worktree, runner, effort."""
    repo = (d / "config").read_text().split("repo=")[1].split("\n")[0]
    name = f"dispatch-{repo}-{slug}"
    run = f"{name}-{at or int(time.time())}"
    with (d / "manifest").open("a") as f:
        f.write(f"{name}\t{run}\t/nowhere/{repo}-{slug}\t{d / 'run-worker.sh'}\tmedium\n")
    return run


def finished(d: Path, run: str) -> None:
    (d / f"{run}.status").write_text("attempts=1 exit=0 report=yes session=ccc models=claude-opus-5-5\n")


def rows(root: Path, env: dict[str, str]) -> list[list[str]]:
    out = subprocess.run(["bash", str(PS), str(root)], capture_output=True, text=True, check=True, env=env)
    return [line.split("\t") for line in out.stdout.splitlines()]


def running(d: Path, run: str) -> subprocess.Popen:
    """A live runner for <run>, as probe finds one: a process whose command line is the runner's."""
    runner = d / "run-worker.sh"
    runner.write_text("#!/usr/bin/env bash\nsleep 30\n")
    return Runner(["bash", str(runner), "prompt", "slug", "opus", run], process_group=0)


class Runner(subprocess.Popen):
    """Killed with its process group, so the sleep it waits on goes with it."""

    def kill(self) -> None:
        try:
            os.killpg(self.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


# --- the host's side: dispatch-ps --------------------------------------------


@pytest.mark.starts_process
def test_a_finished_run_reports_its_status_line_less_the_session(tmp_path: Path, tmux: dict[str, str]):
    d = scratch(tmp_path, "agents", "master")
    run = spawned(d, "hypofuzz-default", at=int(time.time()) - 3600)
    log = d / f"{run}.log"
    log.write_text("16:45 done: review round 4 landed\n")
    os.utime(log, (time.time() - 600, time.time() - 600))
    finished(d, run)

    ((base, ticket, state, age, idle, name, pane, detail),) = rows(tmp_path, tmux)
    assert (base, ticket, state) == ("agents/master", "hypofuzz-default", "exited")
    assert name == "dispatch-agents-hypofuzz-default"
    assert 3600 <= int(age) < 3660, "the run id's suffix is the second it was spawned"
    assert 600 <= int(idle) < 660, "the worklog's mtime is when the worker last said anything"
    assert detail == "attempts=1 exit=0 report=yes models=claude-opus-5-5"
    assert pane == "n", "nothing was started on this check's tmux server"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_worker_of_a_branch_with_a_slash_in_its_name_has_a_row(tmp_path: Path, tmux: dict[str, str]):
    """Its scratch dir is `<repo>-feature/presets`, a level further down than the rest."""
    d = scratch(tmp_path, "lamp", "feature/presets")
    finished(d, spawned(d, "warm"))
    finished(scratch(tmp_path, ".lamp", "main"), spawned(tmp_path / ".lamp-main", "light"))
    named_as_a_leftover = scratch(tmp_path, "lamp", "fix/install-linux")
    finished(named_as_a_leftover, spawned(named_as_a_leftover, "cold"))
    (d / "install-1").mkdir()
    (d / "install-1" / "config").write_text("a plugin's\n")
    assert sorted(row[:3] for row in rows(tmp_path, tmux)) == [
        [".lamp/main", "light", "exited"], ["lamp/feature/presets", "warm", "exited"], ["lamp/fix/install-linux", "cold", "exited"]]


@pytest.mark.starts_process
def test_a_run_without_status_or_runner_is_gone(tmp_path: Path, tmux: dict[str, str]):
    spawned(scratch(tmp_path, "agents", "master"), "greenlet-setting")

    (row,) = rows(tmp_path, tmux)
    assert row[2] == "gone"
    assert "runner dead" in row[7]


@pytest.mark.starts_process
def test_a_live_runner_reports_its_worklogs_last_line(tmp_path: Path, tmux: dict[str, str]):
    d = scratch(tmp_path, "agents", "master")
    run = spawned(d, "attach-and-peek")
    (d / f"{run}.log").write_text("first line\nreview round 2: make test 45 passed\n")
    worker = running(d, run)
    try:
        (row,) = rows(tmp_path, tmux)
    finally:
        worker.kill()
        worker.wait()
    assert row[2] == "running"
    assert row[7] == "review round 2: make test 45 passed", "the worklog's last line, without the probe's `log:`"


def ctl(d: Path, env: dict[str, str], *args: str) -> str:
    said = subprocess.run(["bash", str(d / "dispatch-ctl"), *args], capture_output=True, text=True, env=env, timeout=60)
    return said.stdout + said.stderr


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_live_run_of_a_repo_named_as_a_pattern_is_running(tmp_path: Path, tmux: dict[str, str]):
    """`c++` as a pattern matches no `c++`: the run read as `gone`, and a resume started a second worker beside it."""
    d = scratch(tmp_path, "c++", "main")
    worker = running(d, spawned(d, "port"))
    try:
        assert ctl(d, tmux, "probe").split()[:2] == ["dispatch-c++-port", "running"]
    finally:
        worker.kill()
        worker.wait()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_runner_that_ends_while_probe_looks_reads_as_exited(tmp_path: Path, tmux: dict[str, str]):
    """Its status line comes after probe looked for one, and it is gone before probe looks for its process."""
    d = scratch(tmp_path, "agents", "master")
    status = d / f"{spawned(d, 'light')}.status"
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "pgrep").write_text(f"#!/bin/sh\necho 'attempts=1 exit=0 report=yes session=ccc' > '{status}'\nexit 1\n")
    (tmp_path / "bin" / "pgrep").chmod(0o755)
    assert ctl(d, {**tmux, "PATH": f"{tmp_path / 'bin'}:{tmux['PATH']}"}, "probe").split()[1] == "exited"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_stop_reaches_a_runner_that_has_forked_a_subshell(tmp_path: Path, tmux: dict[str, str]):
    """The subshell has the runner's command line, as every `$(...)` of run-worker.sh does while it runs."""
    d = scratch(tmp_path, "agents", "master")
    run = spawned(d, "light")
    (d / "run-worker.sh").write_text(
        "trap 'echo exit=stopped session=ccc > \"${0%/*}/$4.status\"; exit' TERM\n( touch \"$0.forked\"; sleep 50; : ) &\nwait\n")
    worker = Runner(["bash", str(d / "run-worker.sh"), "prompt", "light", "opus", run], process_group=0)
    try:
        assert until((d / "run-worker.sh.forked").exists), "the runner forked no subshell"
        assert "stopped dispatch-agents-light  exit=stopped" in ctl(d, tmux, "stop", "light")
    finally:
        worker.kill()
        worker.wait()


@pytest.mark.starts_process
@pytest.mark.parametrize(("worklog", "said"), [("", "(nothing written yet)"), (None, "(no worklog)")])
def test_an_empty_worklog_reads_apart_from_an_absent_one(tmp_path: Path, tmux: dict[str, str], worklog, said):
    """P4: beside an idle time of hours, a worker that has said nothing is the whole story."""
    d = scratch(tmp_path, "agents", "master")
    run = spawned(d, "hypofuzz-default")
    if worklog is not None:
        (d / f"{run}.log").write_text(worklog)
    worker = running(d, run)
    try:
        (row,) = rows(tmp_path, tmux)
    finally:
        worker.kill()
        worker.wait()
    assert row[2] == "running"
    assert row[7] == said


@pytest.mark.starts_process
def test_only_the_newest_run_of_a_ticket_shows(tmp_path: Path, tmux: dict[str, str]):
    """A resumed ticket has several runs in the manifest; the worker is one row, at its latest."""
    d = scratch(tmp_path, "agents", "master")
    old = spawned(d, "hypofuzz-default", at=int(time.time()) - 7200)
    (d / f"{old}.status").write_text("attempts=3 exit=stopped report=no session=aaa models=-\n")
    new = spawned(d, "hypofuzz-default", at=int(time.time()) - 60)
    finished(d, new)

    (row,) = rows(tmp_path, tmux)
    assert row[7] == "attempts=1 exit=0 report=yes models=claude-opus-5-5"
    assert int(row[3]) < 120


@pytest.mark.starts_process
def test_every_scratch_dir_on_the_host_is_read(tmp_path: Path, tmux: dict[str, str]):
    spawned(scratch(tmp_path, "agents", "master"), "hypofuzz-default")
    spawned(scratch(tmp_path, "jarvis", "discord-threads"), "thread-registry")
    spawned(scratch(tmp_path, ".dotfiles", "master"), "dns-filter-toggle")

    assert sorted(row[:2] for row in rows(tmp_path, tmux)) == [
        [".dotfiles/master", "dns-filter-toggle"], ["agents/master", "hypofuzz-default"],
        ["jarvis/discord-threads", "thread-registry"]]


@pytest.mark.starts_process
def test_a_scratch_dir_that_never_spawned_gives_no_row(tmp_path: Path, tmux: dict[str, str]):
    scratch(tmp_path, "agents", "master")
    assert rows(tmp_path, tmux) == []


@pytest.mark.starts_process
def test_a_scratch_dir_staged_per_feature_is_still_read(tmp_path: Path, tmux: dict[str, str]):
    """Before v1.0 a scratch dir was per feature and its worktrees carried the feature's name."""
    d = tmp_path / "agents-testing-workflow"
    d.mkdir()
    (d / "config").write_text("repo=agents\nfeature=testing-workflow\ngit=/nowhere.git\nworktrees=/nowhere\n")
    shutil.copy(SKILL / "dispatch-ctl", d / "dispatch-ctl")
    run = "dispatch-agents-testing-workflow-01-1790000000"
    (d / "manifest").write_text(
        f"dispatch-agents-testing-workflow-01\t{run}\t/nowhere/agents-testing-workflow-01-hypofuzz-default\trw\n")
    (d / f"{run}.status").write_text("attempts=1 exit=0 status=done session=ddd\n")

    (row,) = rows(tmp_path, tmux)
    assert row[:3] == ["agents/testing-workflow", "01-hypofuzz-default", "exited"]


@pytest.mark.starts_process
def test_a_probe_that_fails_over_a_manifest_is_a_row_not_an_empty_scratch_dir(tmp_path: Path, tmux: dict[str, str]):
    """A half-staged scratch dir holds runs its probe cannot read; left out, the table would read short."""
    d = scratch(tmp_path, "agents", "master")
    spawned(d, "hypofuzz-default")
    (d / "dispatch-ctl").write_text("exit 3\n")

    (row,) = rows(tmp_path, tmux)
    assert row[:3] == ["agents/master", "-", "unreadable"]
    assert "exit 3" in row[7]


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_live_session_is_a_pane_to_attach_to(tmp_path: Path, tmux: dict[str, str]):
    d = scratch(tmp_path, "agents", "master")
    finished(d, spawned(d, "hypofuzz-default"))
    session(tmux, "dispatch-agents-hypofuzz-default")

    (row,) = rows(tmp_path, tmux)
    assert row[6] == "y", "cleanup has not run, so the finished worker's scrollback is still there"


# --- the commands over those rows --------------------------------------------


@pytest.fixture
def home(tmp_path: Path) -> Path:
    """A home whose state root holds one finished worker, `hypofuzz-default` of agents/master."""
    home = tmp_path / "home"
    d = scratch(home / ROOT, "agents", "master")
    run = spawned(d, "hypofuzz-default")
    finished(d, run)
    (d / f"{run}.log").write_text("review round 4 landed\n")
    return home


def dispatch(env: dict[str, str], home: Path, *args: str, hosts: str = SELF, register_exit: int = 0,
             answers: dict[str, tuple[str, int]] | None = None, cwd: Path | None = None,
             ) -> subprocess.CompletedProcess:
    """`dispatch` in <home>, with a register that publishes <hosts> and exits <register_exit>, and an
    ssh that answers each host in <answers> with its rows and exit status."""
    env = adapters(env, home, hosts, FAKE_SSH, register_exit)
    (home / "bin" / "ssh-answers").mkdir(exist_ok=True)
    for host, (said, rc) in (answers or {}).items():
        (home / "bin" / "ssh-answers" / host).write_text(said + "\n")
        (home / "bin" / "ssh-answers" / f"{host}.rc").write_text(f"{rc}\n")
    return forked.run([DISPATCH, *args], cwd=cwd or home, timeout=60, env=env)


# The start of every register stand-in: it answers `hosts targets` alone, so a dispatch that asks
# the register anything else reads a failed register.
TARGETS_ONLY = '[ "$*" = targets ] || { echo "hosts: not a targets call: $*" >&2; exit 64; }\n'


def adapters(env: dict[str, str], home: Path, hosts: str, ssh: str, register_exit: int = 0) -> dict[str, str]:
    """<env> as `dispatch` in <home> runs in it: a register that publishes <hosts> and exits
    <register_exit>, and the ssh script <ssh>, both in <home>/bin."""
    bin_dir = home / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    (bin_dir / "hosts").write_text(f"#!/usr/bin/env bash\n{TARGETS_ONLY}printf '%s\\n' {hosts}\nexit {register_exit}\n")
    (bin_dir / "ssh").write_text(ssh)
    for f in ("hosts", "ssh"):
        (bin_dir / f).chmod(0o755)
    return {**env, "HOME": str(home), "PATH": f"{bin_dir}:{env['PATH']}", "GIT_CONFIG_GLOBAL": "/dev/null"}


def ssh_calls(home: Path) -> list[str]:
    calls = home / "bin" / "ssh.calls"
    return calls.read_text().splitlines() if calls.exists() else []


def elsewhere(slug: str, base: str = "agents/master", detail: str = "on the other host") -> tuple[str, int]:
    """A remote host's answer: one running worker, with its session up."""
    repo = base.split("/")[0]
    return f"{base}\t{slug}\trunning\t60\t5\tdispatch-{repo}-{slug}\ty\t{detail}", 0


@pytest.mark.starts_process
@pytest.mark.full_path
def test_the_hosts_are_the_registers_and_the_repos_runs_from_anywhere_in_it(home: Path, tmux: dict[str, str]):
    """The register names one host, the repo's runs another, and ps is run from a subdirectory on a
    branch no run was spawned from: both hosts are read."""
    repo = home / "repo"
    (repo / "deep" / "er").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "elsewhere", str(repo)], check=True)
    (repo / ".git" / "dispatch").mkdir()
    (repo / ".git" / "dispatch" / "runs").write_text("master\tsome-slug\tagent@far\n")

    out = dispatch(tmux, home, "ps", answers={"agent@far": elsewhere("far-away")}, cwd=repo / "deep" / "er")
    assert out.returncode == 0, out.stderr
    assert "hypofuzz-default" in out.stdout, "the register's host"
    assert "far-away" in out.stdout, "the host the repo's runs name"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_peek_prints_the_last_lines_of_the_workers_pane(home: Path, tmux: dict[str, str]):
    session(tmux, "dispatch-agents-hypofuzz-default", "seq 1 40; tmux wait-for -S printed; sleep 30")
    signalled(tmux, "printed")

    out = dispatch(tmux, home, "peek", "hypofuzz-default", "3")
    assert out.returncode == 0, out.stderr
    assert out.stdout.splitlines() == ["38", "39", "40"]
    assert "hypofuzz-default" in out.stderr, "which worker it is goes to stderr, so the pane pipes clean"


# ssh as the real one delivers a command: the arguments after the host joined into one line, run by
# the remote user's login shell, which is REMOTE_SHELL here, in the remote home.
LOGIN_SHELL_SSH = """#!/usr/bin/env bash
while [[ ${1:-} == -* ]]; do case $1 in -o) shift 2 ;; *) shift ;; esac; done
shift
cd "$REMOTE_HOME" && HOME=$REMOTE_HOME exec "$REMOTE_SHELL" -c "$*"
"""


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("shell", ["bash", "zsh"])
def test_a_remote_login_shell_hands_every_word_to_the_command_as_sent(
        tmp_path: Path, home: Path, tmux: dict[str, str], shell: str):
    """A tmux target starts with `=`, which zsh reads as the path of a command: `=name` unescaped
    never reaches tmux. The host is `agent@far`, whose home is <home> and whose login shell is
    <shell>; ps reads it, peek captures its pane and attach reaches its tmux, all through ssh."""
    login = shutil.which(shell)
    if login is None:
        pytest.skip(f"no {shell} here; the escaped form is pinned by the remote attach check")
    session(tmux, "dispatch-agents-hypofuzz-default", "printf 'said on far\\n'; tmux wait-for -S printed; sleep 30")
    here = tmp_path / "here"
    fakes = here / "bin"
    fakes.mkdir(parents=True)
    (fakes / "ssh").write_text(LOGIN_SHELL_SSH)
    (fakes / "ssh").chmod(0o755)
    (fakes / "hosts").write_text(f"#!/bin/sh\n{TARGETS_ONLY}echo agent@far\n")
    (fakes / "hosts").chmod(0o755)
    real = shutil.which("tmux", path=tmux["PATH"])
    (fakes / "tmux").write_text(
        f'#!/usr/bin/env bash\n[ "$1" = attach ] || exec {real} "$@"\necho "$*" > {here / "attached"}\n')
    (fakes / "tmux").chmod(0o755)
    env = {**tmux, "HOME": str(here), "PATH": f"{fakes}:{tmux['PATH']}", "REMOTE_HOME": str(home),
           "REMOTE_SHELL": login}

    def dispatched(*args: str) -> subprocess.CompletedProcess:
        return forked.run([DISPATCH, *args], cwd=here, env=env, timeout=60)

    listed = dispatched("ps")
    assert listed.returncode == 0, listed.stderr
    assert "agent@far" in listed.stdout and "hypofuzz-default" in listed.stdout
    signalled(tmux, "printed")
    peeked = dispatched("peek", "hypofuzz-default", "12")
    assert peeked.returncode == 0, peeked.stderr
    assert "said on far" in peeked.stdout
    attached = dispatched("attach", "hypofuzz-default")
    assert attached.returncode == 0, attached.stderr
    assert (here / "attached").read_text().strip() == "attach -t =dispatch-agents-hypofuzz-default:"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_attach_to_a_local_worker_is_tmux_outside_any_session(home: Path, tmux: dict[str, str]):
    """Inside the caller's own tmux, a plain attach refuses to nest; TMUX unset, it nests."""
    session(tmux, "dispatch-agents-hypofuzz-default")
    wrapper = home / "bin" / "tmux"
    wrapper.parent.mkdir(parents=True, exist_ok=True)
    real = shutil.which("tmux", path=tmux["PATH"])
    wrapper.write_text(
        f'#!/usr/bin/env bash\n[ "$1" = attach ] || exec {real} "$@"\n'
        f'echo "TMUX=${{TMUX-unset}} $*" > {home / "attached"}\n')
    wrapper.chmod(0o755)

    out = dispatch({**tmux, "TMUX": "/tmp/somebodys-socket,1,0"}, home, "attach", "hypofuzz-default")
    assert out.returncode == 0, out.stderr
    assert (home / "attached").read_text().strip() == "TMUX=unset attach -t =dispatch-agents-hypofuzz-default:"
    assert "prefix twice" in out.stderr


@pytest.mark.starts_process
@pytest.mark.full_path
def test_ctrl_c_in_a_pane_ends_the_run_the_way_stop_does(tmp_path: Path, tmux: dict[str, str]):
    """P5, what attach invites: a Ctrl-C leaves the status line a resume needs, rather than killing
    the runner before its last act."""
    state = tmp_path / "state"
    state.mkdir()
    stage_runner(state)
    (tmp_path / "message.md").write_text("Work it.\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "claude").write_text('#!/bin/sh\n[ "$1" = --version ] && exit 0\ntmux -S "$JOB_TMUX_SOCKET" wait-for -S started\nsleep 30\n')
    (bin_dir / "claude").chmod(0o755)
    env = {**tmux, "PATH": f"{bin_dir}:{tmux['PATH']}", "HOME": str(tmp_path), "DISPATCH_PLUGIN_DIR": str(mx(tmp_path)),
           "DISPATCH_HARNESS": "claude"}
    subprocess.run(
        ["tmux", "new-session", "-d", "-s", "runner", "-c", str(tmp_path),
         f"exec bash {state / 'run-worker.sh'} {tmp_path / 'message.md'} warm-preset opus therun"],
        env=env, check=True)
    status = state / "therun.status"
    signalled(env, "started")
    runner = os.pidfd_open(int(subprocess.run(["tmux", "display", "-p", "-t", "=runner:", "#{pane_pid}"], env=env,
                                              capture_output=True, text=True, check=True).stdout))
    subprocess.run(["tmux", "send-keys", "-t", "=runner:", "C-c"], env=env, check=True)
    # a pidfd turns readable once its process has exited
    assert select.select([runner], [], [], 60)[0], "the runner outlived the Ctrl-C"
    assert status.exists(), "no status line: the run reads as a crash and cannot be resumed"
    written = status.read_text()
    assert "exit=stopped" in written
    assert re.search(r"session=[0-9a-f-]{36}", written), f"a resume needs the session id: {written}"
    assert not (state / "therun.plugin").exists(), "the worker's view of the install outlived its run"


# --- following: ps --follow ---------------------------------------------------


# ssh to a host whose home is homes/<host> beside it: the command runs there in bash, as a login
# shell runs it, and every call is recorded host first. A host with no home is off. Once
# homes/<host>.hung exists, the host's output stops arriving and the connection drops
# ServerAliveInterval x ServerAliveCountMax seconds later on the check's clock, as ssh's keepalive
# drops it, counted from the moment it leaves homes/<host>.silent; with no keepalive it never drops.
FOLLOW_SSH = """#!/usr/bin/env bash
alive=0 count=3
while [[ ${1:-} == -* ]]; do
    case $1 in
        -o) case $2 in ServerAliveInterval=*) alive=${2#*=} ;; ServerAliveCountMax=*) count=${2#*=} ;; esac
            shift 2 ;;
        *)  shift ;;
    esac
done
host=$1; shift
here=$(dirname "$0")
printf '%s\\t%s\\n' "$host" "$*" >> "$here/ssh.calls"
home=$here/homes/$host
[ -d "$home" ] || { echo "ssh: connect to host $host: No route to host" >&2; exit 255; }
cd "$home" && HOME=$home bash -c "$*" | while IFS= read -r line; do
    [ -e "$home.hung" ] && exit
    printf '%s\\n' "$line"
done
rc=${PIPESTATUS[0]}
[ -e "$home.hung" ] || exit "$rc"
dropped=$(($(<"$DISPATCH_CLOCK") + alive * count))
touch "$home.silent"
[ "$alive" -gt 0 ] || sleep infinity
while [ "$(<"$DISPATCH_CLOCK")" -lt "$dropped" ]; do sleep 0.05; done
exit 255
"""


def until(check, within: float = 20):
    """<check>'s first truthy answer, or its last one when <within> seconds run out."""
    deadline = time.monotonic() + within
    while not (answer := check()) and time.monotonic() < deadline:
        time.sleep(0.2)
    return answer


def waited(clock: Clock, what: str, count: int) -> list[int]:
    """The clock's waits for <what>, once <count> of them have begun."""
    until(lambda: len(clock.waits(what)) >= count)
    return clock.waits(what)


@pytest.fixture
def clock(tmp_path: Path) -> Clock:
    return Clock(tmp_path / "clock")


class Following:
    """`dispatch ps --follow` in <home>, over a register that publishes <hosts> and FOLLOW_SSH, its
    output read as it arrives."""

    def __init__(self, env: dict[str, str], home: Path, hosts: str):
        self.home = home
        self.env = adapters(env, home, hosts, FOLLOW_SSH)
        self.out = ""
        self.arrived = threading.Condition()
        # A session of its own, so the check can see what of it is left once it is stopped.
        self.proc = subprocess.Popen([str(DISPATCH), "ps", "--follow"], stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, cwd=home, env=self.env, start_new_session=True)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        while chunk := os.read(self.proc.stdout.fileno(), 65536):
            with self.arrived:
                self.out += chunk.decode(errors="replace")
                self.arrived.notify_all()

    def drawn(self) -> str:
        """The table on screen now: the last whole draw, as plain text."""
        draws = [d for d in self.out.split("\x1b[H") if d.endswith("\x1b[J")]
        return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", draws[-1]) if draws else ""

    def printed(self) -> str:
        """What `dispatch ps` prints now, over the same hosts."""
        return forked.run([DISPATCH, "ps"], cwd=self.home, env=self.env, timeout=60).stdout.rstrip("\n")

    def shows(self, check, within: float = 20) -> str:
        """The table drawn once <check> holds of it, or the last one drawn when <within> seconds
        pass with no draw it holds of."""
        with self.arrived:
            self.arrived.wait_for(lambda: check(self.drawn()), timeout=within)
            return self.drawn()

    def matches_ps(self, within: float = 20) -> tuple[str, str]:
        """The drawn table and ps's output, once a draw agrees with ps or <within> seconds pass
        with none that does."""
        deadline = time.monotonic() + within
        while (drawn := self.drawn()) != (printed := self.printed()) and time.monotonic() < deadline:
            self.shows(lambda t: t != drawn, deadline - time.monotonic())
        return drawn, printed

    def logins(self, host: str) -> int:
        return sum(1 for c in ssh_calls(self.home) if c.split("\t")[0] == host)

    def left(self) -> list[str]:
        """Every process of the follow's session still running."""
        out = subprocess.run(["pgrep", "-a", "-s", str(self.proc.pid)], capture_output=True, text=True)
        return out.stdout.splitlines()

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=10)


@pytest.fixture
def follow(tmux: dict[str, str], clock: Clock) -> Iterator:
    """Starts a Following on the stand-in clock; every one started is stopped at the end, and
    anything left of it killed."""
    started: list[Following] = []

    def start(home: Path, hosts: str = SELF, **env: str) -> Following:
        started.append(Following({**tmux, "DISPATCH_CLOCK": str(clock.path), **env}, home, hosts))
        return started[-1]

    yield start
    try:
        for f in started:
            f.stop()
    finally:
        for f in started:
            try:
                os.killpg(f.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def remote(home: Path, name: str) -> Path:
    """The home of the host <name>, which FOLLOW_SSH reaches from <home>. Made before the follow
    starts, or its first connection finds a host that is off."""
    there = home / "bin" / "homes" / name
    there.mkdir(parents=True, exist_ok=True)
    return there


def aged(root: Path, repo: str, slug: str, seconds: int, clock: Clock) -> Path:
    """A finished run of <slug> spawned <seconds> ago on <clock>, whose worklog last spoke then
    too; its scratch dir."""
    d = root / f"{repo}-master"
    if not d.exists():
        d = scratch(root, repo, "master")
    run = spawned(d, slug, at=clock.now - seconds)
    log = d / f"{run}.log"
    log.write_text("said its last\n")
    os.utime(log, (clock.now - seconds, clock.now - seconds))
    finished(d, run)
    return d


@pytest.mark.starts_process
@pytest.mark.full_path
def test_following_draws_what_ps_prints(tmp_path: Path, follow, clock: Clock):
    """dispatch-ps-follow P3, across what a host's rows are read from: a worklog line, a runner
    that dies, a new run. The worklog line ends inside a character, as one cut to a length does."""
    home = tmp_path / "home"
    aged(home / ROOT, "agents", "hypofuzz-default", 7200, clock)
    d = aged(remote(home, "agent@far") / ROOT, "jarvis", "thread-registry", 9000, clock)
    live = spawned(d, "dns-filter-toggle", at=clock.now - 7200)
    log = d / f"{live}.log"
    log.write_text("working\n")
    os.utime(log, (clock.now - 7200, clock.now - 7200))
    worker = running(d, live)
    f = follow(home, f"{SELF} agent@far")
    try:
        drawn, printed = f.matches_ps()
        assert re.search(r"dns-filter-toggle +running", drawn), drawn
        assert drawn == printed

        with log.open("ab") as said:
            said.write(b"review round 2: make test 45 passed \xe2\x80\n")
        drawn, printed = f.matches_ps()
        assert "review round 2" in drawn
        assert drawn == printed

        worker.kill()
        worker.wait()
        drawn, printed = f.matches_ps()
        assert re.search(r"dns-filter-toggle +gone", drawn)
        assert drawn == printed

        finished(d, spawned(d, "late-comer", at=clock.now - 7200))
        drawn, printed = f.matches_ps()
        assert "late-comer" in drawn
        assert drawn == printed
    finally:
        worker.kill()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_silent_host_holds_up_no_other_and_comes_back_on_one_more_login(tmp_path: Path, follow, clock: Clock):
    """dispatch-ps-follow P1 and P2: a change reaches the table over the one login; while a host is
    silent the other hosts' rows still move; it turns `unreachable` once its keepalive drops it, and
    its reconnect is the only other login."""
    home = tmp_path / "home"
    aged(home / ROOT, "agents", "hypofuzz-default", 7200, clock)
    far = remote(home, "agent@far")
    aged(far / ROOT, "jarvis", "far-one", 7200, clock)
    stuck = remote(home, "agent@stuck")
    aged(stuck / ROOT, "jarvis", "stuck-one", 7200, clock)
    f = follow(home, f"{SELF} agent@far agent@stuck")
    assert "stuck-one" in f.shows(lambda t: "far-one" in t and "stuck-one" in t)
    aged(stuck / ROOT, "jarvis", "stuck-two", 7200, clock)
    assert "stuck-two" in f.shows(lambda t: "stuck-two" in t)
    assert f.logins("agent@stuck") == 1

    stuck.with_suffix(".hung").touch()
    assert until(stuck.with_suffix(".silent").exists)
    aged(far / ROOT, "jarvis", "far-two", 7200, clock)
    aged(home / ROOT, "agents", "here-two", 7200, clock)
    table = f.shows(lambda t: "far-two" in t and "here-two" in t)
    assert "far-two" in table and "here-two" in table and "stuck-one" in table
    assert "unreachable" not in table, "the keepalive dropped the host before its time"

    clock.advance(30)
    table = f.shows(lambda t: "unreachable" in t)
    assert "stuck-one" not in table and "no answer from the host" in table
    stuck.with_suffix(".hung").unlink()
    (back,) = waited(clock, "backoff agent@stuck", 1)
    assert back == clock.now + 2, "the first reconnect waits 2 s"
    clock.advance(2)
    assert "stuck-one" in f.shows(lambda t: "stuck-one" in t)
    assert f.logins("agent@stuck") == 2


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_host_that_is_off_is_asked_less_and_less_often(tmp_path: Path, follow, clock: Clock):
    """dispatch-ps-follow P1: a host that stays off costs a login per backoff, which doubles: 2,
    then 4, then 8 seconds after each failed login, where a fixed retry would wait 2 each time."""
    home = tmp_path / "home"
    aged(home / ROOT, "agents", "hypofuzz-default", 7200, clock)
    f = follow(home, f"{SELF} agent@off")
    for logins, wait in ((1, 2), (2, 4), (3, 8)):
        waits = waited(clock, "backoff agent@off", logins)
        assert waits[-1] == clock.now + wait, waits
        assert f.logins("agent@off") == logins
        clock.advance(wait)
    assert until(lambda: f.logins("agent@off") == 4), f.logins("agent@off")


def test_the_machines_clock_ends_a_wait_at_its_deadline_or_once_it_is_stopped(monkeypatch: pytest.MonkeyPatch):
    """What every loop of dispatch waits through when no check stands in for it, over a machine whose
    second is 1000 and whose sleeps and event waits are noted and not slept."""
    slept: list[float] = []
    stop = threading.Event()
    monkeypatch.setattr(time, "time", lambda: 1000.0)
    monkeypatch.setattr(time, "sleep", slept.append)
    monkeypatch.setattr(stop, "wait", lambda left: slept.append(left) or stop.is_set())
    clock = MachineClock()
    assert [clock.wait_until(1060), clock.wait_until(999), clock.wait_until(1060, stop)] == [False, False, False]
    assert slept == [60, 0, 60]
    stop.set()
    assert clock.wait_until(1060, stop) is True


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_host_silent_from_the_start_holds_up_no_other(tmp_path: Path, follow, clock: Clock):
    """dispatch-ps-follow P2 before the first frame: the hosts that answered are drawn at once, the
    silent one as `connecting` until its connection drops."""
    home = tmp_path / "home"
    aged(home / ROOT, "agents", "hypofuzz-default", 7200, clock)
    stuck = remote(home, "agent@stuck")
    aged(stuck / ROOT, "jarvis", "stuck-one", 7200, clock)
    stuck.with_suffix(".hung").touch()
    f = follow(home, f"{SELF} agent@stuck")
    table = f.shows(lambda t: "hypofuzz-default" in t)
    assert "hypofuzz-default" in table
    assert re.search(r"agent@stuck +- +- +connecting", table), table
    assert until(stuck.with_suffix(".silent").exists)
    clock.advance(30)
    assert "unreachable" in f.shows(lambda t: "unreachable" in t)


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_stopped_follow_leaves_nothing_running(tmp_path: Path, follow, clock: Clock):
    """Its loops on the hosts end with it, rather than scanning on for nobody."""
    home = tmp_path / "home"
    aged(home / ROOT, "agents", "hypofuzz-default", 7200, clock)
    aged(remote(home, "agent@far") / ROOT, "jarvis", "far-one", 7200, clock)
    f = follow(home, f"{SELF} agent@far")
    assert "far-one" in f.shows(lambda t: "far-one" in t)
    assert any("--follow" in p for p in f.left())

    f.stop()
    assert until(lambda: not f.left(), within=10), f.left()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_host_the_register_comes_to_publish_is_followed(tmp_path: Path, follow, clock: Clock):
    """dispatch-ps-follow P3: ps asks for the hosts on every run, and a follow asks again every half
    minute."""
    home = tmp_path / "home"
    aged(home / ROOT, "agents", "hypofuzz-default", 7200, clock)
    aged(remote(home, "agent@far") / ROOT, "jarvis", "far-one", 7200, clock)
    f = follow(home)
    assert "hypofuzz-default" in f.shows(lambda t: "hypofuzz-default" in t)
    (home / "bin" / "hosts").write_text(f"#!/usr/bin/env bash\n{TARGETS_ONLY}printf '%s\\n' {SELF} agent@far\n")
    clock.advance(30)
    drawn, printed = f.matches_ps()
    assert "far-one" in drawn
    assert drawn == printed


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_register_that_comes_to_fail_is_a_row_and_writes_nothing_over_the_table(tmp_path: Path, follow, clock: Clock):
    """dispatch-ps P2 in a follow: the hosts it had stay, and what the register says of its failure
    never reaches the terminal the table is drawn on."""
    home = tmp_path / "home"
    aged(home / ROOT, "agents", "hypofuzz-default", 7200, clock)
    f = follow(home)
    assert "hypofuzz-default" in f.shows(lambda t: "hypofuzz-default" in t)
    (home / "bin" / "hosts").write_text(f"#!/usr/bin/env bash\necho {SELF}\necho 'hosts: half a register' >&2\nexit 1\n")
    clock.advance(30)
    assert "incomplete" in f.shows(lambda t: "incomplete" in t)
    assert "hosts: half a register" not in f.out


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_table_taller_than_the_screen_keeps_its_header_and_tally(tmp_path: Path, follow, clock: Clock):
    """Printed whole, it would scroll on every draw. LINES is the height with no terminal."""
    home = tmp_path / "home"
    for n in range(10):
        aged(home / ROOT, "agents", f"ticket-{n}", 7200, clock)
    f = follow(home, LINES="8")
    printed = f.printed().splitlines()
    assert len(printed) == 13, "a header, ten rows, a blank line and the tally"
    drawn = f.shows(lambda t: "ticket-" in t).splitlines()
    assert drawn == [*printed[:5], "(6 more rows than the screen holds)", *printed[-2:]]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
