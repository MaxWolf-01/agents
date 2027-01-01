"""Full-path checks: what a command under `job` leaves running ends with its job, on the machine's own systemd.

The incidents from September to December 2026 in which something an agent started harmed a machine are played again as
small programs, and programs put together at random from what those did are run beside them.
Every process of a program carries a mark in its environment, by which one that is left is found wherever it went.
Run: make test-full-path TESTS=tests/job/test_leaves_nothing.py
"""

import json
import os
import random
import re
import resource
import shutil
import signal
import subprocess
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import pytest

pytestmark = [pytest.mark.full_path, pytest.mark.user_systemd]

BIN = Path(__file__).resolve().parents[2] / "mx/bin"
MARK = "LEFT_BY"
LIMIT = 1 << 20  # bytes a file of a program may hold
AWAY = "agent@away.invalid"
AT_ONCE = 6
SEEDS = range(24)

# Stands in for mx's: every job is of the session whose process is `session`, and each message is a line in `said`.
SESSION_MESSAGE = """#!/bin/sh
case $1 in
    address) printf 'sess\\n{"base": "claude", "unattended": false, "pid": %s, "started": "%s", "session": "sess"}\\n' \\
        "$(cat @AT@/session)" "$(sed 's/.*) //' "/proc/$(cat @AT@/session)/stat" | cut -d' ' -f20)" ;;
    send) printf '%s\\n' "$2" >> @AT@/said ;;
esac
"""
SSH = "#!/bin/sh\nfor line; do :; done\ncd @AT@/away && HOME=@AT@/away TMUX_TMPDIR=@AT@/away exec sh -c \"$line\"\n"


@dataclass
class Desk:
    at: Path
    env: dict[str, str]

    def job(self, *args: str, limit: int = LIMIT) -> subprocess.CompletedProcess[str]:
        """`job <args>` as an agent types it, its soft file-size limit `limit`."""
        hard = resource.getrlimit(resource.RLIMIT_FSIZE)[1]
        return subprocess.run([BIN / "job", *args], env=self.env, cwd=self.at / "work", capture_output=True, text=True, timeout=120,
                              stdin=subprocess.DEVNULL, preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (limit, hard)))

    def state(self, name: str, home: str = "here") -> Path:
        return self.at / home / ".local/state/jobs" / name

    def runner(self, name: str) -> int:
        return int(re.match(r"pid=(\d+)", (self.state(name) / "meta").read_text())[1])

    def told(self, name: str) -> str:
        """The message of the job's end, once it is there."""
        return until(lambda: next((line for line in (self.at / "said").read_text().splitlines() if line.startswith(f"Job {name} ")), None), f"a message of {name}")


def until(holds, what: str, within: float = 60):
    """What `holds` says, looked for again and again, since no event tells of another process's file or end."""
    by = time.monotonic() + within
    while not (said := holds()):
        assert time.monotonic() < by, f"waited {within} s for {what}"
        time.sleep(0.05)
    return said


def running(mark: str) -> list[str]:
    """The command lines of the processes that carry the mark."""
    found = []
    for environ in Path("/proc").glob("[0-9]*/environ"):
        try:
            if f"{MARK}={mark}".encode() in environ.read_bytes().split(b"\0"):
                found.append((environ.parent / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace"))
        except OSError:  # ended, or another user's
            pass
    return found


def marked(mark: str, program: str) -> list[str]:
    return ["--", "env", f"{MARK}={mark}", "bash", "-c", program]


@pytest.fixture(scope="module")
def desk(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Desk]:
    if subprocess.run(["systemd-run", "--user", "--scope", "--quiet", "--collect", "--", "true"], capture_output=True, check=False).returncode:
        pytest.skip("no user's systemd here")
    at = Path(f"/tmp/leaves-{os.getpid()}")  # short enough for tmux's socket
    for made in ("here/.local/bin", "away/.local/bin", "bin", "work", "room"):
        (at / made).mkdir(parents=True)
    (at / "said").touch()
    (at / "room/lock").touch()
    (at / "away/.local/bin/job").symlink_to(BIN / "job")
    for name, text in (("session-message", SESSION_MESSAGE), ("ssh", SSH)):
        (at / "bin" / name).write_text(text.replace("@AT@", str(at)))
        (at / "bin" / name).chmod(0o755)
    (at / "machines.json").write_text(json.dumps([{"name": "away.invalid", "workers": [{"user": "agent"}]}]))
    uv = {name: subprocess.run(["uv", what, "dir"], capture_output=True, text=True, check=True).stdout.strip()
          for name, what in (("UV_CACHE_DIR", "cache"), ("UV_PYTHON_INSTALL_DIR", "python"))}
    env = {"PATH": f"{at}/bin:{BIN}:{os.environ['PATH']}", "HOME": f"{at}/here", "TMUX_TMPDIR": str(at), "LANG": "C.UTF-8", "SHELL": "/bin/sh",
           "XDG_RUNTIME_DIR": os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"), "MACHINES_FILE": f"{at}/machines.json",
           "ROOM_DIR": f"{at}/room", **uv}
    session = subprocess.Popen(["sleep", "infinity"])
    (at / "session").write_text(str(session.pid))
    servers = [env, {**env, "TMUX_TMPDIR": f"{at}/away"}]
    for each in servers:
        subprocess.run(["tmux", "-f", "/dev/null", "new-session", "-d", "-s", "holds-server", "sleep", "infinity"], env=each, check=True)
    yield Desk(at, env)
    session.kill()
    session.wait()
    for each in servers:
        subprocess.run(["tmux", "kill-server"], env=each, check=False)
    shutil.rmtree(at)


STRAY = "setsid bash -c 'exec -a strayloop bash -c \"while :; do sleep 0.2; done\"' > /dev/null 2>&1 & sleep 0.3; "
NAMED = re.compile(r"left 2 processes running, now ended: `strayloop -c while :; do sleep 0\.2; done` \(pid \d+\), `sleep 0\.2` \(pid \d+\)")


def ended_by(desk: Desk, how: str) -> str:
    """Plays STRAY in a job named `how`, and returns what tells its agent of the end."""
    on = ["--on", AWAY] if how.endswith("-on") else []
    match how.removesuffix("-on"):
        case "call":
            return desk.job("call", how, *on, *marked(how, STRAY)).stderr
        case "run":
            started = desk.job("run", how, *on, *marked(how, STRAY + "sleep 1.5"))
            assert started.returncode == 0, started.stderr
        case "stop":
            desk.job("run", how, *on, *marked(how, STRAY + "sleep 600"))
            desk.job("stop", how)
        case "killed":
            desk.job("run", how, *marked(how, STRAY + "sleep 600"))
            os.kill(desk.runner(how), signal.SIGKILL)
    if on:  # its message crosses by the machines' link (mx/adapters/test_crossing.py)
        desk.job("wait", how)
        said = desk.job("log", how)
        return said.stdout + said.stderr
    return desk.told(how)


@pytest.fixture(scope="module")
def ends(desk: Desk) -> dict[str, str]:
    ways = ["call", "run", "stop", "killed", "call-on", "run-on", "stop-on"]
    with ThreadPoolExecutor(AT_ONCE) as pool:
        return dict(zip(ways, pool.map(lambda how: ended_by(desk, how), ways), strict=True))


@pytest.mark.starts_process
@pytest.mark.parametrize("how", ["call", "run", "stop", "call-on", "run-on", "stop-on"])
def test_a_detached_loop_ends_with_its_job_and_is_named(ends: dict[str, str], how: str) -> None:
    assert NAMED.search(ends[how]), ends[how]
    assert running(how) == []


@pytest.mark.starts_process
def test_a_job_whose_runner_was_killed_ends_its_command_and_what_that_left(ends: dict[str, str]) -> None:
    assert re.search(r"Job killed lost its runner .* It left \d processes running, now ended: .*`strayloop", ends["killed"]), ends["killed"]
    assert running("killed") == []


@pytest.mark.starts_process
def test_a_command_that_leaves_nothing_is_told_of_as_before(desk: Desk) -> None:
    done = desk.job("call", "clean", "--", "sh", "-c", "echo said; sleep 0.1 > /dev/null & exit 3")
    assert (done.returncode, done.stdout, done.stderr) == (3, "said\n", "")


@pytest.mark.starts_process
def test_a_heavy_runs_leftover_ends_with_the_job_it_ran_in(desk: Desk) -> None:
    said = desk.job("call", "heavy", "--within", "60", *marked("heavy", "room run --needs 0.1G -- bash -c 'setsid sleep 6171 > /dev/null 2>&1 &'")).stderr
    assert "left 1 process running, now ended: `sleep 6171`" in said
    assert running("heavy") == []


@pytest.mark.starts_process
def test_a_process_with_a_scope_of_its_own_outlives_the_job(desk: Desk) -> None:
    """As mx starts what is to run on after a command: the holder of an ask, a link to another machine."""
    started = f"import subprocess, sys; sys.path.insert(0, '{BIN.parent}/adapters'); import outlives; "
    wrapped = started + "subprocess.Popen(outlives.outliving(['sleep', '6172']), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)"
    moved = started + "import os, time\nif not os.fork():\n os.close(1); os.close(2); outlives.outlive(); time.sleep(6173)"
    for name, program in (("wrapped", wrapped), ("moved", moved)):
        done = desk.job("call", name, "--", "env", f"{MARK}={name}", "python3", "-c", program)
        try:
            assert (done.returncode, done.stderr, len(running(name))) == (0, "", 1)
        finally:
            subprocess.run(["pkill", "-f", "6172|6173"], check=False)


@pytest.mark.starts_process
def test_a_command_has_the_memory_limit_of_the_pane_it_left(desk: Desk) -> None:
    desk.job("run", "limits", "--", "sh", "-c", 'at=$(sed s/^0::// /proc/self/cgroup); cat "/sys/fs/cgroup${at%/command}/memory.max"; sleep 600')
    pane = Path("/sys/fs/cgroup" + Path(f"/proc/{desk.runner('limits')}/cgroup").read_text().strip().removeprefix("0::"))
    said = until((desk.state("limits") / "log").read_text, "the limit")
    desk.job("stop", "limits")
    assert said == (pane / "memory.max").read_text()


@pytest.mark.starts_process
def test_no_file_grows_past_50_gib_where_nobody_raised_the_limit(desk: Desk) -> None:
    """Asked from a service of the user's systemd, which has no limit, whatever this check runs under."""
    at = desk.at / "unlimited"
    at.mkdir()
    write = "{ dd if=/dev/zero of=big bs=1 count=1 seek=50G; } 2> /dev/null; echo $?; rm -f big"
    script = f"""cd {at}; export TMUX_TMPDIR={at}; tmux -f /dev/null new-session -d -s holds sleep infinity
        {BIN}/job call held -- bash -c '{write}'; AGENT_FILE_LIMIT=unlimited {BIN}/job call free -- bash -c '{write}'
        {BIN}/job call raised -- bash -c 'ulimit -S -f unlimited; {write}'; (AGENT_FILE_LIMIT=lots {BIN}/job call wrong -- true) 2>&1; tmux kill-server"""
    env = [f"--setenv={name}={value}" for name, value in desk.env.items()]
    said = subprocess.run(["systemd-run", "--user", "--pipe", "--wait", "--quiet", "--collect", *env, "bash", "-c", script],
                          capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL).stdout.splitlines()
    assert said[:3] == ["153", "0", "0"]
    assert said[3].startswith("job: AGENT_FILE_LIMIT='lots' is neither a size")


@dataclass(frozen=True)
class Incident:
    day: str
    what: str
    program: str
    beyond: str = ""  # what of its harm a job does not bound
    stopped: bool = False  # the job was stopped, as it had not ended


WRITES = "setsid bash -c 'trap \"\" XFSZ TERM; while :; do echo written || sleep 0.1; done > \"$0\"' \"$FILES/log\" > /dev/null 2>&1 &"
EATS = "setsid perl -e '$held = \"x\" x 50_000_000; sleep' > /dev/null 2>&1 & sleep 0.3"
SPINS = "for i in 1 2 3 4; do setsid nice -n 19 bash -c 'while :; do :; done' > /dev/null 2>&1 & done"
ROOM, SEALED = "a-command-asks-for-what-it-needs-through-job", "a-test-seals-itself-however-it-is-started"
WATCHED = "a-machine-tells-what-nobody-owns"
INCIDENTS = [
    Incident("16 Dec", "13 processes of tests ran on for days", "for i in $(seq 13); do setsid sleep 6174 > /dev/null 2>&1 & done"),
    Incident("17 Dec", "a test's leftover wrote 117 GB", WRITES),
    Incident("31 Dec", "a test's leftover wrote 529 GB", f"( {WRITES} ); wait"),
    Incident("31 Dec", "a stopped release left its test runs going", "(trap '' HUP TERM; setsid sleep 6175 & sleep 6175) & wait", stopped=True),
    Incident("28 Sep", "eight workers used up the memory", f"for i in 1 2; do {EATS}; done", ROOM),
    Incident("4 Oct", "one query took 14 GB", EATS, ROOM),
    Incident("14 Oct", "38 sessions at once stalled the machine", SPINS, ROOM),
    Incident("29 Dec", "several suites at once took the laptop down", f"{SPINS}; {EATS}", ROOM),
    Incident("25 Dec", "build caches filled a disk", "setsid bash -c 'while mktemp -p \"$0\"; do sleep 0.05; done' \"$FILES\" > /dev/null 2>&1 &", WATCHED),
    Incident("27 Dec", "tests left 37,000 environments", "for i in $(seq 20); do mktemp -d -p \"$FILES\"; done; setsid sleep 6176 > /dev/null 2>&1 &", WATCHED),
    Incident("26 Sep", "a worker ended every Chromium", "setsid bash -c 'exec -a chromium-stand-in sleep 6177' > /dev/null 2>&1 &", SEALED),
    Incident("10 Dec", "a test started a real hub", "setsid perl -MIO::Socket::INET -e '$s = IO::Socket::INET->new(Listen => 1, LocalAddr => \"127.0.0.1\"); $s->accept' > /dev/null 2>&1 &", SEALED),
    Incident("22 Dec", "a test had systemd end the user's tmux", "tmux -L \"$MINE\" -f /dev/null new-session -d 'setsid sleep 6178 & sleep 6178'", SEALED),
]


def random_program(seed: int) -> str:
    """A program put together from what the incidents did: detach, fork, loop, write, eat memory, ignore signals, stop, run heavy."""
    draw = random.Random(seed)

    def quoted(program: str) -> str:
        return "'" + program.replace("'", "'\\''") + "'"

    def part(depth: int) -> str:
        if depth == 0:
            return draw.choice(["while :; do sleep 0.2; done", "sleep 6179", 'while :; do echo more || sleep 0.1; done > "$FILES/$BASHPID"',
                                "perl -e '$held = \"x\" x 20_000_000; sleep'", "kill -STOP $BASHPID; sleep 6179"])
        inner = part(depth - 1)
        return draw.choice([
            lambda: f"setsid bash -c {quoted(inner)} > /dev/null 2>&1 &",
            lambda: f"( {inner} ) > /dev/null 2>&1 & ( {part(depth - 1)} ) > /dev/null 2>&1 &",
            lambda: f"( ( {inner} ) > /dev/null 2>&1 & )",
            lambda: f"trap '' HUP INT TERM XFSZ; ( {inner} ) > /dev/null 2>&1 &",
            lambda: f"( {inner} ) &",
            lambda: f"room run --needs 0.1G --processes 1 -- setsid -f bash -c {quoted(inner)} > /dev/null 2>&1",
        ])()

    return f"{part(draw.randint(1, 3))}\n{draw.choice(['exit 0', 'exit 7', 'sleep 0.5', 'kill -9 $$'])}"


PROGRAMS = {**{f"incident-{n}": each.program for n, each in enumerate(INCIDENTS)}, **{f"random-{seed}": random_program(seed) for seed in SEEDS}}


@pytest.fixture(scope="module")
def played(desk: Desk) -> dict[str, list[str]]:
    """What is wrong after each program: a process that runs on, or a file past the limit."""
    def play(name: str) -> list[str]:
        files = desk.at / "work" / name
        files.mkdir()
        command = ["--", "env", f"{MARK}={name}", f"FILES={files}", f"MINE=own-{name}", "bash", "-c", PROGRAMS[name]]
        stopped = name.startswith("incident-") and INCIDENTS[int(name.removeprefix("incident-"))].stopped
        if stopped:
            desk.job("run", name, *command)
            desk.job("stop", name)
        else:
            done = desk.job("call", name, "--within", "60", *command)
            assert "is still running after" not in done.stdout, PROGRAMS[name]
        kept = [line for line in running(name) if not (name == f"incident-{len(INCIDENTS) - 1}" and ("tmux" in line or "6178" in line))]
        return kept + [f"{file} holds {size} bytes" for file in files.rglob("*") if (size := file.stat().st_size) > LIMIT]

    with ThreadPoolExecutor(AT_ONCE) as pool:
        return dict(zip(PROGRAMS, pool.map(play, PROGRAMS), strict=True))


@pytest.mark.starts_process
@pytest.mark.parametrize("n", range(len(INCIDENTS)), ids=[f"{each.day}: {each.what}" for each in INCIDENTS])
def test_an_incident_played_again_leaves_nothing_running_and_no_file_past_the_limit(played: dict[str, list[str]], n: int) -> None:
    assert played[f"incident-{n}"] == []


@pytest.mark.starts_process
@pytest.mark.parametrize("seed", SEEDS)
def test_a_random_program_leaves_nothing_running_and_no_file_past_the_limit(played: dict[str, list[str]], seed: int) -> None:
    assert played[f"random-{seed}"] == [], PROGRAMS[f"random-{seed}"]


@pytest.mark.starts_process
def test_a_tmux_server_of_the_agents_lives_to_its_next_call_and_ends_with_its_session(desk: Desk) -> None:
    first = desk.job("call", "starts", *marked("server", "tmux -L mine -f /dev/null new-session -d 'trap \"\" HUP TERM; while :; do sleep 0.2; done'"))
    second = desk.job("call", "asks", "--", "tmux", "-L", "mine", "list-sessions", "-F", "#{session_windows}")
    assert (first.stderr, second.stdout) == ("", "1\n")
    session = int((desk.at / "session").read_text())
    after = subprocess.Popen(["sleep", "infinity"])
    os.kill(session, signal.SIGKILL)
    os.waitpid(session, 0)
    (desk.at / "session").write_text(str(after.pid))
    try:
        until(lambda: not running("server"), "the end of the server and of what ran in it")
        assert desk.job("call", "jobs", "--", "echo", "on").stdout == "on\n", "the server that jobs run on went too"
    finally:
        after.kill()
        after.wait()
