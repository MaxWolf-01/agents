"""`run-checks` run as its callers run it, on machines that are second homes here, reached by a stand-in ssh; `hosts`,
git, rsync and pytest are the real ones. The oracles: the command's own exit, output and files, and what is left in the
machine's home and process table."""

import fcntl
import json
import os
import select
import signal
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

COMMAND = Path(__file__).resolve().parents[2] / "bin" / "run-checks"
# A connection that follows a run is a process group of its own, named in `follows`, for a check to cut.
SSH = r"""#!/usr/bin/env bash
while [[ $1 = -* ]]; do case $1 in -o|-l) shift 2 ;; *) shift ;; esac; done
target=$1 name=${1#*@}; shift
export HOME=$FAKES/$name PATH=$FAKES/$name/bin:$PATH
cd "$HOME"
case $* in *"tail -c"*) setsid bash -c "$*" & echo $! >> "$FAKES/follows"; wait $!; exit ;; esac
bash -c "$*"
"""
ROOT = Path(__file__).resolve().parents[3]
SHELL = """{ inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.11";
  outputs = { nixpkgs, ... }: { devShells = nixpkgs.lib.mapAttrs (_: pkgs: { default = pkgs.mkShellNoCC { packages = [ pkgs.hello ]; }; }) nixpkgs.legacyPackages; }; }
"""
TESTS = """import os, pytest

@pytest.mark.needs("gpu")
def test_forward():
    assert os.environ["QUEUED"] == "1"

@pytest.mark.needs("camera")
def test_photo(): pass

def test_plain(): pass
"""


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repo here, and two machines: agent@plain, and agent@gpus, which has a GPU and its queue, and comes last."""
    fakes = tmp_path / "machines"
    for name in ("plain", "gpus"):
        (fakes / name / "bin").mkdir(parents=True)
        executable(fakes / name / "bin/host-slots", '#!/bin/sh\n[ "$1" = count ] && echo 0 4\nexit 0\n')
    executable(fakes / "gpus/bin/gpu-run", '#!/bin/sh\necho "$@" >> "$HOME/queued"; while [ "$1" != -- ]; do shift; done; shift; QUEUED=1 exec "$@"\n')
    executable(tmp_path / "bin/ssh", SSH)
    (tmp_path / "machines.json").write_text(json.dumps([
        dict(name=name, workers=[dict(user="agent", account="personal", has=has, withholds=withholds, placement=placement)])
        for name, has, withholds, placement in (("plain", [], ["gpu"], None), ("gpus", ["gpu"], [], "last"))]))
    for name, value in dict(PATH=f"{tmp_path / 'bin'}:{os.environ['PATH']}", FAKES=fakes, MACHINES_FILE=tmp_path / "machines.json",
                            XDG_STATE_HOME=tmp_path / "state", UV_CACHE_DIR=said("uv", "cache", "dir"), UV_PYTHON_INSTALL_DIR=said("uv", "python", "dir"),
                            NIX_CACHE_HOME=os.environ.get("NIX_CACHE_HOME") or Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "nix",
                            ROOM_DIR="/dev/null", DISPATCH_ACCOUNT="personal", GIT_CONFIG_GLOBAL="/dev/null", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t").items():
        monkeypatch.setenv(name, str(value))
    for name in ("CHECK_OFFERS", "CHECK_ONLY", "CHECK_REPORT", "PYTEST_ADDOPTS"):
        monkeypatch.delenv(name, raising=False)
    repo = tmp_path / "repo"
    said("git", "init", "-q", "-b", "main", str(repo))
    commit(repo, "kept.txt", "committed\n")
    commit(repo, "pytest.ini", "[pytest]\n")  # its root, wherever another project's setup.py sits above it
    return repo


def executable(path: Path, text: str) -> None:
    path.parent.mkdir(exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def said(*command: str, cwd: Path | None = None) -> str:
    return subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def commit(repo: Path, name: str, text: str) -> None:
    (repo / name).write_text(text)
    said("git", "add", name, cwd=repo)
    said("git", "-c", "commit.gpgsign=false", "commit", "-q", "-m", name, cwd=repo)


def run(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(COMMAND), *args], cwd=repo, capture_output=True, text=True, timeout=90)


def left_on(repo: Path, machine: str) -> list[str]:
    home = repo.parent / "machines" / machine
    return [path.name for path in (home / ".cache/mx-runs").glob("*")]


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_command_runs_on_the_commit_there_and_its_status_output_and_files_are_here_afterwards(repo: Path) -> None:
    (repo / "kept.txt").write_text("not committed\n")
    done = run(repo, "--bring", "made", "--bring", "never", "sh", "-c",
               'cat kept.txt; echo "$HOME"; git status --porcelain; mkdir made; echo it > made/file; touch "$TMPDIR/left"; echo "$TMPDIR" > made/tmp; '
               "exit 7")
    assert done.returncode == 7, done.stderr
    assert "committed\n" in done.stdout and "not committed" not in done.stdout and str(repo.parent / "machines/plain") in done.stdout
    assert (repo / "made/file").read_text() == "it\n"
    assert "1 uncommitted changes here are not in" in done.stderr and "left no never on agent@plain" in done.stderr
    log = next((repo.parent / "state/run-checks").glob("*/1.log"))
    assert log.read_text() == done.stdout and f"exited 7, its output in {log}" in done.stderr
    assert left_on(repo, "plain") == [] and not Path((repo / "made/tmp").read_text().strip()).exists()
    assert [path.name for path in (repo.parent / "machines/plain/.cache/mx-kept").glob("*.git")] == [f"{str(repo).replace('/', '%')}.git"]


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.user_systemd
def test_a_run_is_held_to_its_memory_and_what_it_leaves_running_ends_with_it(repo: Path) -> None:
    done = run(repo, "--needs", "mem=1G", "--bring", "pid", "sh", "-c",
               "setsid sleep 300 > /dev/null 2>&1 & echo $! > pid; cat /sys/fs/cgroup$(cut -d: -f3 /proc/self/cgroup)/memory.max")
    assert (done.returncode, done.stdout) == (0, f"{2**30}\n"), done.stderr
    assert not Path(f"/proc/{(repo / 'pid').read_text().strip()}").exists()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_test_runs_on_the_machine_that_has_what_it_needs_and_one_no_machine_has_fails_the_run_by_name(repo: Path) -> None:
    commit(repo, "test_t.py", TESTS)
    pytest_there = ("uv", "run", "--quiet", "--offline", "--with", "pytest", "--with", "pytest-xdist", "pytest", "-q", "-n", "2",
                    "-p", "no:cacheprovider", "--junitxml=r.xml")
    done = run(repo, "--bring", "r.xml", *pytest_there)
    assert done.returncode == 1, done.stderr
    lines = [line.removeprefix("run-checks:").strip() for line in done.stderr.splitlines()]
    assert "ran there: test_t.py::test_forward (needs gpu)" in lines[lines.index(next(line for line in lines if line.startswith("agent@gpus ran"))):]
    assert lines[-1] == "ran nowhere: test_t.py::test_photo (needs camera)"
    assert any(line.startswith("agent@plain ran everything but 2 tests it left and exited 0") for line in lines)
    assert "test_plain" in (repo / "r.xml").read_text() and "test_forward" in (repo / "r.xml.2").read_text()
    assert "1 passed, 2 skipped" in done.stdout and "--eta 10m" in (repo.parent / "machines/gpus/queued").read_text()
    said("git", "rm", "-q", "test_t.py", cwd=repo)
    commit(repo, "test_t.py", TESTS.replace('needs("camera")', 'needs("sh")'))
    assert run(repo, *pytest_there).returncode == 0
    assert run(repo, "--needs", "camera", "true").returncode == 125


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_call_that_failed_waits_for_no_busy_machine(repo: Path) -> None:
    executable(repo.parent / "machines/gpus/bin/host-slots", '#!/bin/sh\n[ "$1" = count ] && echo 4 4\nexit 0\n')
    commit(repo, "test_t.py", TESTS + "\ndef test_broken(): assert False\n")
    done = run(repo, "uv", "run", "--quiet", "--with", "pytest", "pytest", "-q")
    assert done.returncode == 1 and "ran nowhere: test_t.py::test_forward (needs gpu)" in done.stderr, done.stderr


@pytest.mark.starts_process
@pytest.mark.full_path
def test_what_a_run_prints_reaches_a_reader_slower_than_it_whatever_ssh_does_to_its_stderr(repo: Path) -> None:
    """2026-12-27, under `job run`: ssh makes the stderr it is given non-blocking, which was one pipe with stdout, and a write to the full pipe ended the call."""
    unblocks = "python3 -c 'import os; os.set_blocking(2, False)'; echo ssh says >&2\n"
    executable(repo.parent / "bin/ssh", SSH.replace("\n", f"\n{unblocks}", 1))
    ours, theirs = os.pipe()
    fcntl.fcntl(theirs, fcntl.F_SETPIPE_SZ, 4096)  # a write of what comes at once always finds it full
    call = subprocess.Popen([str(COMMAND), "sh", "-c", "seq 100000; exit 3"], cwd=repo, stdout=theirs, stderr=theirs)
    os.close(theirs)
    with open(ours, "rb") as reader:
        lines = reader.read().decode().splitlines()
    assert call.wait() == 3, lines[-5:]
    assert [line for line in lines if line.isdigit()] == [str(number) for number in range(1, 100001)]
    assert "ssh says" in lines[lines.index("100000"):], "what ssh said while it followed the run"


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("others", ["full", "gone once placed"])
def test_a_command_that_waits_for_no_machine_runs_here_whatever_slots_are_held(repo: Path, monkeypatch: pytest.MonkeyPatch, others: str) -> None:
    here = repo.parent / "home"
    here.mkdir()
    monkeypatch.setenv("HOME", str(here))
    executable(repo.parent / "bin/host-slots", '#!/bin/sh\n[ "$1" = count ] && echo 4 4\nexit 3\n')
    if others == "full":
        for name in ("plain", "gpus"):
            executable(repo.parent / f"machines/{name}/bin/host-slots", '#!/bin/sh\n[ "$1" = count ] && echo 4 4\nexit 3\n')
    else:
        executable(repo.parent / "bin/ssh", SSH.replace("case $*", 'case $* in *receive-pack*) echo "no route" >&2; exit 255 ;; esac\ncase $*', 1))
    done = run(repo, "--or-here", "sh", "-c", "pwd; exit 4")
    assert done.returncode == 4 and str(here / ".cache/mx-runs") in done.stdout, done.stderr
    assert "looking again" not in done.stderr and left_on(repo, "plain") == []


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize(("shell", "checked_on"), [(False, "home"), (True, "machines/plain")])
def test_a_landings_check_leaves_this_machine_only_with_the_dev_shell_that_brings_its_tools(
        repo: Path, monkeypatch: pytest.MonkeyPatch, shell: bool, checked_on: str) -> None:
    """2026-12-26, the dotfiles: a merge's check went to a machine without the `sops` it calls, which nobody had said it needs.
    `hello` is in the shell, and on no machine's PATH."""
    here = repo.parent / "home"
    here.mkdir()
    monkeypatch.setenv("HOME", str(here))
    if shell:
        commit(repo, "flake.lock", (ROOT / "flake.lock").read_text())
        commit(repo, "flake.nix", SHELL)
    said("git", "checkout", "-q", "-b", "feature", cwd=repo)
    commit(repo, "Makefile", f"check:\n\t@{'hello &&' if shell else '! command -v hello &&'} echo \"$$HOME\" > '{repo.parent}/checked-on'\n")
    said("git", "checkout", "-q", "main", cwd=repo)
    landed = subprocess.run([str(COMMAND.with_name("mq")), "merge", "feature", "--into", "main"], cwd=repo, input="it lands\n", capture_output=True, text=True, timeout=90)
    assert landed.returncode == 0, landed.stderr
    assert (repo.parent / "checked-on").read_text().strip() == str(repo.parent / checked_on)


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_sessions_repo_goes_to_its_own_accounts_worker_alone(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DISPATCH_ACCOUNT", "work")
    done = run(repo, "true")
    assert done.returncode == 125 and "no host on account work" in done.stderr, done.stderr


@pytest.fixture
def held(repo: Path) -> Callable[[], tuple[subprocess.Popen[str], Path]]:
    """Starts a call whose command waits for `go`, and hands it on once the command has printed that it runs."""
    fifo = repo.parent / "go"
    os.mkfifo(fifo)
    calls = []

    def start() -> tuple[subprocess.Popen[str], Path]:
        call = subprocess.Popen([str(COMMAND), "sh", "-c", f"echo started $$; echo run >> {repo.parent}/runs; cat {fifo}; exit 3"], cwd=repo,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        calls.append(call)
        assert select.select([call.stdout], [], [], 60)[0], "the command never started there"
        assert call.stdout.readline().startswith("started")
        return call, fifo

    yield start
    for call in calls:
        if call.poll() is None:
            os.killpg(call.pid, signal.SIGKILL)
        call.communicate()


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("after", ["a line that drops", "a call that was killed"])
def test_a_run_outlasts_the_line_and_the_call_and_its_result_is_the_one_runs(repo: Path, held, after: str) -> None:
    call, go = held()
    if after == "a call that was killed":
        os.killpg(call.pid, signal.SIGKILL)
        call.wait()
        call, _ = held()
    else:
        os.killpg(int((repo.parent / "machines/follows").read_text().split()[-1]), signal.SIGKILL)
        for line in call.stderr:
            if "no connection" in line:
                break
    go.write_text("the end\n")
    out, err = call.communicate(timeout=60)
    assert call.returncode == 3, err
    assert out == "the end\n" and (repo.parent / "runs").read_text() == "run\n"
    assert left_on(repo, "plain") == []


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_run_cut_off_there_gives_no_result_and_the_same_call_starts_it_anew(repo: Path, held) -> None:
    call, go = held()
    tree = next((repo.parent / "machines/plain/.cache/mx-runs").iterdir())
    scratch = Path((tree / "stop").read_text().split()[-1])
    assert scratch.is_dir()
    os.killpg(int((tree / "pid").read_text()), signal.SIGKILL)
    _, err = call.communicate(timeout=60)
    assert call.returncode == 125 and "was cut off" in err and left_on(repo, "plain") == [] and not scratch.exists()
    call, go = held()
    go.write_text("the end\n")
    assert call.wait(60) == 3


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_machine_whose_last_slot_went_meanwhile_is_asked_again(repo: Path) -> None:
    executable(repo.parent / "machines/plain/bin/host-slots",
               '#!/bin/sh\n[ "$1" = count ] && echo 0 4 && exit\n[ -e "$HOME/asked" ] || { touch "$HOME/asked"; exit 3; }\n')
    done = run(repo, "sh", "-c", "exit 4")
    assert done.returncode == 4 and "had no slot after all" in done.stderr and left_on(repo, "plain") == []


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_call_that_is_stopped_ends_its_run_there(repo: Path, held) -> None:
    call, _ = held()
    call.stderr.close()  # as whoever stops it may, having gone themselves
    call.send_signal(signal.SIGTERM)
    os.killpg(call.pid, signal.SIGTERM)
    call.wait(60)
    assert left_on(repo, "plain") == []
    assert not list((repo.parent / "state/run-checks").glob("*/state.json"))


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_call_stopped_while_its_machine_is_out_of_reach_keeps_hold_of_the_run(repo: Path, held) -> None:
    call, go = held()
    ssh = repo.parent / "bin/ssh"
    works = ssh.read_text()
    ssh.write_text("#!/bin/sh\nexit 255\n")
    os.killpg(int((repo.parent / "machines/follows").read_text().split()[-1]), signal.SIGKILL)
    for line in call.stderr:
        if "no connection" in line:
            break
    os.killpg(call.pid, signal.SIGINT)
    _, err = call.communicate(timeout=60)
    assert "the run goes on there" in err
    ssh.write_text(works)
    call, _ = held()
    go.write_text("the end\n")
    assert call.wait(60) == 3 and (repo.parent / "runs").read_text() == "run\n"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_where_no_list_names_machines_the_command_runs_on_this_one(repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MACHINES_FILE", str(tmp_path / "none.json"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    done = run(repo, "--needs", "sh", "sh", "-c", "pwd; exit 4")
    assert done.returncode == 4 and str(tmp_path / "home/.cache/mx-runs") in done.stdout, done.stderr
    assert run(repo, "--needs", "camera", "true").returncode == 125
