"""How much of each Claude plan is used, as the interface gives it, from a stand-in for Anthropic's usage endpoint,
which answers the login's own token alone. Run: make test, or pytest on this file."""

import json
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

import base_harness
import claude_quota

WEEK_END = 1792126800  # 2026-10-16T05:00:00Z


@pytest.fixture
def home(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    replies = own_home / "api" / "oauth"
    replies.mkdir(parents=True)
    (replies / "profile").write_text(json.dumps({"organization": {"uuid": "org-1"}}))
    (replies / "usage").write_text(json.dumps({
        "five_hour": {"utilization": 12.0, "resets_at": "2026-10-14T22:10:00+00:00"},
        "seven_day": {"utilization": 31.0, "resets_at": "2026-10-16T04:59:59.854121+00:00"}, "seven_day_sonnet": None,
        "seven_day_opus": {"utilization": 55.0, "resets_at": "2026-10-16T05:00:00+00:00"},
        "iguana_necktie": {"utilization": 40.0, "resets_at": "2026-11-05T07:59:00+00:00", "remaining_dollars": 150.0, "limit_dollars": 250},
        "extra_usage": {"is_enabled": False, "utilization": None}}))

    class Endpoint(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            reply = own_home / self.path.strip("/")
            code = 401 if self.headers["Authorization"] != "Bearer t" else 200 if reply.is_file() else 404
            body = reply.read_bytes() if code == 200 else b""
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body[:-1] if (own_home / "drops").exists() else body)

        def log_message(self, *said: object) -> None:
            pass

    with HTTPServer(("127.0.0.1", 0), Endpoint) as server:
        monkeypatch.setattr(claude_quota, "API", f"http://127.0.0.1:{server.server_port}")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield own_home
        server.shutdown()


def login(home: Path, profile: str = ".claude", lasts: float = 3600) -> None:
    (home / profile).mkdir()
    (home / profile / ".credentials.json").write_text(json.dumps(
        {"claudeAiOauth": {"accessToken": "t", "expiresAt": (time.time() + lasts) * 1000, "subscriptionType": "max"}}))


def week(org: str = "org-1", five_hour: dict | None = None) -> dict:
    return {"used": 32.5, "resets_at": "2026-10-16T05:00:00Z", "five_hour": five_hour, "org": org}


FIVE_HOUR = {"used": 7.0, "resets_at": "2026-10-14T22:10:00Z"}


def used(plan: base_harness.Plan) -> dict[str, float]:
    return {limit.id: limit.used for limit in plan.limits}


def plans(week_of=lambda account: None) -> list[base_harness.Plan]:
    return [plan for harness, plan in base_harness.plans(week_of) if harness == "claude"]


def test_a_login_reads_every_bucket_the_endpoint_fills_in_with_its_reset_on_the_minute(home: Path) -> None:
    login(home)
    [plan] = plans()
    assert (plan.account, plan.tier, plan.credit) == ("personal", "max", {"iguana_necktie": (150.0, 250)})
    assert [(limit.window, limit.models, limit.used) for limit in plan.limits] == [
        ("5h", "", 12.0), ("week", "", 31.0), ("week", "opus", 55.0), ("cloud credit", "", 40.0)]
    assert plan.limits[1].resets_at == WEEK_END


def test_a_tokens_week_stands_before_the_logins_and_the_login_adds_the_rest(home: Path) -> None:
    login(home)
    [plan] = plans(lambda account: week())
    assert (used(plan), plan.note) == ({"seven_day": 32.5, "five_hour": 12.0, "seven_day_opus": 55.0, "iguana_necktie": 40.0}, "")
    assert (plan.tier, plan.credit) == ("max", {"iguana_necktie": (150.0, 250)})


def test_a_token_that_says_its_five_hour_window_needs_no_login_for_it(home: Path) -> None:
    (home / ".claude").mkdir()
    [plan] = plans(lambda account: week(five_hour=FIVE_HOUR))
    assert [(limit.window, limit.used, limit.resets_at) for limit in plan.limits] == [("week", 32.5, WEEK_END), ("5h", 7.0, 1792015800)]
    assert plan.error == ""
    (home / ".claude").rmdir()
    login(home)
    [plan] = plans(lambda account: week(five_hour=FIVE_HOUR))
    assert [(limit.id, limit.used) for limit in plan.limits][:3] == [("seven_day", 32.5), ("five_hour", 7.0), ("seven_day_opus", 55.0)]


def test_a_tokens_five_hour_window_that_could_not_be_read_leaves_its_week_and_says_why(home: Path) -> None:
    (home / ".claude").mkdir()
    [plan] = plans(lambda account: week(five_hour={"unread": "its headers do not parse"}))
    assert (used(plan), plan.error) == ({"seven_day": 32.5}, "its headers do not parse")


def test_a_window_nothing_was_used_of_is_listed_with_no_reset(home: Path) -> None:
    login(home)
    (home / "api" / "oauth" / "usage").write_text(json.dumps({"five_hour": {"utilization": 0.0, "resets_at": None}, "seven_day": None}))
    [plan] = plans()
    assert [(limit.window, limit.used, limit.resets_at) for limit in plan.limits] == [("5h", 0, None)]


def test_a_login_of_another_account_lends_the_token_nothing(home: Path) -> None:
    login(home)
    [plan] = plans(lambda account: week("org-2", FIVE_HOUR))
    assert used(plan) == {"seven_day": 32.5, "five_hour": 7.0}
    assert "another account's" in plan.note


def test_a_token_whose_profile_holds_no_login_or_a_refused_one_reports_its_windows_alone(home: Path) -> None:
    login(home)
    (home / "api" / "oauth" / "usage").unlink()
    (home / ".claude-work").mkdir()
    personal, work = plans(lambda account: week(five_hour=FIVE_HOUR))
    assert used(personal) == used(work) == {"seven_day": 32.5, "five_hour": 7.0}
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
    (home / ".claude-torn").mkdir()
    (home / ".claude-torn" / ".credentials.json").write_text('{"claudeAi')
    (home / "api" / "oauth" / "usage").unlink()
    assert {plan.account: (plan.error, plan.limits) for plan in plans(week_of)} == {
        "personal": ("the usage endpoint refused the request", ()), "locked": ("its setup-token did not decrypt", ()),
        "torn": (".credentials.json cannot be read", ()),
        "old": ("token expired; open claude in this profile to renew it", ())}


def test_a_connection_lost_halfway_through_the_reply_is_said_of_the_plan(home: Path) -> None:
    login(home)
    (home / "drops").touch()
    [plan] = plans()
    assert (plan.limits, plan.error) == ((), "the usage endpoint refused the request")
    [plan] = plans(lambda account: week())
    assert used(plan) == {"seven_day": 32.5} and "the usage endpoint refused its login" in plan.note
