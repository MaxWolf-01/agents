"""`pick-model`'s rules, and its command beside a stand-in `clawd`. Run: pytest test_pick_model.py

The oracle is max's: CASES are the worked cases of the design he ruled on for pick-model-by-the-work, by the table he
gave on 2026-12-22, and the properties are what that design says quota may do.
The adapters are the real ones, on a machine set up as max's laptop: both base harnesses on PATH, and no ~/HOST.md that
says the host is isolated.
"""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import forked
import pick_model
from pick_model import Answer, Subscription, Window, Work, choose

OPUS, NEON, LAST = "claude-opus-5-6", "gemini-4-neon", "agy/claude-opus-5-5"
MACHINE = os.environ["PATH"]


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
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    return tmp_path


def sub(five_hour: float, week: float, days_left: float) -> Subscription:
    return Subscription(1, None, {"5h": Window(five_hour, 3), "week": Window(week, days_left * 24)})


CALM, FAST, FULL, HOUR, UNREAD = sub(20, 40, 4), sub(40, 75, 4), sub(30, 97, 2), sub(93, 40, 4), Subscription(error="refused")
UNUSED = Subscription(1, None, {"5h": Window(0, 5), "week": Window(0, 168)})
MEASURED = Subscription(1, None, {"5h": Window(36, 3.75), "week": Window(12, 94)})

CASES = [
    ("a ticket", Work("code", "worker"), CALM, CALM, {"model": OPUS, "effort": "low", "why": "the default for code"}),
    ("the same, Claude's week ahead of the clock", Work("code", "worker"), FAST, MEASURED, {"model": OPUS}),
    ("the same, Claude's week full for 2 days", Work("code", "worker"), FULL, CALM,
     {"model": LAST, "effort": "low", "subscription": "agy/3p", "why": f"stands in for {OPUS}: claude/personal is full; this is Opus 5.5 on Antigravity's plan, not Opus 5.6"}),
    ("the same, Gemini asked for", Work("code", "worker", named=NEON), FULL, CALM, {"model": NEON, "effort": "high", "why": "asked for by name"}),
    ("a ticket on the harness", Work("critical", "worker"), CALM, CALM, {"model": OPUS, "effort": "medium"}),
    ("an orchestrator, Claude's week full", Work("critical"), FULL, CALM, {"model": LAST, "effort": "medium", "held": "instructions, and the user can be asked"}),
    ("a training run", Work("ml", "worker"), CALM, FAST, {"model": NEON, "effort": "high"}),
    ("the same, Gemini's 5 hours full", Work("ml", "worker"), CALM, HOUR, {"model": OPUS, "effort": "high", "why": f"stands in for {NEON}: agy/gemini is full"}),
    ("the same, and Claude unread", Work("ml", "worker"), UNREAD, HOUR, {"model": LAST, "effort": "high"}),
    ("research for a decision", Work("think", "worker"), CALM, CALM, {"model": OPUS, "effort": "high"}),
    ("the same, Claude's week full", Work("think", "worker"), FULL, CALM, {"model": NEON, "effort": "high"}),
    ("a README rewritten", Work("light", "worker"), CALM, CALM, {"model": NEON, "effort": "medium"}),
    ("the same, Gemini unread", Work("light", "worker"), CALM, UNREAD, {"model": NEON}),
    ("a talk with max", Work("light"), CALM, CALM, {"model": NEON, "held": "instructions, and the user can be asked"}),
    ("an errand that restarts a service", Work("code", "task"), CALM, CALM, {"model": OPUS, "effort": "low", "held": "classifier", "why": "the default for code"}),
    ("a letter by a one-shot", Work("light", "task"), FAST, CALM,
     {"model": OPUS, "effort": "low", "held": "classifier", "why": f"stands in for {NEON}: nothing but its instructions would hold {NEON} here"}),
    ("the same, Gemini asked for", Work("light", "task", named=NEON), CALM, CALM,
     {"model": None, "wait": None, "why": f"nothing but its instructions would hold {NEON} here"}),
    ("review of Claude's branch", Work("review", "gated", "claude"), CALM, CALM, {"model": NEON, "effort": "high", "held": "gate"}),
    ("review of Gemini's script", Work("review", "gated", "gemini"), CALM, CALM, {"model": OPUS, "effort": "high", "why": "the default for review"}),
    ("review of Claude's branch, Gemini full", Work("review", "gated", "claude"), CALM, HOUR, {"model": OPUS, "effort": "high"}),
    ("machine learning on the work account", Work("ml", "worker", account="work"), CALM, CALM,
     {"model": OPUS, "subscription": "claude/work", "why": f"stands in for {NEON}: the work stays on claude/work"}),
    ("prose for a drain of Gemini's week", Work("light", "worker", drain="agy/gemini"), CALM, UNUSED, {"model": NEON}),
    ("a feature for that drain", Work("code", "worker", drain="agy/gemini"), CALM, UNUSED,
     {"model": None, "wait": None, "why": "no model listed for code draws on agy/gemini"}),
    ("a feature for a drain of Antigravity's Claude week", Work("code", "worker", drain="agy/3p"), CALM, CALM, {"model": LAST, "effort": "low"}),
    ("a ticket on the work account, its week full", Work("code", "worker", account="full"), CALM, CALM, {"wait": 48}),
    ("a review by it asked for", Work("review", "gated", "gemini", named=LAST), CALM, CALM, {"model": LAST, "effort": "high", "held": "gate"}),
]


def both(claude: Subscription, gemini: Subscription) -> dict[str, Subscription]:
    return {"claude/personal": claude, "agy/gemini": gemini, "claude/work": CALM, "claude/full": FULL, "agy/3p": UNUSED}


def said(answer: Answer) -> dict:
    run = {name: getattr(answer.run, name, None) for name in ("model", "effort", "subscription", "held")}
    return run | {"why": answer.why, "wait": answer.wait}


@pytest.mark.parametrize("work, claude, gemini, gives", [case[1:] for case in CASES], ids=[case[0] for case in CASES])
def test_each_worked_case_goes_where_the_table_sends_it(laptop, work, claude, gemini, gives) -> None:
    answer = said(choose(work, both(claude, gemini)))
    assert {name: answer[name] for name in gives} == gives


def test_a_drain_of_a_claude_account_runs_on_that_account(laptop) -> None:
    answer = said(choose(Work("ml", "worker", drain="claude/work"), both(FULL, CALM)))
    assert (answer["model"], answer["subscription"]) == (OPUS, "claude/work")


HELD = "claude/helferline"


@pytest.mark.parametrize("runs", ["worker", "task", "gated"])
@pytest.mark.parametrize("named", ["", "opus"])
@pytest.mark.parametrize("used, left, wait", [
    (45, 0.7 * 168, 0.15 * 168),  # 45 % used with 30 % of the week gone waits until 45 % is gone
    (20, 0.7 * 168, None), (30, 0.7 * 168, None),
    (96, 10, 10),  # the week is full, whatever the line says
])
def test_an_unattended_run_waits_while_the_teams_week_is_above_the_line(laptop, runs: str, named: str, used: float, left: float, wait: float | None) -> None:
    week = Subscription(1, None, {"5h": Window(10, 3), "week": Window(used, left)})
    answer = choose(Work("code", runs, named=named, account="helferline"), pick_model.held_to_the_line(runs, both(CALM, CALM) | {HELD: week}, UNREAD))
    assert answer.wait == (None if wait is None else pytest.approx(wait))
    assert wait is not None or answer.run.subscription == HELD


def test_a_session_max_opens_may_fall_back_on_the_teams_week_above_the_line(laptop) -> None:
    read = both(CALM, CALM) | {HELD: Subscription(1, None, {"week": Window(45, 0.7 * 168)})}
    assert choose(Work("code", "window", account="helferline"), pick_model.held_to_the_line("window", read, UNREAD)).run.subscription == HELD


@pytest.mark.parametrize("read", [{}, {HELD: UNREAD}, {HELD: Subscription(60, None, CALM.windows)}, {HELD: Subscription(1, None, {"5h": Window(1, 3)})}],
                         ids=["not listed", "refused", "old", "no week in it"])
def test_an_unattended_run_is_refused_while_the_teams_week_is_unread(laptop, read: dict) -> None:
    held = pick_model.held_to_the_line("worker", both(CALM, CALM) | read, UNREAD)
    for work in (Work("code", "worker", account="helferline"), Work("code", "worker", drain=HELD)):
        answer = choose(work, held)
        assert (answer.run, answer.wait) == (None, None) and "is not known" in answer.why
    assert choose(Work("code", "worker"), held).run.subscription == "claude/personal", "other work goes on"


def test_a_named_model_waits_for_its_own_subscription(laptop) -> None:
    assert said(choose(Work("light", "worker", named="opus"), both(FULL, CALM)))["wait"] == 48
    both_windows = said(choose(Work("light", "worker", named="opus"), both(sub(93, 97, 2), CALM)))
    assert both_windows["wait"] == 48, "the later of its two resets"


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
    assert said(choose(Work("ml", "worker"), both(old, HOUR) | {"agy/3p": old}))["wait"] == 3


def test_a_window_that_reset_since_it_was_read_is_open_again() -> None:
    def iso(minutes: float) -> str:
        return datetime.fromtimestamp(minutes * 60, timezone.utc).isoformat()

    read = {"read": iso(990), "error": None, "windows": {"5h": {"used": 95, "resets": iso(995)}, "week": {"used": 20, "resets": iso(5000)}}}
    assert pick_model.subscription(read, 994 * 60).standing == "full"
    assert pick_model.subscription(read, 996 * 60).standing == "open"


def test_what_runs_here_goes_to_a_base_harness_installed_here(laptop) -> None:
    (laptop / "bin" / "agy").unlink()
    here = said(choose(Work("review", "gated", "claude"), both(CALM, CALM)))
    assert (here["model"], here["why"]) == (OPUS, f"stands in for {NEON}: agy, which runs {NEON}, is not installed here")
    assert said(choose(Work("ml", "worker"), both(CALM, CALM)))["model"] == NEON, "a worker runs on another host"
    (laptop / "bin" / "claude").unlink()
    assert "claude" in said(choose(Work("review", "gated", "claude"), both(CALM, CALM)))["why"]


windows = st.builds(Window, st.sampled_from([0, 50, 92, 97]), st.sampled_from([2, 6, 90, 160]))
readings = st.builds(Subscription, st.sampled_from([1, 60, None]), st.sampled_from([None, "refused"]),
                     st.fixed_dictionaries({}, optional={"5h": windows, "week": windows}))
named = st.sampled_from(["", "", NEON, "opus"])
works = st.builds(Work, st.sampled_from(list(pick_model.KINDS)), st.sampled_from(["window", "worker", "task", "gated"]),
                  st.sampled_from(["claude", "gemini"]), named, account=st.sampled_from(["personal", "work"]))


@settings(max_examples=600, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(work=works, claude=readings, gemini=readings, last=readings)
def test_quota_moves_work_only_to_a_listed_model_with_room(laptop, work: Work, claude: Subscription, gemini: Subscription, last: Subscription) -> None:
    subscriptions = {"claude/personal": claude, "claude/work": claude, "agy/gemini": gemini, "agy/3p": last}
    answer = choose(work, subscriptions)
    if work.named:
        subscription = subscriptions["agy/gemini" if work.named == NEON else f"claude/{work.account}"]
        if not answer.run and answer.wait is None:
            assert (work.named, work.runs) == (NEON, "task")
        else:
            assert (answer.wait is not None) == (subscription.standing == "full"), "it waits for its own subscription alone"
            assert answer.wait is not None or answer.run.model == work.named
        return
    if work.kind in ("code", "critical"):
        assert not answer.run or answer.run.model != NEON, "nothing but max's word or a reason sends code to Gemini"
        assert claude.standing == "full" or answer.run.harness == "claude"
    if answer.run:
        assert answer.run.held
        assert subscriptions[answer.run.subscription].standing != "full"
        assert work.account == "personal" or answer.run.subscription == "claude/work"
        if answer.run.model == LAST:
            assert claude.standing != "open" and "Opus 5.5" in answer.why, "it is the last to take the work"
            assert "gemini" not in pick_model.KINDS[work.kind] or work.account != "personal" or work.runs == "task" or gemini.standing != "open"
        if " is full" in answer.why:
            assert subscriptions[answer.run.subscription].standing == "open", "no work is moved to one that is unread"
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
    return forked.run([pick_model.__file__, *args], env={**os.environ, "PATH": machine, **env})


OPEN = {"windows": {"5h": {"used": 36.2, "resets": "2099-01-01T03:00:00Z"}, "week": {"used": 11.8, "resets": None}}}
SPENT = {"windows": {"week": {"used": 97, "resets": "2099-01-02T00:00:00Z"}}}


@pytest.mark.starts_process
def test_the_answer_says_why_and_the_readings_it_was_decided_on(laptop) -> None:
    clawd(laptop, report(OPEN, SPENT))
    done = pick(laptop, "ml", "--runs", "worker", "--json")
    answer = json.loads(done.stdout)
    assert (done.returncode, answer["model"], answer["effort"], answer["subscription"]) == (0, OPUS, "high", "claude/personal")
    assert (answer["why"], answer["wait"], answer["note"]) == (f"stands in for {NEON}: agy/gemini is full", None, None)
    assert answer["readings"].pop("agy/3p")["why"] == "`clawd quota` does not list it"
    assert {name: (one["standing"], one["windows"]["week"]["used"]) for name, one in answer["readings"].items()} == {
        "claude/personal": ("open", 11.8), "agy/gemini": ("full", 97)}
    assert answer["readings"]["claude/personal"]["windows"]["week"]["left"] == 168, "nothing used of it yet"

    text = pick(laptop, "ml", "--runs", "worker").stdout
    assert "\033[" not in text, "stdout is no terminal"
    for part in (OPUS, "stands in for", NEON, "claude/personal open", "agy/gemini full", "97% used"):
        assert part in text


@pytest.mark.starts_process
def test_full_work_says_when_it_resets_and_exits_3(laptop) -> None:
    clawd(laptop, report(SPENT, OPEN))
    done = pick(laptop, "code", "--json")
    assert done.returncode == 3
    assert json.loads(done.stdout)["wait"]["until"] == "2099-01-02T00:00:00Z"
    assert "until 2099-01-02T00:00:00Z" in pick(laptop, "code").stdout


def test_the_command_holds_a_worker_to_the_line_and_says_so(laptop, monkeypatch, capsys) -> None:
    read = {HELD: Subscription(1, None, {"week": Window(45, 0.7 * 168)})}
    monkeypatch.setattr(pick_model, "read_subscriptions", lambda: (read, "" if read else "signed out"))
    monkeypatch.setattr("sys.argv", ["pick-model", "code", "--runs", "worker", "--account", "helferline", "--json"])
    assert pick_model.main() == 3
    answer = json.loads(capsys.readouterr().out)
    assert (answer["why"], answer["wait"]["hours"]) == (f"{HELD} above the line", 25.2)
    assert "no unattended run starts on it" in answer["readings"][HELD]["why"]
    read.clear()
    assert pick_model.main() == 1
    assert json.loads(capsys.readouterr().out)["readings"][HELD]["why"] == "signed out"


@pytest.mark.starts_process
def test_a_refusal_says_why_and_exits_1(laptop) -> None:
    clawd(laptop, report(OPEN, OPEN))
    done = pick(laptop, "code", "--drain", "agy/gemini")
    assert done.returncode == 1 and "refused" in done.stdout and "agy/gemini" in done.stdout


@pytest.mark.starts_process
def test_a_default_says_when_another_effort_fits_and_a_model_asked_for_does_not(laptop) -> None:
    clawd(laptop, report(OPEN, OPEN))
    assert "effort: medium where it is more sophisticated" in pick(laptop, "code").stdout
    assert "effort:" not in pick(laptop, "code", "--runs", "worker", "--model", NEON).stdout


@pytest.mark.starts_process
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


@pytest.mark.starts_process
def test_no_clawd_and_one_that_never_answers_read_as_unread(laptop, monkeypatch) -> None:
    assert pick_model.read_subscriptions() == ({}, "no clawd on PATH here, which reads what a subscription has left")
    clawd(laptop, "read never < /dev/zero")
    monkeypatch.setattr(pick_model, "QUOTA_WITHIN", 0)
    assert "did not answer within" in pick_model.read_subscriptions()[1]


@pytest.mark.starts_process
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
    assert json.loads(pick(laptop, "light", "--json", "--runs", *args, **env).stdout)["subscription"] == subscription


@pytest.mark.starts_process
def test_the_answer_names_the_account_to_start_on_where_there_is_one_to_choose(laptop) -> None:
    clawd(laptop, report(OPEN, OPEN))
    account = lambda *args: json.loads(pick(laptop, *args, "--json").stdout)["account"]
    assert account("code") == "personal"
    assert account("light", "--account", "work") == "work"
    assert account("code", "--runs", "worker", "--drain", "claude/work") == "work"
    assert account("light") is None, "agy has one sign-in"


@pytest.mark.starts_process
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


@pytest.mark.starts_process
def test_a_model_asked_for_takes_the_defaults_place(laptop) -> None:
    clawd(laptop, report(OPEN, OPEN))
    answer = json.loads(pick(laptop, "code", "--runs", "worker", "--model", NEON, "--json").stdout)
    assert (answer["model"], answer["effort"]) == (NEON, "high"), "code lists no Gemini model"


@pytest.mark.starts_process
def test_a_review_goes_to_the_family_this_session_is_not(laptop) -> None:
    clawd(laptop, report(OPEN, OPEN))
    model = lambda **env: json.loads(pick(laptop, "review", "--runs", "gated", "--json", **env).stdout)["model"]
    assert model(CLAUDE_CODE_SESSION_ID="s") == NEON
    assert model(CLAUDE_CODE_SESSION_ID="", ANTIGRAVITY_CONVERSATION_ID="c") == OPUS
    assert model(CLAUDE_CODE_SESSION_ID="", MX_PI_PID="1", TMUX_PANE="") == NEON, "pi runs either family, so the first listed"


@pytest.mark.parametrize("ran_on, reviewer", [("Claude Opus 5.5 (High)", NEON), ("claude-opus-5-5", NEON), ("gemini-4-neon-low", OPUS)])
def test_a_session_on_antigravity_is_reviewed_by_the_family_its_record_does_not_name(laptop, monkeypatch, capsys, ran_on: str, reviewer: str) -> None:
    monkeypatch.setenv("ANTIGRAVITY_CONVERSATION_ID", "c-1")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    base = pick_model.base_harness
    base.save(base.fresh(base.new_id(), base.ADAPTERS["agy"], "c-1", 1.0, "new") | {"runs_on": {"model": ran_on, "effort": "high"}})
    monkeypatch.setattr(pick_model, "read_subscriptions", lambda: (both(CALM, CALM), ""))
    monkeypatch.setattr("sys.argv", ["pick-model", "review", "--runs", "gated", "--json"])
    assert pick_model.main() == 0
    assert json.loads(capsys.readouterr().out)["model"] == reviewer
