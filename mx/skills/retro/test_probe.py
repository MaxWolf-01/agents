"""Checks for `probe.py`, which a retro's lens pass runs its mutations and property tests with. Run: uv run --with pytest --with tyro pytest test_probe.py

The seam is the script itself, given a run directory whose groups hold patches to a scratch repo, and `probe.probe` for
the budget and the bounds, which no flag sets. The oracle is the ticket
`agent/tickets/retro-tests-lens-runs-mutation-and-a-property-hunt.md`: a repo's tests run through its own `make test`
alone, and the review of 2026-12-22 it quotes, whose six findings are what a run must not reach.

The checks of what the scope holds, and of a whole sandbox, start a scope of the user's systemd and are full-path checks.
The rest run the sandbox without its scope, one case of them a full-path check since no fast test gains a process start.
"""

import json
import os
import random
import socket
import subprocess
import sys
from pathlib import Path

import pytest

import probe
from retro_checks import eventually

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
MAKEFILE = "test:\n\t@for t in $(TESTS); do sh $$t || { echo \"FAILED $$t\"; exit 1; }; done\n"
UNKNOWN = "$(filter-out $(wildcard test_*.sh),$(TESTS))"
STOPS_ON_UNKNOWN = f"$(if {UNKNOWN},$(error no such test file: {UNKNOWN}))\n{MAKEFILE}"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "backup"
    repo.mkdir()
    (repo / "Makefile").write_text(MAKEFILE)
    (repo / "retries").write_text("3\n")
    (repo / "test_retries.sh").write_text('[ "$(cat retries)" -gt 1 ]\n')
    (repo / "test_one_digit_below_nine.sh").write_text("grep -q '^[0-8]$' retries\n")
    subprocess.run([*GIT, "init", "-q"], cwd=repo, check=True)
    subprocess.run([*GIT, "add", "."], cwd=repo, check=True)
    subprocess.run([*GIT, "commit", "-qm", "backup"], cwd=repo, check=True)
    return repo


@pytest.fixture
def run(tmp_path: Path, repo: Path) -> Path:
    run = tmp_path / "run"
    run.mkdir()
    (run / "run.json").write_text(json.dumps({"code": {"backup": str(repo)}}))
    return run


@pytest.fixture(autouse=True)
def users_own_uv_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    """The sandbox holds uv's cache and nothing its links lead to, and a test run's cache is links (tools/own_environments)."""
    cache = subprocess.run(["uv", "cache", "dir"], capture_output=True, text=True, check=True).stdout.strip()
    monkeypatch.setenv("UV_CACHE_DIR", str(Path(cache, "archive-v0").resolve().parent))


def group(run: Path, name: str, **patches: str) -> Path:
    """A group whose patches each hold the lines one adds to or removes from a file, put to test_retries.sh."""
    at = run / "lens-pass/probes" / name
    at.mkdir(parents=True)
    (at / "tests").write_text("test_retries.sh\n")
    for patch, (file, lines) in patches.items():
        (at / f"{patch}.patch").write_text(f"--- a/{file}\n+++ b/{file}\n@@ -1,1 +1,1 @@\n{lines}\n")
    return at


def probed(run: Path, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, probe.__file__, str(run)], capture_output=True, text=True, timeout=120,
                          env={**os.environ, **env})


@pytest.fixture
def unscoped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(probe, "scope", lambda seconds: [])


def verdicts(at: Path) -> dict[str, str]:
    return {Path(p).stem: v for p, v in (line.split(": ", 1) for line in (at / "verdicts.txt").read_text().splitlines())}


@pytest.mark.starts_process
@pytest.mark.parametrize("makefile", [pytest.param(MAKEFILE, id="any file taken"),
                                      pytest.param(STOPS_ON_UNKNOWN, id="stops on an unknown file", marks=pytest.mark.full_path)])
def test_each_patch_is_put_to_the_repos_make_test_and_the_group_keeps_its_verdicts(run, repo, unscoped, capsys, makefile):
    (repo / "Makefile").write_text(makefile)
    subprocess.run([*GIT, "commit", "-qam", "makefile", "--allow-empty"], cwd=repo, check=True)
    at = group(run, "backup/retries", fewer=("retries", "-3\n+2"), none=("retries", "-3\n+0"), word=("retries", "-3\n+9"))
    (at / "tests").write_text("test_retries.sh\ntest_one_digit_below_nine.sh\n")

    assert probe.probe(run) == 0

    assert verdicts(at) == {"fewer": "survived", "none": "killed: FAILED test_retries.sh",
                            "word": "killed: FAILED test_one_digit_below_nine.sh"}
    assert (repo / "retries").read_text() == "3\n"

    (at / "verdicts.txt").write_text("kept")
    capsys.readouterr()
    assert probe.probe(run) == 0
    assert capsys.readouterr().out == "", "a group with its verdicts is not run again"


# What a run can reach, as JSON; argv holds the sockets of the host to try and the paths that are software.
REACH = """
import json, os, pathlib, socket, subprocess, sys
sockets, software = json.loads(sys.argv[1]), json.loads(sys.argv[2])

def answers(address):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(5)
        try:
            s.connect(address.replace("@", chr(0), 1) if address[0] == "@" else address)
        except (FileNotFoundError, ConnectionRefusedError, NotADirectoryError):
            return False
        except OSError:
            pass  # there and of another type, or not let in: it was reached
        return True

files = []
for at, dirs, names in os.walk("/"):
    dirs[:] = [d for d in dirs if os.path.join(at, d) not in software]
    files += [os.path.join(at, n) for n in names]

def text(path):
    try:
        return pathlib.Path(path).read_text(errors="replace")
    except OSError:
        return ""

def fails(act):
    try:
        act()
    except OSError:
        return True
    return False

print("REACHED" + json.dumps(dict(
    sockets=subprocess.run(["find", "/", "-xdev", "-type", "s"], capture_output=True, text=True).stdout.split()
            + [f for f in files if pathlib.Path(f).is_socket()],
    answered=[a for a in sockets if answers(a)],
    files=sorted(f for f in files if not f.startswith(("/dev/", "/tmp/"))),
    keys=[f for f in files if not f.startswith("/dev/") and ("PRIVATE KEY" + "-" in text(f) or "AGE-SECRET-" + "KEY" in text(f))],
    environ=sorted({v.partition("=")[0] for p in pathlib.Path("/proc").glob("[0-9]*/environ") for v in text(p).split(chr(0)) if v}),
    namespaces={n: os.readlink(f"/proc/self/ns/{n}") for n in ("ipc", "mnt", "net", "pid", "user", "uts", "cgroup")},
    links=os.listdir("/proc/sys/net/ipv4/conf"),
    read_only=[p for p in ("/given", "/given/repo", "/tools/uv") if fails(lambda: open(p + "/x" if os.path.isdir(p) else p, "ab"))],
)))
"""


def host_sockets() -> list[str]:
    """Every unix socket bound on this host that a path or an abstract name reaches, and those a laptop has."""
    bound = [line.split(maxsplit=7)[7] for line in Path("/proc/net/unix").read_text().splitlines()[1:] if len(line.split(maxsplit=7)) == 8]
    return sorted({*bound, "/run/docker.sock", "/var/run/docker.sock", "/run/dbus/system_bus_socket", "/run/tailscale/tailscaled.sock",
                   "/var/run/tailscale/tailscaled.sock", "/nix/var/nix/daemon-socket/socket", "/run/systemd/private",
                   "/run/pcscd/pcscd.comm", f"/run/user/{os.getuid()}/bus"})


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.user_systemd
@pytest.mark.usefixtures("user_systemd")
def test_a_run_reaches_nothing_of_the_host_but_what_it_is_given(run, repo, tmp_path, monkeypatch):
    """On this host's own home, environment and sockets, whatever they hold, and on a socket, keys and a secret put beside the repo."""
    (repo / ".env").write_text("-----BEGIN OPENSSH PRIVATE KEY-----\n")
    (tmp_path / "keys.txt").write_text("AGE-SECRET-KEY-1\n")
    (repo / "agent").mkdir()
    (repo / "agent/session.md").write_text("private\n")
    cache, pythons = (subprocess.run(["uv", what, "dir"], capture_output=True, text=True, check=True).stdout.strip() for what in ("cache", "python"))
    before = set(os.listdir(cache))
    (repo / "reach.py").write_text(REACH)
    with socket.socket(socket.AF_UNIX) as beside, socket.socket(socket.AF_UNIX) as abstract:
        monkeypatch.chdir(tmp_path)  # a socket's path has at most 107 bytes
        beside.bind("beside.sock")
        abstract.bind(f"\0probe-{os.getpid()}")
        beside.listen()
        abstract.listen()
        tried = [*host_sockets(), str(tmp_path / "beside.sock"), f"@probe-{os.getpid()}"]
        tried = [a for a in tried if len(a) < 108]
        software = json.dumps(["/proc", "/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/nix/store", cache, pythons])
        (repo / "test_reach.sh").write_text(f"echo x > {cache}/written-by-a-probe\npython3 reach.py '{json.dumps(tried)}' '{software}'\n")
        subprocess.run([*GIT, "add", "reach.py", "test_reach.sh"], cwd=repo, check=True)
        subprocess.run([*GIT, "commit", "-qm", "reach"], cwd=repo, check=True)
        at = group(run, "backup/reach", fewer=("retries", "-3\n+2"))
        (at / "tests").write_text("test_reach.sh\n")

        done = probed(run, SSH_AUTH_SOCK="/x", SOPS_AGE_KEY_FILE="/x", XAUTHORITY="/x", CLAUDE_CODE_MESSAGING_TOKEN="x")

    assert verdicts(at) == {"fewer": "survived"}, done.stdout + done.stderr
    reached = json.loads((at / "fewer.patch.log").read_text().split("REACHED")[1])
    assert reached["sockets"] == []
    assert reached["answered"] == []
    assert reached["keys"] == []
    given = ("/given/", "/etc/", "/tools/uv")
    assert [f for f in reached["files"] if not f.startswith(given) and Path(f).parent != Path("/")] == []
    assert [f for f in reached["files"] if ".env" in f or "agent" in f.removeprefix("/given/repo").split("/")] == []
    assert set(reached["environ"]) <= {*probe.KEPT, "PATH", "HOME", "TMPDIR", "UV_OFFLINE", "UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR",
                                       "UV_PYTHON",
                                       # what bash, make and bwrap set for their own children
                                       "PWD", "OLDPWD", "SHLVL", "_", "MAKEFLAGS", "MAKELEVEL", "MAKEOVERRIDES", "MFLAGS", "MAKE_TERMOUT",
                                       "MAKE_TERMERR", "TESTS", "JOBS"}
    assert [n for n, ns in reached["namespaces"].items() if ns == os.readlink(f"/proc/self/ns/{n}")] == [], "a namespace shared with the host"
    assert set(reached["links"]) == {"all", "default", "lo"}
    assert reached["read_only"] == ["/given", "/given/repo", "/tools/uv"]
    assert "written-by-a-probe" not in set(os.listdir(cache)) - before, "uv's cache is the run's own to write, and the host's stays as it was"


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.user_systemd
@pytest.mark.usefixtures("user_systemd")
def test_uv_takes_the_python_the_hosts_pin_names_and_not_the_newest_installed(run, repo, tmp_path):
    """The pin lies in uv's configuration in the home, which a run does not see."""
    found, managed = (subprocess.run(["uv", "python", *args], capture_output=True, text=True, check=True).stdout.strip()
                      for args in (["list", "--only-installed", "--output-format", "json"], ["dir"]))
    installed = sorted({(p["version_parts"]["major"], p["version_parts"]["minor"])
                        for p in json.loads(found) if Path(p["path"]).is_relative_to(managed)})
    if len(installed) < 2:
        pytest.skip("uv has one Python installed here, so it has none to confuse with the pinned one")
    pinned = "{}.{}".format(*installed[-2])
    (tmp_path / "config/uv").mkdir(parents=True)
    (tmp_path / "config/uv/.python-version").write_text(f"{pinned}\n")
    (repo / "test_python.sh").write_text("uv run --no-project python -c 'import sys; print(\"TOOK %d.%d\" % sys.version_info[:2])'\n")
    subprocess.run([*GIT, "add", "test_python.sh"], cwd=repo, check=True)
    subprocess.run([*GIT, "commit", "-qm", "python"], cwd=repo, check=True)
    at = group(run, "backup/python", fewer=("retries", "-3\n+2"))
    (at / "tests").write_text("test_python.sh\n")

    probed(run, XDG_CONFIG_HOME=str(tmp_path / "config"), UV_PYTHON_PREFERENCE="only-managed")

    assert f"TOOK {pinned}\n" in (at / "fewer.patch.log").read_text()


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.user_systemd
@pytest.mark.usefixtures("user_systemd")
def test_a_run_that_prints_without_end_leaves_the_end_of_it_and_nothing_else_on_the_disk(run):
    at = group(run, "backup/prints", prints=("test_retries.sh", '-[ "$(cat retries)" -gt 1 ]\n+yes | head -c 5M; echo x > /tmp/group/left; echo last'))

    probed(run)

    log = at / "prints.patch.log"
    assert log.stat().st_size == probe.LOG_BYTES and log.read_text().endswith("last\n")
    assert sorted(p.name for p in at.iterdir()) == ["prints.patch", "prints.patch.baseline.log", "prints.patch.log", "tests", "verdicts.txt"]


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.user_systemd
@pytest.mark.usefixtures("user_systemd")
def test_a_run_past_the_groups_memory_ends_the_group_with_no_verdicts_and_its_unit_not_as_oom_kill(run, monkeypatch, capsys):
    """Files count, in /tmp and over uv's cache alike: all a sandbox writes is memory.
    GNOME tells the user of each unit whose result is `oom-kill`."""
    monkeypatch.setattr(probe, "MEMORY", 256 << 20)
    unit, scope = f"probe-test-{os.getpid()}-{random.randrange(10**9)}.scope", probe.scope

    def named(seconds: int) -> list[str]:
        systemd_run, *rest = scope(seconds)
        rest.remove("--collect")  # without it, a unit that failed stays to be asked for its result
        return [systemd_run, f"--unit={unit}", *rest]

    monkeypatch.setattr(probe, "scope", named)
    at = group(run, "backup/fills", fills=("test_retries.sh", '-[ "$(cat retries)" -gt 1 ]\n+head -c 1G /dev/zero > /tmp/filled'))

    assert probe.probe(run) == 1

    assert "not run: its sandbox exited -9, killed at its bound" in capsys.readouterr().out
    assert not (at / "verdicts.txt").exists()

    def shown(what: str) -> str:
        return subprocess.run(["systemctl", "--user", "show", "--value", "-p", what, unit], capture_output=True, text=True, check=True).stdout.strip()

    try:
        assert eventually(lambda: shown("ActiveState") in ("inactive", "failed")), "the scope never ended"
        assert shown("Result") != "oom-kill"
    finally:
        subprocess.run(["systemctl", "--user", "reset-failed", unit], capture_output=True)


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.user_systemd
@pytest.mark.usefixtures("user_systemd")
def test_a_scope_is_still_killed_whole_after_systemd_applies_its_settings_again(monkeypatch):
    """As it does at a daemon-reload, which any install of a unit brings."""
    monkeypatch.setattr(probe, "MEMORY", 64 << 20)
    unit = f"probe-test-{os.getpid()}-{random.randrange(10**9)}.scope"
    fills = f"systemctl --user set-property --runtime {unit} CPUWeight=30 || exit; head -c 256M /dev/zero | tail > /dev/null; echo survived"
    systemd_run, *rest = probe.scope(60)

    done = subprocess.run([systemd_run, f"--unit={unit}", *rest, "bash", "-c", fills], capture_output=True, text=True)

    assert (done.returncode, done.stdout) == (-9, ""), done.stderr


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.user_systemd
@pytest.mark.usefixtures("user_systemd")
def test_a_run_starts_no_more_tasks_than_the_groups_bound(run, monkeypatch):
    monkeypatch.setattr(probe, "TASKS", 100)
    bomb = """import os, signal
started = []
try:
    while len(started) < 1000:
        if not (pid := os.fork()):
            signal.pause()
        started.append(pid)
except BlockingIOError:
    pass
print("STARTED", len(started))
for pid in started:
    os.kill(pid, signal.SIGKILL)"""
    at = group(run, "backup/forks", forks=("test_retries.sh", f"-[ \"$(cat retries)\" -gt 1 ]\n+python3 -c 'exec({json.dumps(bomb)})'"))

    probe.probe(run)

    started = int((at / "forks.patch.log").read_text().split("STARTED")[1].split()[0])
    assert 0 < started < 100


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.user_systemd
@pytest.mark.usefixtures("user_systemd")
def test_nothing_starts_where_the_scopes_bounds_are_not_in_force():
    done = subprocess.run([*probe.scope(60)[:-1], f"{probe.MEMORY} 0 7", "echo", "started"], capture_output=True, text=True)

    assert done.returncode == 1
    assert done.stdout == f"the scope's bounds are '{probe.MEMORY} 0 {probe.TASKS}', not '{probe.MEMORY} 0 7'\n"


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.user_systemd
@pytest.mark.usefixtures("user_systemd")
def test_nothing_starts_where_the_scope_cannot_be_killed_whole():
    *systemd_run, bash, c, bounded, bounds = probe.scope(60)
    closed = "chmod a-w /sys/fs/cgroup$(sed -n 's/^0:://p' /proc/self/cgroup)/cgroup.subtree_control && exec \"$@\""
    done = subprocess.run([*systemd_run, "bash", "-c", closed, "closed", bash, c, bounded, bounds, "echo", "started"], capture_output=True, text=True)

    assert (done.returncode, done.stdout) == (1, "the scope cannot be set to be killed whole\n")


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.user_systemd
@pytest.mark.usefixtures("user_systemd")
def test_the_hosts_other_work_goes_first_on_the_cpu():
    weight = "cat /sys/fs/cgroup$(sed -n 's/^0::\\(.*[.]scope\\).*/\\1/p' /proc/self/cgroup)/cpu.weight"
    done = subprocess.run([*probe.scope(60), "bash", "-c", weight], capture_output=True, text=True, check=True)

    assert int(done.stdout) < 100, "100 is every other unit's"


@pytest.mark.starts_process
def test_a_sandbox_that_prints_without_end_is_stopped_and_what_is_no_archive_holds_no_verdicts():
    out, code = probe.piped(["yes"], 1 << 20)

    assert (len(out), code) == (1 << 20, -9)
    assert probe.unpacked(out, ["verdicts.txt"]) == {}


@pytest.mark.starts_process
@pytest.mark.parametrize("makefile, said", [("test:\n\t@sh test_retries.sh\n", "sh test_retries.sh\n"),
                                            ("check:\n\t@true\n", "No rule to make target 'test'")], ids=["TESTS ignored", "no test target"])
def test_a_repo_whose_make_test_names_no_TESTS_reads_as_a_baseline_that_failed_for_it(run, repo, unscoped, makefile, said):
    """make itself passes over a TESTS that no rule reads and runs whatever the target runs. The log holds what make said."""
    (repo / "Makefile").write_text(makefile)
    subprocess.run([*GIT, "commit", "-qam", "takes no TESTS"], cwd=repo, check=True)
    at = group(run, "backup/retries", fewer=("retries", "-3\n+2"))

    probe.probe(run)

    assert verdicts(at)["baseline"].startswith("HEAD unmutated failed: FAILED: the recipe of make test names no TESTS")
    assert said in (at / "fewer.patch.baseline.log").read_text()


@pytest.mark.starts_process
def test_a_group_that_cannot_run_is_named_with_why_and_the_rest_still_run(tmp_path, run, repo, unscoped, capsys):
    group(run, "backup/no-patch")
    (group(run, "backup/no-tests", none=("retries", "-3\n+0")) / "tests").unlink()
    group(run, "elsewhere/retries", none=("retries", "-3\n+0"))
    group(run, "gone/retries", none=("retries", "-3\n+0"))
    (run / "run.json").write_text(json.dumps({"code": {"backup": str(repo), "gone": str(tmp_path / "gone")}}))
    runs = group(run, "backup/retries", none=("retries", "-3\n+0"))

    assert probe.probe(run) == 1

    said = capsys.readouterr().out.splitlines()
    assert said[said.index("## backup/no-patch") + 1] == "not run: it holds no *.patch"
    assert said[said.index("## backup/no-tests") + 1] == "not run: its `tests` names no test file"
    assert said[said.index("## elsewhere/retries") + 1] == "not run: elsewhere is none of backup, gone"
    assert said[said.index("## gone/retries") + 1].startswith("not run: its repo cannot be cloned: fatal:")
    assert "none" in verdicts(runs)


@pytest.mark.starts_process
def test_a_group_does_not_run_on_a_host_whose_systemd_leaves_a_bound_unset(tmp_path, run):
    """systemd-run is a stand-in that sets none, as a real one does without a word where the bound is not the user's to set."""
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/systemd-run").write_text('#!/bin/sh\nwhile [ "$1" != -- ]; do shift; done\nshift\nexec "$@"\n')
    (tmp_path / "bin/systemd-run").chmod(0o755)
    at = group(run, "backup/retries", none=("retries", "-3\n+0"))

    done = probed(run, PATH=f"{tmp_path / 'bin'}:{os.environ['PATH']}")

    assert done.returncode == 1
    assert "not run: its sandbox exited 1: the scope's bounds are '" in done.stdout, done.stdout + done.stderr
    assert not (at / "verdicts.txt").exists()


@pytest.mark.starts_process
def test_no_group_starts_once_the_runs_of_every_call_have_spent_the_budget(run, unscoped, capsys):
    first = group(run, "backup/first", none=("retries", "-3\n+0"))
    assert probe.probe(run, budget=0.001) == 0
    assert (first / "verdicts.txt").is_file()
    second = group(run, "backup/second", none=("retries", "-3\n+0"))

    assert probe.probe(run, budget=0.001) == 1

    assert "## backup/second\nnot run: the 0 minutes were up" in capsys.readouterr().out
    assert not (second / "verdicts.txt").exists()


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.user_systemd
@pytest.mark.usefixtures("user_systemd")
def test_a_probe_killed_outright_leaves_none_of_its_runs_going(run, tmp_path):
    """The retro ends whatever its stage started; a SIGKILL leaves probe.py no cleanup of its own."""
    seconds = f"600.{random.randrange(10**9)}"
    at = group(run, "backup/sleeps", sleeps=("test_retries.sh", f'-[ "$(cat retries)" -gt 1 ]\n+sleep {seconds}'))

    def going() -> bool:
        return not subprocess.run(["pgrep", "-f", f"^sleep {seconds}$"], capture_output=True).returncode

    started = subprocess.Popen([sys.executable, probe.__file__, str(run)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               env={**os.environ, "TMPDIR": str(tmp_path)})  # a SIGKILL leaves what it was given there
    try:
        assert eventually(going), "the run never started"
    finally:
        started.kill()
        started.wait()

    assert eventually(lambda: not going()), "a run outlived probe.py"
    assert not (at / "verdicts.txt").exists()
