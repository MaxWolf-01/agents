"""How much of agy's plan is used, as the interface gives it, from a stand-in `agy usage` that answers in the shape agy
1.6.2 does. Run: make test, or pytest on this file."""

import json
from pathlib import Path

import pytest

import base_harness

GROUPS = [
    {"name": "Gemini Models", "buckets": [
        {"id": "gemini-weekly", "window": "weekly", "remaining_fraction": 0.92, "reset_time": "2026-12-28T11:36:33Z"},
        {"id": "gemini-5h", "window": "5h", "remaining_fraction": 0.2, "reset_time": "2026-12-22T12:00:00Z"}]},
    {"name": "Claude and GPT models", "buckets": [{"id": "3p-5h", "window": "5h", "remaining_amount": 12}]}]


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    (tmp_path / "bin").mkdir()
    (tmp_path / ".gemini" / "antigravity-cli" / "brain").mkdir(parents=True)
    return tmp_path


def answers(home: Path, said: str = "", error: str = "", code: int = 0) -> base_harness.Plan:
    """The plan where `agy usage --json` prints `said`, and `error` on stderr."""
    agy = home / "bin" / "agy"
    agy.write_text(f"#!/bin/sh\n[ \"$*\" = 'usage --json' ] || exit 9\necho '{said}'\necho '{error}' >&2\nexit {code}\n")
    agy.chmod(0o755)
    [plan] = [plan for harness, plan in base_harness.plans(lambda account: None) if harness == "agy"]
    return plan


def test_both_windows_of_each_group_of_models_are_reported_and_one_counted_in_requests_is_named(home: Path) -> None:
    plan = answers(home, json.dumps({"status": "SUCCESS", "command": {"name": "usage", "data": {"groups": GROUPS}}}))
    assert [(limit.models, limit.window, limit.used, limit.resets_at) for limit in plan.limits] == [
        ("gemini", "5h", 80, 1797940800), ("gemini", "week", 8, 1798457793)]
    assert (plan.account, plan.note, plan.error) == ("agy", "agy says no share used of 3p-5h", "")


@pytest.mark.parametrize("answer, error", [
    ({"error": "Error: Please sign in to view account usage.", "code": 1}, "Error: Please sign in to view account usage."),
    ({"code": 3}, "`agy usage` failed (exit 3)"),
    ({"said": "{}"}, "`agy usage --json` answered in a shape mx does not know"),
    ({"said": '{"command": {"data": {"groups": [{"buckets": [{"name": "gemini-5h"}]}]}}}'}, "`agy usage --json` answered in a shape mx does not know"),
])
def test_a_plan_agy_does_not_say_the_use_of_carries_why(home: Path, answer: dict, error: str) -> None:
    plan = answers(home, **answer)
    assert (plan.error, plan.limits) == (error, ())


def test_an_agy_that_never_answers_is_not_waited_for(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(base_harness.ADAPTERS["agy"], "USAGE_WITHIN", 0)
    assert answers(home).error == "`agy usage` did not answer within 0 s"


def test_a_host_without_agy_says_so_only_where_agy_was_used(home: Path) -> None:
    listed = lambda: [plan.error for harness, plan in base_harness.plans(lambda account: None) if harness == "agy"]
    assert listed() == ["agy is not on PATH"]
    (home / ".gemini" / "antigravity-cli" / "brain").rmdir()
    (home / ".gemini" / "antigravity-cli" / "settings.json").write_text("{}")
    assert listed() == []
