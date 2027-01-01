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
import shlex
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
PANE = 200 << 20  # and the memory of a pane, on the server at `limited`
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

    def job(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        """`job <args>` as an agent types it, its soft file-size limit LIMIT, with `env` in its environment."""
        hard = resource.getrlimit(resource.RLIMIT_FSIZE)[1]
        return subprocess.run([BIN / "job", *args], env=self.env | env, cwd=self.at / "work", capture_output=True, text=True, timeout=120,
                              stdin=subprocess.DEVNULL, preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (LIMIT, hard)))

    def state(self, name: str, home: str = "here") -> Path:
        return self.at / home / ".local/state/jobs" / name

    def runner(self, name: str, home: str = "here") -> int:
        return int(re.match(r"pid=(\d+)", (self.state(name, home) / "meta").read_text())[1])

    def told(self, name: str) -> str:
        """The message of the job's end, once it is there."""
        return until(lambda: next((line for line in (self.at / "said").read_text().splitlines() if line.startswith(f"Job {name} ")), None), f"a message of {name}")


def until(holds, what: str):
    """What `holds` says, looked for again and again, since no event tells of another process's file or end."""
    by = time.monotonic() + 60
    while not (said := holds()):
        assert time.monotonic() < by, f"waited 60 s for {what}"
        time.sleep(0.05)
    return said


def running(mark: str) -> dict[int, str]:
    """The command lines of the processes that carry the mark, by their pids."""
    found = {}
    for environ in Path("/proc").glob("[0-9]*/environ"):
        try:
            if f"{MARK}={mark}".encode() in environ.read_bytes().split(b"\0"):
                found[int(environ.parent.name)] = ((environ.parent / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace"))
        except OSError:  # ended, or another user's
            pass
    return found


def marked(mark: str, program: str) -> list[str]:
    return ["--", "env", f"{MARK}={mark}", "bash", "-c", program]


@pytest.fixture(scope="module")
def desk() -> Iterator[Desk]:
    if subprocess.run(["systemd-run", "--user", "--scope", "--quiet", "--collect", "--", "true"], capture_output=True, check=False).returncode:
        pytest.skip("no user's systemd here")
    at = Path(f"/tmp/leaves-{os.getpid()}")  # short enough for tmux's socket
    for made in ("here/.local/bin", "away/.local/bin", "bin", "work", "room", "limited"):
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
    # One without the user's systemd has its panes in its own scope, whose limit is then a pane's.
    apart = {name: value for name, value in env.items() if name != "XDG_RUNTIME_DIR"}
    scope = ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--property=MemoryMax={PANE}", "--property=MemorySwapMax=0", "--property=OOMPolicy=continue",
             "env", "-u", "XDG_RUNTIME_DIR", "-u", "DBUS_SESSION_BUS_ADDRESS"]
    starts = ["tmux", "-f", "/dev/null", "new-session", "-d", "-P", "-F", "#{pid}", "-s", "holds-server", "sleep", "infinity"]
    servers = [int(subprocess.run([*before, *starts], env=env | {"TMUX_TMPDIR": str(where)}, capture_output=True, text=True, check=True).stdout)
               for where, before in ((at, ()), (at / "away", ()), (at / "limited", scope))]
    yield Desk(at, env)
    session.kill()
    session.wait()
    for server in servers:  # by its pid: a host may refuse a bare kill-server
        os.kill(server, signal.SIGTERM)
    shutil.rmtree(at)


# A detached loop that is between two rounds, which says `up` once it is.
STRAY = ("mkfifo \"$0\"; setsid bash -c 'exec -a strayloop bash -c \"while :; do sleep 6171 & echo up > \\$0; wait; done\" \"$0\"' \"$0\" > /dev/null 2>&1 & "
         "read -r up < \"$0\"; echo \"$up\"; ")
NAMED = re.compile(r"left 2 processes running, now ended: `strayloop -c while :; do sleep 6171 & echo up > \$0; wait; do…` \(pid \d+\), `sleep 6171` \(pid \d+\)")


def ended_by(desk: Desk, how: str) -> str:
    """Plays STRAY in a job named `how`, and returns what tells its agent of the end."""
    way, _, where = how.partition("-")
    on = ["--on", AWAY] if where == "on" else ["--tty"] if where == "tty" else []
    then = {"run": "", "call": "", "waited": "", "killedcall": "sleep 600"}.get(way, "sleep 600")
    command = [*on, *marked(how, STRAY + then), str(desk.at / f"{how}.up")]
    if way == "call":
        return desk.job("call", how, *command).stderr
    started = desk.job("run", how, *command)
    assert started.returncode == 0, started.stderr
    assert desk.job("wait", how, "--watch", "^up", "--deadline", "60").returncode in (0, 3)
    if way == "stop":
        desk.job("stop", how)
    if way == "killed":
        os.kill(desk.runner(how, "away" if on == ["--on", AWAY] else "here"), signal.SIGKILL)
    waited = desk.job("wait", how)
    # That of a job on another machine crosses by the machines' link, which mx/adapters/test_crossing.py holds.
    return waited.stderr if where == "on" else desk.told(how)


@pytest.fixture(scope="module")
def ends(desk: Desk) -> dict[str, str]:
    with ThreadPoolExecutor(AT_ONCE) as pool:
        return dict(zip(WAYS, pool.map(lambda how: ended_by(desk, how), WAYS), strict=True))


WAYS = ["call", "run", "run-tty", "stop", "killed", "call-on", "run-on", "stop-on", "killed-on"]


@pytest.mark.starts_process
@pytest.mark.parametrize("how", WAYS)
def test_a_detached_loop_ends_with_its_job_and_is_named(ends: dict[str, str], how: str) -> None:
    if how.startswith("killed"):  # which leaves the command itself too
        assert re.search(r"left 3 processes running, now ended: .*`strayloop", ends[how]), ends[how]
    else:
        assert NAMED.search(ends[how]), ends[how]
    assert not running(how)


@pytest.mark.starts_process
def test_a_call_whose_runner_was_killed_ends_what_its_command_left_and_says_so(desk: Desk) -> None:
    with ThreadPoolExecutor(1) as pool:
        called = pool.submit(desk.job, "call", "cut", "--no-window", *marked("cut", STRAY + "sleep 600"), str(desk.at / "cut.up"))
        until(lambda: (desk.state("cut") / "log").exists() and "up" in (desk.state("cut") / "log").read_text(), "the loop")
        os.kill(desk.runner("cut"), signal.SIGKILL)
        assert called.result().returncode == 4 and "job: cut left 3 processes running, now ended: " in called.result().stderr
    assert not running("cut")


@pytest.mark.starts_process
def test_a_removed_jobs_command_that_has_the_terminal_and_ignores_the_hangup_is_killed(desk: Desk) -> None:
    """The session's hangup reaches the command there, and not the runner."""
    desk.job("run", "sticky", *marked("sticky", "trap '' HUP; stty -echo < /dev/tty; echo up; while :; do sleep 1; done"))
    desk.job("wait", "sticky", "--watch", "^up", "--deadline", "60")
    desk.job("rm", "sticky")
    until(lambda: not running("sticky"), "the command's end, 30 s after the hangup")


@pytest.mark.starts_process
def test_a_command_that_leaves_nothing_is_told_of_as_before(desk: Desk) -> None:
    done = desk.job("call", "clean", "--", "sh", "-c", "echo said; sleep 0.1 > /dev/null & exit 3")
    assert (done.returncode, done.stdout, done.stderr) == (3, "said\n", "")


@pytest.mark.starts_process
def test_a_heavy_runs_leftover_ends_with_the_job_it_ran_in(desk: Desk) -> None:
    said = desk.job("call", "heavy", "--within", "60", *marked("heavy", "room run --needs 0.1G -- bash -c 'setsid sleep 6171 > /dev/null 2>&1 &'")).stderr
    assert "left 1 process running, now ended: `sleep 6171`" in said
    assert not running("heavy")


@pytest.mark.starts_process
def test_a_process_with_a_scope_of_its_own_outlives_the_job(desk: Desk) -> None:
    """As mx starts what is to run on after a command: the holder of an ask, a link to another machine, and what either starts.
    Twenty move at once, since a child born before its parent has moved is a matter of a few milliseconds."""
    started = f"import subprocess, sys; sys.path.insert(0, '{BIN.parent}/adapters'); import outlives; "
    wrapped = started + "subprocess.Popen(outlives.outliving(['sleep', '6172']), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)"
    moved = started + ("import os\nfor _ in range(20):\n if not os.fork():\n  os.close(1); os.close(2); outlives.outlive()\n"
                       "  os.posix_spawnp('sleep', ['sleep', '6173'], os.environ); os._exit(0)\nfor _ in range(20): os.wait()")
    for name, program, count in (("wrapped", wrapped, 1), ("moved", moved, 20)):
        done = desk.job("call", name, "--", "env", f"{MARK}={name}", "python3", "-c", program)
        try:
            assert (done.returncode, done.stderr, len(running(name))) == (0, "", count)
        finally:
            for pid in running(name):
                os.kill(pid, signal.SIGKILL)


@pytest.mark.starts_process
def test_a_command_has_the_memory_limit_of_the_pane_it_left_and_is_told_how_to_ask_for_more(desk: Desk) -> None:
    program = 'at=$(sed s/^0::// /proc/self/cgroup); cat "/sys/fs/cgroup${at%/command}/memory.max"; perl -e \'$held = "x" x 400_000_000\'; echo "ended by $?"'
    said = desk.job("call", "limits", "--within", "60", "--", "bash", "-c", program, TMUX_TMPDIR=str(desk.at / "limited")).stdout
    assert said.splitlines()[0] == str(PANE) and "ended by 137" in said
    assert "room: the kernel ended a process here: a command that did not ask for room may hold 0.2G." in said


@pytest.mark.starts_process
def test_no_file_grows_past_50_gib_where_nobody_raised_the_limit(desk: Desk) -> None:
    """Asked from a service of the user's systemd, which has no limit, whatever this check runs under."""
    at = desk.at / "unlimited"
    at.mkdir()
    write = "{ dd if=/dev/zero of=big bs=1 count=1 seek=50G; } 2> /dev/null; echo $?; rm -f big"
    script = f"""cd {at}; export TMUX_TMPDIR={at}; tmux -f /dev/null new-session -d -s holds sleep infinity
        {BIN}/job call held -- bash -c '{write}'; AGENT_FILE_LIMIT=unlimited {BIN}/job call free -- bash -c '{write}'
        {BIN}/job call raised -- bash -c 'ulimit -S -f unlimited; {write}'; (AGENT_FILE_LIMIT=lots {BIN}/job call wrong -- true) 2>&1; kill $(tmux display-message -p "#{{pid}}")"""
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
    stopped: bool = False  # the job was stopped, as it had not ended
    keeps: int = 0  # the processes that are to go on


WRITES = "setsid bash -c 'trap \"\" XFSZ TERM; while :; do echo written || sleep 0.1; done > \"$0\"' \"$FILES/log\" > /dev/null 2>&1 &"
EATS = "setsid perl -e '$held = \"x\" x 50_000_000; sleep' > /dev/null 2>&1 & sleep 0.3"
SPINS = "for i in 1 2 3 4; do setsid nice -n 19 bash -c 'while :; do :; done' > /dev/null 2>&1 & done"
INCIDENTS = [
    Incident("16 Dec", "13 processes of tests ran on for days", "for i in $(seq 13); do setsid sleep 6174 > /dev/null 2>&1 & done"),
    Incident("17 Dec", "a test's leftover wrote 117 GB", WRITES),
    Incident("31 Dec", "a test's leftover wrote 529 GB", f"( {WRITES} ); wait"),
    Incident("31 Dec", "a stopped release left its test runs going", "(trap '' HUP TERM; setsid sleep 6175 & sleep 6175) & wait", stopped=True),
    Incident("28 Sep", "eight workers used up the memory", f"for i in 1 2; do {EATS}; done"),
    Incident("4 Oct", "one query took 14 GB", EATS),
    Incident("14 Oct", "38 sessions at once stalled the machine", SPINS),
    Incident("29 Dec", "several suites at once took the laptop down", f"{SPINS}; {EATS}"),
    Incident("25 Dec", "build caches filled a disk", "setsid bash -c 'while mktemp -p \"$0\"; do sleep 0.05; done' \"$FILES\" > /dev/null 2>&1 &"),
    Incident("27 Dec", "tests left 37,000 environments", "for i in $(seq 20); do mktemp -d -p \"$FILES\"; done; setsid sleep 6176 > /dev/null 2>&1 &"),
    Incident("26 Sep", "a worker ended every Chromium", "setsid perl -e '$0 = \"chromium\"; sleep' > /dev/null 2>&1 & sleep 0.3"),
    Incident("10 Dec", "a test started a real hub", "setsid perl -MIO::Socket::INET -e '$s = IO::Socket::INET->new(Listen => 1, LocalAddr => \"127.0.0.1\"); $s->accept' > /dev/null 2>&1 &"),
    Incident("22 Dec", "a test had systemd end the user's tmux", "tmux -L \"$MINE\" -f /dev/null new-session -d 'setsid sleep 6178 & sleep 6178'", keeps=4),
]


def random_program(seed: int) -> str:
    """A program put together from what the incidents did: detach, fork, loop, write, eat memory, ignore signals, stop, run heavy."""
    draw = random.Random(seed)

    def part(depth: int) -> str:
        if depth == 0:
            return draw.choice(["while :; do sleep 0.2; done", "sleep 6179", 'while :; do echo more || sleep 0.1; done > "$FILES/$BASHPID"',
                                "perl -e '$held = \"x\" x 20_000_000; sleep'", "kill -STOP $BASHPID; sleep 6179"])
        inner = part(depth - 1)
        return draw.choice([
            lambda: f"setsid bash -c {shlex.quote(inner)} > /dev/null 2>&1 &",
            lambda: f"( {inner} ) > /dev/null 2>&1 & ( {part(depth - 1)} ) > /dev/null 2>&1 &",
            lambda: f"( ( {inner} ) > /dev/null 2>&1 & )",
            lambda: f"trap '' HUP INT TERM XFSZ; ( {inner} ) > /dev/null 2>&1 &",
            lambda: f"( {inner} ) &",
            lambda: f"room run --needs 0.1G --processes 1 -- setsid -f bash -c {shlex.quote(inner)} > /dev/null 2>&1",
        ])()

    return f"{part(draw.randint(1, 3))}\n{draw.choice(['exit 0', 'exit 7', 'sleep 0.5', 'kill -9 $$'])}"


PROGRAMS = {**{f"incident-{n}": each.program for n, each in enumerate(INCIDENTS)}, **{f"random-{seed}": random_program(seed) for seed in SEEDS}}


@dataclass(frozen=True)
class Played:
    running: dict[int, str]
    past: list[str]  # the files that grew past the limit
    said: str  # of the end


@pytest.fixture(scope="module")
def played(desk: Desk) -> dict[str, Played]:
    stops = {f"incident-{n}" for n, each in enumerate(INCIDENTS) if each.stopped}

    def play(name: str) -> Played:
        files = desk.at / "work" / name
        files.mkdir()
        command = ["--", "env", f"{MARK}={name}", f"FILES={files}", f"MINE=own-{name}", "bash", "-c", PROGRAMS[name]]
        if name in stops:
            desk.job("run", name, *command)
            done = desk.job("stop", name)
        else:
            done = desk.job("call", name, "--within", "60", *command)
            assert "is still running after" not in done.stdout, PROGRAMS[name]
        return Played(running(name), [str(file) for file in files.rglob("*") if file.stat().st_size > LIMIT], done.stderr)

    with ThreadPoolExecutor(AT_ONCE) as pool:
        return dict(zip(PROGRAMS, pool.map(play, PROGRAMS), strict=True))


@pytest.mark.starts_process
@pytest.mark.parametrize("n", range(len(INCIDENTS)), ids=[f"{each.day}: {each.what}" for each in INCIDENTS])
def test_an_incident_played_again_leaves_nothing_running_and_no_file_past_the_limit(played: dict[str, Played], n: int) -> None:
    it = played[f"incident-{n}"]
    assert (len(it.running), it.past) == (INCIDENTS[n].keeps, [])
    assert (" running, now ended: " in it.said) == (not INCIDENTS[n].keeps), it.said


@pytest.mark.starts_process
@pytest.mark.parametrize("seed", SEEDS)
def test_a_random_program_leaves_nothing_running_and_no_file_past_the_limit(played: dict[str, Played], seed: int) -> None:
    it = played[f"random-{seed}"]
    assert (it.running, it.past) == ({}, []), PROGRAMS[f"random-{seed}"]


@pytest.mark.starts_process
def test_most_random_programs_had_something_to_end(played: dict[str, Played]) -> None:
    assert sum(" running, now ended: " in played[f"random-{seed}"].said for seed in SEEDS) > len(SEEDS) * 2 / 3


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
