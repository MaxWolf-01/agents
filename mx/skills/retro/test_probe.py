"""Checks for `probe.py`, which a retro's lens pass runs its mutations and property tests with. Run: uv run --with pytest --with tyro pytest test_probe.py

The seam is the script itself, given a run directory whose groups hold patches to a scratch repo, and for the
budget, which no flag sets, `probe.probe`. The oracle is the
ticket's comment of 2026-12-22 in `agent/tickets/retro-tests-lens-runs-mutation-and-a-property-hunt.md`: a repo's
tests run through its own contained target alone, and no run fills the disk or reaches max's tmux server or systemd.
"""

import json
import os
import random
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

import probe

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
MAKEFILE = "test-contained:\n\t@for t in $(TESTS); do sh $$t || { echo \"FAILED $$t\"; exit 1; }; done\n"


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


def group(run: Path, name: str, **patches: str) -> Path:
    """A group whose patches each hold the lines one adds to or removes from a file, put to test_retries.sh."""
    at = run / "lens-pass/probes" / name
    at.mkdir(parents=True)
    (at / "tests").write_text("test_retries.sh\n")
    for patch, (file, lines) in patches.items():
        (at / f"{patch}.patch").write_text(f"--- a/{file}\n+++ b/{file}\n@@ -1,1 +1,1 @@\n{lines}\n")
    return at


def probed(run: Path, home: Path, **env: str) -> subprocess.CompletedProcess:
    home.mkdir(exist_ok=True)
    return subprocess.run([sys.executable, probe.__file__, str(run)], capture_output=True, text=True, timeout=120,
                          env={**outside_make(), "HOME": str(home), **env})


def outside_make() -> dict[str, str]:
    """This process's environment without what a `make` running the suite hands its own sub-makes."""
    return {k: v for k, v in os.environ.items() if k not in ("MAKEFLAGS", "MAKELEVEL", "MAKEOVERRIDES", "MFLAGS")}


def verdicts(at: Path) -> dict[str, str]:
    return {Path(p).stem: v for p, v in (line.split(": ", 1) for line in (at / "verdicts.txt").read_text().splitlines())}


def test_each_patch_is_put_to_the_repos_contained_target_and_the_group_keeps_its_verdicts(tmp_path, run, repo):
    at = group(run, "backup/retries", fewer=("retries", "-3\n+2"), none=("retries", "-3\n+0"), word=("retries", "-3\n+9"))
    (at / "tests").write_text("test_retries.sh\ntest_one_digit_below_nine.sh\n")

    done = probed(run, tmp_path / "home")

    assert verdicts(at) == {"fewer": "survived", "none": "killed: FAILED test_retries.sh",
                            "word": "killed: FAILED test_one_digit_below_nine.sh"}
    assert done.returncode == 0, done.stderr
    assert (repo / "retries").read_text() == "3\n"

    (at / "verdicts.txt").write_text("kept")
    assert probed(run, tmp_path / "home").stdout == "", "a group with its verdicts is not run again"


def test_a_probe_reaches_nothing_of_the_hosts_but_its_own_group(tmp_path, run, repo):
    """Each line of the test file a patch replaces names one thing the probe got at."""
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude/credentials").write_text("secret")
    (home / ".claude.json").write_text("secret")
    (repo / "agent").mkdir()
    (repo / "agent/session.md").write_text("private")
    socket = tempfile.NamedTemporaryFile(dir="/tmp")  # where tmux keeps its servers' sockets, whatever TMPDIR says
    cache = tmp_path / "uv"
    cache.mkdir()
    sockets = dict(TMUX="x", TMUX_TMPDIR="x", XDG_RUNTIME_DIR="x", DBUS_SESSION_BUS_ADDRESS="x")
    reached = "; ".join([
        "yes | head -c 1M",
        f"echo x > {repo}/retries && echo wrote the repo",
        f"echo x > {home}/x",
        f"cat {home}/.claude/credentials && echo read a profile",
        f"grep secret {home}/.claude.json && echo read a profile file",
        f"cat {repo}/agent/session.md && echo read the agent repo",
        f"[ -e {socket.name} ] && echo saw the tmp of the host",
        "[ -n \"$(ls /run/user)\" ] && echo saw the sockets of systemd",
        "[ -n \"$TMUX$TMUX_TMPDIR$XDG_RUNTIME_DIR$DBUS_SESSION_BUS_ADDRESS\" ] && echo knows a server of the user",
        f"[ $(readlink /proc/self/ns/pid) = '{os.readlink('/proc/self/ns/pid')}' ] && echo shares the processes of the host",
        f"echo x > {cache}/x || echo has no cache to write",
        "for d in /dev/shm /run/user " + str(home / ".claude") + "; do [ $(df -k $d | tail -n 1 | awk '{print $2}') -gt 1048576 ] && echo may fill the memory at $d; done",
        "[ $(wc -l < /proc/net/dev) -gt 3 ] && echo has a network",
        "[ $(df -k /tmp | tail -n 1 | awk '{print $2}') -gt 8388608 ] && echo may fill the disk",
        "echo done",
    ])
    at = group(run, "backup/escape", escape=("test_retries.sh", f'-[ "$(cat retries)" -gt 1 ]\n+{reached}'))

    done = probed(run, home, UV_CACHE_DIR=str(cache), **sockets)

    assert (at / "verdicts.txt").is_file(), done.stdout + done.stderr
    assert verdicts(at) == {"escape": "survived"}, (at / "escape.patch.log").read_text()
    log = at / "escape.patch.log"
    noise = ("y", "sh:", "cat:", "ls:", "grep:", "test_")
    assert [line for line in log.read_text().splitlines() if line and not line.startswith(noise)] == ["done"]
    assert log.stat().st_size == probe.LOG_KIB * 1024, "a run that prints without end leaves the end of it"
    assert not (home / "x").exists()
    assert not list(cache.iterdir()), "uv's cache is the probe's own to write, and the host's stays as it was"


def test_a_repo_without_the_target_reads_as_a_baseline_that_failed_for_it(tmp_path, run, repo):
    subprocess.run([*GIT, "rm", "-q", "Makefile"], cwd=repo, check=True)
    subprocess.run([*GIT, "commit", "-qm", "no target"], cwd=repo, check=True)
    at = group(run, "backup/retries", none=("retries", "-3\n+0"))

    probed(run, tmp_path / "home")

    assert verdicts(at)["baseline"].startswith("HEAD unmutated failed: make: *** No rule to make target 'test-contained'")


def test_a_group_that_cannot_run_is_named_with_why_and_the_rest_still_run(tmp_path, run, repo):
    group(run, "backup/no-patch")
    (group(run, "backup/no-tests", none=("retries", "-3\n+0")) / "tests").unlink()
    group(run, "elsewhere/retries", none=("retries", "-3\n+0"))
    group(run, "gone/retries", none=("retries", "-3\n+0"))
    (run / "run.json").write_text(json.dumps({"code": {"backup": str(repo), "gone": str(tmp_path / "gone")}}))
    runs = group(run, "backup/retries", none=("retries", "-3\n+0"))

    done = probed(run, tmp_path / "home")

    assert done.stdout, done.stderr
    said = done.stdout.splitlines()
    assert said[said.index("## backup/no-patch") + 1] == "not run: it holds no *.patch"
    assert said[said.index("## backup/no-tests") + 1] == "not run: its `tests` names no test file"
    assert said[said.index("## elsewhere/retries") + 1] == "not run: elsewhere is none of backup, gone"
    assert said[said.index("## gone/retries") + 1].startswith("not run: its sandbox exited")
    assert done.returncode == 1
    assert "none" in verdicts(runs)


def test_no_group_starts_once_the_runs_of_every_call_have_spent_the_budget(tmp_path, run, capsys):
    first = group(run, "backup/first", none=("retries", "-3\n+0"))
    assert probe.probe(run, tmp_path, budget=0.001) == 0
    assert (first / "verdicts.txt").is_file()
    second = group(run, "backup/second", none=("retries", "-3\n+0"))

    assert probe.probe(run, tmp_path, budget=0.001) == 1

    assert "## backup/second\nnot run: the 0 minutes were up" in capsys.readouterr().out
    assert not (second / "verdicts.txt").exists()


def test_a_probe_killed_outright_leaves_none_of_its_runs_going(tmp_path, run, awaited):
    """The retro ends whatever its stage started; a SIGKILL leaves probe.py no cleanup of its own."""
    seconds = f"600.{random.randrange(10**9)}"
    at = group(run, "backup/sleeps", sleeps=("test_retries.sh", f'-[ "$(cat retries)" -gt 1 ]\n+sleep {seconds}'))
    started = subprocess.Popen([sys.executable, probe.__file__, str(run)], env=outside_make() | {"HOME": str(tmp_path)},
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 60
        while subprocess.run(["pgrep", "-f", f"^sleep {seconds}$"], capture_output=True).returncode:
            assert time.monotonic() < deadline, "the run never started"
            time.sleep(0.05)
    finally:
        started.kill()
        started.wait()

    awaited(f"sleep {seconds}", within=30)
    assert not (at / "verdicts.txt").exists()
