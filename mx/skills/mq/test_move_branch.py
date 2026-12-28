"""move_branch on throwaway repos: what a checkout with the branch out holds at any instant of a move, and after one that was ended.

The instants are staged by git's reference-transaction hook, which runs at the moment a ref has moved.
"""

import os
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

import move_branch

MASTER = "refs/heads/master"
# A shell's background job, as a test run can be, starts its children with SIGINT ignored.
MOVES = """import signal, sys, move_branch
for ending in (signal.SIGHUP, signal.SIGINT, signal.SIGQUIT, signal.SIGTERM):
    signal.signal(ending, signal.SIG_DFL)
print(move_branch.move(*sys.argv[1:], 'a move'))"""


class Clock:
    """Time that passes only while the module sleeps, a second each time, and what another git does during the first sleep."""

    def __init__(self) -> None:
        self.now = 0.0
        self.meanwhile: Callable[[], object] = lambda: None

    def monotonic(self) -> float:
        return self.now

    def sleep(self, _: float) -> None:
        self.now += 1
        meanwhile, self.meanwhile = self.meanwhile, lambda: None
        meanwhile()


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(move_branch, "time", clock)
    return clock


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The current directory: a repo with master out, and a branch `new`, one commit on, that changes base.txt and adds new.txt."""
    for name, value in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
                        "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}.items():
        monkeypatch.setenv(name, value)
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.chdir(repo)
    git(repo, "init", "-q", "-b", "master")
    (repo / "base.txt").write_text("base\n")
    (repo / "other.txt").write_text("other\n")
    commit(repo, "old")
    git(repo, "checkout", "-q", "-b", "new")
    (repo / "base.txt").write_text("changed\n")
    (repo / "new.txt").write_text("new\n")
    commit(repo, "new")
    git(repo, "checkout", "-q", "master")
    return repo


@pytest.mark.starts_process
def test_a_commit_made_as_the_branch_moves_does_not_undo_the_move(repo: Path) -> None:
    old, new = tips(repo)
    as_a_ref_moves(repo, MASTER, "echo theirs > other.txt; git commit -q -m theirs other.txt; git commit -q --allow-empty -m theirs")

    moved = move_branch.move(MASTER, old, new, "a move")

    assert moved == move_branch.Moved([str(repo)], {})
    assert git(repo, "show", "master:new.txt") == "new"
    assert git(repo, "status", "--porcelain") == "M other.txt", "the refused commit's change is still there"
    git(repo, "commit", "-q", "-a", "-m", "theirs, once the move is over")
    assert git(repo, "diff", "--name-only", "new", "master") == "other.txt"


@pytest.mark.starts_process
@pytest.mark.parametrize(("ending", "whom"), [("TERM", "$mover"), ("HUP", "$mover"), ("INT", "-$mover"), ("QUIT", "-$mover")])
def test_a_move_ended_as_the_branch_moves_has_brought_the_checkout_along(repo: Path, ending: str, whom: str) -> None:
    """A Ctrl-C, or a tmux session killed, signals the whole process group, the gits of the move among it."""
    old, new = tips(repo)
    as_a_ref_moves(repo, MASTER, f"kill -s {ending} -- {whom}")

    ended = mover(repo, old, new)

    assert ended.returncode == -signal.Signals[f"SIG{ending}"]
    assert git(repo, "rev-parse", "master") == new
    assert git(repo, "status", "--porcelain", "--branch") == "## master"
    assert locks(repo) == []


@pytest.mark.starts_process
def test_a_move_signalled_as_it_takes_the_locks_leaves_none(repo: Path) -> None:
    """A checkout with no index has git write an empty one into the lock, and git runs this hook once an index is written."""
    old, new = tips(repo)
    (repo / ".git/index").unlink()
    script(repo, "post-index-change", "kill -s TERM -- -$(ps -o pgid= -p $$ | tr -d ' ')")

    assert mover(repo, old, new).returncode == -signal.SIGTERM

    assert git(repo, "rev-parse", "HEAD", "master").split() == [old, new]
    assert locks(repo) == []


@pytest.mark.starts_process
def test_a_move_ended_during_the_wait_leaves_everything_as_it_was(repo: Path) -> None:
    old, new = tips(repo)
    held = repo / ".git/index.lock"
    held.touch()
    signalled = "import os, signal, time\ntime.sleep = lambda _: (os.kill(os.getpid(), signal.SIGTERM), print('still waiting'))\n"
    run = [sys.executable, "-c", signalled + MOVES, MASTER, old, new]

    ended = subprocess.run(run, env=importing(), capture_output=True, text=True)

    assert (ended.returncode, ended.stdout) == (-signal.SIGTERM, "")
    assert git(repo, "rev-parse", "master") == old
    assert locks(repo) == [held], "the other git's"
    held.unlink()
    assert git(repo, "status", "--porcelain", "--branch") == "## master"


@pytest.mark.starts_process
@pytest.mark.parametrize("instant", ["the branch has moved", "the files have too"])
def test_a_killed_move_leaves_no_checkout_in_which_a_commit_undoes_it(repo: Path, instant: str) -> None:
    """The way back at the end is the one mq --help gives."""
    old, new = tips(repo)
    if instant == "the branch has moved":
        as_a_ref_moves(repo, MASTER, "kill -s KILL -- -$mover")
    else:
        script(repo, "post-index-change", "[ ! -e new.txt ] || kill -s KILL -- -$(ps -o pgid= -p $$ | tr -d ' ')")

    assert mover(repo, old, new).returncode == -signal.SIGKILL

    (repo / ".git/hooks/post-index-change").unlink(missing_ok=True)
    assert git(repo, "rev-parse", "master") == new
    assert "index.lock" in refused_commit(repo)
    for lock in locks(repo):
        lock.unlink()
    git(repo, "reset", "-q")
    git(repo, "commit", "-q", "--allow-empty", "-m", "theirs")
    assert git(repo, "diff", "--name-only", "new", "master") == ""
    git(repo, "checkout", "-q", "master", "--", ".")
    assert git(repo, "status", "--porcelain", "--branch") == "## master"


@pytest.mark.starts_process
def test_a_checkout_is_detached_only_where_a_change_is_in_the_way_and_before_the_branch_moves(repo: Path, tmp_path: Path) -> None:
    old, new = tips(repo)
    behind = second_checkout(repo, tmp_path)
    (behind / "base.txt").write_text("uncommitted\n")
    as_a_ref_moves(repo, MASTER, f"git -C {behind} rev-parse --abbrev-ref HEAD > {tmp_path}/seen; git rev-parse --abbrev-ref HEAD >> {tmp_path}/seen")

    moved = move_branch.move(MASTER, old, new, "a move")

    assert (tmp_path / "seen").read_text() == "HEAD\nmaster\n"
    assert moved.followed == [str(repo)]
    assert list(moved.left) == [str(behind)] and "base.txt" in moved.left[str(behind)]
    assert git(behind, "rev-parse", "HEAD") == old
    assert git(behind, "status", "--porcelain", "--branch") == "## HEAD (no branch)\n M base.txt"
    assert locks(repo) == []


@pytest.mark.starts_process
def test_a_change_saved_as_the_branch_moves_is_kept_and_its_checkout_left_on_the_old_tip(repo: Path) -> None:
    old, new = tips(repo)
    as_a_ref_moves(repo, MASTER, "echo uncommitted > base.txt")

    moved = move_branch.move(MASTER, old, new, "a move")

    assert moved.followed == [] and "base.txt" in moved.left[str(repo)]
    assert git(repo, "rev-parse", "HEAD", "master").split() == [old, new]
    assert git(repo, "status", "--porcelain", "--branch") == "## HEAD (no branch)\n M base.txt"
    assert (repo / "base.txt").read_text() == "uncommitted\n"


@pytest.mark.starts_process
def test_a_change_git_can_tell_only_by_the_indexs_own_timestamp_is_kept(repo: Path) -> None:
    """A file rewritten at the same size, in the instant the index was written: https://git-scm.com/docs/racy-git."""
    old, new = tips(repo)
    git(repo, "config", "core.trustctime", "false")
    os.utime(repo / "base.txt", (1000, 1000))
    git(repo, "update-index", "--refresh")
    (repo / "base.txt").write_text("BASE\n")
    for path in ("base.txt", ".git/index"):
        os.utime(repo / path, (1000, 1000))

    moved = move_branch.move(MASTER, old, new, "a move")

    assert list(moved.left) == [str(repo)]
    assert (repo / "base.txt").read_text() == "BASE\n"


@pytest.mark.starts_process
def test_a_checkout_that_can_neither_follow_nor_be_detached_stays_locked(repo: Path) -> None:
    old, new = tips(repo)
    hook(repo, f"""refs=$(cat)
case "$1 $refs" in
"committed "*{MASTER}) echo uncommitted > {repo}/base.txt ;;
"prepared "*" HEAD") [ "$(cat {repo}/base.txt)" != uncommitted ] ;;
esac""")

    with pytest.raises(subprocess.CalledProcessError):
        move_branch.move(MASTER, old, new, "a move")

    assert git(repo, "rev-parse", "master") == new
    assert "index.lock" in refused_commit(repo)


@pytest.mark.starts_process
def test_a_branch_that_moved_first_stays_there_and_every_checkout_as_it_was(repo: Path) -> None:
    old, new = tips(repo)
    (repo / "base.txt").write_text("uncommitted\n")
    theirs = git(repo, "commit-tree", "-p", old, "-m", "theirs", f"{old}^{{tree}}")
    as_a_ref_moves(repo, "HEAD", f"git update-ref {MASTER} {theirs}")

    assert move_branch.move(MASTER, old, new, "a move") is None

    assert git(repo, "rev-parse", "master") == theirs
    assert git(repo, "status", "--porcelain", "--branch") == "## master\n M base.txt"
    assert locks(repo) == []


@pytest.mark.starts_process
def test_a_move_git_refuses_says_why_and_changes_nothing(repo: Path) -> None:
    old, new = tips(repo)
    hook(repo, '[ "$1" != prepared ] || { echo no moves on a Friday >&2; exit 1; }')

    with pytest.raises(move_branch.Refused, match="no moves on a Friday"):
        move_branch.move(MASTER, old, new, "a move")

    assert git(repo, "rev-parse", "master") == old
    assert git(repo, "status", "--porcelain", "--branch") == "## master"
    assert locks(repo) == []


@pytest.mark.starts_process
def test_a_lock_another_git_lets_go_of_is_waited_out(repo: Path, clock: Clock) -> None:
    old, new = tips(repo)
    held = repo / ".git/index.lock"
    shutil.copy(repo / ".git/index", held)
    clock.meanwhile = lambda: os.replace(held, repo / ".git/index")

    assert move_branch.move(MASTER, old, new, "a move") == move_branch.Moved([str(repo)], {})

    assert git(repo, "status", "--porcelain", "--branch") == "## master"


@pytest.mark.starts_process
def test_a_lock_nobody_lets_go_of_refuses_the_move_and_stays(repo: Path, tmp_path: Path, clock: Clock) -> None:
    old, new = tips(repo)
    second = second_checkout(repo, tmp_path)
    held = repo / ".git/worktrees/second/index.lock"
    held.write_text("another git's")

    with pytest.raises(move_branch.Refused) as refused:
        move_branch.move(MASTER, old, new, "a move")

    assert str(held) in str(refused.value) and str(second) in str(refused.value)
    assert clock.now == 10
    assert git(repo, "rev-parse", "master") == old
    assert locks(repo) == [held] and held.read_text() == "another git's"
    held.unlink()
    assert [git(checkout, "status", "--porcelain", "--branch") for checkout in (repo, second)] == ["## master", "## master"]


@pytest.mark.starts_process
def test_a_checkout_that_changes_branch_as_its_index_is_locked_is_left_alone(repo: Path) -> None:
    """`git switch` writes the index before HEAD, so its lock is free while the branch it leaves still reads as out."""
    old, new = tips(repo)
    git(repo, "branch", "other")
    as_the_locked_index_is_refreshed(repo, "git symbolic-ref HEAD refs/heads/other")

    assert move_branch.move(MASTER, old, new, "a move") == move_branch.Moved([], {})

    assert git(repo, "rev-parse", "master").split() == [new]
    assert git(repo, "status", "--porcelain", "--branch") == "## other"


@pytest.mark.starts_process
def test_an_index_git_cannot_read_refuses_the_move(repo: Path) -> None:
    old, new = tips(repo)
    (repo / ".git/index").write_text("no index")

    with pytest.raises(move_branch.Refused, match="cannot work on the index"):
        move_branch.move(MASTER, old, new, "a move")

    assert git(repo, "rev-parse", "master") == old
    assert (repo / ".git/index").read_text() == "no index" and locks(repo) == []


@pytest.mark.starts_process
def test_a_checkout_whose_lock_cannot_be_made_refuses_the_move(repo: Path, tmp_path: Path) -> None:
    old, new = tips(repo)
    second = second_checkout(repo, tmp_path)
    (repo / ".git/worktrees/second").chmod(0o555)

    try:
        with pytest.raises(move_branch.Refused, match="Permission denied") as refused:
            move_branch.move(MASTER, old, new, "a move")
    finally:
        (repo / ".git/worktrees/second").chmod(0o755)

    assert str(second) in str(refused.value)
    assert git(repo, "rev-parse", "master") == old and locks(repo) == []


@pytest.mark.starts_process
def test_a_checkout_with_no_index_is_left_on_the_old_tip_and_its_files_kept(repo: Path) -> None:
    """Git reads a missing index as every file staged for deletion, among them the one the move changes."""
    old, new = tips(repo)
    (repo / ".git/index").unlink()
    (repo / "base.txt").write_text("uncommitted\n")

    assert list(move_branch.move(MASTER, old, new, "a move").left) == [str(repo)]

    assert git(repo, "rev-parse", "HEAD", "master").split() == [old, new]
    assert (repo / "base.txt").read_text() == "uncommitted\n"
    assert not (repo / ".git/index").exists() and locks(repo) == []


def tips(repo: Path) -> list[str]:
    return git(repo, "rev-parse", "master", "new").split()


def second_checkout(repo: Path, tmp_path: Path) -> Path:
    git(repo, "worktree", "add", "-q", "--force", str(tmp_path / "second"), "master")
    return tmp_path / "second"


def locks(repo: Path) -> list[Path]:
    return sorted((repo / ".git").rglob("index.lock*"))


def as_a_ref_moves(repo: Path, ref: str, command: str) -> None:
    """Runs the command in the repo's main checkout, once, at the moment the ref has moved. $mover is the process group of the move."""
    hook(repo, f"""
[ "$1" = committed ] && grep -q ' {ref}$' && mkdir "$(git rev-parse --git-common-dir)/staged" 2>/dev/null || exit 0
mover=$(ps -o pgid= -p $$ | tr -d ' ')
unset $(git rev-parse --local-env-vars)
cd {repo}
{command}
exit 0""")


def as_the_locked_index_is_refreshed(repo: Path, command: str) -> None:
    """Runs the command after the move's first write, which a file with a new timestamp makes it do: git runs this hook once an index is written."""
    os.utime(repo / "other.txt", (1, 1))
    script(repo, "post-index-change", f"mkdir {repo}/.git/refreshed 2>/dev/null || exit 0\n{command}")


def refused_commit(repo: Path) -> str:
    refused = subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", "theirs"], cwd=repo, capture_output=True, text=True)
    assert refused.returncode
    return refused.stderr


def hook(repo: Path, body: str) -> None:
    script(repo, "reference-transaction", body)


def script(repo: Path, name: str, body: str) -> None:
    path = repo / ".git/hooks" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


def mover(repo: Path, old: str, new: str) -> subprocess.CompletedProcess[str]:
    """A move in a process group of its own, which a signal can end."""
    return subprocess.run([sys.executable, "-c", MOVES, MASTER, old, new], cwd=repo, env=importing(), capture_output=True, text=True, start_new_session=True)


def importing() -> dict[str, str]:
    paths = [str(Path(move_branch.__file__).parent), os.environ.get("PYTHONPATH", "")]
    return {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, paths))}


def commit(repo: Path, message: str) -> None:
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", message)


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()
