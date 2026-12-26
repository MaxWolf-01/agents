"""A wait for a run on another machine, given what answers and the clock. That a repo and a run get there and back is
the checks of those who send them: test_placed.py, test_run_checks.py and test_dispatch.py."""

import fcntl
import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import pytest

import on_host


def test_what_uv_set_to_run_a_script_leaves_its_environment_and_the_callers_stays() -> None:
    env = {"VIRTUAL_ENV": "/cache/mq-1", "UV": "/bin/uv", "UV_RUN_RECURSION_DEPTH": "1", "UV_OFFLINE": "1", "PATH": "/cache/mq-1/bin:/home/me/bin:/usr/bin"}
    on_host.leave_uvs_environment(env)
    assert env == {"UV_OFFLINE": "1", "PATH": "/home/me/bin:/usr/bin"}


def test_a_wait_outlasts_a_connection_that_drops_after_hours_and_ends_after_an_hour_of_silence() -> None:
    now, tries = [0.0], []

    def sleep(seconds: float) -> None:
        now[0] += seconds

    def ask(*seconds: float, then: str | None) -> Callable[[], str | None]:
        """Each connection holds so many seconds and drops; after those, every try has `then` for an answer."""
        held = iter(seconds)

        def one() -> str | None:
            tries.append(now[0])
            if (took := next(held, None)) is None:
                return then
            now[0] += took
            return None
        return one

    assert on_host.answer_of(ask(7200, 5, 7200, then="done\n0\n"), sleep, lambda: now[0]) == "done\n0\n"
    assert len(tries) == 4
    started = now[0]
    assert on_host.answer_of(ask(7200, then=None), sleep, lambda: now[0]) is None
    assert 3600 <= now[0] - started - 7200 <= 3720, "counted from when the connection dropped"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_bare_repo_starts_with_what_the_hosts_copies_hold_and_keeps_only_what_is_pushed_to_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    repo, home, bare = tmp_path / "repo", tmp_path / "home", tmp_path / "home/repos/dispatch/lamp.git"
    git(tmp_path, "init", "-q", "-b", "main", str(repo))
    held = commit(repo, "the host's copy has this")
    git(tmp_path, "clone", "-q", "--bare", str(repo), str(home / ".cache/mx-kept/repo.git"))
    new = commit(repo, "and lacks this")

    on_host.bare_repo(on_host.this_host(), repo, "repos/dispatch/lamp.git")
    assert git(bare, "cat-file", "-t", held) == "commit" and git(bare, "for-each-ref", "refs/heads") == ""

    subprocess.run(on_host.push(repo, str(bare), "main"), check=True)
    on_host.bare_repo(on_host.this_host(), repo, "repos/dispatch/lamp.git")
    assert git(bare, "for-each-ref", "--format=%(objectname) %(refname)") == f"{new} refs/heads/main"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_tree_nobody_removed_goes_with_the_next_run_unless_its_own_still_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    runs = tmp_path / ".cache/mx-runs"
    for name, days in (("left", 9), ("running", 9), ("young", 1)):
        (runs / name).mkdir(parents=True)
        (runs / name / "lock").touch()
        then = time.time() - days * 86400
        os.utime(runs / name, (then, then))
    with open(runs / "running/lock") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        on_host.make(on_host.this_host(), "new")
    assert sorted(path.name for path in runs.iterdir()) == ["new", "running", "young"]


def commit(repo: Path, message: str) -> str:
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def git(at: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=at, capture_output=True, text=True, check=True).stdout.strip()
