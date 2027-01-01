"""What runs on after the command that started it. That it does is held by tests/job/test_leaves_nothing.py."""

import os
import subprocess

import pytest

import outlives


def test_a_process_asks_systemd_to_move_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[list[str]] = []
    monkeypatch.setattr(subprocess, "run", lambda command, **_: asked.append(command))
    outlives.outlive()
    (command,) = asked
    assert command[:2] == ["busctl", "--user"] and command[command.index("PIDs") + 1:][:3] == ["au", "1", str(os.getpid())]


@pytest.mark.parametrize("why", [FileNotFoundError("busctl"), subprocess.TimeoutExpired("busctl", 10)])
def test_a_process_goes_on_where_it_is_without_a_systemd_that_answers(monkeypatch: pytest.MonkeyPatch, why: Exception) -> None:
    def fails(*_: object, **__: object) -> None:
        raise why
    monkeypatch.setattr(subprocess, "run", fails)
    outlives.outlive()
