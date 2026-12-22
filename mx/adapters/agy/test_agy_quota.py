"""How much of agy's plan is used, as the interface gives it, from a stand-in `agy usage` that prints what the real
one did, signed in (`fixtures/README.md`). Run: make test, or pytest on this file."""

import json
import time
from pathlib import Path

import pytest

import base_harness
import agy_quota

RECORDED = (Path(__file__).resolve().parent / "fixtures" / "usage.json").read_text()


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    (tmp_path / "bin").mkdir()
    (tmp_path / ".gemini" / "antigravity-cli" / "brain").mkdir(parents=True)
    return tmp_path


def answers(home: Path, said: str = "", error: str = "", code: int = 0) -> list[base_harness.Plan]:
    """The plans where `agy usage --json` prints `said`, and `error` on stderr."""
    (home / "said").write_text(said)
    agy = home / "bin" / "agy"
    agy.write_text(f"#!/bin/sh\n[ \"$*\" = 'usage --json' ] || exit 9\nwhile IFS= read -r line; do printf '%s\\n' \"$line\"; done <{home}/said\necho '{error}' >&2\nexit {code}\n")
    agy.chmod(0o755)
    return [plan for harness, plan in base_harness.plans(lambda account: None) if harness == "agy"]


def recorded(**fields: object) -> dict:
    """The recorded answer's first bucket, the week of the Gemini models, with `fields` for its own; one that is None is left out."""
    answer = json.loads(RECORDED)
    bucket = answer["command"]["data"]["groups"][0]["buckets"][0]
    bucket |= fields
    for name in [name for name, value in fields.items() if value is None]:
        del bucket[name]
    return answer


def test_each_group_of_models_is_a_plan_with_its_two_windows_and_one_nothing_was_used_of_has_no_reset(home: Path) -> None:
    before = time.time()
    plans = answers(home, RECORDED + "\n")
    assert [(plan.account, plan.error, [(limit.window, limit.models, limit.used, limit.resets_at) for limit in plan.limits]) for plan in plans] == [
        ("gemini", "", [("5h", "", 36.23, 1797913061), ("week", "", 11.79, 1798238596)]),
        ("3p", "", [("5h", "", 0, None), ("week", "", 0, None)])]
    assert all(before <= plan.read <= time.time() for plan in plans)


def test_a_window_whose_share_agy_leaves_out_is_named_and_the_rest_of_its_plan_stands(home: Path) -> None:
    gemini, other = answers(home, json.dumps(recorded(remaining_fraction=None, remaining_amount=12)) + "\n")
    assert ([limit.window for limit in gemini.limits], gemini.error) == (["5h"], "agy says no share used of gemini-weekly")
    assert other.error == ""


def test_a_window_agy_has_turned_off_is_one_the_plan_does_not_have(home: Path) -> None:
    gemini, _ = answers(home, json.dumps(recorded(disabled=True, remaining_fraction=None)) + "\n")
    assert ([limit.window for limit in gemini.limits], gemini.error) == (["5h"], "")


def test_a_group_of_models_agy_leaves_out_is_never_an_unused_one_and_a_new_one_is_listed(home: Path) -> None:
    answer = json.loads(RECORDED)
    answer["command"]["data"]["groups"][1] = {"name": "New", "buckets": [{"id": "new-5h", "window": "5h", "remaining_fraction": 0.5}]}
    gemini, other, new = answers(home, json.dumps(answer) + "\n")
    assert (new.account, [limit.used for limit in new.limits]) == ("new", [50])
    assert (gemini.error, other.account, other.limits, other.error) == ("", "3p", (), "agy says nothing of these models' limits")


@pytest.mark.parametrize("answer, error", [
    ({"error": "Error: Please sign in to view account usage.", "code": 1}, "Error: Please sign in to view account usage."),
    ({"code": 3}, "`agy usage` failed (exit 3)"),
    ({"said": json.dumps(json.loads(RECORDED) | {"status": "ERROR"}) + "\n"}, "`agy usage` answered ERROR"),
    ({"said": "{}\n"}, "`agy usage --json` answered in a shape mx does not know"),
    ({"said": json.dumps(recorded(id=None)) + "\n"}, "`agy usage --json` answered in a shape mx does not know"),
])
def test_plans_agy_does_not_say_the_use_of_each_carry_why(home: Path, answer: dict, error: str) -> None:
    assert [(plan.account, plan.error, plan.limits) for plan in answers(home, **answer)] == [("gemini", error, ()), ("3p", error, ())]


def test_an_agy_that_never_answers_is_not_waited_for(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agy_quota, "USAGE_WITHIN", 0)
    assert {plan.error for plan in answers(home)} == {"`agy usage` did not answer within 0 s"}


def test_a_host_without_agy_says_so_only_where_agy_was_used(home: Path) -> None:
    listed = lambda: [plan.error for harness, plan in base_harness.plans(lambda account: None) if harness == "agy"]
    assert listed() == ["agy is not on PATH"] * 2
    (home / ".gemini" / "antigravity-cli" / "brain").rmdir()
    (home / ".gemini" / "antigravity-cli" / "settings.json").write_text("{}")
    assert listed() == []
