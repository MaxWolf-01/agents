"""`pick-model`'s rules, and its command beside a stand-in `clawd`. Run: pytest test_pick_model.py

The oracle is the design max ruled on for pick-model-by-the-work: CASES are the worked cases of its `cases.mjs`, each
with the answer written there, beside rows of the model guide that the design has no case for.
The properties are its rules' own.
The adapters are the real ones, on a machine set up as max's laptop: both base harnesses on PATH, and no ~/HOST.md that
says the host is isolated.
"""

import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import pick_model
from pick_model import Answer, Subscription, Window, Work, choose

COMMAND = Path(__file__).resolve().parents[2] / "bin" / "pick-model"
OPUS, NEON, HYDROGEN = "claude-opus-5-6", "gemini-4-neon", "gemini-4-hydrogen"
MACHINE = os.environ["PATH"]
# Where uv keeps what the command's first line needs, since each check has a home of its own.
UV = {name: subprocess.run(["uv", what, "dir"], capture_output=True, text=True, check=True).stdout.strip()
      for name, what in (("UV_CACHE_DIR", "cache"), ("UV_PYTHON_INSTALL_DIR", "python"))}


def program(directory: Path, name: str, text: str = "#!/bin/sh\n") -> None:
    directory.mkdir(exist_ok=True)
    (directory / name).write_text(text)
    (directory / name).chmod(0o755)


@pytest.fixture
def laptop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("claude", "agy"):
        program(tmp_path / "bin", name)
    for name in ("DISPATCH_ACCOUNT", "CLAUDE_ACCOUNT", "CLAUDE_CONFIG_DIR", "ANTIGRAVITY_CONVERSATION_ID", "NO_COLOR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    return tmp_path


def sub(five_hour: float, week: float, days_left: float) -> Subscription:
    return Subscription(1, None, {"5h": Window(five_hour, 3), "week": Window(week, days_left * 24)})


CALM, FAST, FULL, HOUR, UNREAD = sub(20, 40, 4), sub(40, 75, 4), sub(30, 97, 2), sub(93, 40, 4), Subscription(error="refused")
UNUSED = Subscription(1, None, {"5h": Window(0, 5), "week": Window(0, 168)})
MEASURED = Subscription(1, None, {"5h": Window(36, 3.75), "week": Window(12, 94)})

CASES = [
    ("a ticket whose tests and review check it", Work("checked", "worker"), CALM, CALM, {"model": OPUS, "effort": "low", "rule": "Fit"}),
    ("research for a decision", Work("research", "worker"), CALM, CALM, {"model": OPUS, "effort": "high", "rule": "Fit"}),
    ("a ticket that adds a feature", Work("code", "worker"), CALM, CALM, {"model": OPUS, "effort": "medium", "rule": "Fit"}),
    ("the same, Claude's week ahead of the clock", Work("code", "worker"), FAST, MEASURED, {"model": OPUS, "rule": "Fit"}),
    ("the same, Claude's week full for 2 days", Work("code", "worker"), FULL, CALM, {"wait": 48, "rule": "Full"}),
    ("max said use Gemini for it", Work("code", "worker", named=NEON), FULL, CALM, {"model": NEON, "effort": "high", "rule": "Named"}),
    ("a new page's design with max", Work("code"), CALM, CALM, {"model": OPUS, "rule": "Fit"}),
    ("a training run", Work("ml", "worker"), CALM, FAST, {"model": NEON, "effort": "high", "rule": "Fit"}),
    ("the same, Gemini's 5 hours full", Work("ml", "worker"), CALM, HOUR, {"model": OPUS, "effort": "high", "instead": NEON, "rule": "Full"}),
    ("the same, and Claude unread", Work("ml", "worker"), UNREAD, HOUR, {"wait": 3, "rule": "Full"}),
    ("a README rewritten", Work("prose", "worker"), CALM, CALM, {"model": NEON, "effort": "medium", "rule": "Fit"}),
    ("a README, Gemini unread", Work("prose", "worker"), CALM, UNREAD, {"model": NEON, "rule": "Fit"}),
    ("a letter by a one-shot", Work("prose", "task"), CALM, CALM, {"model": OPUS, "held": "classifier", "instead": NEON, "rule": "Held"}),
    ("an orchestrator", Work("orchestrate"), CALM, CALM, {"model": OPUS, "effort": "medium", "rule": "Fit"}),
    ("the same, Claude's week full", Work("orchestrate"), FULL, CALM, {"model": NEON, "effort": "medium", "instead": OPUS, "rule": "Full"}),
    ("a planning session with max", Work("talk"), CALM, CALM, {"model": NEON, "held": "instructions, and the user can be asked", "rule": "Fit"}),
    ("review of Claude's branch", Work("review", "gated", "claude"), CALM, CALM, {"model": NEON, "effort": "high", "held": "gate", "rule": "Fit"}),
    ("review of Gemini's script", Work("review", "gated", "gemini"), CALM, CALM, {"model": OPUS, "effort": "high", "rule": "Fit"}),
    ("review of Claude's branch, Gemini full", Work("review", "gated", "claude"), CALM, HOUR, {"model": OPUS, "instead": NEON, "rule": "Full"}),
    ("a lookup, Claude's week ahead", Work("chore", "gated"), FAST, CALM, {"model": HYDROGEN, "effort": "low", "rule": "Even"}),
    ("a lookup, Gemini's week further ahead", Work("chore", "gated"), CALM, FAST, {"model": OPUS, "effort": "low", "rule": "Even"}),
    ("an errand that restarts a service", Work("chore", "task"), FAST, CALM, {"model": OPUS, "rule": "Held"}),
    ("max said use Gemini for that errand", Work("chore", "task", named=NEON), CALM, CALM, {"model": None, "rule": "Held"}),
    ("machine learning on the work account", Work("ml", "worker", account="work"), CALM, CALM,
     {"model": OPUS, "subscription": "claude/work", "instead": NEON, "rule": "Account"}),
    ("prose for a drain of Gemini's week", Work("prose", "worker", drain="agy/gemini"), CALM, UNUSED, {"model": NEON, "rule": "Drain"}),
    ("a feature for that drain", Work("code", "worker", drain="agy/gemini"), CALM, UNUSED, {"model": None, "rule": "Drain"}),
]


def both(claude: Subscription, gemini: Subscription) -> dict[str, Subscription]:
    return {"claude/personal": claude, "agy/gemini": gemini, "claude/work": CALM, "agy/3p": UNUSED}


def said(answer: Answer) -> dict:
    run = {name: getattr(answer.run, name, None) for name in ("model", "effort", "subscription", "held")}
    return run | {"rule": answer.rule, "instead": answer.instead, "wait": answer.wait, "refused": answer.refused}


@pytest.mark.parametrize("work, claude, gemini, gives", [case[1:] for case in CASES], ids=[case[0] for case in CASES])
def test_each_worked_case_goes_where_the_design_sends_it(laptop, work, claude, gemini, gives) -> None:
    answer = said(choose(work, both(claude, gemini)))
    assert {name: answer[name] for name in gives} == gives


def test_a_drain_of_a_claude_account_runs_on_that_account(laptop) -> None:
    answer = said(choose(Work("ml", "worker", drain="claude/work"), both(FULL, CALM)))
    assert (answer["model"], answer["subscription"], answer["rule"]) == (OPUS, "claude/work", "Drain")


def test_a_named_model_waits_for_its_own_subscription(laptop) -> None:
    answer = said(choose(Work("prose", "worker", named="opus"), both(FULL, CALM)))
    assert (answer["wait"], answer["rule"]) == (48, "Named")
    both_windows = said(choose(Work("prose", "worker", named="opus"), both(sub(93, 97, 2), CALM)))
    assert both_windows["wait"] == 48, "the later of its two resets"


def test_even_work_goes_by_the_clock_and_not_by_the_use_alone(laptop) -> None:
    behind, ahead = sub(20, 60, 1), sub(20, 40, 6)
    assert said(choose(Work("chore", "gated"), both(behind, ahead)))["model"] == OPUS


@pytest.mark.parametrize("claude, standing", [
    (sub(89, 40, 4), "open"), (sub(90, 40, 4), "full"), (sub(20, 94, 4), "open"), (sub(20, 95, 4), "full"),
    (Subscription(15, None, CALM.windows), "open"), (Subscription(16, None, CALM.windows), "unread"),
])
def test_a_window_is_full_from_90_and_a_week_from_95_and_a_reading_counts_for_15_minutes(claude, standing: str) -> None:
    assert claude.standing == standing


def test_a_limit_a_subscription_does_not_have_leaves_it_open(laptop) -> None:
    """`clawd quota` leaves such a window out with `error` null; Claude accounts without a 5-hour window are read so."""
    week_alone = Subscription(1, None, {"week": Window(40, 96)})
    assert said(choose(Work("ml", "worker"), both(week_alone, FULL)))["model"] == OPUS


def test_a_reading_too_old_to_count_moves_no_work(laptop) -> None:
    old = Subscription(16, None, CALM.windows)
    assert said(choose(Work("ml", "worker"), both(old, HOUR)))["wait"] == 3


def test_a_window_that_reset_since_it_was_read_is_open_again() -> None:
    def iso(minutes: float) -> str:
        return datetime.fromtimestamp(minutes * 60, timezone.utc).isoformat()

    read = {"read": iso(990), "error": None, "windows": {"5h": {"used": 95, "resets": iso(995)}, "week": {"used": 20, "resets": iso(5000)}}}
    assert pick_model.subscription(read, 994 * 60).standing == "full"
    assert pick_model.subscription(read, 996 * 60).standing == "open"


def test_what_runs_here_goes_to_a_base_harness_installed_here(laptop) -> None:
    (laptop / "bin" / "agy").unlink()
    here = said(choose(Work("review", "gated", "claude"), both(CALM, CALM)))
    assert (here["model"], here["instead"], here["rule"]) == (OPUS, NEON, "Here")
    assert said(choose(Work("ml", "worker"), both(CALM, CALM)))["model"] == NEON, "a worker runs on another host"
    (laptop / "bin" / "claude").unlink()
    assert "claude" in said(choose(Work("review", "gated", "claude"), both(CALM, CALM)))["refused"]


windows = st.builds(Window, st.sampled_from([0, 50, 92, 97]), st.sampled_from([2, 6, 90, 160]))
readings = st.builds(Subscription, st.sampled_from([1, 60, None]), st.sampled_from([None, "refused"]),
                     st.fixed_dictionaries({}, optional={"5h": windows, "week": windows}))
named = st.sampled_from(["", "", NEON, "opus"])
works = st.builds(Work, st.sampled_from(list(pick_model.KINDS)), st.sampled_from(["window", "worker", "task", "gated"]),
                  st.sampled_from(["claude", "gemini"]), named, account=st.sampled_from(["personal", "work"]))


@settings(max_examples=600, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(work=works, claude=readings, gemini=readings)
def test_quota_moves_work_only_as_the_rules_allow(laptop, work: Work, claude: Subscription, gemini: Subscription) -> None:
    subscriptions = {"claude/personal": claude, "claude/work": claude, "agy/gemini": gemini}
    answer = choose(work, subscriptions)
    if work.named:
        subscription = subscriptions["agy/gemini" if work.named == NEON else f"claude/{work.account}"]
        if answer.refused:
            assert (work.named, work.runs) == (NEON, "task")
        else:
            assert (answer.wait is not None) == (subscription.standing == "full"), "it waits for its own subscription alone"
            assert answer.wait is not None or answer.run.model == work.named
        return
    if work.kind in ("checked", "code"):
        assert not answer.run or answer.run.harness == "claude", "quota never sends code to Gemini"
        assert (answer.wait is not None) == (claude.standing == "full")
    if answer.run:
        assert answer.run.held
        assert subscriptions[answer.run.subscription].standing != "full"
        assert work.account == "personal" or answer.run.subscription == "claude/work"
        if answer.rule == "Full":
            assert subscriptions[answer.run.subscription].standing == "open", "no work is moved to one that is unread"
            assert answer.instead
    else:
        assert claude.standing != "open", "Claude can take every kind, so work waits only where Claude cannot"


# --- the command


def clawd(laptop: Path, text: str) -> None:
    program(laptop / "bin", "clawd", f"#!/bin/sh\n{text}\n")


def report(claude: dict, gemini: dict) -> str:
    """`clawd quota --json` as its `--help` has it, read just now unless said otherwise."""
    one = lambda name, given: {"subscription": name, "harness": name.partition("/")[0], "read": "2099-01-01T00:00:00Z", "error": None, "windows": {}} | given
    said = json.dumps({"at": "2099-01-01T00:00:00Z", "subscriptions": [one("claude/personal", claude), one("agy/gemini", gemini)], "profiles": [], "consoles": []})
    return f"""[ "$*" = "quota --json" ] && [ -z "${{CC_QUOTA_ORG_KEY-unset}}" ] || exit 9\ncat <<'END'\n{said}\nEND"""


def pick(laptop: Path, *args: str, **env: str) -> subprocess.CompletedProcess:
    machine = os.pathsep.join([str(laptop / "bin"), MACHINE])
    return subprocess.run([COMMAND, *args], env={**os.environ, **UV, "PATH": machine, **env}, capture_output=True, text=True, timeout=60)


OPEN = {"windows": {"5h": {"used": 36.2, "resets": "2099-01-01T03:00:00Z"}, "week": {"used": 11.8, "resets": None}}}
SPENT = {"windows": {"week": {"used": 97, "resets": "2099-01-02T00:00:00Z"}}}


def test_the_answer_names_the_rule_the_readings_and_the_better_model(laptop) -> None:
    clawd(laptop, report(OPEN, SPENT))
    done = pick(laptop, "ml", "--runs", "worker", "--json")
    answer = json.loads(done.stdout)
    assert (done.returncode, answer["model"], answer["effort"], answer["subscription"]) == (0, OPUS, "high", "claude/personal")
    assert (answer["rule"], answer["instead"], answer["wait"], answer["refused"]) == ("Full", NEON, None, None)
    assert {name: (one["standing"], one["windows"]["week"]["used"]) for name, one in answer["readings"].items()} == {
        "claude/personal": ("open", 11.8), "agy/gemini": ("full", 97)}
    assert answer["readings"]["claude/personal"]["windows"]["week"]["left"] == 168, "nothing used of it yet"

    assert "stands in" in answer["says"]

    text = pick(laptop, "ml", "--runs", "worker").stdout
    assert "\033[" not in text, "stdout is no terminal"
    for part in (OPUS, "Full:", NEON, "claude/personal open", "agy/gemini full", "97% used"):
        assert part in text


def test_full_work_says_when_it_resets_and_exits_3(laptop) -> None:
    clawd(laptop, report(SPENT, OPEN))
    done = pick(laptop, "code", "--json")
    assert done.returncode == 3
    assert json.loads(done.stdout)["wait"]["until"] == "2099-01-02T00:00:00Z"
    assert "until 2099-01-02T00:00:00Z" in pick(laptop, "code").stdout


def test_a_refusal_says_why_and_exits_1(laptop) -> None:
    clawd(laptop, report(OPEN, OPEN))
    done = pick(laptop, "code", "--drain", "agy/gemini")
    assert done.returncode == 1 and "refused" in done.stdout and "agy/gemini" in done.stdout


@pytest.mark.parametrize("text, why", [
    ("echo 'clawd: no agents checkout' >&2; exit 2", "clawd: no agents checkout"),
    ("exit 4", "exit 4"),
    ("echo '[]'", "in a shape pick-model does not know"),
    (report(OPEN | {"error": "token expired"}, OPEN), "token expired"),
    ("echo '{\"subscriptions\": []}'", "does not list it"),
    (report({"read": "2020-01-01T00:00:00Z"} | OPEN, OPEN), "minutes ago"),
])
def test_a_subscription_that_cannot_be_read_is_named_as_unread_with_why(laptop, text: str, why: str) -> None:
    clawd(laptop, text)
    done = pick(laptop, "code", "--json")
    reading = json.loads(done.stdout)["readings"]["claude/personal"]
    assert done.returncode == 0 and reading["standing"] == "unread" and why in reading["why"]


def test_no_clawd_and_one_that_never_answers_read_as_unread(laptop, monkeypatch) -> None:
    assert pick_model.read_subscriptions() == ({}, "clawd is not on PATH here")
    clawd(laptop, "read never < /dev/zero")
    monkeypatch.setattr(pick_model, "QUOTA_WITHIN", 0)
    assert "did not answer within" in pick_model.read_subscriptions()[1]


@pytest.mark.parametrize("args, env, subscription", [
    (["window"], {}, "agy/gemini"),
    (["window"], {"CLAUDE_ACCOUNT": "work"}, "claude/work"),
    (["window"], {"CLAUDE_CONFIG_DIR": "/home/max/.claude-work"}, "claude/work"),
    (["worker"], {"CLAUDE_ACCOUNT": "work"}, "agy/gemini"),  # `dispatch` spawns on `personal` too
    (["worker"], {"DISPATCH_ACCOUNT": "work"}, "claude/work"),
    (["worker", "--account", "work"], {"DISPATCH_ACCOUNT": "personal"}, "claude/work"),
])
def test_the_account_is_the_one_given_else_the_one_the_run_would_be_on(laptop, args: list, env: dict, subscription: str) -> None:
    clawd(laptop, report(OPEN, OPEN))
    assert json.loads(pick(laptop, "prose", "--json", "--runs", *args, **env).stdout)["subscription"] == subscription


def test_the_answer_names_the_account_to_start_on_where_there_is_one_to_choose(laptop) -> None:
    clawd(laptop, report(OPEN, OPEN))
    account = lambda *args: json.loads(pick(laptop, *args, "--json").stdout)["account"]
    assert account("code") == "personal"
    assert account("prose", "--account", "work") == "work"
    assert account("code", "--runs", "worker", "--drain", "claude/work") == "work"
    assert account("prose") is None, "agy has one sign-in"


def test_without_a_kind_it_says_what_each_subscription_has_left(laptop) -> None:
    clawd(laptop, report(OPEN, SPENT))
    left = json.loads(pick(laptop, "--json").stdout)
    assert {name: one["standing"] for name, one in left["readings"].items()} == {"claude/personal": "open", "agy/gemini": "full"}
    assert left["unread"] is None
    done = pick(laptop)
    assert done.returncode == 0 and "claude/personal open: 5h 36.2% used" in done.stdout and "agy/gemini full: week 97% used" in done.stdout
    clawd(laptop, "echo 'clawd: no agents checkout' >&2; exit 2")
    assert json.loads(pick(laptop, "--json").stdout) == {"readings": {}, "unread": "clawd: no agents checkout"}
    assert pick(laptop).stdout == "unread: clawd: no agents checkout\n"


def test_the_model_the_user_named_decides_first(laptop) -> None:
    clawd(laptop, report(OPEN, OPEN))
    answer = json.loads(pick(laptop, "code", "--runs", "worker", "--model", NEON, "--json").stdout)
    assert (answer["model"], answer["rule"]) == (NEON, "Named")


def test_a_review_goes_to_the_family_this_session_is_not(laptop) -> None:
    clawd(laptop, report(OPEN, OPEN))
    model = lambda **env: json.loads(pick(laptop, "review", "--runs", "gated", "--json", **env).stdout)["model"]
    assert model(CLAUDE_CODE_SESSION_ID="s") == NEON
    assert model(CLAUDE_CODE_SESSION_ID="", ANTIGRAVITY_CONVERSATION_ID="c") == OPUS
