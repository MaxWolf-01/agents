"""What runs on after the command that started it. That it does is held by tests/job/test_leaves_nothing.py."""

import os
import subprocess

import pytest

import outlives


@pytest.mark.parametrize(("answer", "waits"), [(0, True), (1, False)])
def test_a_process_asks_systemd_to_move_itself_and_waits_for_a_move_that_was_granted(
        monkeypatch: pytest.MonkeyPatch, answer: int, waits: bool) -> None:
    asked: list[list[str]] = []

    def run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        asked.append(command)
        return subprocess.CompletedProcess(command, answer)
    monkeypatch.setattr(subprocess, "run", run)
    outlives.outlive()
    move, *wait = asked
    assert move[:2] == ["busctl", "--user"] and move[move.index("PIDs") + 1:][:3] == ["au", "1", str(os.getpid())]
    scope = next(word for word in move if word.endswith(".scope"))
    assert wait == ([["systemctl", "--user", "--quiet", "start", scope]] if waits else [])


@pytest.mark.parametrize("why", [FileNotFoundError("busctl"), subprocess.TimeoutExpired("busctl", 10)])
def test_a_process_goes_on_where_it_is_without_a_systemd_that_answers(monkeypatch: pytest.MonkeyPatch, why: Exception) -> None:
    def fails(*_: object, **__: object) -> None:
        raise why
    monkeypatch.setattr(subprocess, "run", fails)
    outlives.outlive()
