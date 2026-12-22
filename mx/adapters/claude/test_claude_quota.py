"""How much of each Claude plan is used, as the interface gives it, from a stand-in for Anthropic's usage endpoint: a
directory of its replies. Run: make test, or pytest on this file."""

import json
import time
from pathlib import Path

import pytest

import base_harness
import claude_quota

WEEK_END = 1792126800  # 2026-10-16T05:00:00Z


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setattr(claude_quota, "API", f"file://{tmp_path}")
    replies = tmp_path / "api" / "oauth"
    replies.mkdir(parents=True)
    (replies / "profile").write_text(json.dumps({"organization": {"uuid": "org-1"}}))
    (replies / "usage").write_text(json.dumps({
        "seven_day": {"utilization": 31.0, "resets_at": "2026-10-16T04:59:59.854121+00:00"}, "seven_day_opus": None,
        "iguana_necktie": {"utilization": 40.0, "resets_at": "2026-11-05T07:59:00+00:00", "remaining_dollars": 150.0, "limit_dollars": 250},
        "extra_usage": {"is_enabled": False, "utilization": None}}))
    return tmp_path


def login(home: Path, profile: str = ".claude", lasts: float = 3600) -> None:
    (home / profile).mkdir()
    (home / profile / ".credentials.json").write_text(json.dumps(
        {"claudeAiOauth": {"accessToken": "t", "expiresAt": (time.time() + lasts) * 1000, "subscriptionType": "max"}}))


def week(org: str = "org-1") -> dict:
    return {"used": 32.5, "resets_at": "2026-10-16T05:00:00Z", "org": org}


def used(plan: base_harness.Plan) -> dict[str, float]:
    return {limit.id: limit.used for limit in plan.limits}


def plans(week_of=lambda account: None) -> list[base_harness.Plan]:
    return [plan for harness, plan in base_harness.plans(week_of) if harness == "claude"]


def test_a_login_reads_every_bucket_the_endpoint_fills_in_with_its_reset_on_the_minute(home: Path) -> None:
    login(home)
    [plan] = plans()
    assert (plan.account, plan.tier, plan.credit) == ("personal", "max", {"iguana_necktie": (150.0, 250)})
    week, credit = plan.limits
    assert (week.window, week.used, week.resets_at) == ("week", 31.0, WEEK_END)
    assert (credit.window, credit.used) == ("cloud credit", 40.0)


def test_a_tokens_week_stands_before_the_logins_and_the_login_adds_the_rest(home: Path) -> None:
    login(home)
    [plan] = plans(lambda account: week())
    assert (used(plan), plan.note) == ({"seven_day": 32.5, "iguana_necktie": 40.0}, "")


def test_a_login_of_another_account_lends_the_token_nothing(home: Path) -> None:
    login(home)
    [plan] = plans(lambda account: week("org-2"))
    assert used(plan) == {"seven_day": 32.5}
    assert "another account's" in plan.note


def test_a_token_whose_profile_holds_no_login_or_a_refused_one_reports_its_week_alone(home: Path) -> None:
    login(home)
    (home / "api" / "oauth" / "usage").unlink()
    (home / ".claude-work").mkdir()
    personal, work = plans(lambda account: week())
    assert used(personal) == used(work) == {"seven_day": 32.5}
    assert ("refused its login" in personal.note, "no login here" in work.note) == (True, True)


def test_a_plan_that_cannot_be_read_says_why_and_a_profile_with_nothing_to_read_it_by_is_none(home: Path) -> None:
    def week_of(account: str) -> dict | None:
        if account == "locked":
            raise base_harness.Unread("its setup-token did not decrypt")
        return None
    login(home)
    login(home, ".claude-old", lasts=-1)
    (home / ".claude-locked").mkdir()
    (home / ".claude-empty").mkdir()
    (home / "api" / "oauth" / "usage").unlink()
    assert {plan.account: (plan.error, plan.limits) for plan in plans(week_of)} == {
        "personal": ("the usage endpoint refused the request", ()), "locked": ("its setup-token did not decrypt", ()),
        "old": ("token expired; open claude in this profile to renew it", ())}
