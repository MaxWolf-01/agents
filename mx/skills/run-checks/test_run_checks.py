"""`run-checks` run as its callers run it, on machines that are second homes here, reached by a stand-in ssh; `hosts`,
git, rsync and pytest are the real ones. The oracles: the command's own exit, output and files, and what is left in the
machine's home and process table."""

import contextlib
import fcntl
import json
import os
import select
import signal
import subprocess
import time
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
  outputs = { nixpkgs, ... }: { devShells = nixpkgs.lib.mapAttrs (_: pkgs: { default = pkgs.mkShellNoCC { packages = [ pkgs.hello pkgs.python3 ]; }; }) nixpkgs.legacyPackages; }; }
"""
# Room on a machine, whose home holds a pipe named `full` while it has none. It knows no `--may`.
ROOM = """#!/usr/bin/env bash
[ "$*" != "run --help" ] || exit 0
if [ "$1" = list ]; then
    [ -e ~/full ] && spare=0 || spare=20
    echo '{"spare": '$spare', "battery": false, "free": 20, "most": 30, "worker": null, "first_worker": null, "now": [], "next": []}'; exit
fi
while [ "$1" != -- ]; do [ "$1" != --as ] || as=$2; shift; done; shift
[ ! -e ~/full ] || { echo "room: $as waits for room" >&2; cat ~/full; }
exec "$@"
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
               'cat kept.txt; echo "$HOME"; as=written; echo "${as%ten}"; git status --porcelain; mkdir made; echo it > made/file; mkdir "$TMPDIR/left"; touch "$TMPDIR/left/file"; chmod a-w "$TMPDIR/left"; echo "$TMPDIR" > made/tmp; '
               "exit 7")
    assert done.returncode == 7, done.stderr
    assert "committed\n" in done.stdout and "\nwrit\n" in done.stdout and "not committed" not in done.stdout and str(repo.parent / "machines/plain") in done.stdout
    assert (repo / "made/file").read_text() == "it\n"
    assert "1 uncommitted changes here are not in" in done.stderr and "left no never on agent@plain" in done.stderr
    log = next((repo.parent / "state/run-checks").glob("*/1.log"))
    assert log.read_text().endswith(done.stdout) and f"exited 7, its output in {log}" in done.stderr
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
def test_a_command_whose_machines_cannot_be_sent_it_runs_here(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    here = repo.parent / "home"
    here.mkdir()
    monkeypatch.setenv("HOME", str(here))
    executable(repo.parent / "bin/ssh", SSH.replace("case $*", 'case $* in *receive-pack*) echo "no route" >&2; exit 255 ;; esac\ncase $*', 1))
    done = run(repo, "sh", "-c", "pwd; exit 4")
    assert done.returncode == 4 and str(here / ".cache/mx-runs") in done.stdout, done.stderr
    assert left_on(repo, "plain") == left_on(repo, "gpus") == []


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_command_that_waits_for_room_on_one_machine_starts_on_another_that_has_room_first(repo: Path) -> None:
    for name in ("plain", "gpus"):
        os.mkfifo(repo.parent / f"machines/{name}/full")
        executable(repo.parent / f"machines/{name}/bin/room", ROOM)
    call = subprocess.Popen([str(COMMAND), "--as", "the check", "sh", "-c", "pwd; exit 4"], cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    waited = next(line for line in call.stderr if "waits for room" in line)
    (repo.parent / "machines/gpus/full").unlink()
    out, err = call.communicate(timeout=90)
    assert waited == "room: the check waits for room\n" and call.returncode == 4, err
    assert "machines/gpus/" in out and left_on(repo, "plain") == left_on(repo, "gpus") == []


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize(("shell", "checked_on"), [(False, "home"), pytest.param(True, "machines/plain", marks=pytest.mark.needs("nix"))])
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
    commit(repo, "Makefile", f"check:\n\t@{'hello && [ "$$(dirname "$$TMPDIR")" = /tmp ] && python3 -c "import importlib.util as u; assert u.find_spec(\'check_needs\')" &&' if shell else '! command -v hello &&'} echo \"$$HOME\" > '{repo.parent}/checked-on'\n")
    said("git", "checkout", "-q", "main", cwd=repo)
    landed = subprocess.run([str(COMMAND.with_name("mq")), "merge", "feature", "--into", "main"], cwd=repo, input="it lands\n", capture_output=True, text=True, timeout=90)
    assert landed.returncode == 0, landed.stderr
    assert (repo.parent / "checked-on").read_text().strip() == str(repo.parent / checked_on)


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.needs("nix")
@pytest.mark.parametrize(("name", "entered"), [("default", "yes"), ("relay", "no")])
def test_a_command_enters_the_default_dev_shell_alone(repo: Path, name: str, entered: str) -> None:
    """2027-01-01, jarvis: its flake has dev shells for two of its parts and no default one, and every check failed in `nix develop`."""
    commit(repo, "flake.lock", (ROOT / "flake.lock").read_text())
    commit(repo, "flake.nix", SHELL.replace("default =", f"{name} ="))
    done = run(repo, "sh", "-c", "command -v hello > /dev/null && echo yes || echo no")
    assert (done.returncode, done.stdout) == (0, f"{entered}\n"), done.stderr
    assert ("has no default dev shell" in done.stdout + done.stderr) == (entered == "no") or "has no default dev shell" in next((repo.parent / "state/run-checks").glob("*/1.log")).read_text()


@pytest.fixture
def laptop(repo: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[str]]:
    """This machine as a laptop that takes agents' work by word, with a camera, which neither of the two others has, and an
    agent's shell on it. Gives the command that asks the real `room` something there, outside any heavy run this test is in."""
    here, listed = repo.parent / "home", repo.parent / "room"
    for made in (here, listed):
        made.mkdir()
    for name in ("lock", "by-word"):
        (listed / name).touch()
    executable(repo.parent / "own/camera", "#!/bin/sh\n")
    executable(repo.parent / "bin/ssh", SSH.replace("bin:$PATH", "bin:$THEIRS ROOM_DIR=/dev/null"))
    for name, value in dict(HOME=here, PATH=f"{repo.parent}/own:{COMMAND.parent}:{os.environ['PATH']}", THEIRS=os.environ["PATH"], ROOM_DIR=listed, ROOM_MAY="1").items():
        monkeypatch.setenv(name, str(value))
    return lambda *asked: ["systemd-run", "--user", "--scope", "--quiet", "--collect", "--", "room", *asked]


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.user_systemd
def test_a_check_that_waits_on_a_laptop_as_it_closes_gives_no_result_and_is_not_red(repo: Path, laptop: Callable[..., list[str]]) -> None:
    if subprocess.run(laptop("open", "--until", time.strftime("%H:%M", time.localtime(time.time() + 3600)))).returncode == 3:
        pytest.skip("this machine runs on battery")
    fifo = repo.parent / "go"
    os.mkfifo(fifo)
    under_way = subprocess.Popen(laptop("run", "--needs", "0.1G", "--", "sh", "-c", f"echo up; cat {fifo}"), env=os.environ | {"ROOM_MAY": "0"}, stdout=subprocess.PIPE, text=True)
    assert under_way.stdout.readline() == "up\n"
    call = subprocess.Popen([str(COMMAND), "--here", "--needs", "mem=1G", "touch", str(repo.parent / "ran")], cwd=repo, stderr=subprocess.PIPE, text=True)
    waited = next(line for line in call.stderr if "waits for room" in line)
    subprocess.run(laptop("close"), check=True)
    fifo.write_text("")
    _, err = call.communicate(timeout=240)
    assert under_way.wait(60) == 0 and "this machine takes one heavy run at a time" in waited
    assert call.returncode == 125 and "takes the check no longer" in err and "is closed for agents' work while gpus or plain answers" in err, err
    assert not (repo.parent / "ran").exists() and list((repo.parent / "home/.cache/mx-runs").iterdir()) == []


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.user_systemd
def test_on_a_closed_laptop_only_the_tests_nothing_else_can_run_start_and_as_a_heavy_run(repo: Path, laptop: Callable[..., list[str]]) -> None:
    where = f"""(): open({str(repo.parent / "ran")!r}, "a").write(f"{{os.environ['HOME']}} {{os.environ.get('ROOM_MAY')}} {{open('/proc/self/cgroup').read()}}")"""
    commit(repo, "test_t.py", TESTS.replace('needs("gpu")', 'needs("sh")').replace(':\n    assert os.environ["QUEUED"] == "1"', where[2:]).replace("(): pass", where))
    checked = ("--needs", "mem=1G", "uv", "run", "--quiet", "--offline", "--with", "pytest", "pytest", "-q", "-p", "no:cacheprovider")
    refused = run(repo, "--here", *checked)
    assert refused.returncode == 125 and "is closed for agents' work while gpus or plain answers" in refused.stderr and not (repo.parent / "ran").exists(), refused.stderr
    done = run(repo, *checked)
    assert done.returncode == 0 and "ran there: test_t.py::test_photo (needs camera)" in done.stderr, done.stderr
    *others, photo = [line.split(" ", 2) for line in (repo.parent / "ran").read_text().splitlines()]
    assert [(home, may) for home, may, _ in others] == [(str(repo.parent / "machines/plain"), "None")] * 2
    assert photo[:2] == [str(repo.parent / "home"), "None"] and "/room-" in photo[2]


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.user_systemd
def test_a_landing_on_a_closed_laptop_is_refused_an_agent_and_let_through_for_a_person(repo: Path, laptop: Callable[..., list[str]], monkeypatch: pytest.MonkeyPatch) -> None:
    def lands() -> subprocess.CompletedProcess[str]:  # by `commit`, which can ask for less than the 4G the machine may not have free
        return subprocess.run([str(COMMAND.with_name("mq")), "commit", "--into", "main", "--build", "git -c commit.gpgsign=false commit -q --allow-empty -m new", "--needs", "mem=1G",
                               "--check", f"echo $HOME > {repo.parent}/ran"], cwd=repo, capture_output=True, text=True, timeout=240)
    refused = lands()
    assert refused.returncode == 1 and "is closed for agents' work while gpus or plain answers" in refused.stderr and "gave no result" in refused.stderr, refused.stderr
    assert not (repo.parent / "ran").exists()
    monkeypatch.delenv("ROOM_MAY")
    landed = lands()
    assert landed.returncode == 0 and (repo.parent / "ran").read_text() == f"{repo.parent}/home\n", landed.stderr


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.user_systemd
def test_a_landings_deadline_stands_still_while_its_check_waits_for_room(repo: Path, laptop: Callable[..., list[str]]) -> None:
    if subprocess.run(laptop("open", "--until", time.strftime("%H:%M", time.localtime(time.time() + 3600)))).returncode == 3:
        pytest.skip("this machine runs on battery")
    fifo = repo.parent / "go"
    os.mkfifo(fifo)
    under_way = subprocess.Popen(laptop("run", "--needs", "0.1G", "--", "sh", "-c", f"echo up; cat {fifo}"), env=os.environ | {"ROOM_MAY": "0"}, stdout=subprocess.PIPE, text=True)
    assert under_way.stdout.readline() == "up\n"
    call = subprocess.Popen([str(COMMAND.with_name("mq")), "commit", "--into", "main", "--build", "git -c commit.gpgsign=false commit -q --allow-empty -m new", "--needs", "mem=1G",
                             "--check", "echo it ran"], cwd=repo, stderr=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True)
    said = []
    for line in call.stderr:
        said.append(line)
        if "room: echo it ran waits for room" in line:
            break
    assert any(line.startswith("mq: `echo it ran` waits for room, 7200 s more at most, and its deadline stands still") for line in said), said
    fifo.write_text("")
    _, err = call.communicate(timeout=240)
    assert under_way.wait(60) == 0 and call.returncode == 0 and "mq: `echo it ran` waits for room no longer, after " in err, err


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.user_systemd
def test_a_check_a_person_sends_to_a_laptop_that_closes_is_refused_there_until_it_opens(repo: Path, laptop: Callable[..., list[str]], monkeypatch: pytest.MonkeyPatch) -> None:
    """The laptop is agent@plain here, and the call comes from a machine that takes any run."""
    opens = laptop("open", "--until", time.strftime("%H:%M", time.localtime(time.time() + 3600)))
    if subprocess.run(opens).returncode == 3:
        pytest.skip("this machine runs on battery")
    executable(repo.parent / "machines/plain/bin/scanner", "#!/bin/sh\n")
    executable(repo.parent / "bin/ssh", SSH.replace("bin:$PATH", f"bin:{COMMAND.parent}:$PATH\n[ $name != plain ] || export ROOM_DIR={repo.parent}/room"))
    fifo = repo.parent / "go"
    os.mkfifo(fifo)
    under_way = subprocess.Popen(laptop("run", "--needs", "0.1G", "--", "sh", "-c", f"echo up; cat {fifo}"), env=os.environ | {"ROOM_MAY": "0"}, stdout=subprocess.PIPE, text=True)
    assert under_way.stdout.readline() == "up\n"
    sender = {name: value for name, value in os.environ.items() if name != "ROOM_MAY"} | {"ROOM_DIR": "/dev/null"}
    call = subprocess.Popen([str(COMMAND), "--needs", "scanner", "--needs", "mem=1G", "sh", "-c", "echo $HOME"], cwd=repo, env=sender, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    next(line for line in call.stderr if "waits for room" in line)
    subprocess.run(laptop("close"), check=True)
    fifo.write_text("")
    refused = [next(line for line in call.stderr if "is closed for agents' work while" in line), next(line for line in call.stderr if "takes the check no longer" in line)]
    assert under_way.wait(60) == 0 and "agent@plain" in refused[1]
    subprocess.run(opens, check=True)
    out, err = call.communicate(timeout=240)
    assert call.returncode == 0 and out == f"{repo.parent}/machines/plain\n", err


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
def test_a_run_cut_off_there_starts_on_another_machine(repo: Path, held) -> None:
    call, go = held()
    tree = next((repo.parent / "machines/plain/.cache/mx-runs").iterdir())
    scratch = Path((tree / "stop").read_text().split()[-1])
    assert scratch.is_dir()
    os.killpg(int((tree / "pid").read_text()), signal.SIGKILL)
    assert call.stdout.readline().startswith("started")
    go.write_text("the end\n")
    out, err = call.communicate(timeout=60)
    assert (call.returncode, out) == (3, "the end\n") and "agent@plain was cut off" in err and "goes to agent@gpus" in err
    assert left_on(repo, "plain") == left_on(repo, "gpus") == [] and not scratch.exists()


def left_to_end(repo: Path) -> list[int]:
    """A pidfd, readable once it is gone, of each process a call of this test left to end its runs."""
    found = []
    for process in Path("/proc").glob("[0-9]*"):
        with contextlib.suppress(OSError):  # one that is gone, or another user's
            if b"__end-what-is-left" in (process / "cmdline").read_bytes() and str(repo.parent).encode() in (process / "environ").read_bytes():
                found.append(os.pidfd_open(int(process.name)))
    return found


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("answers", [True, False])
def test_a_stopped_call_ends_its_run_there_now_or_once_the_machine_answers(repo: Path, held, answers: bool) -> None:
    call, _ = held()
    ssh = repo.parent / "bin/ssh"
    works = ssh.read_text()
    if not answers:
        executable(ssh, "#!/bin/sh\nexit 255\n")
        os.killpg(int((repo.parent / "machines/follows").read_text().split()[-1]), signal.SIGKILL)
        next(line for line in call.stderr if "no connection" in line)
    call.stderr.close()  # as whoever stops it may, having gone themselves
    os.killpg(call.pid, signal.SIGTERM)
    call.wait(60)
    assert not list((repo.parent / "state/run-checks").glob("*/state.json"))
    if not answers:
        assert len(left_on(repo, "plain")) == 1
        executable(ssh, works)
        subprocess.run([str(COMMAND), "__end-what-is-left"], check=True, timeout=60)
        for ending in left_to_end(repo):
            assert select.select([ending], [], [], 60)[0], "the process the call left is still at it"
    assert left_on(repo, "plain") == []


@pytest.mark.starts_process
@pytest.mark.full_path
def test_where_no_list_names_machines_the_command_runs_on_this_one(repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MACHINES_FILE")
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    done = run(repo, "--needs", "sh", "sh", "-c", "pwd; exit 4")
    assert done.returncode == 4 and str(tmp_path / "home/.cache/mx-runs") in done.stdout, done.stderr
