"""How much of agy's plan is used, from what the real `agy usage --json` said, signed in (`fixtures/README.md`), and as
the interface gives it from a stand-in for agy. Run: make test, or pytest on this file."""

import json
import time
from pathlib import Path

import pytest

import base_harness
import agy_quota

RECORDED = (Path(__file__).resolve().parent / "fixtures" / "usage.json").read_text()


@pytest.fixture
def home(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("PATH", str(own_home / "bin"))
    (own_home / "bin").mkdir()
    (own_home / ".gemini" / "antigravity-cli" / "brain").mkdir(parents=True)
    return own_home


def stands_in(home: Path, script: str) -> None:
    """Have `agy usage --json` run `script`."""
    agy = home / "bin" / "agy"
    agy.write_text(f"#!/bin/sh\n[ \"$*\" = 'usage --json' ] || exit 9\n{script}\n")
    agy.chmod(0o755)


def listed() -> list[base_harness.Plan]:
    return [plan for harness, plan in base_harness.plans(lambda account: None) if harness == "agy"]


def said(answer: dict) -> list[base_harness.Plan]:
    """The plans where agy gives `answer`."""
    return agy_quota.plans_said(lambda: json.dumps(answer) + "\n")


def recorded(**fields: object) -> dict:
    """The recorded answer's first bucket, the week of the Gemini models, with `fields` for its own; one that is None is left out."""
    answer = json.loads(RECORDED)
    bucket = answer["command"]["data"]["groups"][0]["buckets"][0]
    bucket |= fields
    for name in [name for name, value in fields.items() if value is None]:
        del bucket[name]
    return answer


@pytest.mark.starts_process
def test_each_group_of_models_is_a_plan_with_its_two_windows_and_one_nothing_was_used_of_has_no_reset(home: Path) -> None:
    before = time.time()
    (home / "said").write_text(RECORDED)
    stands_in(home, f"while IFS= read -r line; do printf '%s\\n' \"$line\"; done <{home}/said")
    plans = listed()
    assert [(plan.account, plan.error, [(limit.window, limit.models, limit.used, limit.resets_at) for limit in plan.limits]) for plan in plans] == [
        ("gemini", "", [("5h", "", 36.23, 1797913061), ("week", "", 11.79, 1798238596)]),
        ("3p", "", [("5h", "", 0, None), ("week", "", 0, None)])]
    assert all(before <= plan.read <= time.time() for plan in plans)


def test_a_window_whose_share_agy_leaves_out_is_named_and_the_rest_of_its_plan_stands() -> None:
    gemini, other = said(recorded(remaining_fraction=None, remaining_amount=12))
    assert ([limit.window for limit in gemini.limits], gemini.error) == (["5h"], "agy says no share used of gemini-weekly")
    assert other.error == ""


def test_a_window_agy_has_turned_off_is_one_the_plan_does_not_have() -> None:
    gemini, _ = said(recorded(disabled=True, remaining_fraction=None))
    assert ([limit.window for limit in gemini.limits], gemini.error) == (["5h"], "")


def test_a_group_of_models_agy_leaves_out_is_never_an_unused_one_and_a_new_one_is_listed() -> None:
    answer = json.loads(RECORDED)
    answer["command"]["data"]["groups"][1] = {"name": "New", "buckets": [{"id": "new-5h", "window": "5h", "remaining_fraction": 0.5}]}
    gemini, other, new = said(answer)
    assert (new.account, [limit.used for limit in new.limits]) == ("new", [50])
    assert (gemini.error, other.account, other.limits, other.error) == ("", "3p", (), "agy says nothing of these models' limits")


@pytest.mark.parametrize("answer, error", [
    (json.loads(RECORDED) | {"status": "ERROR"}, "`agy usage` answered ERROR"),
    ({}, "`agy usage --json` answered in a shape mx does not know"),
    (recorded(id=None), "`agy usage --json` answered in a shape mx does not know"),
])
def test_plans_agy_does_not_say_the_use_of_each_carry_why(answer: dict, error: str) -> None:
    assert [(plan.account, plan.error, plan.limits) for plan in said(answer)] == [("gemini", error, ()), ("3p", error, ())]


@pytest.mark.starts_process
@pytest.mark.parametrize("script, error", [
    ("echo warned >&2; echo 'Error: Please sign in to view account usage.' >&2; exit 1", "Error: Please sign in to view account usage."),
    ("exit 3", "`agy usage` failed (exit 3)"),
])
def test_an_agy_that_fails_says_why(home: Path, script: str, error: str) -> None:
    stands_in(home, script)
    assert [(plan.account, plan.error) for plan in listed()] == [("gemini", error), ("3p", error)]


@pytest.mark.starts_process
def test_an_agy_that_never_answers_is_not_waited_for(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agy_quota, "USAGE_WITHIN", 0)
    stands_in(home, "exit 0")
    assert {plan.error for plan in listed()} == {"`agy usage` did not answer within 0 s"}


@pytest.mark.parametrize("model, plan", [("gemini-4-neon", "agy/gemini"), ("agy/claude-opus-5-5", "agy/3p"), ("claude-opus-5-5", "claude/personal")])
def test_a_run_draws_on_the_plan_of_its_models_group(model: str, plan: str) -> None:
    assert base_harness.subscription(model, "personal") == plan


def test_a_host_without_agy_says_so_only_where_agy_was_used(home: Path) -> None:
    assert [plan.error for plan in listed()] == ["agy is not on PATH"] * 2
    (home / ".gemini" / "antigravity-cli" / "brain").rmdir()
    (home / ".gemini" / "antigravity-cli" / "settings.json").write_text("{}")
    assert listed() == []
