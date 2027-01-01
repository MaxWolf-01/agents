"""`unfinished` cut at every change it makes to the disk, killed at random, copied while it is written, and as its programs and its watch run it.
Run: make test-full-path TESTS=mx/unfinished/test_unfinished_full_path.py"""

import contextlib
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
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

import cut_checks
import unfinished as module
import unfinished_service
from unfinished import COPY, UNCHANGED, Unfinished, connected, looked_through

HERE = Path(__file__).resolve().parent
COMMAND = HERE.parent / "bin/unfinished"
pytestmark = [pytest.mark.full_path]
PATIENCE = 60  # seconds a check waits for what is to come at once


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Two machines, as the cases know them, and a home."""
    for machine in cut_checks.MACHINES:
        (tmp_path / machine).mkdir()
    for name, value in {"WORLD": tmp_path, "HOME": tmp_path, "UNFINISHED_DIR": tmp_path / "unfinished", "UNFINISHED_WAITS": "0.2 0.4",
                        "PATH": f"{COMMAND.parent}:{HERE}/cases:{os.environ['PATH']}"}.items():
        monkeypatch.setenv(name, str(value))
    return tmp_path


def run(command: str, **how: object) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", "-c", command], capture_output=True, text=True, timeout=PATIENCE, **how)


def ended(*pids: int) -> None:
    """Waits for processes that are nobody's children here."""
    for pid in pids:
        with contextlib.suppress(ProcessLookupError):
            fd = os.pidfd_open(pid)
            assert select.select([fd], [], [], PATIENCE)[0], f"process {pid} has not ended"
            os.close(fd)


def woken(pid: int) -> tuple:
    """What a process has done so far, which stays as it is while it sleeps."""
    return Path(f"/proc/{pid}/stat").read_text().split()[13:15], re.findall(r"voluntary_ctxt_switches:\s+(\d+)", Path(f"/proc/{pid}/status").read_text())


def standing() -> dict:
    """An environment whose clock stands still, so that what is put off is not due however long the machine takes."""
    return {**os.environ, "UNFINISHED_NOW": str(time.time())}


def later() -> dict:
    """An environment in which whatever was put off is due."""
    return {**os.environ, "UNFINISHED_NOW": str(time.time() + 3600)}


class Signals:
    """What a program under test says, a line each, waited for and not looked for."""

    def __init__(self, at: Path):
        self.at = at
        os.mkfifo(at)
        self.fd = os.open(at, os.O_RDWR | os.O_NONBLOCK)

    def next(self, within: float = PATIENCE) -> str:
        assert select.select([self.fd], [], [], within)[0], f"nothing was said within {within} s"
        return os.read(self.fd, 4096).decode().strip()


@pytest.fixture
def signals(world: Path) -> Iterator[Signals]:
    one = Signals(world / "signals")
    yield one
    os.close(one.fd)


@pytest.fixture
def watch(world: Path) -> Iterator[Callable[[], subprocess.Popen]]:
    begun = []

    def start() -> subprocess.Popen:
        begun.append(subprocess.Popen([COMMAND, "watch"], stderr=subprocess.PIPE, text=True))
        return begun[-1]
    yield start
    for one in begun:
        one.kill()
        one.wait()
        one.stderr.close()


# --- each cut, and random kills

needs_strace = pytest.mark.skipif(not shutil.which("strace") or not shutil.which("bun"), reason="the cases are recorded by strace, and one runs on bun")


def cut(*asked: str) -> tuple[int, list[tuple[int, int]]]:
    """How the command exits, and of each kind of cut how many disks there were and how many of them went wrong."""
    done = subprocess.run([sys.executable, HERE / "cut_checks.py", "cuts", *asked], stdout=subprocess.PIPE, text=True)
    return done.returncode, [(int(disks), int(wrong)) for disks, wrong in re.findall(r"(\d+) disks .* (\d+) wrong", done.stdout)]


@needs_strace
@pytest.mark.starts_process
@pytest.mark.parametrize("asked", ["job-end", "hv-wait", "mail", "mail-moves", "calls", "damaged", "--twice job-end", "--twice hv-wait", "--twice mail"])
def test_no_kill_and_no_power_cut_loses_or_doubles_anything(asked: str, tmp_path_factory: pytest.TempPathFactory) -> None:
    # Each starts as many processes as the whole run may, and a --twice holds 1.6 GB of disks, so they go one at a time.
    # Every process of the run has its base in the same directory.
    with (tmp_path_factory.getbasetemp().parent / "cuts.lock").open("w") as one_at_a_time:
        fcntl.flock(one_at_a_time, fcntl.LOCK_EX)
        code, kinds = cut(*asked.split())
    assert code == 0 and sum(disks for disks, _ in kinds) > 1000 and not any(wrong for _, wrong in kinds)


@needs_strace
@pytest.mark.starts_process
def test_the_cuts_find_a_database_that_forces_too_little() -> None:
    _, kinds = cut("calls-normal")
    assert any(wrong for _, wrong in kinds)


@pytest.mark.starts_process
def test_processes_killed_at_random_lose_and_double_nothing() -> None:
    assert cut_checks.live(jobs=20, seconds=10) == []


# --- single failures, which no cut of a whole machine shows


@pytest.mark.starts_process
def test_a_command_that_was_killed_is_told_as_cut_off_and_not_run_again(world: Path) -> None:
    run("on pc job-end run a s@laptop 'echo ran >> $WORLD/effects; kill -KILL $$'")
    run("on pc unfinished go; on laptop session s", env=later())
    assert (world / "effects").read_text() == "ran\n" and json.loads((world / "laptop/s.jsonl").read_text())["body"] == "Job a: cut off"


@pytest.mark.skipif(not shutil.which("bun"), reason="the case runs on bun")
@pytest.mark.starts_process
def test_a_wait_whose_command_was_killed_is_not_over_and_is_taken_up_again(world: Path) -> None:
    run("on pc hv-wait.ts on b 'merge it' bash -c '[ -e $WORLD/second ] || { touch $WORLD/second; kill -KILL $$; }; echo ended'")
    assert "wait:b  put off" in run("on pc unfinished go", env=standing()).stdout and run("on pc unfinished list mail:").stdout == "no unfinished work\n"
    run("on pc unfinished go; on pc session hypervisor", env=later())
    assert json.loads((world / "pc/hypervisor.jsonl").read_text())["body"] == "ended Your note: merge it"


@pytest.mark.starts_process
def test_a_step_that_was_cut_off_is_done_once_its_caller_has_looked(world: Path) -> None:
    program = world / "program"
    program.write_text('#!/bin/sh\nunfinished step "$1" one --seen "cat $WORLD/happened" -- sh -c "echo ran >> $WORLD/effects; echo it > $WORLD/happened; kill -KILL \\$\\$" > "$WORLD/gave"\n')
    program.chmod(0o755)
    run(f"unfinished put a:1 --go {program}")
    assert run("unfinished go a:1").stdout == "a:1  set aside\n"
    assert run("unfinished resume a:1 && unfinished go a:1").stdout == "a:1  ended\n"
    assert (world / "effects").read_text() == "ran\n" and (world / "gave").read_text() == "it\n"


# --- a filter that is slow


@pytest.mark.starts_process
def test_a_filter_that_hangs_holds_up_nobody_and_one_that_fails_changes_nothing(world: Path, signals: Signals) -> None:
    run("mx-state change n -- echo 1")
    hangs = subprocess.Popen(["mx-state", "change", "n", "--", "sh", "-c", f"cat; echo waits > {signals.at}; read -r _ < {world}/never"], stdout=subprocess.DEVNULL, start_new_session=True)
    os.mkfifo(world / "never")
    try:
        assert signals.next() == "waits"
        assert run("unfinished put a:1 && mx-state change other -- echo 2 && mx-state change n -- jq '. + 1' && unfinished end a:1 && unfinished list").stdout == "new\n2\n2\nno unfinished work\n"
        assert hangs.poll() is None
    finally:
        os.killpg(hangs.pid, signal.SIGKILL)
        hangs.wait()
    assert run("mx-state change n -- sh -c 'echo 9; exit 4'").returncode == 4 and run("mx-state show n").stdout == "2\n"


# --- copies


@pytest.mark.starts_process
def test_every_copy_made_while_others_write_opens_and_is_whole(world: Path) -> None:
    unfinished = Unfinished(world / "unfinished")
    for n in range(300):
        unfinished.put(f"b:{n}", "x" * 300)
    writes = f"import sys; sys.path.insert(0, {str(HERE)!r}); from unfinished import Unfinished; k = Unfinished()\nfor n in range(10**6): k.put(f'a:{{sys.argv[1]}}:{{n}}', 'x' * 300); k.end(f'a:{{sys.argv[1]}}:{{n}}') if n % 2 else None"
    writers = [subprocess.Popen([sys.executable, "-c", writes, str(n)]) for n in range(2)]
    try:
        grew = []
        for n in range(60):
            before = {work["name"] for work in unfinished.store.unfinished()}
            copy = unfinished.store.copy(world / f"copy{n}")
            throughout = before & {work["name"] for work in unfinished.store.unfinished()}
            with contextlib.closing(connected(copy, UNCHANGED)) as db:
                looked_through(db)
                found = {work["name"] for work in module.unfinished(db)}
            assert throughout <= found, f"copy {n}"
            grew.append(len(found))
        assert [one.poll() for one in writers] == [None, None], "a writer has died"
    finally:
        for one in writers:
            one.kill()
            one.wait()
    assert grew[-1] > grew[0], "nothing was written meanwhile"


# --- the watch


@pytest.mark.starts_process
def test_the_watch_goes_on_with_what_is_new_due_or_cut_off_and_sleeps_meanwhile(world: Path, signals: Signals, watch: Callable) -> None:
    said = lambda word: shlex.quote(f"sh -c 'echo {word} > {signals.at}'")
    run(f"unfinished put before:1 --go {said('before')}")
    one = watch()
    assert signals.next() == "before", "what waited as it started"
    run(f"unfinished put new:1 --go {said('new')}")
    assert signals.next() == "new"
    due = time.time() + 1
    run(f"unfinished put due:1 --due @{due} --go {said('due')}")
    assert signals.next() == "due" and time.time() >= due
    program = world / "cut"
    program.write_text(f"#!/bin/sh\nif mkdir {world}/began; then echo $PPID $$ > {signals.at}; exec sleep 600; fi\necho again > {signals.at}\n")
    program.chmod(0o755)
    run(f"unfinished put cut:1 --go {program}")
    for pid in signals.next().split():
        os.kill(int(pid), signal.SIGKILL)
    assert signals.next() == "again"
    until, before = time.monotonic() + PATIENCE, ()
    while before != (before := woken(one.pid)):
        assert time.monotonic() < until, "with nothing to do it never slept"
        time.sleep(2)  # real time, since that nothing wakes it is what is asked
    assert run("unfinished list").stdout == "no unfinished work\n" and (world / "unfinished" / COPY).exists()


@pytest.mark.starts_process
def test_there_is_one_watch_and_it_outlives_a_program_that_leaves_a_process_behind(world: Path, signals: Signals, watch: Callable) -> None:
    one = watch()
    run(f"unfinished put left:1 --go \"bash -c 'sleep 600 & echo \\$! \\$PPID > {signals.at}; exit 75'\"")
    left, its_go = map(int, signals.next().split())
    try:
        ended(its_go)
        assert run("unfinished show left:1 --json | jq .off").stdout == "1\n"
        second = watch()
        assert second.wait(PATIENCE) == 1 and "another `unfinished watch` runs here" in second.stderr.read() and one.poll() is None
        assert "left:1  running" in run("unfinished list left:").stdout, "what was left behind holds it"
    finally:
        os.kill(left, signal.SIGKILL)


# --- as the plugin brings it


@pytest.fixture
def service(world: Path) -> Iterator[Callable[..., subprocess.CompletedProcess]]:
    """`systemctl --user` on the unit `install` writes, under a name of its own and with its work in the world."""
    unit = world / f"unfinished-work-check-{os.getpid()}.service"
    unit.write_text(unfinished_service.unit("0.0.0", COMMAND.parents[1]).replace("[Service]\n", f"[Service]\nEnvironment=UNFINISHED_DIR={world}/unfinished\n"))

    def systemctl(*asked: str) -> subprocess.CompletedProcess:
        return subprocess.run(["systemctl", "--user", *asked, unit.name], capture_output=True, text=True, timeout=PATIENCE)
    if subprocess.run(["systemctl", "--user", "--runtime", "link", unit], capture_output=True).returncode:
        pytest.skip("no user systemd manager here")
    systemctl.unit = unit
    yield systemctl
    systemctl("kill", "--signal=KILL", "--kill-whom=all")
    systemctl("stop")
    systemctl("reset-failed")
    systemctl("--runtime", "disable")


@pytest.mark.user_systemd
@pytest.mark.starts_process
def test_the_service_goes_on_after_a_kill_and_moves_to_a_new_version_leaving_what_runs_alone(world: Path, signals: Signals, service: Callable) -> None:
    assert (started := service("start")).returncode == 0, started.stderr
    os.mkfifo(world / "go-on")
    unfinished = Unfinished()
    unfinished.put("long:1", go=["bash", "-c", f"echo began > {signals.at}; read < {world}/go-on; echo ended > {signals.at}"])
    assert signals.next() == "began"
    (world / "newer").symlink_to(COMMAND.parents[1])
    service.unit.write_text(service.unit.read_text().replace(f"{COMMAND.parents[1]}/bin", f"{world}/newer/bin"))
    for asked in (["daemon-reload"], ["restart", service.unit.name]):  # as `install` does
        subprocess.run(["systemctl", "--user", *asked], check=True, timeout=PATIENCE)
    runs = subprocess.run(["systemctl", "--user", "show", "--value", "--property=MainPID", service.unit.name], capture_output=True, text=True, check=True).stdout.strip()
    assert f"{world}/newer/bin/unfinished" in Path(f"/proc/{runs}/cmdline").read_text()
    service("kill", "--signal=KILL", "--kill-whom=main")
    unfinished.put("short:1", go=["bash", "-c", f"echo again > {signals.at}"])
    assert signals.next() == "again"
    assert unfinished.is_held("long:1")
    with (world / "go-on").open("w") as go_on:
        go_on.write("\n")
    assert signals.next() == "ended"


@pytest.mark.user_systemd
@pytest.mark.starts_process
def test_the_service_of_an_mx_that_cannot_run_fails_to_start(service: Callable) -> None:
    service.unit.write_text(service.unit.read_text().replace("unfinished watch\n", "unfinished wach\n"))
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    assert service("restart").returncode != 0


@pytest.mark.starts_process
@pytest.mark.parametrize("language", ["bash", "python3", "bun", "node"])
def test_each_language_uses_it_with_nothing_but_the_plugin_and_itself(tmp_path: Path, language: str) -> None:
    if not shutil.which(language):
        pytest.skip(f"no {language} here")
    plugin, tools = tmp_path / "plugin", tmp_path / "tools"
    (plugin / "bin").mkdir(parents=True)
    shutil.copy(COMMAND, plugin / "bin")
    shutil.copytree(HERE, plugin / "unfinished", ignore=shutil.ignore_patterns("test_*", "cases", "*checks*", "__pycache__"))
    tools.mkdir()
    for tool in {"bash", "env", "python3", language}:
        (tools / tool).symlink_to(shutil.which(tool))
    program = tmp_path / {"bash": "a.sh", "python3": "a.py"}.get(language, "a.ts")
    program.write_text({
        "bash": '[ "${1-}" = go ] || { unfinished put a:1 --go "bash $0 go"; exec unfinished go a:1; }\nunfinished step a:1 greet -- bash -c "echo hello"',
        "python3": f"import sys; sys.path.insert(0, '{plugin}/unfinished')\nfrom unfinished import Unfinished\nunfinished = Unfinished(); print('new' if unfinished.put('a:1') else 'known')\n"
                   "with unfinished.work('a:1') as work:\n    print(work.step('greet', lambda: 'hello')); work.end()\nprint('a:1  ended')",
    }.get(language, f"import {{ hold, put }} from '{plugin}/unfinished/unfinished.ts'; import {{ spawnSync }} from 'node:child_process';\n"
                    "if (process.argv[2] === 'go') console.log(hold(process.argv[3]!).step('greet', () => 'hello'));\n"
                    "else { console.log(put('a:1', { go: [process.execPath, process.argv[1]!, 'go'] }) ? 'new' : 'known'); process.stdout.write(spawnSync('unfinished', ['go', 'a:1']).stdout); }"))
    done = subprocess.run([tools / language, program], env={"HOME": str(tmp_path), "PATH": f"{plugin}/bin:{tools}"}, capture_output=True, text=True, timeout=PATIENCE)
    assert done.stdout == "new\nhello\na:1  ended\n", done.stderr
    assert (tmp_path / ".local/state/mx/unfinished/1/unfinished.db").exists()


@pytest.mark.skipif(not shutil.which("bun"), reason="unfinished.ts runs on bun or node")
@pytest.mark.starts_process
def test_a_step_that_throws_in_typescript_is_tried_again(world: Path) -> None:
    (world / "throws.ts").write_text(f"import {{ hold }} from '{HERE}/unfinished.ts';\nhold(process.argv[2]!).step('a', () => {{ throw new Error('offline'); }});\n")
    run(f"unfinished put t:1 --go 'bun {world}/throws.ts'")
    assert run("unfinished go t:1", env=standing()).stdout == "t:1  put off\n" and run("unfinished show t:1 --json | jq -c .steps").stdout == "{}\n"
