"""A test run the Makefile starts is contained: every process it started is gone once it has ended, however
it ended and whatever session the process moved to, no file it writes grows past FILE_LIMIT,
it has no user bus but one that reaches the keyring alone, it leaves no script environment in uv's cache, and it is handed no path to what it cannot reach."""

import json
import os
import random
import select
import shutil
import signal
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# Starts one process in a session of its own and one daemon that double-forked, each a `sleep` whose
# duration carries TAG, says so on the fifo READY, and holds the run until the fifo GO has a byte.
ESCAPING = """
import os, subprocess
import pytest

@pytest.mark.full_path
def test_starts_what_escapes_the_run():
    tag = os.environ["TAG"]
    subprocess.Popen(["sleep", "600." + tag + "1"], start_new_session=True)
    if not os.fork():
        subprocess.Popen(["sleep", "600." + tag + "2"], start_new_session=True)
        os._exit(0)
    os.wait()
    with open(os.environ["READY"], "w") as ready:
        ready.write("started")
    os.read(os.open(os.environ["GO"], os.O_RDONLY), 1)
"""

WRITING = """
import subprocess
import pytest

@pytest.mark.full_path
def test_writes_past_the_limit():
    subprocess.run(["head", "-c", "32M", "/dev/zero"], stdout=open("{out}", "wb"))
"""

BUS = """
import os
import subprocess
import pytest

@pytest.mark.full_path
def test_says_which_bus_it_has():
    runtime = f"/run/user/{{os.getuid()}}"
    held = os.listdir(runtime) if os.path.isdir(runtime) else []
    signs = subprocess.run(["git", "config", "--get", "commit.gpgsign"], capture_output=True, text=True).stdout.strip()
    open("{seen}", "w").write(f"{{os.environ['DBUS_SESSION_BUS_ADDRESS']}} {{held}} signs={{signs}}")
"""

CALLING = """
import os
import subprocess
import pytest

@pytest.mark.full_path
def test_calls_services_of_the_users_session():
    for name in ("org.freedesktop.systemd1", "org.freedesktop.secrets"):
        subprocess.run(["dbus-send", "--bus=" + os.environ["KEYRING_BUS"], "--print-reply", "--dest=" + name, "/", "org.freedesktop.DBus.Peer.Ping"])
"""

ENVIRONMENT = """
import json
import os
import pytest

@pytest.mark.full_path
def test_says_what_it_was_handed():
    json.dump(dict(os.environ), open("{seen}", "w"))
"""

STARTING = """
import subprocess
from pathlib import Path
import pytest

def start(name):
    script = Path("{tmp}", name)
    script.write_text("#!/usr/bin/env -S uv run --script --quiet\\n# /// script\\n# dependencies = []\\n# ///\\nimport sys\\nprint(sys.prefix)\\n")
    script.chmod(0o755)
    script.with_suffix(".prefix").write_text(subprocess.run([script], capture_output=True, text=True, check=True).stdout)

@pytest.mark.full_path
def test_contained(): start("contained")

@pytest.mark.full_path
@pytest.mark.user_systemd
def test_beside_systemd(): start("beside-systemd")
"""


AT_ONCE = """
import os
import subprocess
from pathlib import Path
import pytest

@pytest.mark.full_path
def test_at_once(tmp_path):
    def start(name):
        (tmp_path / name).mkdir()
        return subprocess.Popen(["{script}", "--help"], env={{**os.environ, "TMPDIR": str(tmp_path / name)}}, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    starts = [start(str(n)) for n in range(12)]
    assert [said for run in starts if (said := run.communicate()[1]) or run.returncode] == []
"""


INTERRUPTING = """
import signal
import subprocess
import pytest

@pytest.mark.full_path
def test_interrupts_what_it_starts():
    for sent in (signal.SIGINT, signal.SIGQUIT):
        started = subprocess.Popen(["sleep", "60"])
        started.send_signal(sent)
        assert started.wait() == -sent
"""


STUCK = """
import threading
import pytest

@pytest.mark.full_path
def test_that_never_ends():
    threading.Event().wait()

@pytest.mark.full_path
@pytest.mark.parametrize("n", range(3))
def test_beside_it(n): pass
"""


STUCK_NODE = """
import { spawn } from "node:child_process";
import { once } from "node:events";
import { test } from "node:test";

test("that never ends", async () => { await once(spawn("sleep", ["600"]), "exit"); });
test("beside it", () => {});
"""


def full_path_run(tmp_path: Path, tests: Path, *args: str) -> list[str]:
    """`make test-full-path` over the stand-in file `tests` alone, with no install of the extension's
    node modules, which only its .ts checks need, and its log kept out of the repo's."""
    return ["make", "-s", "-o", "hypervisor/extension/node_modules", "test-full-path", f"TESTS={tests}", "JOBS=0",
            f"TEST_LOG={tmp_path / 'test.log'}", *args]


def tagged(tag: str) -> list[int]:
    found = subprocess.run(["pgrep", "-f", rf"^sleep 600\.{tag}[12]$"], capture_output=True, text=True).stdout.split()
    return [int(pid) for pid in found]


def pytest_of(tag: str) -> int:
    """The process running pytest itself: the parent of the `sleep` the stand-in test starts directly, which runs until the run ends."""
    held = subprocess.run(["pgrep", "-f", rf"^sleep 600\.{tag}1$"], capture_output=True, text=True, check=True).stdout.strip()
    return int(subprocess.run(["ps", "-o", "ppid=", "-p", held], capture_output=True, text=True, check=True).stdout)


@pytest.mark.starts_process
@pytest.mark.parametrize("ending", ["exited", "pytest killed", "make killed"])
def test_what_a_run_started_ends_with_it(tmp_path: Path, awaited: Callable[..., None], ending: str) -> None:
    """However the run ends: on its own, or with SIGKILL, so no cleanup of its own runs, to the pytest process
    alone or to make's whole process group. What outlives it carries this process's leak-check mark, so is
    this process's to wait for."""
    (tmp_path / "test_escaping.py").write_text(ESCAPING)
    tag, ready, go = str(random.randrange(10**9)), tmp_path / "ready", tmp_path / "go"
    os.mkfifo(ready)
    os.mkfifo(go)
    # A fifo open for both here reads as empty, not as closed, until something writes.
    said, held = os.open(ready, os.O_RDWR), os.open(go, os.O_RDWR)
    run = subprocess.Popen(full_path_run(tmp_path, tmp_path / "test_escaping.py"), cwd=ROOT, start_new_session=True,
                           env={**os.environ, "TAG": tag, "READY": str(ready), "GO": str(go)},
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        assert select.select([said], [], [], 120)[0], "the stand-in test never started its processes"
        assert len(tagged(tag)) == 2

        if ending == "exited":
            os.write(held, b"x")
        elif ending == "make killed":
            os.killpg(run.pid, signal.SIGKILL)
        elif ending == "pytest killed":
            os.kill(pytest_of(tag), signal.SIGKILL)
        run.wait(timeout=120)
        assert (run.returncode == 0) == (ending == "exited")

        awaited(f"sleep 600.{tag}")
    finally:
        os.close(said)
        os.close(held)
        if run.poll() is None:
            os.killpg(run.pid, signal.SIGKILL)
            run.wait()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_run_started_behind_a_shell_has_checks_that_can_be_interrupted(tmp_path: Path) -> None:
    """A shell starts a command behind `&` deaf to SIGINT and SIGQUIT, and what it starts inherits that."""
    (tmp_path / "test_interrupting.py").write_text(INTERRUPTING)
    run = subprocess.run(["env", "--ignore-signal=INT,QUIT", *full_path_run(tmp_path, tmp_path)], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stdout + run.stderr + (tmp_path / "test.log").read_text()


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("marked", ["", "@pytest.mark.user_systemd"], ids=["contained", "in the stage outside"])
def test_a_check_that_never_ends_fails_by_name_and_the_others_run(tmp_path: Path, marked: str) -> None:
    (tmp_path / "test_stuck.py").write_text(STUCK.replace("@pytest.mark.full_path", f"@pytest.mark.full_path\n{marked}"))
    run = subprocess.run(full_path_run(tmp_path, tmp_path, "JOBS=1", "CHECK_LIMIT=5"), cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert run.returncode != 0 and "::test_that_never_ends - " in run.stdout, run.stdout
    log = (tmp_path / "test.log").read_text()
    assert "1 failed, 3 passed" in log and "in test_that_never_ends" in log


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_node_check_that_never_ends_fails_by_name_and_the_others_run(tmp_path: Path) -> None:
    """What it waits on is a child of its own, which would keep node going past the check's time."""
    (tmp_path / "stuck.ts").write_text(STUCK_NODE)
    extension = Path("hypervisor/extension")  # make tells node's checks by this path
    stuck = extension / os.path.relpath(tmp_path / "stuck.ts", ROOT / extension)
    run = subprocess.run(full_path_run(tmp_path, stuck, "CHECK_LIMIT=5"), cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert run.returncode != 0 and "that never ends - " in run.stdout, run.stdout
    assert "1 failed, 1 passed" in (tmp_path / "test.log").read_text()


@pytest.mark.starts_process
def test_a_file_a_run_writes_stops_at_the_limit(tmp_path: Path) -> None:
    out = tmp_path / "out"
    (tmp_path / "test_writing.py").write_text(WRITING.format(out=out))
    # Past any file uv writes as it builds the run's environment, which the limit holds too.
    limit = 16 * 1024 * 1024

    subprocess.run(full_path_run(tmp_path, tmp_path / "test_writing.py", f"FILE_LIMIT={limit}"), cwd=ROOT,
                   capture_output=True, timeout=300)

    assert out.stat().st_size == limit


@pytest.mark.starts_process
def test_a_run_is_given_no_user_bus_and_signs_no_commit(tmp_path: Path) -> None:
    """systemd reads a pid a contained tmux sends it over the bus as the host's process of that number.
    The agent a user signs commits with is out of reach with the bus."""
    seen = tmp_path / "seen"
    (tmp_path / "test_bus.py").write_text(BUS.format(seen=seen))
    (tmp_path / "gitconfig").write_text("[commit]\n\tgpgsign = true\n")

    subprocess.run(full_path_run(tmp_path, tmp_path / "test_bus.py"), cwd=ROOT, capture_output=True, timeout=300,
                   env={**{key: value for key, value in os.environ.items() if not key.startswith("GIT_CONFIG")},  # an outer contained run's
                        "DBUS_SESSION_BUS_ADDRESS": "unix:path=/the/callers/bus", "GIT_CONFIG_GLOBAL": str(tmp_path / "gitconfig")})

    assert seen.read_text() == "unix:path=/dev/null [] signs=false"


@pytest.mark.starts_process
@pytest.mark.skipif(not all(map(shutil.which, ("dbus-daemon", "dbus-send", "xdg-dbus-proxy"))), reason="no dbus-daemon, dbus-send or xdg-dbus-proxy on PATH")
def test_the_keyring_bus_of_a_full_path_run_reaches_the_keyring_and_not_systemd(tmp_path: Path) -> None:
    """The user's bus is a dbus-daemon of the test's own, which starts a stand-in for whichever service is called."""
    services, called = tmp_path / "services", tmp_path / "called"
    services.mkdir()
    called.mkdir()
    for name in ("org.freedesktop.systemd1", "org.freedesktop.secrets"):
        (services / f"{name}.service").write_text(f"[D-BUS Service]\nName={name}\nExec={shutil.which('touch')} {called / name}\n")
    (tmp_path / "bus.conf").write_text(f"""<busconfig><type>session</type><listen>unix:tmpdir={tempfile.gettempdir()}</listen>
        <servicedir>{services}</servicedir><policy context="default"><allow send_destination="*"/><allow receive_sender="*"/><allow own="*"/></policy></busconfig>""")
    (tmp_path / "test_calling.py").write_text(CALLING)
    with subprocess.Popen(["dbus-daemon", f"--config-file={tmp_path}/bus.conf", "--nofork", "--print-address"], stdout=subprocess.PIPE, text=True) as daemon:
        try:
            address = daemon.stdout.readline().strip()
            done = subprocess.run(full_path_run(tmp_path, tmp_path / "test_calling.py"), cwd=ROOT, capture_output=True, text=True, timeout=300,
                                  env={**os.environ, "DBUS_SESSION_BUS_ADDRESS": address})
        finally:
            daemon.terminate()
    assert done.returncode == 0, (tmp_path / "test.log").read_text()
    assert [path.name for path in called.iterdir()] == ["org.freedesktop.secrets"]


@pytest.mark.full_path
@pytest.mark.starts_process
def test_the_environments_uv_builds_for_scripts_go_with_the_run_and_the_users_cache_gains_none(tmp_path: Path) -> None:
    (tmp_path / "test_starting.py").write_text(STARTING.format(tmp=tmp_path))
    given = Path(subprocess.run(["uv", "cache", "dir"], capture_output=True, text=True, check=True).stdout.strip())
    cache = (given / "archive-v0").resolve().parent  # the user's own, where an outer run gave this one

    done = subprocess.run(full_path_run(tmp_path, tmp_path / "test_starting.py"), cwd=ROOT, capture_output=True, text=True, timeout=300)

    assert done.returncode == 0, done.stdout
    built = [Path((tmp_path / f"{name}.prefix").read_text().strip()) for name in ("contained", "beside-systemd")]
    assert not [environment for environment in built if environment.exists() or cache in environment.parents]
    assert not [*cache.glob("environments-v2/contained-*"), *cache.glob("environments-v2/beside-systemd-*")]


@pytest.mark.full_path
@pytest.mark.starts_process
def test_checks_that_start_one_script_at_once_each_with_a_tmpdir_of_its_own_all_start_it(tmp_path: Path) -> None:
    (tmp_path / "test_starting.py").write_text(AT_ONCE.format(script=ROOT / "mx/skills/mq/mq.py"))
    done = subprocess.run(full_path_run(tmp_path, tmp_path / "test_starting.py"), cwd=ROOT, capture_output=True, text=True, timeout=300,
                          env={name: value for name, value in os.environ.items() if name != "SCRIPT_ENVIRONMENTS_BUILT"})
    assert done.returncode == 0, (tmp_path / "test.log").read_text()


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_run_finds_the_environments_uv_keeps_by_their_packages_and_none_of_a_script(tmp_path: Path) -> None:
    """Those are what `uv run --with` starts on, pytest among them."""
    kept = tmp_path / "cache/environments-v2"
    for name in ("de5ea6902876c18f", "dispatch-f3df0d7d80025ef8"):
        (kept / name).mkdir(parents=True)
    found = subprocess.run([ROOT / "tools/own_environments", "sh", "-c", 'ls "$UV_CACHE_DIR/environments-v2"'], capture_output=True, text=True,
                           check=True, env={**os.environ, "UV_CACHE_DIR": str(tmp_path / "cache")})
    assert found.stdout.split() == ["de5ea6902876c18f"]


@pytest.mark.full_path
@pytest.mark.starts_process
def test_what_a_killed_run_left_of_its_environments_goes_as_the_next_starts_and_a_live_runs_stay(tmp_path: Path) -> None:
    (tmp_path / "cache").mkdir()
    env = {**os.environ, "UV_CACHE_DIR": str(tmp_path / "cache")}
    says_where = [ROOT / "tools/own_environments", "sh", "-c", 'echo "$UV_CACHE_DIR"; read -r line']
    live, killed = (subprocess.Popen(says_where, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) for _ in range(2))
    with live, killed:
        of_live, of_killed = (Path(run.stdout.readline().strip()) for run in (live, killed))
        killed.kill()
        killed.wait()
        assert of_killed.exists()

        subprocess.run([ROOT / "tools/own_environments", "true"], env=env, check=True)

        assert (of_live.exists(), of_killed.exists()) == (True, False)
    assert not of_live.exists()


# What names a check of every kind to `make test-full-path`, whose pytest stage starts none of them here.
OF_EVERY_KIND = "TESTS=tools/none.py hypervisor/extension/none.test.ts mx/cli/none.test.ts"


def suite_run(tmp_path: Path, beside: str, target: str = "test", named: str = "TESTS=") -> list[str]:
    """The target with its node stage running `beside` and its other stages passing at once."""
    log, stage = tmp_path / "test.log", ROOT / "tools" / "run_stage"
    return ["make", "-s", "-o", "hypervisor/extension/node_modules", "-o", "node_modules", target, named,
            f"TEST_LOG={log}", f"STAGE=true {stage}", f"PYTEST_STAGE={stage} pytest {log} /^x/p echo passed",
            f"NODE_STAGE={stage} beside {log} /^x/p {beside}"]


EACH_SUITE = pytest.mark.parametrize("suite", [("test", "TESTS="), ("test-full-path", OF_EVERY_KIND)], ids=lambda suite: suite[0])


@pytest.mark.starts_process
@EACH_SUITE
def test_a_stage_that_fails_beside_a_passing_pytest_fails_the_suite(tmp_path: Path, suite: tuple[str, str]) -> None:
    (tmp_path / "fails").write_text("exit 4\n")
    run = subprocess.run(suite_run(tmp_path, f"sh {tmp_path / 'fails'}", *suite), cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert run.returncode != 0
    assert "pytest: passed" in run.stdout and "ERROR beside - exited 4" in run.stdout


@pytest.mark.starts_process
@EACH_SUITE
def test_an_interrupted_suite_ends_the_stages_beside_pytest(tmp_path: Path, awaited: Callable[..., None], suite: tuple[str, str]) -> None:
    """Ctrl-C reaches every process of the terminal's group but those a shell started in the background, which ignore it."""
    ready, tag = tmp_path / "ready", f"600.{random.randrange(10**9)}"
    os.mkfifo(ready)
    (tmp_path / "hangs").write_text(f"echo > {ready}\nexec sleep {tag}\n")
    run = subprocess.Popen(suite_run(tmp_path, f"sh {tmp_path / 'hangs'}", *suite), cwd=ROOT, start_new_session=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        # The write end held here makes the fifo read as empty, not as closed, until the stage writes.
        said, held = os.open(ready, os.O_RDONLY | os.O_NONBLOCK), os.open(ready, os.O_WRONLY)
        assert select.select([said], [], [], 120)[0], "the stage beside pytest never started"
        os.close(said)
        os.close(held)
    finally:
        os.killpg(run.pid, signal.SIGINT)
        run.wait(timeout=120)
    awaited(f"sleep {tag}")


FAST_AND_FULL = f"""
import shutil
import pytest

def test_fast():
    assert {{shutil.which(name) for name in ("gh", "claude", "agy")}} == {{f"{ROOT}/tests/kept-out/{{name}}" for name in ("gh", "claude", "agy")}}

@pytest.mark.full_path
def test_full(): assert False
"""


@pytest.mark.starts_process
@pytest.mark.parametrize(("named", "installs"), [("{tmp}/test_kinds.py", False), ("tools/none.test.ts", True),
                                                 ("hypervisor/extension/none.test.ts", True)])
def test_the_suite_held_to_named_files_runs_their_fast_checks_and_installs_node_modules_for_a_ts_file_alone(
        tmp_path: Path, named: str, installs: bool) -> None:
    """Every node_modules is out of date here, and the npm that would install it is a stand-in that fails."""
    (tmp_path / "test_kinds.py").write_text(FAST_AND_FULL)
    (tmp_path / "npm").write_text(f"#!/bin/sh\necho asked >> {tmp_path}/npm-asked\nexit 1\n")
    (tmp_path / "npm").chmod(0o755)
    run = subprocess.run(["make", "-s", "-W", "package-lock.json", "-W", "hypervisor/extension/package-lock.json", "test", "JOBS=0",
                          f"TEST_LOG={tmp_path / 'test.log'}", f"TESTS={named.format(tmp=tmp_path)}"], cwd=ROOT, capture_output=True,
                         text=True, timeout=120, env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"})
    assert (tmp_path / "npm-asked").exists() == installs, run.stderr
    assert (run.returncode == 0) != installs, run.stdout + run.stderr
    assert installs or run.stdout.startswith("pytest: 1 passed, 1 deselected"), run.stdout


@pytest.mark.starts_process
def test_a_run_is_handed_no_path_into_the_hidden_runtime_directory_nor_to_the_callers_tmux(tmp_path: Path) -> None:
    seen, runtime = tmp_path / "seen", tmp_path / "runtime"
    runtime.mkdir()
    (tmp_path / "test_environment.py").write_text(ENVIRONMENT.format(seen=seen))
    dropped = {"BASE": f"/elsewhere:{runtime}/base", "TMUX": "/tmp/tmux-1/default,1,0", "TMUX_PANE": "%1",
               "TMUX_TMPDIR": "/tmp/callers", "JOB_TMUX_SOCKET": "/tmp/tmux-1/default"}
    kept = {"XDG_RUNTIME_DIR": str(runtime), "ELSEWHERE": "/srv/socket"}

    subprocess.run(full_path_run(tmp_path, tmp_path / "test_environment.py", f"RUNTIME_DIR={runtime}"), cwd=ROOT,
                   capture_output=True, timeout=300,
                   env={**os.environ, **dropped, **kept, "PATH": f"{os.environ['PATH']}:{runtime}/bin"})

    handed = json.loads(seen.read_text())
    assert not dropped.keys() & handed.keys()
    assert [name for name, value in handed.items() if f"{runtime}/" in value] == ["PATH"]
    assert kept.items() <= handed.items()


@pytest.mark.starts_process
def test_a_file_whose_full_path_checks_all_drive_systemd_passes_when_named(tmp_path: Path) -> None:
    (tmp_path / "test_scope.py").write_text("import pytest\n\n@pytest.mark.full_path\n@pytest.mark.user_systemd\ndef test_scope(): pass\n")
    done = subprocess.run(full_path_run(tmp_path, tmp_path / "test_scope.py"), cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout
    assert "pytest-user-systemd: 1 passed" in done.stdout
