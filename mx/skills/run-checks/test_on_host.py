"""A wait for a run on another machine, given what answers and the clock. That a repo and a run get there and back is
the checks of those who send them: test_placed.py, test_run_checks.py and test_dispatch.py."""

import fcntl
import os
import shlex
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest

import on_host


def test_what_uv_set_to_run_a_script_leaves_its_environment_and_the_callers_stays() -> None:
    env = {"VIRTUAL_ENV": "/cache/mq-1", "UV": "/bin/uv", "UV_RUN_RECURSION_DEPTH": "1", "UV_OFFLINE": "1", "PATH": "/cache/mq-1/bin:/home/me/bin:/usr/bin"}
    on_host.leave_uvs_environment(env)
    assert env == {"UV_OFFLINE": "1", "PATH": "/home/me/bin:/usr/bin"}


class Commands:
    """Stands in for `on_host.ran`: what each step's command prints, by a word of it, and the commands it was given."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, prints: dict[str, str] | None = None) -> None:
        self.prints, self.given = prints or {}, []
        monkeypatch.setattr(on_host, "ran", self.ran)

    def ran(self, step: str, command: Sequence[str], check: bool = True, given: str = "", env: dict[str, str] | None = None, quiet: bool = False) -> str:
        self.given.append((step, list(command), given))
        return next((said for word, said in self.prints.items() if word in f"{step} {' '.join(command)}"), "")

    def fed(self, word: str) -> list[str]:
        """What the commands of the steps with this word read."""
        return [given for step, command, given in self.given if word in f"{step} {' '.join(command)}"]

    def pushed(self) -> list[list[str]]:
        """The refspecs of each push."""
        return [command[command.index("--no-verify") + 2:] for _, command, _ in self.given if "push" in command]


COPIES = ".cache/mx-kept/a.git\ttip shared stranger\nrepos/dispatch/b.git\tstranger\n"


def test_a_host_takes_from_its_copies_what_the_repo_here_knows_and_lacks_the_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    commands = Commands(monkeypatch, {"list its copies": COPIES, "--batch-check": "tip commit\nshared commit\nstranger missing\n", "--is-shallow": "false\n",
                        "what its copies hold": ".cache/mx-runs/t/repos/0.git\tshared\n", "--disk-usage": "1234\n"})
    assert on_host.lacking("u@box", "t", [on_host.Sent(Path("/r"), "src", "c0ffee")]) == [1234]
    (wanted,) = commands.fed("what its copies hold")
    bare, copy, common = wanted.rstrip("\n").split("\t")
    assert (bare, copy, set(common.split())) == (".cache/mx-runs/t/repos/0.git", ".cache/mx-kept/a.git", {"tip", "shared"}), "b.git holds nothing of it"
    assert commands.fed("--disk-usage") == ["^shared\n"], "only what the fetch brought is counted as there"


def test_a_shallow_repo_takes_nothing_from_a_hosts_copies(monkeypatch: pytest.MonkeyPatch) -> None:
    commands = Commands(monkeypatch, {"list its copies": COPIES, "--is-shallow": "true\n", "--disk-usage": "9\n"})
    assert on_host.lacking("u@box", "t", [on_host.Sent(Path("/r"), "src", "c0ffee")]) == [9]
    assert commands.fed("what its copies hold") == [""] and commands.fed("--disk-usage") == [""]


@pytest.mark.parametrize(("shallow", "head", "pushes"), [
    ("false", "c0ffee", [["+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*", "c0ffee:refs/sent/head"]]),
    ("false", "refs/heads/main", [["+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*"]]),
    ("true", "c0ffee", [["+refs/heads/main:refs/heads/main"], ["+refs/tags/v1:refs/tags/v1"], ["c0ffee:refs/sent/head"]])])
def test_a_repo_is_sent_with_its_branches_its_tags_and_the_commit_no_branch_holds(
        monkeypatch: pytest.MonkeyPatch, shallow: str, head: str, pushes: list[list[str]]) -> None:
    commands = Commands(monkeypatch, {"--is-shallow": shallow, "--git-common-dir": "/home/me/r/.git\n", "for-each-ref": "refs/heads/main\nrefs/tags/v1\n"})
    on_host.send("u@box", "t", [on_host.Sent(Path("/home/me/r/worktree"), "src", head)])
    assert commands.pushed() == pushes
    branch = head if head.startswith("refs/") else ""
    assert commands.fed("rebuild") == [f"src\t/home/me/r\t%home%me%r\t{branch}\n"], "a worktree's copy is its main checkout's"


@pytest.mark.parametrize(("said", "fills"), [("empty\n", True), ("", False)])
def test_a_bare_repo_is_filled_from_the_copies_until_a_push_has_reached_it(monkeypatch: pytest.MonkeyPatch, said: str, fills: bool) -> None:
    commands = Commands(monkeypatch, {"--is-shallow": "false"})
    commands.prints["make repos/dispatch/b.git"] = said
    on_host.bare_repo("u@box", Path("/r"), "repos/dispatch/b.git")
    assert bool(commands.fed("what its copies hold")) == fills


def test_a_bare_repos_home_is_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    Commands(monkeypatch, {"--git-common-dir": "/srv/r.git\n"})
    assert on_host.home_of(Path("/srv/r.git")) == Path("/srv/r.git")


@pytest.mark.parametrize("as_worker", [True, False])
def test_a_run_that_counts_as_a_worker_asks_its_machine_to_admit_it(monkeypatch: pytest.MonkeyPatch, as_worker: bool) -> None:
    commands = Commands(monkeypatch)
    on_host.start("u@box", "t", "echo it", "a word", as_worker=as_worker)
    assert commands.fed("write script") == ["echo it"]
    (run,) = commands.fed("start the run")
    assert ("room admit" in run) == as_worker


def test_a_run_is_removed_only_where_its_host_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    commands = Commands(monkeypatch, {"remove the tree": "removed\n"})
    assert on_host.remove("u@box", "t")
    commands.prints = {}
    assert not on_host.remove("u@box", "t")


def test_another_host_is_reached_over_ssh_and_this_one_without(monkeypatch: pytest.MonkeyPatch) -> None:
    here = on_host.this_host()
    assert on_host.reaching(here, "echo hi", "a b") == ["bash", "-c", "echo hi", "mx", "a b"]
    *_, host, line = on_host.reaching("u@box", "echo hi", "a b")
    assert (host, shlex.split(line)) == ("u@box", ["bash", "-c", "echo hi", "mx", "a b"])
    assert on_host.address(here, "x") == str(Path.home() / "x") and on_host.address("u@box", "x") == "u@box:x"
    commands = Commands(monkeypatch)
    on_host.make("u@box", "t", replacing="r")
    on_host.copy("bring it", "u@box:x", "x")
    assert [command[0] for _, command, _ in commands.given] == ["ssh", "rsync"]


def test_a_step_that_fails_ends_the_call_by_its_name_and_reason(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    done = MagicMock(returncode=1, stderr="one\n\ntwo\n")
    done.__enter__.return_value = done
    done.communicate = lambda given: ("out", done.stderr)
    monkeypatch.setattr(on_host, "begun", lambda *_, **__: done)
    with pytest.raises(SystemExit, match="could not send it: one; two"):
        on_host.ran("send it", ["git"])
    assert on_host.ran("send it", ["git"], check=False) == "out" and capsys.readouterr().err == "one\n\ntwo\n"
    assert on_host.ran("send it", ["git"], check=False, quiet=True) == "out" and capsys.readouterr().err == ""
    done.stderr = ""
    with pytest.raises(SystemExit, match="could not send it: exited 1"):
        on_host.ran("send it", ["git"])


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


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_run_is_removed_once_everything_it_started_has_ended(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """2026-12-30: a suite still ending wrote into the tree while it was removed, which failed."""
    monkeypatch.setenv("HOME", str(tmp_path))
    os.mkfifo(tmp_path / "up")
    host = on_host.this_host()
    on_host.make(host, "t")
    on_host.start(host, "t", "bash -c 'trap \"sleep 0.5; exit\" TERM; echo $$ > ~/up; while :; do sleep 0.1; done'; :", as_worker=False)
    child = (tmp_path / "up").read_text().strip()
    assert on_host.remove(host, "t")
    assert not Path(f"/proc/{child}").exists() and not (tmp_path / ".cache/mx-runs/t").exists()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_run_is_in_a_scope_of_its_own_and_ends_as_its_script_did(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Else it counts among what the login that started it left behind, which a machine ends (the dotfiles' machine-tells)."""
    (tmp_path / "bin").mkdir()
    for name, text in {"systemctl": "exit 0", "systemd-run": 'echo "$@" > ~/asked; while [ "$1" != -- ]; do shift; done; shift; exec "$@"'}.items():
        (tmp_path / "bin" / name).write_text(f"#!/bin/sh\n{text}\n")
        (tmp_path / "bin" / name).chmod(0o755)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    host = on_host.this_host()
    on_host.make(host, "t")
    on_host.start(host, "t", "exit 3", as_worker=False)
    with open(tmp_path / "log", "w+b") as log:
        assert on_host.wait(host, "t", log) == "3"
    assert "--user --scope" in (tmp_path / "asked").read_text()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_run_waits_in_a_home_that_is_locked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home, host = tmp_path / "home", on_host.this_host()
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    on_host.make(host, "t")
    on_host.start(host, "t", "echo done; exit 3", as_worker=False)
    with open(tmp_path / "log", "w+b") as log:
        assert on_host.followed(host, "t", log) == "3"
        home.rename(tmp_path / "locked")
        assert not on_host.answers(host) and on_host.followed(host, "t", log) is None and not on_host.remove(host, "t")
        (tmp_path / "locked").rename(home)
        assert on_host.answers(host) and on_host.followed(host, "t", log) == "3" and on_host.remove(host, "t")
        log.seek(0)
        assert log.read() == b"done\n"


def commit(repo: Path, message: str) -> str:
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def git(at: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=at, capture_output=True, text=True, check=True).stdout.strip()


@pytest.mark.parametrize(("says", "ends"), [(b"3\n", "3"), (b"full\n", on_host.FULL), (b"\n", "")])
def test_a_wait_goes_on_where_the_log_stops_and_answers_how_the_run_ended(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path, says: bytes, ends: str) -> None:
    """The line drops twice, once while the run prints and once as it is asked how it ended."""
    printed = b"one\ntwo\nthree\n"
    drops = iter([True, False, True, False, False])

    def heard(command: Sequence[str], hear: Callable[[bytes], object]) -> int:
        dropped = next(drops)
        _, _, script, *args = shlex.split(command[-1])
        if script == on_host.STATUS:
            return 255 if dropped else hear(says) or 0
        came = printed[int(args[-1]) - 1:]
        for piece in (came[:4],) if dropped else (came[:2], came[2:]):
            hear(piece)
        return 255 if dropped else 0

    monkeypatch.setattr(on_host, "heard", heard)
    monkeypatch.setattr(on_host, "answer_of", lambda ask: next(answer for answer in iter(ask, object()) if answer is not None))
    with open(tmp_path / "log", "w+b") as log:
        assert on_host.wait("u@box", "t", log) == ends
        log.seek(0)
        assert log.read() == printed


def test_a_host_answers_once_its_home_is_open(monkeypatch: pytest.MonkeyPatch) -> None:
    commands = Commands(monkeypatch, {"reach u@box": "yes\n"})
    assert on_host.answers("u@box")
    commands.prints = {}
    assert not on_host.answers("u@box")


def test_a_call_that_hangs_up_ends_what_it_started_and_starts_nothing_more(monkeypatch: pytest.MonkeyPatch) -> None:
    ended = []
    monkeypatch.setattr(on_host, "HUNG_UP", threading.Event())
    monkeypatch.setattr(on_host, "STARTED", set())
    monkeypatch.setattr(on_host.subprocess, "Popen", lambda command, **_: Mock(kill=lambda: ended.append(command)))
    on_host.begun(["ssh", "a"])
    on_host.hang_up()
    assert ended == [["ssh", "a"]]
    with pytest.raises(SystemExit, match="the call is over"):
        on_host.begun(["ssh", "b"])


def test_a_call_that_hangs_up_ends_every_connection_though_each_is_forgotten_as_it_ends(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(on_host, "HUNG_UP", threading.Event())
    monkeypatch.setattr(on_host, "STARTED", started := set())
    for _ in range(3):
        one = Mock()
        one.kill = lambda one=one: started.discard(one)
        started.add(one)
    on_host.hang_up()
    assert not started


def test_a_repo_has_a_dev_shell_where_the_commits_flake_names_one(monkeypatch: pytest.MonkeyPatch) -> None:
    commands = Commands(monkeypatch, {"c0ffee:flake.nix": "outputs = _: { devShells = {}; };"})
    assert on_host.has_dev_shell(Path("/r"), "c0ffee") and not on_host.has_dev_shell(Path("/r"), "a commit with no flake")
    commands.prints = {"c0ffee:flake.nix": "outputs = _: { nixosConfigurations = {}; };"}
    assert not on_host.has_dev_shell(Path("/r"), "c0ffee"), "a flake that only configures machines brings no tools"


def test_a_step_whose_caller_is_stopped_ends_its_command(monkeypatch: pytest.MonkeyPatch) -> None:
    step = MagicMock(communicate=Mock(side_effect=KeyboardInterrupt))
    step.__enter__.return_value, step.__exit__.return_value = step, False
    monkeypatch.setattr(on_host, "begun", lambda *_, **__: step)
    with pytest.raises(KeyboardInterrupt):
        on_host.ran("send it", ["git"])
    assert step.kill.called


@pytest.fixture
def follower(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """A command that prints `a line` and says `ssh says` on its stderr."""
    ours, theirs = os.pipe()
    os.write(theirs, b"a line\n")
    os.close(theirs)
    running = Mock(stdout=os.fdopen(ours, "rb"), returncode=255)
    monkeypatch.setattr(on_host, "begun", lambda command, stdin, stdout, stderr: stderr.write(b"ssh says\n") and running)
    return running


def test_what_a_connection_says_is_shown_once_it_has_ended(follower: Mock, capsys: pytest.CaptureFixture) -> None:
    heard: list[tuple[bytes, str]] = []
    assert on_host.heard(["ssh"], lambda new: heard.append((new, capsys.readouterr().err))) == 255
    assert heard == [(b"a line\n", "")] and capsys.readouterr().err == "ssh says\n"


def test_a_caller_stopped_while_it_follows_a_run_leaves_no_connection(follower: Mock) -> None:
    def stopped(new: bytes) -> None:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        on_host.heard(["ssh"], stopped)
    assert follower.kill.called and follower.stdout.closed
