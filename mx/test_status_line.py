"""What Claude Code's status line (`claude/statusline.sh`) keeps of each draw for the hub: when the limits it was handed came.

The script runs as Claude Code runs it. The test puts a `date` of its own first on PATH, which sets the script's clock.
"""

import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "claude/statusline.sh"
SESSION, OTHER = "11111111-0000-4000-8000-000000000001", "22222222-0000-4000-8000-000000000002"
RESETS_AT = 1_800_000_000


def answered(used: float, api_ms: int) -> dict:
    return {"rate_limits": {"seven_day": {"used_percentage": used, "resets_at": RESETS_AT}}, "cost": {"total_api_duration_ms": api_ms}}


UNANSWERED = {"cost": {"total_api_duration_ms": 0}}


@pytest.fixture
def kept(tmp_path: Path) -> Path:
    """Where the status line keeps each session's last input."""
    return tmp_path / ".cache/claude-statusline"


@pytest.fixture
def draw(tmp_path: Path, kept: Path) -> Callable[..., dict]:
    """Draws a session's line at a time, and gives what it kept."""
    clock = tmp_path / "bin/date"
    clock.parent.mkdir()
    clock.write_text('#!/bin/sh\necho "$NOW"\n')
    clock.chmod(0o755)

    def drawn(now: int, numbers: dict, session: str = SESSION, account: str = ".claude") -> dict:
        given = {"session_id": session, "model": {"display_name": "Opus"}, "workspace": {"current_dir": str(tmp_path)}, **numbers}
        subprocess.run([SCRIPT], input=json.dumps(given), text=True, check=True, capture_output=True, cwd=tmp_path,
                       env={**os.environ, "HOME": str(tmp_path), "CLAUDE_CONFIG_DIR": str(tmp_path / account),
                            "PATH": f"{clock.parent}:{os.environ['PATH']}", "NOW": str(now)})
        found = json.loads((kept / f"{session}.json").read_text())
        assert found["written_at"] == now
        return found

    return drawn


def test_limits_are_as_old_as_the_answer_they_came_with(draw: Callable[..., dict]) -> None:
    draw(100, UNANSWERED)
    assert draw(200, answered(84, 5000))["limits_at"] == 200
    draw(210, UNANSWERED, OTHER)
    assert draw(250, answered(28, 3000), OTHER)["limits_at"] == 250
    assert draw(300, answered(84, 5000))["limits_at"] == 200, "drawn again while idle, after another session's answer"
    assert draw(400, answered(84, 9000))["limits_at"] == 400, "an answer that left the percentage as it was"
    assert draw(500, answered(28, 9000))["limits_at"] == 500, "lower limits"
    assert draw(600, answered(28, 9000))["limits_at"] == 500


def test_a_resumed_session_keeps_its_limits_until_its_next_answer(draw: Callable[..., dict]) -> None:
    draw(100, UNANSWERED)
    limits = draw(200, answered(28, 9000))["rate_limits"]
    for now in (300, 400):
        resumed = draw(now, UNANSWERED)
        assert (resumed["rate_limits"], resumed["limits_at"]) == (limits, 200)
    assert draw(500, answered(28, 4000))["limits_at"] == 500


def test_a_session_resumed_on_another_account_leaves_the_first_ones_limits_behind(draw: Callable[..., dict]) -> None:
    draw(100, UNANSWERED)
    draw(200, answered(28, 9000))
    assert "rate_limits" not in draw(300, UNANSWERED, account=".claude-work")


def test_an_input_kept_without_limits_at_says_nothing_until_the_next_answer(draw: Callable[..., dict], kept: Path) -> None:
    kept.mkdir(parents=True)
    (kept / f"{SESSION}.json").write_text(json.dumps({"session_id": SESSION, "written_at": 50, **answered(84, 5000)}))
    assert draw(100, answered(84, 5000))["limits_at"] is None
    assert draw(200, answered(85, 6000))["limits_at"] == 200


def test_a_session_first_seen_with_limits_does_not_say_they_are_new(draw: Callable[..., dict]) -> None:
    assert draw(100, answered(84, 5000))["limits_at"] is None
    assert draw(200, answered(84, 5000))["limits_at"] is None
    assert draw(300, answered(28, 6000))["limits_at"] == 300
