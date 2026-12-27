"""The processes a command runs under, by a process table made up for each case; `test_above_full_path.py` has a real `job`.
Run: make test, or pytest on this file."""

from collections.abc import Callable
from pathlib import Path

import pytest

import base_harness
import operation_hook

Tree = Callable[[dict[int, tuple[int, str]]], list[int]]
RUNNER = "bash /mx/bin/job __exec {}"


@pytest.fixture
def seen_from_9(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Tree:
    """The pids above process 9, in a table of each pid's parent and command line. A runner's job keeps its files in jobs/."""
    monkeypatch.setattr(operation_hook, "PROC", tmp_path)

    def seen(table: dict[int, tuple[int, str]]) -> list[int]:
        for pid, (parent, command) in table.items():
            (tmp_path / str(pid)).mkdir()
            (tmp_path / str(pid) / "stat").write_text(f"{pid} (a (name) S {parent} 0")
            (tmp_path / str(pid) / "cmdline").write_text("\0".join([*command.split(), ""]))
            (tmp_path / str(pid) / "environ").write_text(f"JOB_STATE_DIR={tmp_path}/jobs\0JOB_CALLER=5\0")
        monkeypatch.setattr(operation_hook.os, "getpid", lambda: 9)
        return [pid for pid, _ in base_harness.above()]
    return seen


def recorded(tmp_path: Path, job: str, callers: str) -> None:
    (tmp_path / "jobs" / job).mkdir(parents=True)
    (tmp_path / "jobs" / job / "above").write_text(callers)


SESSION = {4: (1, "claude"), 5: (4, "bash job run")}
UNDER_JOB = {2: (1, "tmux"), 3: (2, RUNNER.format("build")), 9: (3, "pickup.py")}


def test_a_command_under_job_is_under_the_caller_of_its_job_and_not_under_tmux(seen_from_9: Tree, tmp_path: Path) -> None:
    recorded(tmp_path, "build", "4 1\n")
    assert seen_from_9({4: SESSION[4], **UNDER_JOB}) == [3, 4]


def test_a_caller_that_ended_leaves_those_above_it(seen_from_9: Tree, tmp_path: Path) -> None:
    recorded(tmp_path, "build", "7 4\n")
    assert seen_from_9({4: SESSION[4], **UNDER_JOB}) == [3, 4]


@pytest.mark.parametrize("written", [None, ""], ids=["not yet there", "still empty"])
def test_a_job_that_is_only_starting_is_climbed_from_its_caller(seen_from_9: Tree, tmp_path: Path, written: str | None) -> None:
    if written is not None:
        recorded(tmp_path, "build", written)
    assert seen_from_9({**SESSION, **UNDER_JOB}) == [3, 4]


def test_a_job_of_a_job_is_climbed_through_both(seen_from_9: Tree, tmp_path: Path) -> None:
    recorded(tmp_path, "outer", "4\n")
    recorded(tmp_path, "build", "8 6 2\n")
    assert seen_from_9({4: SESSION[4], 6: (2, RUNNER.format("outer")), 8: (6, "sh"), **UNDER_JOB}) == [3, 8, 6, 4]


def test_what_left_its_job_or_runs_in_a_tmux_server_begun_there_is_under_no_session(seen_from_9: Tree, tmp_path: Path) -> None:
    recorded(tmp_path, "build", "4\n")
    assert seen_from_9({4: SESSION[4], 3: UNDER_JOB[3], 7: (1, "tmux"), 9: (7, "pickup.py")}) == [7]


def test_an_outer_job_that_is_gone_leaves_those_the_inner_one_recorded_through_it(seen_from_9: Tree, tmp_path: Path) -> None:
    recorded(tmp_path, "build", "8 6 4\n")
    assert seen_from_9({4: SESSION[4], **UNDER_JOB}) == [3, 4]


def test_the_parents_of_a_process_are_the_runner_and_tmux_which_is_what_its_pane_is_told_by(seen_from_9: Tree, tmp_path: Path) -> None:
    recorded(tmp_path, "build", "4\n")
    seen_from_9({4: SESSION[4], **UNDER_JOB})
    assert [*base_harness.parents(9)] == [3, 2]


@pytest.mark.parametrize("environ", ["HOME=/home/max\0", None], ids=["of an older job", "that ended meanwhile"])
def test_a_runner_that_does_not_say_whose_its_job_is_leads_nowhere(
        seen_from_9: Tree, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, environ: str | None) -> None:
    monkeypatch.chdir(tmp_path / "jobs" if (tmp_path / "jobs").exists() else tmp_path)
    recorded(tmp_path, "build", "4\n")
    seen_from_9({4: SESSION[4], **UNDER_JOB})
    (tmp_path / "3/environ").unlink()
    if environ:
        (tmp_path / "3/environ").write_text(environ)
    assert [pid for pid, _ in base_harness.above()] == [3]
