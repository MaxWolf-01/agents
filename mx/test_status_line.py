"""What Claude Code's status line (`claude/statusline.sh`) keeps of each draw for the hub: when the limits it was handed came.

The script runs as Claude Code runs it, its clock a `date` of the test's on PATH.
"""

import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "claude/statusline.sh"
SESSION = "11111111-0000-4000-8000-000000000001"
RESETS_AT = 1_800_000_000


def answered(used: float, api_ms: int) -> dict:
    return {"rate_limits": {"seven_day": {"used_percentage": used, "resets_at": RESETS_AT}}, "cost": {"total_api_duration_ms": api_ms}}


UNANSWERED = {"cost": {"total_api_duration_ms": 0}}


@pytest.fixture
def kept(tmp_path: Path) -> Path:
    return tmp_path / ".cache/claude-statusline" / f"{SESSION}.json"


@pytest.fixture
def draw(tmp_path: Path, kept: Path) -> Callable[[int, dict], dict]:
    """Draws the line at a time, and gives what it kept."""
    clock = tmp_path / "bin/date"
    clock.parent.mkdir()
    clock.write_text('#!/bin/sh\necho "$NOW"\n')
    clock.chmod(0o755)

    def drawn(now: int, numbers: dict) -> dict:
        given = {"session_id": SESSION, "model": {"display_name": "Opus"}, "workspace": {"current_dir": str(tmp_path)}, **numbers}
        subprocess.run([SCRIPT], input=json.dumps(given), text=True, check=True, capture_output=True, cwd=tmp_path,
                       env={**os.environ, "HOME": str(tmp_path), "PATH": f"{clock.parent}:{os.environ['PATH']}", "NOW": str(now)})
        found = json.loads(kept.read_text())
        assert found["written_at"] == now
        return found

    return drawn


def test_limits_are_as_old_as_the_answer_they_came_with(draw: Callable[[int, dict], dict]) -> None:
    draw(100, UNANSWERED)
    assert draw(200, answered(84, 5000))["limits_at"] == 200
    assert draw(300, answered(84, 5000))["limits_at"] == 200, "drawn again while idle"
    assert draw(400, answered(84, 9000))["limits_at"] == 400, "an answer that left the percentage as it was"
    assert draw(500, answered(28, 9000))["limits_at"] == 500, "lower limits"
    assert draw(600, answered(28, 9000))["limits_at"] == 500


def test_limits_kept_before_their_time_was_say_nothing_until_the_next_answer(draw: Callable[[int, dict], dict], kept: Path) -> None:
    kept.parent.mkdir(parents=True)
    kept.write_text(json.dumps({"session_id": SESSION, "written_at": 50, **answered(84, 5000)}))
    assert draw(100, answered(84, 5000))["limits_at"] is None
    assert draw(200, answered(85, 6000))["limits_at"] == 200


@pytest.mark.parametrize("before", [None, "", '{"session_id": "1111'], ids=["none", "empty", "cut off"])
def test_limits_with_no_readable_input_before_them_say_nothing(draw: Callable[[int, dict], dict], kept: Path, before: str | None) -> None:
    if before is not None:
        kept.parent.mkdir(parents=True)
        kept.write_text(before)
    assert draw(100, answered(84, 5000))["limits_at"] is None
    assert draw(200, answered(84, 5000))["limits_at"] is None
    assert draw(300, answered(28, 6000))["limits_at"] == 300
