"""The log of each plan's use: what a reading leaves in it, whoever made it, and what `plan-use` counts from it."""

import json
import runpy
import subprocess
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st

import base_harness
from base_harness import FIVE_HOURS, WEEK, Limit, Plan, Status
from check import bin_module

plan_use = bin_module("plan-use")
HOUR, DAY = 3600, 86400
MONDAY = int(datetime(2026, 12, 21).timestamp())
RESET = MONDAY + 2 * DAY


@pytest.fixture(autouse=True)
def log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    return tmp_path / "mx" / "plan-use.jsonl"


def lines(log: Path) -> list[tuple]:
    return [tuple(json.loads(line)[k] for k in ("plan", "window", "used", "resets_at", "at")) for line in log.read_text().splitlines()]


def week(used: float, resets_at: float | None = RESET, models: str = "") -> Limit:
    return Limit("seven_day", "week", WEEK, used, resets_at, models)


def read(at: float, *limits: Limit, account: str = "personal") -> list[Plan]:
    """A reading as `clawd quota` and the drain make one."""
    adapter = SimpleNamespace(name="claude", plans=lambda week_of: [Plan(account, limits=limits, read=at)])
    return base_harness.read_plans(adapter, lambda account: None)


def answered(at: float, harness: str, *limits: Limit, answers: int, account: str = ".claude") -> None:
    """A session's status line drawn after its `answers`th answer."""
    base_harness.keep_status(base_harness.ADAPTERS[harness], Status(
        session=f"s-{harness}", home=Path(account), cwd=Path(), model="", effort="", mode="", lasted=None, context_used=0, context_tokens=0, context_window=0,
        limits=limits, answer_mark=answers), at)


def test_a_reading_leaves_a_line_for_each_window_on_all_of_the_plans_models(log: Path) -> None:
    read(MONDAY + 0.7, week(31), week(55, models="opus"), Limit("five_hour", "5h", FIVE_HOURS, 12.04, None), Limit("iguana_necktie", "credit", 0, 40, RESET))
    assert lines(log) == [("claude/personal", "week", 31, RESET, MONDAY), ("claude/personal", "5h", 12.0, None, MONDAY)]


def test_the_same_reading_twice_in_a_row_leaves_one_line(log: Path) -> None:
    read(MONDAY, week(31, RESET + 29))
    read(MONDAY + 60, week(8), account="work")
    read(MONDAY + 120, week(31.0, RESET + 31))
    assert len(lines(log)) == 2
    read(MONDAY + 180, week(32))
    read(MONDAY + 240, week(32, RESET + WEEK))
    read(MONDAY + 300, week(31))
    assert [(used, resets) for plan, _, used, resets, _ in lines(log) if plan == "claude/personal"] == [
        (31, RESET + 29), (32, RESET), (32, RESET + WEEK), (31, RESET)]


def test_a_status_line_leaves_the_limits_of_each_answer_under_the_plan_other_readings_name(log: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLAUDE_ACCOUNT", raising=False)
    gemini, others = Limit("gemini-5h", "5h", FIVE_HOURS, 8, RESET, "gemini"), Limit("3p-weekly", "week", WEEK, 3, RESET, "claude")
    for harness, limits in (("claude", [week(40)]), ("agy", [gemini, others])):
        answered(MONDAY, harness, answers=0)
        answered(MONDAY + 60, harness, *limits, answers=1)
        answered(MONDAY + 120, harness, *limits, answers=1)
    read(MONDAY + 180, week(40.0))
    assert lines(log) == [("claude/personal", "week", 40, RESET, MONDAY + 60), ("agy/gemini", "5h", 8, RESET, MONDAY + 60),
                          ("agy/3p", "week", 3, RESET, MONDAY + 60)]


def test_limits_of_no_known_time_leave_no_line(log: Path) -> None:
    answered(MONDAY, "claude", week(40), answers=3)
    assert not log.exists()


def test_limits_of_a_profile_without_an_account_leave_no_line(log: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLAUDE_ACCOUNT", raising=False)
    answered(MONDAY, "claude", answers=0, account="elsewhere")
    answered(MONDAY + 60, "claude", week(40), answers=1, account="elsewhere")
    assert not log.exists()


def test_a_log_that_cannot_be_written_is_said_and_the_reading_stands(log: Path, capsys: pytest.CaptureFixture) -> None:
    log.mkdir(parents=True)
    [plan] = read(MONDAY, week(31))
    assert plan.limits == (week(31),)
    assert capsys.readouterr().err.startswith("the use of claude/personal was not kept: ")


def test_a_line_a_power_loss_cut_off_takes_no_other_with_it(log: Path, in_process) -> None:
    read(MONDAY, week(31))
    read(MONDAY + 60, week(33))
    log.write_text(log.read_text()[:-4])  # within `at`
    read(MONDAY + HOUR, week(33))
    [row] = json.loads(in_process(plan_use.main, "--since", "2026-12-21", "--until", "2026-12-22").stdout)
    assert row["used"] == 2


def test_a_weeks_use_of_each_plan_is_read_back_across_its_reset(in_process) -> None:
    read(MONDAY - HOUR, week(60))
    read(MONDAY + HOUR, week(70), Limit("five_hour", "5h", FIVE_HOURS, 9, MONDAY + 4 * HOUR))
    read(MONDAY + DAY, week(90))
    read(MONDAY + DAY, Limit("five_hour", "5h", FIVE_HOURS, 7, MONDAY + DAY + 4 * HOUR))
    read(MONDAY + 3 * DAY, week(5, RESET + WEEK))
    read(MONDAY + 3 * DAY, week(0, None), account="unused")
    read(MONDAY + 4 * DAY, week(25, RESET + WEEK))
    read(MONDAY + 8 * DAY, week(80, RESET + WEEK))
    said = json.loads(in_process(plan_use.main, "--since", "2026-12-21", "--until", "2026-12-28").stdout)
    assert [(r["plan"], r["window"], r["used"]) for r in said] == [
        ("claude/personal", "5h", 7), ("claude/personal", "week", 30 + 25), ("claude/unused", "week", 0)]
    assert [datetime.fromisoformat(said[1][k]).timestamp() for k in ("first", "last")] == [MONDAY - HOUR, MONDAY + 4 * DAY]


def test_a_plan_that_stood_still_or_was_not_read_in_the_span_says_when_it_was(in_process) -> None:
    read(MONDAY - HOUR, week(60))
    read(MONDAY + HOUR, week(60))
    read(MONDAY + 3 * DAY, week(9), account="later")
    [row] = json.loads(in_process(plan_use.main, "--since", "2026-12-21", "--until", "2026-12-23").stdout)
    assert (row["used"], *(datetime.fromisoformat(row[k]).timestamp() for k in ("first", "last"))) == (0, MONDAY - HOUR, MONDAY - HOUR)


@given(st.lists(st.tuples(st.integers(1, 3 * DAY), st.integers(0, 9), st.integers(0, 9)), min_size=1, max_size=40), st.integers(0, 30 * DAY), st.integers(0, 30 * DAY))
def test_what_is_counted_is_what_was_spent_in_the_span_however_late_a_session_reports(spent, since: int, long: int) -> None:
    """Weeks reset at each multiple of WEEK, each read as it starts and after everything spent of it."""
    at, use, total = 0, dict.fromkeys(range(20), 0), 0
    readings = [{"plan": "p", "window": "week", "used": 0, "resets_at": (n + 1) * WEEK, "at": n * WEEK} for n in range(20)]
    for step, points, late in spent:
        at += step
        n = at // WEEK
        use[n] += points
        total += points if since <= at <= since + long else 0
        for used in (use[n], max(0, use[n] - late)):
            readings.append({"plan": "p", "window": "week", "used": used, "resets_at": (n + 1) * WEEK + late, "at": at})
    assert sum(row["used"] for row in plan_use.used(readings, since, since + long)) == total


def test_without_a_log_nothing_was_used_and_a_time_that_is_none_is_refused(in_process) -> None:
    assert in_process(plan_use.main).stdout == "[]\n"
    assert in_process(plan_use.main, "--since", "monday").stderr == "plan-use: monday is no ISO time, as 2026-12-21 or 2026-12-21T09:00 is\n"


def test_the_span_is_the_last_week_by_default(in_process) -> None:
    now = int(time.time())
    for days, used in ((9, 10), (8, 30), (6, 20), (1, 45)):
        read(now - days * DAY, week(used, now + HOUR if days < 7 else now - 7 * DAY + HOUR))
    [row] = json.loads(in_process(lambda: runpy.run_path(plan_use.__file__, run_name="__main__")).stdout)
    assert row["used"] == 45


@pytest.mark.full_path
@pytest.mark.starts_process
def test_the_command_reads_the_log(log: Path) -> None:
    read(MONDAY, week(31))
    read(MONDAY + HOUR, week(33))
    done = subprocess.run([Path(__file__).parents[1] / "mx/bin/plan-use", "--since", "2026-12-21", "--until", "2026-12-22"],
                          capture_output=True, text=True, check=True)
    assert [row["used"] for row in json.loads(done.stdout)] == [2]
