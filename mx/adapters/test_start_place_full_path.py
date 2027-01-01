"""A checkout brought up to date by git itself before a session starts in it.

Run: make test-full-path TESTS=mx/adapters/test_start_place_full_path.py
"""

import subprocess
from pathlib import Path

import pytest

import start_place
from start_place import brought_up


def git(at: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(at), "-c", "user.name=a", "-c", "user.email=a@b", *args], check=True, capture_output=True, text=True).stdout.strip()


def commit(at: Path, **files: str) -> None:
    for name, text in files.items():
        (at / name).write_text(text)
    git(at, "add", "--force", *files)
    git(at, "commit", "-qm", " ".join(files))


@pytest.fixture
def pushed(tmp_path: Path) -> Path:
    """Where commits come from that the checkout `ledger` beside it has not fetched."""
    git(tmp_path, "init", "-q", "--bare", "-b", "main", "origin.git")
    for name in ("elsewhere", "ledger"):
        git(tmp_path, "clone", "-q", "origin.git", name)
        if name == "elsewhere":
            commit(tmp_path / name, lamp="off", desk="oak")
            git(tmp_path / name, "push", "-q", "origin", "HEAD:main")
    return tmp_path / "elsewhere"


def push(at: Path, **files: str) -> None:
    commit(at, **files)
    git(at, "push", "-q", "origin", "HEAD:main")


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_checkout_behind_its_remote_is_brought_up_and_what_is_uncommitted_there_stays(pushed: Path) -> None:
    ledger = pushed.parent / "ledger"
    (ledger / "desk").write_text("oak, waxed")
    (ledger / "chair").write_text("ash")
    git(ledger, "add", "chair")
    push(pushed, lamp="on")
    assert brought_up(ledger) == ""
    assert [(ledger / name).read_text() for name in ("lamp", "desk", "chair")] == ["on", "oak, waxed", "ash"]
    assert git(ledger, "status", "--short").split("\n") == ["A  chair", " M desk"]


@pytest.mark.full_path
@pytest.mark.starts_process
@pytest.mark.parametrize("ignored", [False, True])
def test_a_file_of_his_that_the_remote_changed_too_keeps_the_checkout_as_it_is(pushed: Path, ignored: bool) -> None:
    ledger, name = pushed.parent / "ledger", "notes" if ignored else "lamp"
    git(ledger, "config", "merge.autostash", "true")
    (ledger / ".git/info/exclude").write_text("notes\n")
    (ledger / name).write_text("mine")
    before = git(ledger, "rev-parse", "HEAD")
    push(pushed, **{name: "theirs"})
    assert "it lacks 1 commit of origin/main, and git would not merge them" in (said := brought_up(ledger)) and name in said
    assert ((ledger / name).read_text(), git(ledger, "rev-parse", "HEAD")) == ("mine", before)


@pytest.mark.full_path
@pytest.mark.starts_process
def test_commits_of_its_own_and_a_remote_that_is_gone_are_said(pushed: Path) -> None:
    ledger = pushed.parent / "ledger"
    commit(ledger, shelf="pine")
    assert brought_up(ledger) == "", "ahead alone lacks nothing"
    push(pushed, lamp="on")
    assert brought_up(ledger).endswith("main has 1 commit origin/main does not, and lacks 1 it has")
    (pushed.parent / "origin.git").rename(pushed.parent / "moved.git")
    assert "origin could not be fetched" in brought_up(ledger)


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_remote_that_says_nothing_is_given_up_on_and_leaves_no_process(pushed: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ledger = pushed.parent / "ledger"
    git(ledger, "remote", "set-url", "origin", "ssh://away/ledger")
    git(ledger, "config", "core.sshCommand", "sleep 600 #")
    monkeypatch.setattr(start_place, "FETCH_WAIT", 0.5)
    assert "origin could not be fetched (no answer within 0.5 s)" in brought_up(ledger)
