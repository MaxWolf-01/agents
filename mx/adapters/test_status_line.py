"""The status line of every base harness: the rows it draws from the payload each hands it, and what it keeps of the
session, which a live session reports. Run: make test, or pytest on this file.

The payloads are in the shape Claude Code 2.1.354 and agy 1.6.2 document them. Colours are left out of the rows but
where a check is about one.
"""

import importlib.util
import io
import itertools
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

import base_harness

MX = Path(__file__).resolve().parents[1]
STATUS_LINE = MX / "adapters" / "status-line"
loader = SourceFileLoader("status_line", str(STATUS_LINE))
status_line = importlib.util.module_from_spec(importlib.util.spec_from_loader("status_line", loader))
loader.exec_module(status_line)
SESSION = "3ee16d82-d5b5-4b53-8601-7cc46fc4966f"
HOUR, DAY = 3600, 86400
GREEN, YELLOW, RED = "\033[32m", "\033[33m", "\033[31m"


@pytest.fixture
def home(own_home: Path) -> Path:
    (own_home / "lamp").mkdir()
    return own_home


def line(payload: dict, repo: str = "") -> str:
    """The rows drawn of the payload, `repo` said of the repo it is in."""
    _, status = base_harness.read_status(payload)
    return f"{status_line.who(status, repo)}\n{status_line.use(status, time.time())}"


def ran(payload: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    """The script's whole run on the payload."""
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    status_line.main()


def rows(payload: dict, repo: str = "") -> list[str]:
    return re.sub(r"\033\[[\d;]*m", "", line(payload, repo)).splitlines()


def claude(home: Path, used: float = 42.5, week: tuple[float, float] | None = None, **fields: object) -> dict:
    return {"session_id": SESSION, "model": {"id": "claude-opus-5-6", "display_name": "Opus 5.6"}, "effort": {"level": "high"},
            "workspace": {"current_dir": str(home / "lamp")}, "transcript_path": "",
            "context_window": {"used_percentage": used, "total_input_tokens": 85_000},
            "rate_limits": {"seven_day": {"used_percentage": week[0], "resets_at": int(time.time() + week[1])}} if week else {}} | fields


def agy(home: Path, **fields: object) -> dict:
    return {"conversation_id": SESSION, "cwd": str(home), "workspace": {"current_dir": str(home / "lamp")}, "agent_state": "idle",
            "model": {"id": "Gemini 4 Neon (High)", "display_name": "Gemini 4 Neon (High)", "effort": "high"},
            "context_window": {"used_percentage": 14.24, "total_input_tokens": 88_244, "current_usage": {
                "input_tokens": 63_382, "output_tokens": 346, "cache_read_input_tokens": 20_857}}} | fields


def bucket(left: float, resets_in: float) -> dict:
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + resets_in))
    return {"remaining_fraction": left, "reset_time": at, "reset_in_seconds": int(resets_in)}


def test_claude_codes_line_names_the_session_and_draws_its_context_and_its_week(home: Path) -> None:
    who, use = rows(claude(home, week=(30, 2 * DAY + HOUR)))
    assert re.fullmatch(rf"{SESSION} │ \[[^\]]+\] \S+ in lamp with Opus 5\.6 \(high\)", who)
    assert use == "ctx ━━╸─── 85k   week ━━──── ↻2d"


def test_agys_line_is_the_same_with_its_mode_and_the_limits_of_each_group_of_models(home: Path) -> None:
    who, use = rows(agy(home, cycle_mode="plan", quota={
        "3p-weekly": bucket(1.0, 6 * DAY + HOUR), "gemini-weekly": bucket(0.5, 3 * DAY + HOUR), "gemini-5h": bucket(0.92, 2 * HOUR + 60)}))
    assert re.fullmatch(rf"{SESSION} │ \[[^\]]+\] \S+ in lamp with Gemini 4 Neon \(High\)", who)
    assert use == "plan │ ctx ━───── 84k   gemini 5h ╸───── ↻2h   week ━━━─── ↻3d   claude week ────── ↻6d"


@pytest.mark.starts_process
def test_a_line_before_the_first_prompt_names_no_session_and_keeps_none(
        home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    payload = agy(home, conversation_id="", model=None, context_window=None)
    who, use = rows(payload)
    assert who.startswith("[") and who.endswith(" in lamp")
    assert use == "ctx ────── 0"
    ran(payload, monkeypatch)
    assert not (home / "state").exists()


@pytest.mark.parametrize("used, colour", [(50, GREEN), (65, YELLOW), (66, RED)])
def test_a_limits_colour_says_how_far_its_use_runs_ahead_of_its_window(home: Path, used: int, colour: str) -> None:
    """Half the week is gone."""
    assert f"{colour}━" in line(claude(home, used=0, week=(used, 3.5 * DAY))).splitlines()[1]


@pytest.mark.parametrize("used, colour", [(49, GREEN), (50, YELLOW), (74, YELLOW), (75, RED)])
def test_the_context_bars_colour_says_how_full_it_is(home: Path, used: int, colour: str) -> None:
    assert f"{colour}━" in line(claude(home, used=used)).splitlines()[1]


def test_a_limit_whose_window_mx_does_not_know_keeps_its_name_and_claims_no_pace(home: Path) -> None:
    payload = agy(home, context_window=None, quota={"gemini-monthly": bucket(0.8, 20 * DAY + HOUR)})
    assert rows(payload)[1].endswith("gemini monthly ━───── ↻20d")
    assert f"{GREEN}━" in line(payload).splitlines()[1]


def test_agys_effort_is_named_where_the_models_name_leaves_it_out(home: Path) -> None:
    assert rows(agy(home, model={"display_name": "Gemini 4 Neon", "effort": "high"}))[0].endswith("with Gemini 4 Neon (high)")


def test_a_limit_used_up_that_names_no_reset_is_red(home: Path) -> None:
    payload = agy(home, context_window=None, quota={"gemini-5h": {"remaining_fraction": 0, "reset_time": "1970-01-01T00:00:00Z"}})
    assert f"{RED}━" in line(payload).splitlines()[1]


def test_a_window_nothing_was_used_in_yet_has_no_reset(home: Path) -> None:
    """agy gives such a window the epoch's start."""
    assert rows(agy(home, quota={"gemini-5h": {"remaining_fraction": 1, "reset_time": "1970-01-01T00:00:00Z"}}))[1].endswith("gemini 5h ──────")


def test_a_limit_agy_counts_in_requests_or_has_turned_off_is_left_out(home: Path) -> None:
    quota = {"gemini-5h": {"remaining_amount": 12}, "gemini-weekly": bucket(0.5, DAY) | {"disabled": True}}
    assert rows(agy(home, quota=quota))[1] == "ctx ━───── 84k"


# Each is what `git status --porcelain=v2 --branch` says of a repo, and how the line says it.
STANDS = {
    "ahead, behind and changed": (
        ["# branch.oid 1f0c", "# branch.head main", "# branch.upstream origin/main", "# branch.ab +2 -1",
         "1 M. N... 100644 100644 100644 1f 2f base", "1 .M N... 100644 100644 100644 1f 2f wick", "1 .D N... 100644 100644 000000 1f 1f glass", "? oil"],
        "main ↑2↓1 +1 ~2 ?1"),
    "both staged and modified since, renamed and in conflict": (
        ["# branch.head main", "1 AM N... 0 100644 100644 0 2f new", "2 R. N... 100644 100644 100644 1f 1f R100 to\tfrom", "u UU N... 100644 100644 100644 100644 1f 2f 3f both"],
        "main +2 ~1"),
    "as its upstream has it": (["# branch.head main", "# branch.upstream origin/main", "# branch.ab +0 -0"], "main"),
    "with no branch checked out": (["# branch.oid 1f0c", "# branch.head (detached)", "? oil"], ""),
    "no repo": ([], ""),
}


@pytest.mark.parametrize("said, stands", STANDS.values(), ids=STANDS)
def test_the_line_says_how_the_repo_stands(home: Path, said: list[str], stands: str) -> None:
    assert status_line.standing(said) == stands
    assert rows(claude(home), stands)[0].endswith(f"(high) │ {stands}" if stands else "(high)")


@pytest.mark.starts_process
def test_the_line_as_a_base_harness_runs_it(home: Path) -> None:
    """The script itself, in a repo of its own, on what it is handed on stdin."""
    subprocess.run(["git", "init", "-qb", "main", str(home / "lamp")], check=True)
    (home / "lamp" / "oil").write_text("untracked")
    done = subprocess.run([STATUS_LINE], input=json.dumps(claude(home)), capture_output=True, text=True, check=True)
    who, use = re.sub(r"\033\[[\d;]*m", "", done.stdout).splitlines()
    assert who.endswith(" in lamp with Opus 5.6 (high) │ main ?1") and use.startswith("ctx ")
    assert json.loads((base_harness.statuses() / f"{SESSION}.json").read_text())["at"] == pytest.approx(time.time(), abs=60)


@pytest.mark.parametrize("last, said", [("09:00:40.100", "<1m"), ("09:12:00.000", "12m"), ("11:05:59.000", "2h5m")])
def test_the_line_says_how_long_the_session_lasted(home: Path, last: str, said: str) -> None:
    transcript = home / "transcript.jsonl"
    entries = [{"type": "mode"}, *({"timestamp": f"2026-12-22T{at}Z"} for at in ("09:00:00.900", "09:00:01.000", last)), {"type": "mode"}]
    transcript.write_text("".join(json.dumps(e, separators=(",", ":")) + "\n" for e in entries))
    assert rows(claude(home, transcript_path=str(transcript)))[0].endswith(f"(high) │ {said}")


def test_a_session_whose_log_holds_its_times_deeper_is_drawn_without_how_long_it_lasted(home: Path) -> None:
    transcript = home / "transcript.jsonl"
    transcript.write_text('{"message":{"timestamp":"2026-12-22T09:00:00Z"}}\n')
    assert rows(claude(home, transcript_path=str(transcript)))[0].endswith("(high)")


def test_agys_session_is_timed_from_its_own_log(home: Path) -> None:
    log = home / ".gemini" / "antigravity-cli" / "brain" / SESSION / ".system_generated" / "logs" / "transcript_full.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text('{"created_at":"2026-12-22T09:00:00Z"}\n{"created_at":"2026-12-22T10:01:00Z"}\n')
    assert rows(agy(home))[0].endswith(" │ 1h1m")


def test_both_base_harnesses_sessions_are_kept_in_one_shape_and_reported_with_the_session(home: Path) -> None:
    (home / ".claude" / "sessions").mkdir(parents=True)
    resets = int(time.time()) + DAY
    kept_at(time.time(), claude(home, rate_limits={"seven_day": {"used_percentage": 30, "resets_at": resets}}))
    (home / ".claude" / "sessions" / "1.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": SESSION}))
    [live] = base_harness.live_sessions()
    ours = live.status
    shape = set(ours)
    assert ours.pop("at") == pytest.approx(time.time(), abs=60)
    assert ours.pop("limits_at") is None
    del ours["answer_mark"]
    assert ours == {"harness": "claude", "session": SESSION, "home": str(home / ".claude"), "account": "personal", "model": "Opus 5.6",
                    "effort": "high", "context": {"used": 42.5, "tokens": 85_000},
                    "limits": [{"id": "seven_day", "window": "week", "seconds": 7 * DAY, "used": 30, "resets_at": resets, "models": ""}]}
    kept_at(time.time(), agy(home, quota={"gemini-5h": {"remaining_fraction": 0.92, "reset_time": "2026-12-22T12:00:00Z"}}))
    theirs = live.status
    assert theirs.keys() == shape
    assert (theirs["harness"], theirs["home"], theirs["account"], theirs["context"]) == (
        "agy", str(home / "state" / "mx"), "", {"used": 14.24, "tokens": 84_239})
    assert theirs["limits"] == [{"id": "gemini-5h", "window": "5h", "seconds": 5 * HOUR, "used": 8, "resets_at": 1797940800, "models": "gemini"}]


def test_a_session_on_another_accounts_token_is_kept_under_that_account(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_ACCOUNT", "work")
    kept_at(100, claude(home))
    assert json.loads((base_harness.statuses() / f"{SESSION}.json").read_text())["account"] == "work"


def claude_draws(home: Path, used: float | None, answers: int) -> dict:
    """Claude Code hands on the limits of the session's last answer, and none before the first one it has had since it was
    started or resumed."""
    week = {"rate_limits": {"seven_day": {"used_percentage": used, "resets_at": RESETS_AT}}} if used is not None else {}
    return claude(home, cost={"total_api_duration_ms": 1000 * answers}, **week)


def agy_draws(home: Path, used: float | None, answers: int) -> dict:
    """agy counts an answer's tokens whether or not it refreshed the limits, and its countdown runs on between two draws
    of the same ones."""
    left = {"remaining_fraction": 1 - (used or 0) / 100, "reset_time": "2027-01-15T08:00:00Z", "reset_in_seconds": next(COUNTDOWN)}
    return agy(home, quota={"gemini-weekly": left} if used is not None else {},
               context_window={"used_percentage": answers, "total_input_tokens": 9000 * answers, "current_usage": {"input_tokens": 9000 * answers}})


RESETS_AT, COUNTDOWN = 1_800_000_000, itertools.count(500_000, -1)
Draws = Callable[[Path, float | None, int], dict]
on_both = pytest.mark.parametrize("draws", [claude_draws, agy_draws])


def kept_at(now: float, payload: dict) -> tuple[list[float], float | None]:
    """The limits kept of a draw at `now`, as the share used of each, and when they came."""
    base_harness.keep_status(*base_harness.read_status(payload), now)
    kept = json.loads((base_harness.statuses() / f"{SESSION}.json").read_text())
    assert kept["at"] == now
    return [limit["used"] for limit in kept["limits"]], kept["limits_at"]


@on_both
def test_limits_are_as_old_as_the_answer_they_came_with(home: Path, draws: Draws) -> None:
    assert kept_at(100, draws(home, None, 0)) == ([], None)
    assert kept_at(200, draws(home, 84, 1)) == ([84], 200)
    assert kept_at(300, draws(home, 84, 1)) == ([84], 200), "drawn again while idle"
    assert kept_at(400, draws(home, 28, 2)) == ([28], 400), "lower limits"
    assert kept_at(500, draws(home, 28, 2)) == ([28], 400)


def test_an_answer_of_claude_codes_that_leaves_the_percentage_as_it_was_is_new(home: Path) -> None:
    kept_at(100, claude_draws(home, None, 0))
    kept_at(200, claude_draws(home, 84, 1))
    assert kept_at(300, claude_draws(home, 84, 2)) == ([84], 300)


def test_an_answer_of_agys_with_the_limits_it_had_leaves_their_time(home: Path) -> None:
    kept_at(100, agy_draws(home, None, 0))
    kept_at(200, agy_draws(home, 84, 1))
    assert kept_at(300, agy_draws(home, 84, 2)) == ([84], 200)


def test_a_change_in_any_one_of_agys_limits_or_in_its_reset_is_new(home: Path) -> None:
    def draw(weekly_left: float, resets: str) -> dict:
        return agy(home, quota={"gemini-5h": {"remaining_fraction": 0.5, "reset_time": "2027-01-10T08:00:00Z"},
                                "gemini-weekly": {"remaining_fraction": weekly_left, "reset_time": resets}})
    kept_at(100, draw(0.5, "2027-01-15T08:00:00Z"))
    assert kept_at(200, draw(0.4, "2027-01-15T08:00:00Z"))[1] == 200
    assert kept_at(300, draw(0.4, "2027-01-22T08:00:00Z"))[1] == 300


@on_both
def test_a_resumed_session_keeps_its_limits_until_its_next_answer(home: Path, draws: Draws) -> None:
    kept_at(100, draws(home, None, 0))
    kept_at(200, draws(home, 28, 3))
    assert kept_at(300, draws(home, None, 0)) == ([28], 200)
    assert kept_at(400, draws(home, None, 0)) == ([28], 200)
    assert kept_at(500, draws(home, 29, 1)) == ([29], 500)


def test_a_resumed_sessions_answer_is_new_where_it_leaves_the_percentage_as_it_was(home: Path) -> None:
    kept_at(100, claude_draws(home, None, 0))
    kept_at(200, claude_draws(home, 28, 3))
    kept_at(300, claude_draws(home, None, 0))
    assert kept_at(400, claude_draws(home, 28, 1)) == ([28], 400)


@pytest.mark.parametrize("variable, value", [("CLAUDE_ACCOUNT", "work"), ("CLAUDE_CONFIG_DIR", "/home/wren/.claude-work")])
def test_a_session_resumed_on_another_account_leaves_the_first_ones_limits_behind(
        home: Path, monkeypatch: pytest.MonkeyPatch, variable: str, value: str) -> None:
    kept_at(100, claude_draws(home, None, 0))
    kept_at(200, claude_draws(home, 28, 3))
    monkeypatch.setenv(variable, value)
    assert kept_at(300, claude_draws(home, None, 0)) == ([], None)


@on_both
def test_a_session_first_seen_with_limits_does_not_say_they_are_new(home: Path, draws: Draws) -> None:
    assert kept_at(100, draws(home, 84, 1)) == ([84], None)
    assert kept_at(200, draws(home, 84, 1)) == ([84], None)
    assert kept_at(300, draws(home, 28, 2)) == ([28], 300)


def test_a_session_whose_status_line_never_ran_reports_none(home: Path) -> None:
    (home / ".claude" / "sessions").mkdir(parents=True)
    (home / ".claude" / "sessions" / "1.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": SESSION}))
    [live] = base_harness.live_sessions()
    assert live.status is None


def test_a_new_session_clears_what_was_kept_of_sessions_a_week_gone(home: Path) -> None:
    kept = base_harness.statuses()
    kept.mkdir(parents=True)
    for name, days in (("gone.json", 8), ("recent.json", 6)):
        (kept / name).write_text("{}")
        os.utime(kept / name, (time.time() - days * DAY,) * 2)
    kept_at(time.time(), claude(home))
    assert sorted(p.name for p in kept.iterdir()) == [f"{SESSION}.json", "recent.json"]


@pytest.mark.starts_process
def test_the_line_is_drawn_where_nothing_can_be_kept(home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    (home / "state").write_text("a file where the directory would go")
    ran(claude(home), monkeypatch)
    assert len(capsys.readouterr().out.splitlines()) == 2
