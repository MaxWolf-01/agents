"""What the quota spender decides: the pace line and the drain's mode in each of its regions; what the hypervisor is
told, and when; the week read from a reply's rate-limit headers, never guessed; the drain's burn, split from max's
against a log computed by hand; and what an account's watch makes of a refused reading, a failed delivery and a pause.

The controller as a process, its wake on a pause included, is quota-spender.test's.
"""

import io
import json
import os
import runpy
import signal
import subprocess
import sys
import urllib.error
from email.message import Message
from pathlib import Path

import pytest

from check import ROOT_BIN, bin_module

qs = bin_module("quota-spender", where=ROOT_BIN)
S = qs.Settings()
RESET = "2026-12-11T05:00:00Z"
AT = qs.parse(RESET)
HOUR = 3600
D = "alpha@2026-12-11T05:00:00Z"


# --- the line and the mode


@pytest.mark.parametrize(("hours_left", "points"), [
    pytest.param(24.01, None, id="before the window there is none"),
    pytest.param(24, 600 / 7, id="it starts 24 hours before the reset at six sevenths of the week"),
    pytest.param(2.5, 100 * (1 - 2.5 / 168), id="then it is one minus t over 168"),
    pytest.param(2, 100, id="two hours before the reset it is the whole week"),
    pytest.param(0, None, id="past the reset there is none"),
])
def test_the_pace_line(hours_left, points):
    assert qs.line(hours_left, S) == (None if points is None else pytest.approx(points))


@pytest.mark.parametrize(("hours_left", "used", "pause", "mode"), [
    pytest.param(30, 0, None, "idle", id="before the window"),
    pytest.param(12, 50, None, "spending", id="behind the line"),
    pytest.param(12, 100 * (1 - 12 / 168), None, "armed", id="on the line"),
    pytest.param(1.5, 99, None, "spending", id="in the last two hours"),
    pytest.param(12, 50, "spawn", "paused", id="paused on spawn"),
    pytest.param(30, 0, "run", "paused", id="paused on run, outside the window"),
    pytest.param(None, None, None, "idle", id="with no reading"),
])
def test_the_drains_mode(hours_left, used, pause, mode):
    assert qs.mode(hours_left, used, pause, S) == mode


# --- what the hypervisor is told, given what it was told last


def drain(mode="spending", pause=None, spendable=30.0, line=90.0, name=D):
    return qs.Drain(name, mode, pause, spendable, line)


NONE = qs.Drain(None, "idle")
SPEND = (f"30 points of the alpha account's week are spendable now, the line at 90.0% and rising to 100% at the reset, {D}. "
         "File the work by your instructions' Usage drain.")
OVER = f"Usage drain {D} is over: the week reset. File nothing more for it; its running runs finish."


@pytest.mark.parametrize(("before", "now", "said"), [
    pytest.param(None, drain(), f"Usage drain {D}: {SPEND}", id="a drain that opens"),
    pytest.param(drain(), drain(spendable=26, line=90.5), None, id="a gap that moved by less than tell_step"),
    pytest.param(drain(spendable=35), drain(), f"Usage drain {D}: {SPEND}", id="a gap that moved by tell_step"),
    pytest.param(drain(), drain("armed", spendable=0),
                 f"Usage drain {D} caught up with the line: start nothing new for it; its running runs finish.",
                 id="a week that caught up with the line"),
    pytest.param(None, drain("armed", spendable=0), None, id="a week past the line from the start"),
    pytest.param(drain(), drain("paused", "spawn"),
                 f"Usage drain {D} is paused: start nothing new for it; its running runs finish.", id="a pause on spawn"),
    pytest.param(drain(), drain("paused", "run"),
                 f"Usage drain {D} is paused, and its runs stopped: start nothing new for it, and have its orchestrators "
                 "stop its live runs resumably.", id="a pause on run"),
    pytest.param(drain("paused", "run"), drain(),
                 f"Usage drain {D} is resumed: have its orchestrators resume the runs the pause stopped; {SPEND}",
                 id="a resume after a pause on run"),
    pytest.param(drain("paused", "spawn"), drain("armed", spendable=0),
                 f"Usage drain {D} is resumed: the week is on or past the line, so start nothing new for it.",
                 id="a resume past the line"),
    pytest.param(None, NONE, None, id="no drain"),
    pytest.param(drain(), NONE, OVER, id="the reset"),
    pytest.param(drain(name="alpha@2026-12-04T05:00:00Z"), drain(),
                 f"{OVER.replace(D, 'alpha@2026-12-04T05:00:00Z')}\nUsage drain {D}: {SPEND}",
                 id="the reset, with the next drain open"),
])
def test_what_the_hypervisor_is_told(before, now, said):
    assert qs.message(before, now, S) == said


# --- the week, from a reply's rate-limit headers


def week(used: str, resets_at: float = AT) -> dict:
    return {"anthropic-ratelimit-unified-7d-utilization": used, "anthropic-ratelimit-unified-7d-reset": str(int(resets_at))}


def test_the_week_is_read_in_percent_and_its_reset_on_the_minute():
    assert qs.week_from_headers({**week("0.1", AT + 1), "anthropic-organization-id": "o-1"}) == {
        "used": 10.0, "resets_at": RESET, "five_hour": None, "org": "o-1"}


@pytest.mark.parametrize("headers", [
    pytest.param({"anthropic-ratelimit-unified-5h-utilization": "0.2"}, id="absent"),
    pytest.param(week("much"), id="not a number"),
])
def test_a_reply_without_the_week_is_unread_never_unused(headers):
    with pytest.raises(qs.UsageUnread, match="the reply carried no weekly rate-limit headers"):
        qs.week_from_headers(headers)


def test_five_hour_headers_that_do_not_parse_leave_the_week_read():
    read = qs.week_from_headers({**week("0.1"), "anthropic-ratelimit-unified-5h-utilization": "0.2"})
    assert (read["used"], read["five_hour"]) == (10.0, {"unread": "the reply's 5-hour rate-limit headers do not parse"})


# --- the burn, from a log computed by hand
#
# The week stands at 10, 12, 20 and 21 at the four snapshots; a drain run ending between the second and third spent
# 1 M input, 0.2 M output, 10 M cache reads and 0.8 M cache writes, 1 + 1 + 1 + 1 = 4 M weighted. The 8 points of that
# interval over its 4 M bound the rate at 2 points per M, so the drain's 8 of the 11 points used, and max's 3.

TOKENS = {"input": 1_000_000, "output": 200_000, "cache_read": 10_000_000, "cache_write": 800_000}
LOG = [
    {"at": "2026-12-10T06:00:00Z", "type": "snapshot", "used": 10},
    {"at": "2026-12-10T07:00:00Z", "type": "snapshot", "used": 12},
    {"at": "2026-12-10T07:30:00Z", "type": "tokens", "repo": "code", "ticket": "a", "tokens": TOKENS},
    {"at": "2026-12-10T08:00:00Z", "type": "snapshot", "used": 20},
    {"at": "2026-12-10T09:00:00Z", "type": "snapshot", "used": 21},
]


@pytest.mark.parametrize(("points_per_mtok", "rate_from", "split"), [
    pytest.param(None, "bound", {"rate": 2, "spender": 8, "max": 3}, id="at the bound"),
    pytest.param(1.5, "setting", {"rate": 1.5, "spender": 6, "max": 5}, id="at a set rate"),
    pytest.param(5, "setting", {"rate": 5, "spender": 11, "max": 0}, id="never more than was used"),
])
def test_the_burn_is_split_between_the_drain_and_max(points_per_mtok, rate_from, split):
    before = {"at": "2026-12-10T05:30:00Z", "type": "tokens", "tokens": TOKENS}  # ended before the first reading, so nobody's
    got = qs.attribute([before, *LOG], qs.Settings(points_per_mtok=points_per_mtok))
    assert got["rate_from"] == rate_from
    assert {k: got[k] for k in ("used", "mtok", *split)} == pytest.approx({"used": 11, "mtok": 4, **split})


@pytest.mark.parametrize(("now", "burn"), [
    pytest.param("2026-12-10T08:00:00Z", {"hours": 1.0, "used": 8.0, "spender": 8.0, "max": 0.0}, id="with drain tokens"),
    pytest.param("2026-12-10T09:00:00Z", {"hours": 1.0, "used": 1.0, "spender": None, "max": None}, id="without, unsplit"),
    pytest.param("2026-12-10T06:30:00Z", None, id="one reading is no burn"),
])
def test_the_last_hours_burn(now, burn):
    assert qs.burn_rate(LOG, S, qs.parse(now)) == burn


# --- the drain's tickets, and the model runs on them


def test_a_drains_tickets_are_those_a_commit_carrying_its_trailer_added():
    log = (f"\x1e{D}\n\ntickets/a.md\nshow/a/index.html\n" "\x1e\n\ntickets/b.md\n"
           "\x1ealpha@2026-12-04T05:00:00Z\n\ntickets/c.md\n" f"\x1ebeta@{RESET}\n\ntickets/d.md\n" f"\x1e{D}\n")
    assert qs.drain_tickets(log, D) == {"a"}


def test_a_drains_runs_are_those_on_its_tickets_in_their_repo_each_at_its_end():
    run = {"at": "2026-12-10T07:20:00Z", "duration_s": 600, "repo": "code", "ticket": "a", "tokens": TOKENS}
    runs = qs.runs_on([run, {**run, "ticket": "b"}, {**run, "repo": "other"}, {**run, "tokens": None}], {("code", "a")})
    assert runs == [LOG[2]]
    [ticket] = qs.tickets_of(runs * 2, S)
    assert ticket == {"repo": "code", "ticket": "a", "runs": 2, "mtok": pytest.approx(8)}


# --- the state's words, which the panel dot and the hub's rail show as they are

ALPHA = {"account": "alpha", "mode": "spending", "pause": None, "used": 60, "line": 91.07, "gap": 31.07, "resets_at": RESET,
         "drain": D, "pending": None, "error": None, "told": {"at": "2026-12-10T05:00:00Z", "said": "Usage drain …"},
         "burn": {"hours": 1.0, "used": 4.0, "spender": 3.0, "max": 1.0}}
BETA = {"account": "beta", "mode": "armed", "error": "no usage reading"}


def test_an_accounts_words():
    said = qs.described_account(ALPHA)
    assert said["says"] == "spending · gap 31.1 · 4.0/h (drain 3.0)"
    assert said["detail"].splitlines() == [
        "spending: the drain is open", f"week 60% used, resets {RESET}", "line 91.1%, gap 31.1 points",
        "burn 4.0 points/h over 1.0 h: drain 3.0, max 1.0", "told the hypervisor at 2026-12-10T05:00:00Z: Usage drain …"]


@pytest.mark.parametrize(("entry", "says"), [
    pytest.param(BETA, "error · armed", id="an error leads"),
    pytest.param({"mode": "paused", "pause": "run"}, "paused, runs stopped", id="a pause on run says what stops"),
    pytest.param({"mode": "paused", "pause": "spawn"}, "paused", id="a pause on spawn"),
])
def test_an_accounts_one_line(entry, says):
    assert qs.described_account(entry)["says"] == says


def test_the_whole_states_words_are_each_accounts_under_its_name():
    whole = qs.described({"accounts": [qs.described_account(ALPHA), qs.described_account(BETA)]})
    assert whole["error"] == "beta: no usage reading"
    assert whole["says"] == "alpha: spending · gap 31.1 · 4.0/h (drain 3.0) | beta: error · armed"
    assert whole["detail"].startswith("alpha:\n  spending: the drain is open\n")
    assert whole["detail"].endswith("\nbeta:\n  armed: on or past the line\n  no usage reading")


@pytest.mark.parametrize(("pause", "modes", "leads"), [
    ("spawn", ["spending"], "paused"), (None, ["armed", "spending"], "spending"), (None, ["idle", "armed"], "armed"), (None, [], "idle"),
])
def test_the_state_leads_with_a_pause_else_its_most_active_account(pause, modes, leads):
    assert qs.most_active(pause, [{"mode": m} for m in modes]) == leads


# --- the settings and the accounts


def test_the_accounts_drained_are_those_the_private_file_lists_else_the_personal_one(tmp_path):
    listed = tmp_path / "accounts.toml"
    assert qs.load_accounts(listed) == ("personal",)
    listed.write_text('accounts = ["alpha", "beta"]\n')
    assert qs.load_accounts(listed) == ("alpha", "beta")


@pytest.mark.parametrize(("text", "why"), [
    ("accounts = []", "list no accounts to drain"), ('accounts = ["../x"]', "not an account's"), ("accounts =", "cannot read the accounts"),
])
def test_an_accounts_file_that_names_none_is_refused(tmp_path, capsys, text, why):
    (tmp_path / "accounts.toml").write_text(text)
    with pytest.raises(SystemExit):
        qs.load_accounts(tmp_path / "accounts.toml")
    assert why in capsys.readouterr().err


@pytest.mark.parametrize(("text", "why"), [
    pytest.param('accounts = ["alpha"]', f"belong in {qs.ACCOUNTS}", id="accounts, which are private"),
    pytest.param("window = 3", "a field this version does not know", id="an unknown field"),
    pytest.param("window_hours =", "cannot read the settings", id="no TOML"),
])
def test_settings_are_refused_saying_why(tmp_path, in_process, text, why):
    (tmp_path / "settings.toml").write_text(text)
    done = in_process(qs.main, "burn", "--settings", str(tmp_path / "settings.toml"))
    assert done.returncode == 2
    assert why in done.stderr


# --- an account's watch


class Outside:
    """What the spender asks of the world, answered without it: the Messages API, the tokens' script, the hypervisor
    and the agent repos' git."""

    def __init__(self):
        self.weeks: dict[str, dict | int | OSError] = {}  # by account: a reply's headers, the status it is refused with, or no answer
        self.asked: list[str] = []
        self.minted: list[str] = []
        self.unminted: tuple[int, str] | None = None
        self.told: list[str] = []
        self.asleep: str | None = None  # why the hypervisor is out of reach
        self.git_log = ""

    def run(self, argv, input="", **_):
        done = lambda code=0, out="", err="": subprocess.CompletedProcess(argv, code, out, err)
        if argv[0] == "git":
            return done(out=self.git_log)
        if argv[0] == "bash":
            if self.unminted:
                return done(self.unminted[0], err=self.unminted[1])
            self.minted.append(argv[-1])
            return done(out=f"tok-{argv[-1]}\n")
        assert argv == ["hv", "tell", "--ping"]
        if self.asleep == "timed out":
            raise subprocess.TimeoutExpired(argv, 60)
        if self.asleep:
            return done(255, err=f"{self.asleep}\n")
        self.told.append(input)
        return done()

    def urlopen(self, request, **_):
        account = request.get_header("Authorization").removeprefix("Bearer tok-")
        self.asked.append(account)
        answer = self.weeks[account]
        if isinstance(answer, int):
            raise urllib.error.HTTPError(request.full_url, answer, "", Message(), None)
        if isinstance(answer, OSError):
            raise answer
        reply = io.BytesIO(b"{}")
        reply.headers = answer
        return reply


@pytest.fixture
def outside(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Outside:
    world = Outside()
    monkeypatch.setattr(qs, "DIR", tmp_path)
    monkeypatch.setattr(qs, "ACCOUNTS", tmp_path / "accounts.toml")
    monkeypatch.setenv("HOME", str(tmp_path))  # where the settings' `runs_log` is by default
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(qs.subprocess, "run", world.run)
    monkeypatch.setattr(qs.urllib.request, "urlopen", world.urlopen)
    monkeypatch.delenv("QUOTA_SPENDER_TELL", raising=False)
    (tmp_path / "log").mkdir()
    world.weeks["alpha"] = week("0.5")
    return world


TELL = ["hv", "tell", "--ping"]
TEN_OUT = AT - 10 * HOUR
"""Ten hours before the reset, where the line is at 94.05%."""


def test_an_account_behind_the_line_is_told_of_once(outside):
    alpha = qs.Account("alpha")
    entry = alpha.step(TEN_OUT, None, S, TELL)
    assert (entry["mode"], entry["drain"], entry["used"], entry["gap"]) == ("spending", D, 50.0, 44.05)
    assert [said.partition(" of ")[0] for said in outside.told] == [f"Usage drain {D}: 44 points"]
    alpha.step(TEN_OUT + 60, None, S, TELL)
    assert (len(outside.told), outside.asked) == (1, ["alpha"])


def test_a_poll_keeps_its_reading_in_the_log_of_each_plans_use(outside, tmp_path):
    outside.weeks["alpha"] |= {"anthropic-ratelimit-unified-5h-utilization": "0.2", "anthropic-ratelimit-unified-5h-reset": str(int(AT - 8 * HOUR))}
    qs.Account("alpha").step(TEN_OUT, None, S, TELL)
    kept = map(json.loads, (tmp_path / "mx/plan-use.jsonl").read_text().splitlines())
    assert [(k["plan"], k["window"], k["used"], k["resets_at"]) for k in kept] == [
        ("claude/alpha", "week", 50.0, AT), ("claude/alpha", "5h", 20.0, AT - 8 * HOUR)]


@pytest.mark.parametrize("why", ["No route to host", "timed out"])
def test_a_message_that_does_not_get_through_waits_and_is_sent_at_a_later_poll(outside, why):
    outside.asleep = why
    alpha = qs.Account("alpha")
    entry = alpha.step(TEN_OUT, None, S, TELL)
    assert entry["pending"].startswith(f"Usage drain {D}: 44 points")
    assert entry["told"] is None
    assert why in entry["error"]
    outside.asleep = None
    outside.weeks["alpha"] = week("0.6")
    entry = alpha.step(alpha.next_poll, None, S, TELL)
    assert (entry["pending"], entry["error"]) == (None, None)
    assert [said.partition(" of ")[0] for said in outside.told] == [f"Usage drain {D}: 34 points"]


@pytest.mark.parametrize(("hours_left", "used"), [
    pytest.param(9, "0.99", id="the week caught up with the line"),
    pytest.param(-1, "0.5", id="the week reset"),
])
def test_a_message_that_no_longer_holds_when_the_hypervisor_is_back_is_not_sent(outside, hours_left, used):
    outside.asleep = "No route to host"
    alpha = qs.Account("alpha")
    alpha.step(TEN_OUT, None, S, TELL)
    outside.asleep = None
    outside.weeks["alpha"] = week(used)
    entry = alpha.step(AT - hours_left * HOUR, None, S, TELL)
    assert (entry["pending"], entry["error"], outside.told) == (None, None, [])


def test_a_pause_undone_before_the_hypervisor_heard_of_it_leaves_nothing_to_tell(outside):
    alpha = qs.Account("alpha")
    alpha.step(TEN_OUT, None, S, TELL)
    outside.asleep = "No route to host"
    assert "is paused" in alpha.step(TEN_OUT + 60, "spawn", S, TELL)["pending"]
    outside.asleep = None
    entry = alpha.step(TEN_OUT + 120, None, S, TELL)
    assert (entry["pending"], entry["error"], len(outside.told)) == (None, None, 1)


def test_an_account_whose_week_was_never_read_wakes_at_its_next_poll(outside):
    outside.weeks["alpha"] = 529
    alpha = qs.Account("alpha")
    alpha.step(TEN_OUT, None, S, TELL)
    assert alpha.wake_at(TEN_OUT, S) == alpha.next_poll == TEN_OUT + HOUR


def test_a_poll_that_reads_no_week_keeps_the_last_reading_and_says_so(outside):
    alpha = qs.Account("alpha")
    alpha.step(TEN_OUT, None, S, TELL)
    outside.weeks["alpha"] = {}
    entry = alpha.step(alpha.next_poll, "spawn", S, TELL)
    assert "is paused" in outside.told[-1]
    assert (entry["used"], entry["error"]) == (50.0, "no usage reading: the reply carried no weekly rate-limit headers")
    outside.weeks["alpha"] = week("0.52")
    entry = alpha.step(alpha.next_poll, None, S, TELL)
    assert (entry["used"], entry["error"]) == (52.0, None)


@pytest.mark.parametrize(("answer", "why", "minted"), [
    pytest.param(401, "HTTP 401", 2, id="a refused token is asked for again"),
    pytest.param(529, "HTTP 529", 1, id="another refusal keeps it"),
    pytest.param(OSError("network down"), "network down", 1, id="no answer keeps it"),
])
def test_a_call_that_reads_no_week(outside, answer, why, minted):
    outside.weeks["alpha"] = answer
    alpha = qs.Account("alpha")
    entry = alpha.step(TEN_OUT, None, S, TELL)
    assert (entry["mode"], entry["used"]) == ("idle", None)
    assert why in entry["error"]
    alpha.step(alpha.next_poll, None, S, TELL)
    assert outside.minted == ["alpha"] * minted


@pytest.mark.parametrize(("exit_code", "stderr", "why"), [
    (3, "", "the alpha account has no credential file"), (1, "x\nagenix: no key\n", "agenix: no key"), (0, "", "no token minted for it"),
])
def test_an_account_without_a_token_is_unread_saying_why(outside, exit_code, stderr, why):
    outside.unminted = exit_code, stderr
    assert why in qs.Account("alpha").step(TEN_OUT, None, S, TELL)["error"]
    assert outside.asked == []


@pytest.mark.parametrize(("hours_left", "next_poll", "wakes"), [
    pytest.param(10, 5 / 60, 5 / 60, id="inside the window, every poll_minutes"),
    pytest.param(30, 1, 1, id="outside it, hourly"),
    pytest.param(24.5, 1, 0.5, id="as the window opens, where that comes before the poll"),
])
def test_when_an_account_is_polled_and_wakes(outside, hours_left, next_poll, wakes):
    now = AT - hours_left * HOUR
    alpha = qs.Account("alpha")
    alpha.step(now, None, S, TELL)
    assert (alpha.next_poll, alpha.wake_at(now, S)) == (now + next_poll * HOUR, now + wakes * HOUR)


@pytest.mark.parametrize("edge", [AT - 2 * HOUR, AT], ids=["two hours before the reset", "the reset"])
def test_an_account_polled_a_minute_before_the_line_changes_wakes_as_it_does(outside, edge):
    alpha = qs.Account("alpha")
    alpha.step(edge - 60, None, S, TELL)
    assert alpha.wake_at(edge - 60, S) == edge


# --- the controller's state, and the commands


@pytest.fixture
def controller(outside, monkeypatch):
    """The controller of alpha, behind the line, and beta, past it, ten hours before the reset."""
    outside.weeks["beta"] = week("0.95")
    monkeypatch.setattr(qs.time, "time", lambda: TEN_OUT)
    made = qs.Controller(qs.Settings(accounts=("alpha", "beta")))
    yield made
    made.selector.close()


def test_a_teams_week_is_held_to_the_line_up_to_its_reset(outside, monkeypatch):
    outside.weeks |= {"alpha": week("0.996"), "helferline": week("0.996")}
    monkeypatch.setattr(qs.time, "time", lambda: AT - HOUR)
    made = qs.Controller(qs.Settings(accounts=("alpha", "helferline")))
    made.step()
    made.selector.close()
    assert [(a["account"], a["mode"]) for a in qs.read_state()["accounts"]] == [("alpha", "spending"), ("helferline", "armed")]


def modes() -> tuple:
    state = qs.read_state()
    return state["mode"], [(a["account"], a["mode"]) for a in state["accounts"]]


def test_the_state_holds_every_account_and_a_pause_holds_for_all(outside, controller, in_process):
    controller.step()
    assert modes() == ("spending", [("alpha", "spending"), ("beta", "armed")])
    assert [said for said in outside.told if "beta" in said] == []
    in_process(qs.main, "pause", "run")
    controller.step()
    assert modes() == ("paused", [("alpha", "paused"), ("beta", "paused")])
    assert "stop its live runs resumably" in outside.told[-1]
    in_process(qs.main, "resume")
    controller.step()
    assert modes() == ("spending", [("alpha", "spending"), ("beta", "armed")])
    assert "resume the runs the pause stopped" in outside.told[-1]


def test_the_controller_wakes_for_whichever_account_is_due_first(outside, controller):
    outside.weeks["beta"] = week("0.95", AT + 48 * HOUR)  # outside its window, so polled hourly
    controller.step()
    assert controller.wake_at(TEN_OUT) == TEN_OUT + 5 * 60


def test_a_pause_ends_the_controllers_wait(controller, in_process):
    controller.step()
    assert controller.selector.select(5), "its own write of the state"
    controller.notify.drain()
    in_process(qs.main, "pause", "spawn")
    assert controller.selector.select(0), "the pause woke it"
    controller.wait()
    assert controller.selector.select(0) == [], "and wakes it once"


def test_a_state_that_stands_is_not_written_again(controller):
    controller.step()
    controller.step()  # the first has told alpha's drain, which the state then says
    assert controller.selector.select(5), "what the two wrote"
    controller.notify.drain()
    controller.step()
    assert controller.selector.select(0) == [], "so nobody who watches it wakes"


def test_the_help_lists_every_command(in_process):
    said = in_process(qs.main, "--help").stdout
    assert [name for name in qs.COMMANDS if f"• {name} " not in said] == []


def test_a_controller_told_to_stop_says_every_drain_is_off(outside, tmp_path, monkeypatch, in_process):
    """The signal comes while it tells the hypervisor, before its wait, which it then has to end."""
    monkeypatch.setattr(qs.time, "time", lambda: TEN_OUT)
    (tmp_path / "accounts.toml").write_text('accounts = ["alpha"]')
    (tmp_path / "settings.toml").write_text("")
    run, handlers = outside.run, {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)}

    def stopping(argv, **given):
        if argv == TELL:
            os.kill(os.getpid(), signal.SIGTERM)
        return run(argv, **given)

    monkeypatch.setattr(qs.subprocess, "run", stopping)
    try:
        in_process(qs.main, "run", "--settings", str(tmp_path / "settings.toml"))
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)
    assert len(outside.told) == 1
    assert modes() == ("off", [("alpha", "off")])


def test_watch_prints_each_change_of_the_state_once(outside, tmp_path, monkeypatch, in_process):
    """What changes between its read and its wait is read next, and a pause written again as it was is no change."""
    pause, state = tmp_path / "pause", {"mode": "spending"}

    def killed():
        raise SystemExit

    then = iter([lambda: pause.write_text("spawn\n"), lambda: pause.write_text("spawn\n"), lambda: pause.unlink(),
                 lambda: qs.write_atomic(tmp_path / "state.json", json.dumps(state)), lambda: pause.touch(), killed])
    read = qs.read_state

    def read_then():
        state = read()
        next(then)()
        return state

    monkeypatch.setattr(qs, "read_state", read_then)
    printed = in_process(qs.main, "watch").stdout.splitlines()
    assert [json.loads(line).get("pause") for line in printed[:3]] == [None, "spawn", None]
    assert [json.loads(line) for line in printed[3:]] == [state]


def test_a_wait_on_names_sleeps_through_any_other(tmp_path, monkeypatch):
    notify, drain, seen = qs.Inotify(tmp_path), qs.Inotify.drain, []

    def drained(self):
        seen.append(drain(self))
        (tmp_path / "pause").touch()
        return seen[-1]

    monkeypatch.setattr(qs.Inotify, "drain", drained)
    (tmp_path / "log.jsonl").touch()
    notify.wait({"pause"})
    assert seen == [{"log.jsonl"}, {"pause"}]


def test_a_directory_that_cannot_be_watched_is_refused(tmp_path, capsys):
    with pytest.raises(SystemExit):
        qs.Inotify(tmp_path / "gone")
    assert f"cannot watch {tmp_path / 'gone'}: No such file or directory" in capsys.readouterr().err


def test_the_command_alone_says_the_status(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("QUOTA_SPENDER_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["quota-spender"])
    runpy.run_path(qs.__file__, run_name="__main__")
    assert capsys.readouterr().out == "off: not running\n"


def test_status_is_the_state_in_words_or_json(controller, in_process):
    assert in_process(qs.main, "status").stdout == "off: not running\n"
    controller.step()
    assert "alpha:\n  spending: the drain is open" in in_process(qs.main, "status").stdout
    assert json.loads(in_process(qs.main, "status", "--json").stdout) == qs.read_state()


def test_burn_reports_each_drain_with_its_tickets(outside, tmp_path, in_process):
    """The hand-computed week, logged under alpha's drain, its run on a ticket filed for that drain."""
    (tmp_path / "log" / f"{D}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in LOG if r["type"] == "snapshot") + "torn")
    (tmp_path / "runs.jsonl").write_text(json.dumps(
        {"at": "2026-12-10T07:20:00Z", "duration_s": 600, "repo": "code", "ticket": "a", "tokens": TOKENS}))
    (tmp_path / "settings.toml").write_text(f'agent_repos = ["/x/code/agent"]\nruns_log = "{tmp_path / "runs.jsonl"}"\n')
    outside.git_log = f"\x1e{D}\n\ntickets/a.md\n"
    burn = lambda *a: in_process(qs.main, "burn", "--settings", str(tmp_path / "settings.toml"), *a).stdout
    assert burn().splitlines() == [f"drain {D}: 11 points used, drain 8.0 (bound), max 3.0; 4.00 Mtok on 1 tickets",
                                   f"  {'code:a':<50}   1 runs    4.00 Mtok"]
    [row] = json.loads(burn("--json"))
    assert (row["account"], row["resets_at"], [t["ticket"] for t in row["tickets"]]) == ("alpha", RESET, ["a"])
