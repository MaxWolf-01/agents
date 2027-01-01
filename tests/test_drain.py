"""bin/drain: its loop with a stand-in job and a stand-in meter, killed among its items, and its decisions over simulated weeks.
Run: make test, or pytest on this file."""

import fcntl
import gc
import json
import os
import resource
import runpy
import select
import shlex
import signal
import subprocess
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import suppress
from pathlib import Path
from types import SimpleNamespace

import pytest
from check import ROOT_BIN, bin_module
from hypothesis import example, given, settings
from hypothesis import strategies as st

DRAIN = ROOT_BIN / "drain"
drain = bin_module("drain", where=ROOT_BIN)
BUDGET = "agy/gemini"

# Does the items 1 to `count`, the highest first, one a call: it claims one by a lock, waits for the gate, and writes the
# item to `paid`. An item in `bad` fails.
JOB = """
import fcntl, json, os, signal, sys
from pathlib import Path
here = Path(sys.argv[1])
paid = lambda: (here / "paid").read_text().split()
items = [str(i) for i in range(int((here / "count").read_text()), 0, -1)]
aside = json.loads(os.environ.get("DRAIN_ASIDE", "[]"))
if "--left" in sys.argv:
    print(json.dumps({"new": len(set(items) - set(paid())), "backfill": 0}))
    sys.exit()
for item in items:
    claim = open(here / f"claim-{item}", "w")
    try:
        fcntl.flock(claim, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        continue
    if item in paid() or item in aside:
        continue
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(os.write(os.open(here / "let-go", os.O_WRONLY | os.O_APPEND), b"x")))
    os.write(os.open(here / "claims", os.O_RDWR), f"{item} {os.getpid()} {os.getppid()}\\n".encode())
    said = json.dumps({"item": item, "title": f"item {item}"})
    if item in (here / "bad").read_text().split():
        print(said)
        sys.exit("it is bad")
    with open(here / "gate") as gate:
        fcntl.flock(gate, fcntl.LOCK_SH)
    with open(here / "paid", "a") as out:
        out.write(item + "\\n")
    print(said)
    sys.exit()
sys.exit(3)
"""
# Every item costs 2 points on top of the 10 used before.
METER = """
import json, sys, time
from pathlib import Path
used = 10 + 2 * len((Path(sys.argv[1]) / "paid").read_text().split())
week = {"used": used, "resets_at": time.time() + 2 * 86400, "five_hour": None}
print(json.dumps({budget: week for budget in sys.argv[2:]}))
"""
class Desk:
    """A drain of its own, with its job and meter, and the loops started on it."""

    def __init__(self, home: Path):
        self.home, self.loops = home, []
        for name, text in {"paid": "", "bad": "", "let-go": "", "count": "8", "gate": "", "job.py": JOB, "meter.py": METER}.items():
            (home / name).write_text(text)
        os.mkfifo(home / "claims")
        self.claims = open(os.open(home / "claims", os.O_RDWR), "rb", buffering=0)
        (home / "jobs").mkdir()
        (home / "jobs/stand-in.toml").write_text(
            f'command = "{sys.executable} {home}/job.py {home}"\nbudgets = ["{BUDGET}"]\n')
        self.env = {**os.environ, "DRAIN_DIR": str(home / "state"), "DRAIN_JOBS": str(home / "jobs"), "DRAIN_POLL": "0.3",
                    "DRAIN_METER": f"{sys.executable} {home}/meter.py {home}", "DRAIN_SETTLE": "0",
                    "DRAIN_TELL": "true", "DRAIN_ROOM": "true"}

    def drain(self, *args: str) -> str:
        return subprocess.run([sys.executable, DRAIN, *args], env=self.env, capture_output=True, text=True, check=True).stdout

    def start(self) -> subprocess.Popen:
        self.loops.append(subprocess.Popen([sys.executable, DRAIN, "run"], env=self.env))
        return self.loops[-1]

    def log(self) -> list[dict]:
        return [json.loads(line) for line in self.drain("log", "--json", "--every").splitlines()]

    def claim(self) -> tuple[str, int, int]:
        """The next item a command claimed, with the command's pid and its runner's."""
        assert select.select([self.claims], [], [], 120)[0], "within 120 s no command claimed an item"
        item, command, runner = self.claims.readline().split()
        return item.decode(), int(command), int(runner)

    def paid(self) -> Counter:
        return Counter((self.home / "paid").read_text().split())

    def until(self, holds, what: str) -> dict:
        """The first state, as `drain watch` tells of them, that `holds`."""
        watch = subprocess.Popen([sys.executable, DRAIN, "watch"], env=self.env, stdout=subprocess.PIPE, text=True)
        deadline = signal.signal(signal.SIGALRM, lambda *_: watch.send_signal(signal.SIGINT))
        signal.alarm(120)
        try:
            for line in watch.stdout:
                if holds(state := json.loads(line)):
                    return state
            raise AssertionError(f"within 120 s the drain never came to {what}:\n{self.drain('status')}\n{self.drain('log')}")
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, deadline)
            watch.send_signal(signal.SIGINT)
            watch.wait()
            watch.stdout.close()


@pytest.fixture
def desk(tmp_path: Path, awaited):
    desk = Desk(tmp_path)
    yield desk
    for loop in desk.loops:
        loop.terminate()
        loop.wait()
    desk.drain("stop")
    awaited(" _item ")
    desk.claims.close()


def running(n: int):
    return lambda state: len(state["budgets"][BUDGET]["items"]) == n


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_loop_killed_among_eight_items_and_started_again_finishes_each_once(desk: Desk) -> None:
    desk.drain("set", BUDGET, "--rate", "100000", "--until", "97")
    with (desk.home / "gate").open() as gate:
        (desk.home / "count").write_text("9")
        first = desk.start()
        # One item goes alone, to show what an item costs; the eight others then run at once.
        desk.until(lambda s: s["jobs"]["stand-in"]["done"] == 1, "the first item's end")
        fcntl.flock(gate, fcntl.LOCK_EX)
        desk.until(lambda s: len(s["budgets"][BUDGET]["items"]) + s["jobs"]["stand-in"]["done"] == 9, "eight items at once")
        first.kill()
        first.wait()
        # What runs item 3 dies too, its command with it; what runs item 2 dies and leaves its command to finish.
        claimed = {item: (command, runner) for item, command, runner in (desk.claim() for _ in range(9))}
        for pid in (claimed["3"][1], claimed["3"][0], claimed["2"][1]):
            os.kill(pid, signal.SIGKILL)
        desk.start()
        desk.until(lambda s: s["running"], "a second loop")
        fcntl.flock(gate, fcntl.LOCK_UN)
    state = desk.until(lambda s: running(0)(s) and sum(desk.paid().values()) >= 9, "nine items done")
    assert desk.paid() == Counter(str(i) for i in range(1, 10))
    assert state["aside"] == []
    ends = Counter(e["outcome"] for e in desk.log() if e["type"] == "end")
    # One more is lost where the kill fell between a start's line and its launch.
    assert ends["done"] == 8 and ends["lost"] in (2, 3)


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_pause_starts_nothing_more_and_a_stop_ends_what_runs_until_it_is_resumed(desk: Desk) -> None:
    with (desk.home / "gate").open() as gate:
        fcntl.flock(gate, fcntl.LOCK_EX)
        desk.drain("set", BUDGET, "--rate", "100000", "--until", "97")
        desk.start()
        desk.claim()
        desk.drain("stop", "--why", "a game")
        assert desk.paid() == Counter()
        desk.until(running(0), "nothing running")
        lines = desk.log()
        assert [e["outcome"] for e in lines if e["type"] == "end"] == ["stopped"]
        assert [e["why"] for e in lines if e["type"] == "limit" and e["to"]["paused"]] == ["a game"] * 3
        # A runner killed leaves its command going, which a stop ends all the same.
        desk.drain("resume")
        os.kill(desk.claim()[2], signal.SIGKILL)
        desk.drain("stop")
        desk.until(running(0), "nothing running again")
        assert (desk.home / "let-go").read_text() == "xx", "each command stopped let go of its item"
        desk.drain("resume")
    state = desk.until(lambda s: running(0)(s) and s["jobs"]["stand-in"]["done"] == 8, "eight items done")
    assert desk.paid() == Counter("12345678") and state["aside"] == []


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_stop_that_reaches_a_runner_as_it_starts_is_in_the_log(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRAIN_DIR", str(desk.home / "state"))
    monkeypatch.setattr(drain, "DIR", desk.home / "state")
    monkeypatch.setattr(drain, "LOG", desk.home / "state/log.jsonl")
    (drain.DIR / "runs").mkdir(parents=True)
    put("start", run="a", budget=BUDGET, job="stand-in", entry=None)
    drain.launch("a", drain.Job("stand-in", (sys.executable, f"{desk.home}/job.py", str(desk.home)), (BUDGET,)), BUDGET, [])
    drain.end("a")
    drain.released("a")
    assert [e["outcome"] for e in desk.log() if e["type"] == "end"] == ["stopped"] and desk.paid() == Counter()


@pytest.mark.full_path
@pytest.mark.starts_process
@pytest.mark.parametrize("does", ["fills its stderr", "closes its stdout and stays"])
def test_no_command_the_loop_asks_holds_it_up(desk: Desk, does: str) -> None:
    os.mkfifo(desk.home / "stay")
    meter = desk.home / "meter.py"
    meter.write_text({
        "fills its stderr": 'import sys\nif "claude/personal" in sys.argv: sys.exit("x" * 200_000 + "signed out")\n',
        "closes its stdout and stays": 'import os, sys\nif "claude/personal" in sys.argv: os.close(1); open(sys.argv[1] + "/stay").read(); os._exit(1)\n',
    }[does] + METER)
    desk.drain("set", BUDGET, "--rate", "100000", "--until", "97")
    # What the command that stays reads: it goes once the last writer, this one, has.
    with open(os.open(desk.home / "stay", os.O_RDWR), "w"):
        desk.start()
        desk.until(lambda s: s["jobs"]["stand-in"]["done"] == 8, "eight items done")
        if does == "fills its stderr":
            desk.until(lambda s: (s["budgets"]["claude/personal"]["error"] or "").endswith("signed out"), "the meter's error")


WEEK = 7 * 86400.0


class Week:
    """A budget's week run forward by a stand-in clock: an item of each job costs its points and lasts its seconds, its
    points are used evenly while it runs, and max uses `his` points an hour beside them. The meter says nothing in
    `silent` and takes `lag` seconds to answer, and an item started in `offline` finds no connection when it is done and
    costs nothing. `before` points were used when it begins, and where `five` is given, so many fill a five-hour window."""

    def __init__(self, rate: float, until: float, costs: dict[str, tuple[float, float]], his: float = 0,
                 silent: tuple[float, float] = (0, 0), offline: tuple[float, float] = (0, 0), lag: float = 0,
                 before: float = 0, five: float | None = None):
        self.state, self.jobs = drain.State(), {name: drain.Job(name, ("x",), (BUDGET,)) for name in costs}
        self.now, self.costs, self.his, self.silent, self.offline = 1000.0, costs, his, silent, offline
        self.lag, self.asked = lag, None  # the reading the meter has yet to give
        self.gone: set[str] = set()
        self.before, self.five, self.window = before, five, (self.now, before)  # when the five-hour window began, and what was used by then
        self.starts: list[tuple[str, float]] = []
        off = {"rate": 0.0, "until": 100.0, "paused": False, "every_week": False}
        self.fold("limit", budget=BUDGET, **{"from": off, "to": {**off, "rate": rate, "until": until}})

    def fold(self, kind: str, **fields: object) -> None:
        self.state.fold({"at": self.now, "who": "loop", "type": kind, "why": "", **fields})

    def used(self) -> float:
        return self.before + self.his * (self.now - 1000) / 3600 + sum(
            self.costs[job][0] * min((self.now - at) / self.costs[job][1], 1) for job, at in self.starts)

    def five_hour(self) -> dict | None:
        if self.five is None:
            return None
        if self.now >= self.window[0] + 5 * 3600:
            self.window = (self.now, self.used())
        return {"used": (self.used() - self.window[1]) / self.five * 100, "resets_at": self.window[0] + 5 * 3600}

    def points(self, since: float = 0, until: float = float("inf")) -> float:
        """What the items started in a time cost once they have ended."""
        return sum(self.costs[job][0] for job, at in self.starts if since <= at < until)

    def step(self) -> bool:
        """Ten seconds on: whether an item started."""
        self.now += 10
        for run in [r for r in self.state.runs.values() if self.now - r.since >= self.costs[r.job][1]]:
            self.fold("end", run=run.run, outcome="offline" if run.run in self.gone else "done", item=run.run)
        if self.now % 120 == 0 and not self.silent[0] <= self.now <= self.silent[1]:
            self.asked = {"read_at": self.now, "budgets": {BUDGET: {"used": self.used(), "resets_at": WEEK, "five_hour": self.five_hour()}}}
        if self.asked and self.now >= self.asked["read_at"] + self.lag:
            self.fold("reading", **self.asked)
            self.asked = None
        if not isinstance(found := drain.decide(self.state, self.jobs, BUDGET, self.now), drain.Start):
            return False
        self.fold("start", run=str(self.now), budget=BUDGET, job=found.job, entry=found.entry)
        if self.offline[0] <= self.now <= self.offline[1]:
            self.gone.add(str(self.now))
            return False
        self.starts.append((found.job, self.now))
        return True


COSTS = st.tuples(st.floats(0.05, 1), st.floats(30, 1500))
SPANS = st.tuples(st.floats(1000, 10000), st.floats(0, 10000)).map(lambda a: (a[0], a[0] + a[1]))


@settings(max_examples=25, deadline=None)
@given(rate=st.floats(0.5, 200), until=st.floats(5, 100), cost=COSTS, his=st.floats(0, 5), silent=SPANS, offline=SPANS, lag=st.floats(0, 110))
@example(rate=28, until=11, cost=(1, 409), his=0, silent=(1000, 1000), offline=(1081, 1850), lag=0)  # items that stall
def test_no_start_takes_the_week_past_its_cap_or_the_rate_or_goes_without_a_fresh_reading(rate, until, cost, his, silent, offline, lag) -> None:
    week = Week(rate, until, {"stand-in": cost}, his, silent, offline, lag)
    for _ in range(2500):
        if not week.step():
            continue
        # The one thing the reading cannot hold is what max has used in the minutes since.
        assert his * (week.now - 1000) / 3600 + week.points() <= until + his * 900 / 3600 + 1e-6
        assert week.now - week.state.readings[BUDGET]["at"] < 900
        assert len(week.state.runs) <= 12
        since = week.starts[1][1] if len(week.starts) > 1 else week.now
        # The points of what started since the second item, the last aside, are what the rate gave in that time. One that
        # will find no connection reads as cheap until it ends, which is worth less than two.
        slack = 2 * cost[0] if week.gone else 0
        assert week.points(since, week.now) <= rate * (week.now - since) / 3600 * 1.02 + slack + 1e-6


@settings(max_examples=15, deadline=None)
@given(rate=st.floats(2, 60), one=COSTS, other=COSTS, turns=st.lists(st.integers(1, 40), min_size=2, max_size=6))
def test_two_jobs_that_cost_unlike_amounts_keep_to_the_rate_together(rate, one, other, turns) -> None:
    week = Week(rate, 100, {"one": one, "other": other})
    plan = [{"job": ("one", "other")[i % 2], "items": n} for i, n in enumerate(turns)] + [{"job": "one", "items": None}]
    week.fold("plan", **{"from": None, "to": {BUDGET: plan}})
    for _ in range(1500):
        week.step()
    # An hour may hold beside its rate the item at each end of it, and what the readings had yet to tell apart.
    for _, at in week.starts:
        assert week.points(at, at + 3600) <= rate * 1.1 + 2


def test_a_week_at_half_a_day_before_its_reset_ends_above_90_inside_the_five_hour_limit() -> None:
    # What Gemini showed on 2026-12-26: a review of a long file is about 0.4 points in 15 minutes, and a five-hour window holds a quarter of the week.
    week = Week(1000, 97, {"reviews": (0.4, 900)}, before=50, five=25)
    for _ in range(8640):
        week.step()
        assert week.five_hour()["used"] < 100
    assert 90 < week.used() <= 97


class Weeks:
    """The budget over whole weeks run forward by a stand-in clock, its log a list: the loop's own functions say when the meter is
    asked and what starts. max uses `his` points an hour in the first two days of a week, an item is `cost` points in
    `lasts` seconds, and the meter fails while `fails` holds of the hours since the start."""

    def __init__(self, cost: float, his: float, lasts: float = 900, fails: Callable[[float], bool] = lambda hours: False):
        self.log, self.state, self.now, self.asked = [], drain.State(), 0.0, float("-inf")
        self.jobs = {"reviews": drain.Job("reviews", ("x",), (BUDGET,))}
        self.cost, self.his, self.lasts, self.fails = cost, his, lasts, fails
        self.used, self.ended, self.rates = 0.0, [], []

    def append(self, kind: str, who: str, why: str = "", **fields: object) -> None:
        self.log.append({"at": self.now, "who": who, "type": kind, "why": why, **fields})
        self.state.fold(self.log[-1])

    def restart(self) -> None:
        """A loop started again has what the log gives it, and asks the meter at once."""
        self.state, self.asked = drain.State(), float("-inf")
        for event in self.log:
            self.state.fold(event)

    def run(self, hours: float) -> None:
        for _ in range(int(hours * 60)):
            self.step()

    def step(self) -> None:
        self.now += 60
        self.used += self.cost * len(self.state.runs) * 60 / self.lasts + (self.his / 60 if self.now % WEEK < 2 * 86400 else 0)
        if self.now % WEEK == 0:
            self.ended.append(self.used)
            self.used = 0.0
        for run in [r.run for r in self.state.runs.values() if self.now - r.since >= self.lasts]:
            self.append("end", "loop", run=run, outcome="done", item=run)
        drain.expire(self, self.now)
        if drain.Loop.reading_due(self.state, BUDGET, self.asked, self.now) <= self.now:
            self.asked = self.now
            week = {"used": self.used, "resets_at": (self.now // WEEK + 1) * WEEK + self.now % 7, "five_hour": None}
            self.append("reading", "loop", read_at=self.now, budgets={BUDGET: {"error": "signed out"} if self.fails(self.now / 3600) else week})
        drain.use_up(self, self.now)
        if isinstance(found := drain.decide(self.state, self.jobs, BUDGET, self.now), drain.Start):
            self.append("start", "loop", run=str(self.now), budget=BUDGET, job=found.job, entry=found.entry)
        if rate := drain.by_itself(self.state, BUDGET, self.now)["rate"]:
            self.rates.append((self.now / 3600, rate))

    def starts(self) -> list[float]:
        """The hours at which items started."""
        return [e["at"] / 3600 for e in self.log if e["type"] == "start"]


@pytest.mark.parametrize(("cost", "dearer", "hour"), [(0.4, 0.4, 0), (4, 4, 0), (0.4, 1.6, 150), (0.4, 1.6, 166)],
                         ids=["runs of 0.4 points", "a first run four times as dear as counted", "dearer from hour 150 on", "dearer in the last two hours"])
def test_a_week_that_would_lapse_starts_by_itself_a_day_before_and_ends_just_below_its_cap(cost: float, dearer: float, hour: float) -> None:
    week = Weeks(cost, his=0.3)
    week.run(hour)
    week.cost = dearer
    week.run(168 - hour)
    starts = week.starts()
    assert 144 <= starts[0] < 144.1
    assert 97 - 1.5 * dearer - 0.5 < week.ended[0] <= 97
    assert week.rates[0][1] == pytest.approx((97 - 14.4) / 24, abs=0.01)


def test_the_rate_of_a_lapsing_week_rises_with_what_is_behind() -> None:
    # The meter fails for six hours: what was to run in them is spread over the 12 that are left.
    week = Weeks(0.4, his=0, fails=lambda hours: 150 < hours < 156)
    week.run(168)
    at = lambda hour: next(rate for hours, rate in week.rates if hours >= hour)
    assert at(149) == pytest.approx(97 / 24, rel=0.1)
    assert at(156.1) == pytest.approx((97 - 6 * 97 / 24) / 12, rel=0.1)
    assert not [h for h in week.starts() if 150.3 < h < 156] and 96 < week.ended[0] <= 97


@pytest.mark.parametrize(("his", "fails"), [(0.45, lambda hours: False), (0.3, lambda hours: hours > 143), (0.3, lambda hours: hours > 143.95)],
                         ids=["78.4 % left", "a meter that fails from the hour before", "a meter that fails minutes after it answered"])
def test_a_week_that_does_not_meet_the_rule_or_is_not_read_starts_nothing(his: float, fails: Callable[[float], bool]) -> None:
    week = Weeks(0.4, his, fails=fails)
    week.run(143.9)
    week.restart()  # which has the meter read a few minutes before the last day
    week.run(24.1)
    assert week.starts() == [] and not week.state.lapsing and week.ended == [pytest.approx(48 * his)]


def test_a_cap_ends_with_its_week_and_a_plan_that_has_run_out_leaves_the_jobs_to_the_next_lapsing_week() -> None:
    weeks = Weeks(1.6, his=0.3)
    drain.limit(weeks, BUDGET, "max", "", rate=1.0, until=16.0, by_hand=True)
    weeks.append("plan", "hypervisor", **{"from": None, "to": {BUDGET: [{"job": "reviews", "items": 1}]}})
    weeks.run(2 * 168)
    assert weeks.ended[0] <= 16.001 and 93 < weeks.ended[1] <= 97


def test_lapsing_weeks_are_used_up_one_after_another_through_restarts_with_nobody_touching_it() -> None:
    weeks = Weeks(0.4, his=0.3)
    for hours in [*[50] * 10, 4]:
        weeks.run(hours)
        weeks.restart()
    assert len(weeks.ended) == 3 and all(95.5 < used <= 97 for used in weeks.ended)
    assert all(h % 168 >= 144 for h in weeks.starts())
    assert sum(e["type"] == "lapse" for e in weeks.log) == 3 and not [e for e in weeks.log if e["type"] == "limit"]


class Past:
    """What the log says of one job on one budget, each line at a second of its own."""

    def __init__(self, rate: float, resets_at: float = WEEK):
        self.state, self.jobs, self.resets_at = drain.State(), {"videos": drain.Job("videos", ("x",), (BUDGET,))}, resets_at
        off = drain.asdict(drain.Limits())
        self.fold(0, "limit", budget=BUDGET, **{"from": off, "to": {**off, "rate": rate}})

    def fold(self, at: float, kind: str, **fields: object) -> None:
        self.state.fold({"at": at, "who": "loop", "type": kind, "why": "", **fields})

    def start(self, at: float, run: str) -> None:
        self.fold(at, "start", run=run, budget=BUDGET, job="videos", entry=None)

    def done(self, at: float, run: str) -> None:
        self.fold(at, "end", run=run, outcome="done", item=run)

    def read(self, asked: float, used: float, said: float | None = None) -> None:
        self.fold(said or asked, "reading", read_at=asked, budgets={BUDGET: {"used": used, "resets_at": self.resets_at, "five_hour": None}})

    def decide(self, now: float):
        return drain.decide(self.state, self.jobs, BUDGET, now)


def test_an_item_that_ends_while_the_meter_is_asked_costs_what_it_used() -> None:
    past = Past(rate=8)
    past.read(0, used=10)
    past.start(10, "first")
    past.done(105, "first")
    past.read(100, used=18, said=110)
    past.read(125, used=18)
    due = past.decide(130)
    assert isinstance(due, drain.Wait) and due.until >= 10 + 3600, "8 points are an hour of the rate"


def test_an_item_that_stalls_makes_the_next_no_cheaper() -> None:
    past = Past(rate=10)
    past.read(0, used=10)
    past.start(0, "first")
    past.done(120, "first")
    past.read(120, used=12)
    past.start(1000, "stalled")
    for at in range(1000, 1700, 120):
        past.read(at, used=12)
    due = past.decide(1700)
    assert isinstance(due, drain.Wait) and due.until >= 1000 + 720, "2 points are 12 minutes of the rate"


def test_an_item_of_the_week_before_does_not_read_as_free() -> None:
    past = Past(rate=1000, resets_at=5000)
    past.read(880, used=5)
    past.start(890, "old week")
    past.done(990, "old week")
    past.resets_at = 1000 + WEEK
    past.read(1000, used=5)
    past.start(1010, "new week")
    assert past.decide(1100).why == "the first item of videos shows what one costs"


def test_an_item_that_ends_just_after_the_reset_does_not_read_as_free() -> None:
    past = Past(rate=8, resets_at=1000)
    past.read(880, used=82)
    past.start(890, "over the reset")  # it used its points by 990, and then writes its result
    past.resets_at = 1000 + WEEK
    past.read(1000, used=0)
    past.done(1005, "over the reset")
    past.read(1120, used=0)
    past.start(1130, "next")
    assert past.decide(1200).why == "the first item of videos shows what one costs"


def test_from_a_pause_on_nothing_starts_and_from_a_resume_on_it_goes_on() -> None:
    week = Week(50, 100, {"stand-in": (0.5, 60)})
    on, count = week.state.limits[BUDGET], []
    for paused in (False, True, False):
        week.fold("limit", budget=BUDGET, **{"from": drain.asdict(on), "to": {**drain.asdict(on), "paused": paused}})
        count.append(sum(week.step() for _ in range(200)))
    assert count[0] > 0 and count[1] == 0 and count[2] > 0


def test_a_limit_ends_with_its_week_unless_it_was_set_for_every_week(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(drain, "DIR", tmp_path)
    monkeypatch.setattr(drain, "LOG", tmp_path / "log.jsonl")
    log = drain.Log()
    with log:
        drain.limit(log, "agy/gemini", "max", "", rate=25.0)
        drain.limit(log, "agy/3p", "max", "", rate=5.0, every_week=True)
        now = log.state.set_at["agy/3p"]
        week = {"used": 90, "resets_at": now + 60, "five_hour": None}
        log.append("reading", "loop", read_at=now, budgets={"agy/gemini": week, "agy/3p": week})
        drain.expire(log, now + 59)
        assert log.state.limits["agy/gemini"].rate == 25
        drain.expire(log, now + 60)
    assert [log.state.limits[b].rate for b in ("agy/gemini", "agy/3p")] == [0, 5]
    assert drain.decide(log.state, {}, "agy/3p", now + 60).why.startswith("the week has reset")


@pytest.mark.parametrize(("again", "rate"), [({"lapse_hours": 12.0}, 0), ({"lapse_hours": 24.0}, 0), ({"rate": 25.0}, 25), ({"rate": 25.0, "lapse_hours": 6.0}, 25)],
                         ids=["when it lapses", "when it lapses, as it was", "the same limit", "the same limit, and when it lapses"])
def test_only_a_limit_set_again_after_the_reset_holds_in_the_new_week(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, again: dict, rate: float) -> None:
    monkeypatch.setattr(drain, "DIR", tmp_path)
    monkeypatch.setattr(drain, "LOG", tmp_path / "log.jsonl")
    now = time.time()
    with drain.Log() as log:
        monkeypatch.setattr(time, "time", lambda: now)
        drain.limit(log, BUDGET, "max", "", rate=25.0)
        log.append("reading", "loop", read_at=now, budgets={BUDGET: {"used": 90, "resets_at": now + 60, "five_hour": None}})
        monkeypatch.setattr(time, "time", lambda: now + 90)
        drain.limit(log, BUDGET, "max", "", **again)
        drain.expire(log, now + 100)
        assert log.state.limits[BUDGET].rate == rate


@pytest.mark.parametrize(("back", "used", "rate"), [(9 * 86400, 30, 0), (9 * 86400, 0, 0), (2 * 86400, 50, 25)],
                         ids=["a week later", "a week later, with nothing used yet", "in the same week"])
def test_a_limit_set_while_no_loop_ran_ends_with_its_week_all_the_same(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, back: float, used: float, rate: float) -> None:
    monkeypatch.setattr(drain, "DIR", tmp_path)
    monkeypatch.setattr(drain, "LOG", tmp_path / "log.jsonl")
    with drain.Log() as log:
        now = time.time()
        log.append("reading", "loop", read_at=now - 3 * 86400, budgets={BUDGET: {"used": 90, "resets_at": now - 86400, "five_hour": None}})
        drain.limit(log, BUDGET, "max", "", rate=25.0)
        reset = now + 6 * 86400 + (WEEK if back > 6 * 86400 else 0) if used else None  # agy names none before the first use
        drain.expire(log, now + back, {BUDGET: {"used": used, "resets_at": reset, "five_hour": None}})
        assert log.state.limits[BUDGET].rate == rate


# --- one process, a log of its own


@pytest.fixture
def own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys):
    """Runs the command line in this process on a log and jobs of its own; `own.says` gives what it printed, `own.refuses`
    why it refused, `own.job` files a job."""
    monkeypatch.setattr(drain, "DIR", tmp_path / "state")
    monkeypatch.setattr(drain, "LOG", tmp_path / "state/log.jsonl")
    monkeypatch.setattr(drain, "JOBS", tmp_path / "jobs")
    monkeypatch.setattr(drain, "HOST_FILE", tmp_path / "host")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(drain.leading, "DIR", tmp_path / "lead")
    monkeypatch.setenv("MACHINES_FILE", str(tmp_path / "machines.json"))
    for name in ("DRAIN_HOST", "DRAIN_DIR"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "jobs").mkdir()

    def says(*args: str) -> str:
        monkeypatch.setattr(sys, "argv", ["drain", *args])
        drain.main()
        return capsys.readouterr().out

    def refuses(*args: str) -> str:
        with pytest.raises(SystemExit):
            says(*args)
        return capsys.readouterr().err

    def job(name: str, text: str) -> None:
        (tmp_path / "jobs" / f"{name}.toml").write_text(text)

    return SimpleNamespace(says=says, refuses=refuses, job=job, monkeypatch=monkeypatch, home=tmp_path)


VIDEOS = f'command = "true"\nbudgets = ["{BUDGET}", "claude/personal"]\n'


def put(kind: str, **fields: object) -> None:
    with drain.Log() as log:
        log.append(kind, "loop", **fields)


def read(used: float, five_hour: dict | None = None, resets_in: float = 3600.0, budget: str = BUDGET) -> None:
    now = drain.time.time()
    put("reading", read_at=now, budgets={budget: {"used": used, "resets_at": now + resets_in, "five_hour": five_hour}})


def says_of(own, budget: str = BUDGET) -> str:
    return json.loads(own.says("status", "--json"))["budgets"][budget]["says"]


def test_every_change_is_a_line_that_says_who_changed_what_and_why(own) -> None:
    own.job("videos", VIDEOS)
    own.says("set", BUDGET, "--rate", "25", "--until", "60", "--who", "max", "--why", "a day off")
    own.says("prompt", "mostly videos", "--who", "max")
    own.says("plan", json.dumps({BUDGET: [{"job": "videos", "items": 4}]}), "--who", "hypervisor", "--why", "he said videos")
    read(9)
    lines = [line.split(" ", 2)[2] for line in own.says("log").splitlines()]
    assert lines == [f"max limit budget={BUDGET} rate=0.0 -> 25.0 until=100.0 -> 60.0 (a day off)",
                     'max prompt "" -> "mostly videos"',
                     f'hypervisor plan null -> {{"{BUDGET}": [{{"job": "videos", "items": 4}}]}} (he said videos)']
    assert own.says("prompt") == "mostly videos\n"
    assert json.loads(own.says("log", "--json", "--every").splitlines()[-1])["type"] == "reading"
    own.says("plan", "null")
    assert own.says("plan") == "null\n"


@pytest.mark.parametrize(("args", "why"), [
    (("set", "agy/gemma", "--rate", "1"), "no budget agy/gemma; the budgets are claude/personal, agy/gemini, agy/3p"),
    (("set", BUDGET, "--rate", "-1"), "--rate is 0 or more"),
    (("set", BUDGET, "--until", "101"), "--until is from 0 to 100"),
    (("set", BUDGET, "--lapse-left", "101"), "--lapse-left is from 0 to 100"),
    (("set", BUDGET, "--lapse-hours", "169"), "--lapse-hours is from 0 to 168"),
    (("set", "claude/personal", "--lapse-left", "50"), "claude/personal never starts by itself; agy/gemini and agy/3p do"),
    (("set", BUDGET, "--every-week", "--this-week"), "--every-week or --this-week"),
    (("plan", "[1]"), "a plan is {budget:"),
    (("plan", f'{{"{BUDGET}": [{{"job": "films"}}]}}'), "no job films; the jobs are videos"),
    (("plan", '{"agy/3p": [{"job": "videos"}]}'), f"videos may not run on agy/3p, only on {BUDGET}, claude/personal"),
    (("plan", f'{{"{BUDGET}": [{{"job": "videos", "items": 0}}]}}'), "items of videos is a whole number from 1, or null"),
])
def test_what_names_no_budget_job_or_amount_is_refused_and_changes_nothing(own, args: tuple, why: str) -> None:
    own.job("videos", VIDEOS)
    assert why in own.refuses(*args)
    assert own.says("log") == ""


def test_a_budget_says_what_keeps_it_from_starting(own) -> None:
    own.job("videos", VIDEOS)
    assert says_of(own) == "off: its rate is 0"
    own.says("set", BUDGET, "--rate", "10", "--until", "50")
    put("reading", read_at=0, budgets={BUDGET: {"error": "signed out"}})
    assert says_of(own) == "no reading of the week in the last 15 minutes: signed out"
    read(20, {"used": 85, "resets_at": drain.time.time() + 60})
    assert says_of(own) == "85 % of the 5-hour limit is used"
    read(20, {"used": 85, "resets_at": drain.time.time() - 1})
    assert says_of(own) == "videos is next"
    put("start", run="a", budget=BUDGET, job="videos", entry=None)
    put("end", run="a", outcome="offline", item=None, title=None, error="no route")
    assert says_of(own) == "the connection was gone"
    read(50)
    assert says_of(own) == "at its cap: 50.0 of 50 points are used"
    for _ in range(2):
        own.says("pause", BUDGET, "--who", "max")
    assert says_of(own) == "paused" and says_of(own, "agy/3p") == "off: its rate is 0"
    assert own.says("log").count("paused=False -> True") == 1
    assert f"loop start run=a budget={BUDGET} job=videos" in own.says("log")


def test_a_budget_says_whether_it_starts_by_itself_and_when_and_on_whose_word(own) -> None:
    own.job("videos", VIDEOS)
    now = 1_800_000_000.0
    own.monkeypatch.setattr(drain, "time", SimpleNamespace(time=lambda: now, strftime=time.strftime, localtime=time.localtime))
    at = lambda hours: time.strftime("%a %H:%M", time.localtime(now + hours * 3600))
    says = lambda budget=BUDGET: json.loads(own.says("status", "--json"))["budgets"][budget]["by_itself"]["says"]
    rule = "more than 80 % left in the last 24 h before the reset, by max's word of 2026-12-30"
    assert says("claude/personal").startswith("never starts by itself, by an agent's call of 2026-12-30")
    assert says() == f"starts by itself with {rule}; no reading gives the reset yet"
    read(15, resets_in=60 * 3600)
    assert says() == f"starts by itself {at(36)}, if there is {rule}; 85.0 % is left now"
    read(22.4, resets_in=60 * 3600)
    assert says() == f"does not start by itself this week, with 77.6 % left: it takes {rule}"
    assert "more than 75 % left in the last 36 h before the reset, by ann's word of 20" in own.says(
        "set", BUDGET, "--lapse-left", "75", "--lapse-hours", "36", "--who", "ann")
    own.says("set", BUDGET, "--lapse-hours", "30", "--who", "bob")
    assert "more than 75 % left, by ann's word of 2027-01-15" in says() and "in the last 30 h before the reset, by bob's word of" in says()
    own.says("set", BUDGET, "--lapse-hours", "36", "--who", "bob")
    read(22.4, resets_in=36 * 3600 - 60)
    assert says().startswith("starts by itself with its next reading: it takes more than 75 % left")
    put("lapse", budget=BUDGET, used=22.4, resets_at=drain.time.time() + 36 * 3600 - 60)
    read(61, resets_in=12 * 3600)
    assert says().startswith("started by itself ") and "with 77.6 % left then" in says() and says_of(own) == "videos is next"
    assert "3 points an hour by itself until 97\n" in own.says("status")
    own.says("set", BUDGET, "--until", "85")
    assert "2 points an hour by itself until 85\n" in own.says("status")
    own.says("pause", BUDGET)
    assert says() == "does not start by itself while it is paused" and says_of(own) == "paused"


@pytest.mark.parametrize("rate", ["0", "2"])
def test_a_rate_set_by_hand_goes_before_the_one_of_a_lapsing_week_until_the_reset(own, rate: str) -> None:
    own.job("videos", VIDEOS)
    read(10)
    put("lapse", budget=BUDGET, used=10, resets_at=drain.time.time() + 3600)
    assert says_of(own) == "videos is next"
    own.says("set", BUDGET, "--rate", rate, "--who", "max")
    said = own.says("status")
    assert f"does not start by itself this week: its rate is {rate} by max's word of 20" in said and f"; {rate} points an hour until 100\n" in said
    assert says_of(own) == ("off: its rate is 0" if rate == "0" else "videos is next")
    with drain.Log() as log:
        drain.expire(log, drain.time.time() + 3601)
        assert log.state.limits[BUDGET] == drain.Limits()


def test_a_rate_of_0_for_every_week_keeps_a_budget_from_starting_by_itself_over_its_resets(own) -> None:
    read(10)
    own.says("set", BUDGET, "--rate", "0", "--every-week", "--who", "max")
    assert "rate=0 by hand, so its week does not start by itself" in own.says("log")
    with drain.Log() as log:
        drain.expire(log, drain.time.time() + 3601)
    read(10)
    assert "does not start by itself while that stands: its rate is 0 by max's word of 20" in own.says("status")


def test_a_plan_is_worked_through_in_its_order_and_a_job_without_one_runs_on_the_budget_it_prefers(own) -> None:
    own.job("pictures", VIDEOS)
    own.job("videos", VIDEOS)
    for budget in (BUDGET, "claude/personal"):
        own.says("set", budget, "--rate", "1000000", "--until", "90")
        read(20, budget=budget)
    own.says("set", BUDGET, "--every-week")
    own.says("set", BUDGET, "--until", "80")
    assert json.loads(own.says("status", "--json"))["budgets"][BUDGET]["every_week"] is True
    own.says("set", BUDGET, "--this-week")
    assert json.loads(own.says("status", "--json"))["budgets"][BUDGET]["every_week"] is False
    assert (says_of(own), says_of(own, "claude/personal")) == ("pictures is next", "nothing is left to do")
    put("left", job="pictures", budget=BUDGET, new=0, backfill=0)
    assert (says_of(own), says_of(own, "claude/personal")) == ("videos is next", "pictures is next")
    put("start", run="before", budget=BUDGET, job="videos", entry=None)
    own.says("plan", json.dumps({BUDGET: [{"job": "videos", "items": 1}, {"job": "pictures"}]}))
    put("end", run="before", outcome="done", item="0", title="none", error=None)
    put("start", run="a", budget=BUDGET, job="videos", entry=0)
    put("end", run="a", outcome="done", item="1", title="one", error=None)
    put("retry", job="pictures", item=None)
    assert says_of(own) == "pictures is next"


def test_a_job_whose_items_all_fail_is_set_aside_itself_and_a_retry_takes_it_back(own) -> None:
    own.job("videos", VIDEOS)
    own.says("set", BUDGET, "--rate", "1000000", "--until", "90")
    read(20)
    for i in range(15):
        put("start", run=str(i), budget=BUDGET, job="videos", entry=None)
        put("end", run=str(i), outcome="failed", item=str(i // 3), title=None, error="signed out")
    read(20)
    assert says_of(own) == "nothing is left to do"
    said = own.says("status")
    assert "set aside: 5 items in a row were set aside, the last for: signed out" in said and "set aside: videos 4: signed out" in said
    own.says("retry", "videos")
    assert says_of(own) == "videos is next"


def test_the_status_reads_as_a_page_of_what_there_is(own) -> None:
    own.job("videos", VIDEOS)
    own.job("broken", 'budgets = []\n')
    own.says("set", BUDGET, "--rate", "10", "--until", "50", "--every-week")
    own.says("plan", json.dumps({BUDGET: [{"job": "videos"}]}))
    own.job("videos", 'command = "true"\nbudgets = ["claude/personal"]\n')
    read(20)
    read(23)
    put("reading", read_at=0, budgets={BUDGET: {"error": "signed out"}})
    put("left", job="videos", budget="claude/personal", new=2, backfill=7)
    put("start", run="a", budget=BUDGET, job="videos", entry=0)
    put("untold", error="no hv here")
    said = own.says()
    for line in ("the loop does not run: `drain run` starts it", "10 points an hour until 50 every week", "3.0 points in the last hour",
                 "the last reading failed: signed out", "claude/personal: 2 new, 7 older left", "the hypervisor could not be told: no hv here",
                 f"the plan names videos on {BUDGET}, which no job file allows", "broken.toml: budgets are claude/personal", "  videos since "):
        assert line in said


@pytest.mark.parametrize(("text", "why"), [
    ('command = "x"', "it lacks 'budgets'"), ('command = ""\nbudgets = ["agy/3p"]', "its command is empty"),
    ('command = "x"\nbudgets = ["agy/3p"]\nminute = 3', "no field of a job: minute"), ("command", "="),
    ('command = "x"\nbudgets = ["here"]', "not ['here']"),
    *((f'command = "x"\nbudgets = ["agy/3p"]\nminutes = {minutes}', why) for minutes, why in (
        ("inf", "not inf"), ("nan", "not nan"), ("-5", "not -5"), ("0", "not 0"), ("1" + "0" * 400, "too large"))),
    ('command = "x"\nbudgets = ["agy/3p"]\npoints = 0', "points is above 0 and at most 100, not 0"),
    ('command = "x"\nbudgets = ["agy/3p"]\ndue = 1', "due is true or false, not 1"),
])
def test_a_job_file_that_is_none_is_named_with_why(own, text: str, why: str) -> None:
    own.job("x", text)
    [error] = json.loads(own.says("status", "--json"))["errors"]
    assert "x.toml: " in error and why in error


def test_a_line_a_power_loss_cut_off_takes_no_other_with_it(own) -> None:
    own.says("prompt", "first")
    with drain.LOG.open("a") as log:
        log.write('{"at": 1, "who": "max", "ty')
    assert own.says("prompt") == "first\n"
    own.says("prompt", "second")
    assert own.says("prompt") == "second\n" and len(own.says("log").splitlines()) == 2


def test_a_line_the_disk_took_a_part_of_is_finished_or_an_error(own) -> None:
    write = os.write
    own.monkeypatch.setattr(os, "write", lambda fd, line: write(fd, line[:40]))
    own.says("prompt", "mostly videos")
    assert own.says("prompt") == "mostly videos\n"
    parts = iter([40])

    def full(fd: int, line: bytes) -> int:
        if not (part := next(parts, 0)):
            raise OSError(28, "No space left on device")
        return write(fd, line[:part])

    own.monkeypatch.setattr(os, "write", full)
    with pytest.raises(OSError, match="No space left"):
        own.says("prompt", "none of it")
    own.monkeypatch.setattr(os, "write", write)
    own.says("prompt", "papers")
    assert own.says("prompt") == "papers\n"


def test_the_meter_reads_each_budget_through_its_base_harness_and_a_claude_week_no_login_reads_by_its_setup_token(own) -> None:
    sys.path.insert(0, str(drain.REPO / "mx/adapters"))
    import base_harness

    limit = lambda window, used, models="": base_harness.Limit("x", window, 1, used, 5.0, models)
    spender = drain.quota_spender()
    said = {"personal": {"used": 40.0, "resets_at": 9.0}}

    def claude(week_of) -> list:
        week = week_of("personal")
        return [base_harness.Plan("personal", limits=(base_harness.Limit("x", "week", 1, week["used"], week["resets_at"]),))
                if week else base_harness.Plan("personal", error="token expired")]

    def agy(week_of) -> list:
        return [base_harness.Plan("gemini", limits=(limit("week", 12), limit("week", 99, "one"), limit("5h", 3))), base_harness.Plan("3p", error="off")]

    own.monkeypatch.setattr(base_harness, "implementing", lambda operation: [SimpleNamespace(name="claude", plans=claude), SimpleNamespace(name="agy", plans=agy)])
    spender.account_token = lambda account: account
    spender.read_week = lambda token: said[token]
    own.monkeypatch.setattr(drain, "quota_spender", lambda: spender)
    assert json.loads(own.says("meter", BUDGET, "agy/3p")) == {
        BUDGET: {"used": 12, "resets_at": 5.0, "five_hour": {"used": 3, "resets_at": 5.0}}, "agy/3p": {"error": "off"}}
    assert json.loads(own.says("meter", "claude/personal")) == {"claude/personal": {"used": 40.0, "resets_at": 9.0, "five_hour": None}}
    kept = [json.loads(line) for line in (own.home / "mx/plan-use.jsonl").read_text().splitlines()]
    assert [(k["plan"], k["window"], k["used"]) for k in kept] == [("agy/gemini", "week", 12), ("agy/gemini", "5h", 3), ("claude/personal", "week", 40)], "for `plan-use`"

    def refused(token: str) -> dict:
        raise spender.UsageUnread("the Messages call was refused")

    spender.read_week = refused
    own.monkeypatch.setattr(base_harness, "implementing", lambda operation: [SimpleNamespace(name="claude", plans=lambda week_of: [
        base_harness.Plan("other"), base_harness.Plan("personal", error=unread_of(week_of))])])

    def unread_of(week_of) -> str:
        try:
            return "" if week_of("personal") else "token expired"
        except base_harness.Unread as e:
            return str(e)

    assert json.loads(own.says("meter", "claude/personal")) == {"claude/personal": {"error": "the Messages call was refused"}}


# --- the loop on a stand-in clock, its processes stood in for


class Stand:
    """What `drain` starts, in this process: `does` answers a command with its exit code and what it prints, or with None
    where it never ends by itself. A wait of the loop is where time passes and where items get to run, so a day of the
    drain takes no time. The loop runs until `until` holds."""

    def __init__(self, does: Callable[[list[str], dict], tuple[int, str, str] | None], monkeypatch: pytest.MonkeyPatch):
        self.does, self.now, self.pids = does, 1_800_000_000.0, iter(range(10**8, 10**9))
        self.runners: dict[int, tuple[list[str], int, dict]] = {}
        self.hangs: dict[int, list[int]] = {}  # the ends of the pidfds of what never ends, by pid
        self.until: Callable[[], bool] = lambda: True
        self.stops: set[int] = set()
        stand, kill = self, os.kill

        class Process:
            def __init__(self, command, stdin=None, stdout=None, stderr=None, pass_fds=(), env=None, **_):
                self.pid = next(stand.pids)
                if "_item" in command:
                    self.code = -9
                    stand.runners[self.pid] = (command, os.dup(pass_fds[0]), env)
                    return
                said = "" if isinstance(stdin, int) else stdin.read().decode()
                if (answer := stand.does([*command, *([said] if said else [])], env or dict(os.environ))) is None:
                    stand.hangs[self.pid] = []
                self.code, *texts = answer or (-9, "", "")
                for file, text in zip((stdout, stderr), texts):
                    file.write(text.encode())
                    file.flush()

            def wait(self) -> int:
                return self.code

        class Selector(drain.selectors.DefaultSelector):
            def select(self, timeout=None):
                if stand.until():
                    kill(os.getpid(), signal.SIGTERM)
                    return super().select(0)
                if stand.runners:
                    stand.work(next(iter(stand.runners)))
                if ready := super().select(0):
                    return ready
                stand.now += 86400 if timeout is None else timeout
                return []

        monkeypatch.setattr(drain.subprocess, "Popen", Process)
        monkeypatch.setattr(drain.selectors, "DefaultSelector", Selector)
        monkeypatch.setattr(drain, "time", SimpleNamespace(time=lambda: self.now, strftime=time.strftime, localtime=time.localtime))
        monkeypatch.setattr(drain, "GRACE", 0)
        monkeypatch.setattr(os, "pidfd_open", self.pidfd)
        monkeypatch.setattr(os, "killpg", lambda pid, sig: self.die(pid) if pid in self.runners else
                            [os.close(end) for end in self.hangs.pop(pid, [])])
        monkeypatch.setattr(os, "kill", lambda pid, sig: self.stops.add(pid) if pid in self.runners else kill(pid, sig))
        self.kill = kill

    def pidfd(self, pid: int) -> int:
        """Readable where the process has ended, as a pidfd is."""
        ended, end = os.pipe()
        if pid in self.hangs:
            self.hangs[pid].append(end)
        elif pid not in self.runners:
            os.close(end)
        return ended

    def work(self, pid: int) -> None:
        """Has a runner do its item."""
        command, fd, env = self.runners.pop(pid)
        self.now += 60
        was = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGHUP)}
        wakes = signal.set_wakeup_fd(-1)
        try:
            with pytest.MonkeyPatch.context() as patch:
                patch.setenv("DRAIN_ASIDE", env["DRAIN_ASIDE"])
                patch.setattr(sys, "argv", ["drain", *command[2:-1], str(fd)])
                if pid in self.stops:
                    patch.setattr(drain, "attend", lambda *a, attend=drain.attend: (self.kill(os.getpid(), signal.SIGTERM), attend(*a))[1])
                drain.main()
        finally:
            for sig, handler in was.items():
                signal.signal(sig, handler)
            signal.set_wakeup_fd(wakes)
            os.close(fd)

    def die(self, pid: int) -> None:
        """Has a runner end before it did anything."""
        os.close(self.runners.pop(pid)[1])

    def run(self, until: Callable[[], bool], most: int = 3000) -> None:
        turns = iter(range(most))
        self.until = lambda: until() or next(turns, None) is None
        loop = drain.Loop()
        term, wakes = signal.getsignal(signal.SIGTERM), signal.set_wakeup_fd(-1)
        interrupt = signal.getsignal(signal.SIGINT)
        try:
            loop.loop()
        finally:
            signal.set_wakeup_fd(wakes)
            signal.signal(signal.SIGTERM, term)
            signal.signal(signal.SIGINT, interrupt)
        assert until(), "the drain never came to it:\n" + drain.described(drain.status(loop.log.state, self.now))


class Desktop:
    """What the stand-in commands do: the job does the items of `left`, the last first, at 2 points each on top of 10, and
    `answers` puts another answer in the place of a command's own."""

    def __init__(self, own: SimpleNamespace):
        self.own, self.left, self.paid, self.told = own, [str(i) for i in range(1, 9)], [], []
        self.answers: dict[str, object] = {}
        own.job("stand-in", f'command = "job"\nbudgets = ["{BUDGET}"]\n')
        for name, command in (("DRAIN_METER", "meter"), ("DRAIN_TELL", "tell"), ("DRAIN_ROOM", "room")):
            own.monkeypatch.setenv(name, command)
        self.stand = Stand(self.does, own.monkeypatch)

    def does(self, command: list[str], env: dict) -> tuple[int, str, str] | None:
        name = "one" if "--one" in command else "left" if "--left" in command else command[0]
        if name in self.answers:
            answer = self.answers[name]
            return answer(command) if callable(answer) else answer
        if name == "meter":
            week = {"used": 10 + 2 * len(self.paid), "resets_at": self.stand.now + 2 * 86400, "five_hour": None}
            return 0, json.dumps({budget: week for budget in command[1:]}), ""
        if name == "room":
            return 0, "{}", ""
        if name == "tell":
            self.told.append(command[-1])
            return 0, "", ""
        aside = json.loads(env["DRAIN_ASIDE"])
        open_items = [i for i in self.left if i not in self.paid and i not in aside]
        if name == "left":
            return 0, json.dumps({"new": len(open_items), "backfill": 0}), ""
        if not open_items:
            return 3, "", ""
        item = open_items[-1]
        if item in self.answers.get("bad", ""):
            return 1, json.dumps({"item": item}), "it is bad"
        self.paid.append(item)
        return 0, json.dumps({"item": item, "title": f"item {item}"}), ""

    def log(self, kind: str) -> list[dict]:
        # Read as a file: `drain log` closes the log as one that may write, which wakes the loop that asks this each turn.
        return [e for line in drain.LOG.read_text().split("\n")[:-1] if (e := json.loads(line))["type"] == kind]


@pytest.fixture
def desktop(own) -> Iterator[Desktop]:
    desktop = Desktop(own)
    yield desktop
    for pid in list(desktop.stand.runners):
        desktop.stand.die(pid)


def test_a_loop_started_again_over_items_whose_runners_died_does_each_item_once(desktop: Desktop) -> None:
    desktop.own.says("set", BUDGET, "--rate", "1000000", "--until", "97")
    stand, work = desktop.stand, desktop.stand.work
    stand.work = lambda pid: work(pid) if not desktop.paid else None  # after the first item, none gets to run
    stand.run(lambda: len(stand.runners) == 12)
    for pid in list(stand.runners)[:3]:
        stand.die(pid)
    stand.work = work
    stand.run(lambda: len(desktop.paid) == 8 and not stand.runners)
    assert sorted(desktop.paid) == desktop.left
    assert Counter(e["outcome"] for e in desktop.log("end"))["lost"] == 3


def test_a_clock_set_back_leaves_no_reading_to_count_for_longer(desktop: Desktop) -> None:
    desktop.own.says("set", BUDGET, "--rate", "1")
    desktop.stand.run(lambda: desktop.stand.now > 1_800_001_000)
    desktop.stand.now -= 20_000
    assert says_of(desktop.own).startswith("no reading of the week in the last 15 minutes")
    was = drain.Loop.loop

    def on(loop: drain.Loop) -> None:
        loop.asked = {("meter", "agy"): 1_800_001_000.0, ("meter", "claude"): 1_800_001_000.0}
        was(loop)

    desktop.own.monkeypatch.setattr(drain.Loop, "loop", on)
    desktop.stand.run(lambda: desktop.stand.now > 1_799_983_000)
    reads = [e["read_at"] for e in desktop.log("reading") if e["read_at"] < 1_800_000_000]
    assert len(reads) > 5
    assert [e for e in desktop.log("start") if e["at"] < 1_800_000_000], "what began before the clock was set back holds up nothing"


def test_what_an_item_costs_paces_the_next_and_the_cap_ends_it(desktop: Desktop) -> None:
    desktop.own.says("set", BUDGET, "--rate", "4", "--until", "17")
    desktop.stand.run(lambda: desktop.stand.now > 1_800_010_000)
    starts = [e["at"] for e in desktop.log("start")]
    assert len(starts) == 3 and all(b - a >= 1800 for a, b in zip(starts, starts[1:]))


def test_an_item_that_failed_three_times_is_tried_no_more_until_it_is_taken_back(desktop: Desktop) -> None:
    desktop.answers["bad"] = "85"
    desktop.own.says("set", BUDGET, "--rate", "1000000", "--until", "97")
    desktop.stand.run(lambda: len(desktop.paid) == 6)
    aside = json.loads(desktop.own.says("status", "--json"))["aside"]
    assert sorted((a["item"], a["error"]) for a in aside) == [("5", "it is bad"), ("8", "it is bad")]
    # A start is written under the lock its third failure was, so none after it may come to the item.
    lines = [json.loads(line) for line in desktop.own.says("log", "--json").splitlines()]
    for item in "85":
        failed = [n for n, e in enumerate(lines) if e["type"] == "end" and e["item"] == item]
        started = {e["run"]: n for n, e in enumerate(lines) if e["type"] == "start"}
        assert all(started[lines[n]["run"]] < failed[2] for n in failed)
    del desktop.answers["bad"]
    desktop.own.says("retry", "stand-in", "8")
    desktop.stand.run(lambda: "8" in desktop.paid)


@pytest.mark.parametrize(("answer", "outcome", "error"), [
    ((0, "", ""), "failed", "it exited 0 and printed no item"),
    ((1, "[]\nhalf", ""), "failed", "exit 1"),
    ((0, '{"item": null}', ""), "failed", "it exited 0 and printed no item"),
    ((3, "", ""), "nothing", None),
    ((4, "", "no route"), "offline", "no route"),
    (None, "failed", "still running after 60 minutes"),
    (OSError("no such command"), "failed", "no such command"),
])
def test_how_an_item_ended_is_in_the_log(desktop: Desktop, answer: object, outcome: str, error: str | None) -> None:
    waits = []

    def one(command: list[str]):
        if isinstance(answer, OSError):
            raise OSError(*answer.args)  # a new one: the list of cases keeps `answer`, whose traceback would keep the loop
        return answer

    if answer is None:
        class Poll:
            """A poll(2) whose time is over at once."""

            def __init__(self, poll=select.poll):
                self.real = poll()
                self.register = self.real.register

            def poll(self, within: float | None):
                waits.append(within)
                return self.real.poll(0)

        desktop.own.monkeypatch.setattr(drain.select, "poll", Poll)
    desktop.answers["one"] = one
    desktop.own.says("set", BUDGET, "--rate", "1")
    desktop.stand.run(lambda: bool(desktop.log("end")))
    end = desktop.log("end")[0]
    assert (end["outcome"], end["error"]) == (outcome, error)
    assert answer is not None or 60 * 60 * 1000 in waits, "an hour, in poll's milliseconds"


def open_fds() -> dict[str, str]:
    gc.collect()
    held = {}
    for fd in os.listdir("/proc/self/fd"):
        with suppress(FileNotFoundError):  # the listing's own
            held[fd] = os.readlink(f"/proc/self/fd/{fd}")
    return held


@pytest.fixture
def past_1024() -> Iterator[None]:
    """Every file the test opens gets a descriptor of 1024 or more, which select(2) does not take."""
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (max(soft, min(hard, 4096)), hard))
    held = [os.open(os.devnull, os.O_RDONLY)]
    try:
        while held[-1] < 1024:
            held.append(os.dup(held[0]))
        yield
    finally:
        for fd in held:
            os.close(fd)
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))


def test_an_item_is_done_where_every_descriptor_is_past_1024(desktop: Desktop, past_1024: None) -> None:
    desktop.own.says("set", BUDGET, "--rate", "1")
    desktop.stand.run(lambda: bool(desktop.log("end")))
    assert [e["outcome"] for e in desktop.log("end")] == ["done"]


def test_a_drain_that_is_over_holds_no_file(desktop: Desktop) -> None:
    before, threads = open_fds(), set(threading.enumerate())
    week = {"used": 10, "resets_at": None, "five_hour": None}
    desktop.answers["meter"] = lambda command: None if "claude/personal" in command else (
        0, json.dumps({budget: week for budget in command[1:]}), "")  # one still asked when the loop ends
    desktop.own.says("set", BUDGET, "--rate", "1")
    desktop.stand.run(lambda: bool(desktop.log("end")))
    assert desktop.stand.hangs
    for pid in list(desktop.stand.hangs):
        os.killpg(pid, signal.SIGKILL)
    for waiting in set(threading.enumerate()) - threads:
        waiting.join(30)  # it holds the loop until its run is let go
    assert open_fds().items() <= before.items()  # one an earlier test left may be closed meanwhile


def test_failures_whose_item_is_null_name_no_item_and_set_the_job_aside(desktop: Desktop) -> None:
    desktop.answers["one"] = lambda command: (1, '{"item": null}', "signed out")
    desktop.own.says("set", BUDGET, "--rate", "1000000")
    desktop.stand.run(lambda: desktop.stand.now > 1_800_010_000)
    assert [e["item"] for e in desktop.log("end")] == [None] * 3
    assert json.loads(desktop.own.says("status", "--json"))["jobs"]["stand-in"]["aside"] == "signed out"


@pytest.mark.parametrize("times", [1, 100])
def test_a_runner_that_cannot_start_is_a_failure_and_the_loop_goes_on(desktop: Desktop, times: int) -> None:
    start, refused = drain.subprocess.Popen, iter(range(times))

    def popen(command: list[str], **given):
        if "_item" in command and next(refused, None) is not None:
            raise BlockingIOError(11, "Resource temporarily unavailable")
        return start(command, **given)

    desktop.own.monkeypatch.setattr(drain.subprocess, "Popen", popen)
    desktop.own.says("set", BUDGET, "--rate", "1000000", "--until", "97")
    desktop.stand.run(lambda: desktop.stand.now > 1_800_010_000)
    failed = [e["error"] for e in desktop.log("end") if e["outcome"] == "failed"]
    assert len(failed) == min(times, 3) and "Resource temporarily unavailable" in failed[0]
    assert len(desktop.paid) == (8 if times == 1 else 0) and list((drain.DIR / "runs").iterdir()) == []


def test_a_title_with_a_line_separator_in_it_is_a_title(desktop: Desktop) -> None:
    said = json.dumps({"item": "8", "title": "one\u2028two\x85"}, ensure_ascii=False)
    desktop.answers["one"] = lambda command: (0, f"at work\n{said}\n", "")
    desktop.own.says("set", BUDGET, "--rate", "1")
    desktop.stand.run(lambda: bool(desktop.log("end")))
    end = desktop.log("end")[0]
    assert (end["outcome"], end["item"], end["title"]) == ("done", "8", "one\u2028two\x85")


def test_a_connection_that_is_gone_is_no_failure_of_an_item(desktop: Desktop) -> None:
    desktop.answers["one"] = lambda command: (4, json.dumps({"item": "8"}), "no route")
    desktop.own.says("set", BUDGET, "--rate", "1000000")
    desktop.stand.run(lambda: len(desktop.log("end")) == 5)
    assert json.loads(desktop.own.says("status", "--json"))["aside"] == []
    ends = [e["at"] for e in desktop.log("end")]
    assert all(b - a >= 60 for a, b in zip(ends, ends[1:]))


def test_a_stop_ends_what_runs_and_a_resume_starts_it_again(desktop: Desktop) -> None:
    desktop.own.says("set", BUDGET, "--rate", "1", "--until", "97")
    stand, work = desktop.stand, desktop.stand.work
    stand.work = lambda pid: None
    stand.run(lambda: bool(stand.runners))
    desktop.answers["one"] = None  # it never ends by itself
    await_end, runs = drain.await_end, []
    desktop.own.monkeypatch.setattr(drain, "await_end", lambda run: (runs.append(run), [work(pid) for pid in list(stand.runners)], await_end(run)))
    assert "1 running items ended" in desktop.own.says("stop", "--why", "a game")
    assert [e["outcome"] for e in desktop.log("end")] == ["stopped"]
    assert desktop.own.says("stop") == "paused, and 0 running items ended; `drain resume` starts them again\n"
    del desktop.answers["one"]
    stand.work = work
    desktop.own.monkeypatch.setattr(drain, "await_end", await_end)
    desktop.own.says("resume")
    stand.run(lambda: len(desktop.paid) == 1)


@pytest.mark.parametrize("command", ["runs", "is gone, and what it left runs"])
def test_a_stop_ends_the_command_of_a_runner_that_was_killed_and_passes_over_what_is_over(desktop: Desktop, command: str) -> None:
    drain.Log()
    (drain.DIR / "runs").mkdir()
    for run in ("gone", "over", "left"):
        put("start", run=run, budget=BUDGET, job="stand-in", entry=None)
    (drain.DIR / "runs/over").write_text("7 8")
    held = (drain.DIR / "runs/left").open("w")
    held.write("5 6")
    held.flush()
    fcntl.flock(held, fcntl.LOCK_EX)
    killed = []

    def pidfd(pid: int) -> int:
        if pid == 6 and command == "runs":
            return os.open("/dev/null", os.O_RDONLY)
        raise ProcessLookupError

    desktop.own.monkeypatch.setattr(os, "killpg", lambda pid, sig: (killed.append((pid, sig)), command == "runs" and held.close()))
    desktop.own.monkeypatch.setattr(os, "pidfd_open", pidfd)
    desktop.own.says("stop")
    assert killed[-1] == (6, signal.SIGKILL) and {pid for pid, _ in killed} == {6}
    held.close()


def test_a_stop_waits_for_the_runner_and_not_for_what_the_item_left_running(own) -> None:
    drain.Log()
    (drain.DIR / "runs").mkdir()
    exited, runs = os.pipe()  # the runner's pidfd, readable once it ends
    own.monkeypatch.setattr(os, "pidfd_open", lambda pid: os.dup(exited))
    with (drain.DIR / "runs/a").open("w") as left:  # what the command put in a session of its own holds this on
        left.write("5 6")
        left.flush()
        fcntl.flock(left, fcntl.LOCK_EX)
        waits = threading.Thread(target=drain.await_end, args=("a",), daemon=True)
        waits.start()
        waits.join(0.1)
        assert waits.is_alive()
        os.close(runs)
        waits.join(120)
        assert not waits.is_alive()
    os.close(exited)


def test_a_run_whose_file_is_gone_is_lost_and_the_loop_goes_on(desktop: Desktop) -> None:
    put("start", run="gone", budget=BUDGET, job="stand-in", entry=None)
    desktop.own.says("set", BUDGET, "--rate", "1")
    desktop.stand.run(lambda: len(desktop.log("end")) == 2)
    assert {(e["run"] == "gone", e["outcome"]) for e in desktop.log("end")} == {(True, "lost"), (False, "done")}


def test_a_launch_the_disk_has_no_room_for_leaves_no_runner_at_work(desktop: Desktop) -> None:
    write, refused = os.pwrite, iter([True])

    def pwrite(fd: int, data: bytes, at: int) -> int:
        if next(refused, False):
            raise OSError(28, "No space left on device")
        return write(fd, data, at)

    desktop.own.monkeypatch.setattr(os, "pwrite", pwrite)
    desktop.own.says("set", BUDGET, "--rate", "1")
    desktop.stand.run(lambda: len(desktop.log("end")) == 2)
    assert [e["outcome"] for e in desktop.log("end")] == ["failed", "done"] and len(desktop.paid) == 1


def test_an_item_stopped_before_its_command_started_never_starts_it(desktop: Desktop) -> None:
    drain.Log()
    (drain.DIR / "runs").mkdir()
    put("start", run="a", budget=BUDGET, job="stand-in", entry=None)
    job = {"command": ["job"], "budgets": [BUDGET], "minutes": 60}
    was = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGHUP)}
    # A runner starts with SIGTERM held back, so one sent while it starts is there when it looks.
    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
    signal.pthread_kill(threading.get_ident(), signal.SIGTERM)
    try:
        with (drain.DIR / "runs/a").open("w") as lock:
            desktop.own.says("_item", "a", BUDGET, json.dumps(job), str(lock.fileno()))
    finally:
        signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM})
        for sig, handler in was.items():
            signal.signal(sig, handler)
    assert [e["outcome"] for e in desktop.log("end")] == ["stopped"] and desktop.paid == []


@pytest.mark.parametrize("planned", [False, True])
@pytest.mark.parametrize("one", ["works", "fails"])
def test_a_job_that_cannot_count_what_is_left_is_broken_and_its_budget_not_dry(desktop: Desktop, planned: bool, one: str) -> None:
    desktop.own.job("stand-in", f'command = "job"\nbudgets = ["{BUDGET}", "claude/personal"]\n')
    desktop.answers["left"] = lambda command: (1, "", "no such file") if BUDGET in command else (0, '{"new": 8, "backfill": 0}', "")
    if one == "fails":
        desktop.answers["one"] = (1, "", "no such file")
    for budget in (BUDGET, "claude/personal"):
        desktop.own.says("set", budget, "--rate", "1000000", "--who", "hypervisor")
    if planned:
        desktop.own.says("plan", json.dumps({BUDGET: [{"job": "stand-in"}], "claude/personal": [{"job": "stand-in", "items": 1}]}))
        put("told", about="dry", upto=len(desktop.own.says("log").splitlines()), budgets=["claude/personal"], said="")
    # The first items run before the first count; they set aside a job whose every item fails.
    for i in range(3 if one == "fails" else 0):
        put("start", run=f"early {i}", budget=BUDGET, job="stand-in", entry=None)
        put("end", run=f"early {i}", outcome="failed", item=None, title=None, error="no such file")
    desktop.stand.run(lambda: desktop.stand.now > 1_800_005_000)
    said = json.loads(desktop.own.says("status", "--json"))
    assert said["errors"] == [f"stand-in cannot count what is left on {BUDGET}: no such file"]
    assert said["budgets"][BUDGET]["says"] == "stand-in cannot count what is left" and desktop.told == []
    if not planned:
        assert {e["budget"] for e in desktop.log("start")} <= {BUDGET}, "it stays on the budget it prefers"


@pytest.mark.parametrize("then", [WEEK, 2 * 86400, None])
def test_a_limit_ends_with_its_week_where_the_next_one_shows_before_the_reset_was_due(desktop: Desktop, then: float | None) -> None:
    reset = desktop.stand.now + 3600

    def meter(command: list[str]) -> tuple[int, str, str]:
        over = desktop.stand.now > reset - 300
        week = {"used": 0 if over else 60, "resets_at": reset if not over else then and reset + then, "five_hour": None}
        return 0, json.dumps({budget: week for budget in command[1:]}), ""

    desktop.answers |= {"meter": meter, "left": (0, '{"new": 0, "backfill": 0}', "")}
    desktop.own.says("set", BUDGET, "--rate", "25")
    desktop.own.says("set", "agy/3p", "--rate", "5", "--every-week")
    desktop.stand.run(lambda: desktop.stand.now > reset + 3600)
    budgets = json.loads(desktop.own.says("status", "--json"))["budgets"]
    assert (budgets[BUDGET]["rate"], budgets["agy/3p"]["rate"]) == (0, 5)
    assert budgets[BUDGET]["last_week"]["used"] == 60 and "no work" in budgets[BUDGET]["last_week"]["held"]


def test_a_week_that_lapsed_says_what_held_its_last_day(desktop: Desktop) -> None:
    began = desktop.stand.now
    reset = began + 86400
    desktop.answers["meter"] = lambda command: (0, json.dumps({b: {
        "used": 0 if desktop.stand.now >= reset else 10 + 2 * len(desktop.paid), "resets_at": reset if desktop.stand.now < reset else reset + WEEK,
        "five_hour": {"used": 90, "resets_at": began + 6 * 3600}} for b in command[1:]}), "")
    desktop.own.says("set", BUDGET, "--rate", "1000000", "--until", "97")
    desktop.stand.run(lambda: desktop.stand.now > reset + 600)
    last = json.loads(desktop.own.says("status", "--json"))["budgets"][BUDGET]["last_week"]
    assert last["used"] == 26 and list(last["held"])[:2] == ["no work", "the 5-hour limit"]
    assert last["held"]["the 5-hour limit"] == pytest.approx(6, abs=0.2) and sum(last["held"].values()) == pytest.approx(24, abs=0.3)
    assert "the week before ended at 26.0; its last day was held by no work for 1" in desktop.own.says("status")


def test_the_loop_starts_a_lapsing_week_when_its_last_day_begins_and_tells_the_hypervisor_once(desktop: Desktop) -> None:
    opens = desktop.stand.now + 5 * 3600 + 600
    desktop.answers["meter"] = lambda command: (0, json.dumps({b: {
        "used": 10 + 2 * len(desktop.paid) if b != "agy/3p" else 60, "resets_at": opens + 86400, "five_hour": None} for b in command[1:]}), "")
    desktop.stand.run(lambda: len(desktop.paid) == 3)
    assert opens <= desktop.log("start")[0]["at"] < opens + 120
    desktop.stand.run(lambda: len(desktop.paid) == 5)
    [said] = desktop.told
    assert said.startswith(f"The drain: {BUDGET} started by itself: 90.0 % of its week is left")
    assert [e["budget"] for e in desktop.log("lapse")] == [BUDGET]


def untouched(desktop: Desktop, opened_by: Callable[[], float | None]) -> None:
    """Has the meter give no reset until `opened_by` gives the time the week was first used, and then one a week after that."""
    def meter(command: list[str]) -> tuple[int, str, str]:
        used = 2 * len(desktop.paid) if (first := opened_by()) else 0
        return 0, json.dumps({b: {"used": used if b == BUDGET else 0, "resets_at": first + WEEK if first and b == BUDGET else None, "five_hour": None}
                              for b in command[1:]}), ""

    desktop.answers["meter"] = meter


def test_a_week_nobody_has_used_is_opened_by_one_item_and_used_up_in_its_last_hours(desktop: Desktop) -> None:
    began = desktop.stand.now
    desktop.own.says("set", BUDGET, "--lapse-hours", "160")
    untouched(desktop, lambda: next((e["at"] for e in desktop.log("start")), None))
    desktop.stand.run(lambda: len(desktop.paid) == 3)
    first, second = (e["at"] for e in desktop.log("start")[:2])
    assert first < began + 60 and first + 8 * 3600 <= second < first + 8 * 3600 + 120
    assert [e["used"] for e in desktop.log("lapse")] == [2]


def test_a_week_that_shows_no_reset_after_its_one_item_gets_no_other_and_nobody_is_told(desktop: Desktop) -> None:
    ends = desktop.stand.now + 86400
    desktop.own.job("stand-in", f'command = "job"\nbudgets = ["claude/personal", "{BUDGET}"]\n')
    untouched(desktop, lambda: None)
    desktop.stand.run(lambda: desktop.stand.now > ends)
    assert desktop.told == [] and [e["budget"] for e in desktop.log("start")] == [BUDGET]
    assert "; an item was started " in (said := desktop.own.says("status")) and "to open the week, and no reading gives the reset yet" in said


@pytest.mark.parametrize("off", [("pause",), ("set", BUDGET, "--rate", "0"), ("set", BUDGET, "--lapse-left", "100"), ("set", BUDGET, "--lapse-hours", "0")],
                         ids=" ".join)
def test_a_budget_switched_off_or_paused_by_hand_is_not_opened(desktop: Desktop, off: tuple) -> None:
    ends = desktop.stand.now + 6 * 3600
    untouched(desktop, lambda: None)
    desktop.own.says(*off, "--who", "max")
    desktop.stand.run(lambda: desktop.stand.now > ends)
    assert desktop.log("start") == []


@pytest.mark.parametrize("answer", [(4, "", "no route"), (1, '{"item": "8"}', "it is bad")], ids=["no connection", "a failure"])
def test_an_item_that_did_not_get_done_leaves_the_week_to_another_after_the_next_reading(desktop: Desktop, answer: tuple) -> None:
    untouched(desktop, lambda: None)
    desktop.answers["one"] = lambda command: answer if len(desktop.log("start")) == 1 else (desktop.paid.append("8"), (0, '{"item": "8"}', ""))[1]
    ends = desktop.stand.now + 6 * 3600
    desktop.stand.run(lambda: desktop.stand.now > ends)
    assert [e["outcome"] for e in desktop.log("end")][1:] == ["done"]
    assert any(desktop.log("end")[0]["at"] < e["read_at"] <= desktop.log("start")[1]["at"] for e in desktop.log("reading"))


def test_a_week_nobody_has_used_waits_for_a_job_to_have_work_and_nobody_is_told(desktop: Desktop) -> None:
    left, desktop.left = desktop.left, []
    ends = desktop.stand.now + 6 * 3600
    untouched(desktop, lambda: None)
    desktop.stand.run(lambda: desktop.stand.now > ends)
    assert desktop.told == [] and desktop.paid == []
    desktop.left = left
    desktop.stand.run(lambda: len(desktop.paid) == 1)


def test_a_budget_with_a_rate_works_on_beside_one_nobody_has_used_that_its_jobs_prefer(desktop: Desktop) -> None:
    desktop.own.job("stand-in", f'command = "job"\nbudgets = ["{BUDGET}", "agy/3p"]\n')
    untouched(desktop, lambda: None)
    desktop.own.says("set", "agy/3p", "--rate", "5", "--who", "hypervisor")
    desktop.stand.run(lambda: {e["budget"] for e in desktop.log("start")} == {BUDGET, "agy/3p"} and len(desktop.paid) >= 2)
    assert desktop.told == []


def test_each_week_nobody_has_used_is_opened_once(own) -> None:
    own.job("videos", VIDEOS)
    now = 1_800_000_000.0
    own.monkeypatch.setattr(drain, "time", SimpleNamespace(time=lambda: now, strftime=time.strftime, localtime=time.localtime))
    opens = lambda: says_of(own) == "videos is next"

    def shows(resets_in: float | None) -> None:
        nonlocal now
        now += 60
        put("reading", read_at=now, budgets={BUDGET: {"used": 0, "resets_at": resets_in and now + resets_in, "five_hour": None}})

    def ends(run: str) -> None:
        put("end", run=run, outcome="done", item=run, title=run)

    shows(3600)
    put("start", run="of the week before", budget=BUDGET, job="videos", entry=None)
    shows(None)
    assert not opens(), "what still runs may open it"
    ends("of the week before")
    shows(None)
    assert opens()
    put("start", run="first", budget=BUDGET, job="videos", entry=None)
    ends("first")
    shows(None)
    assert not opens()
    now += WEEK
    shows(None)
    assert opens(), "no reset showed for a whole week"
    put("start", run="second", budget=BUDGET, job="videos", entry=None)
    ends("second")
    shows(WEEK)
    assert not opens()
    now += 2 * 86400
    shows(None)
    assert opens(), "the week ended before its reset was due"


def test_a_job_opens_a_week_nobody_has_used_though_it_has_work_on_a_budget_it_prefers(own) -> None:
    own.job("papers", f'command = "true"\nbudgets = ["{BUDGET}", "agy/3p"]\n')
    own.says("set", BUDGET, "--rate", "1")
    now = drain.time.time()
    put("reading", read_at=now, budgets={BUDGET: {"used": 9, "resets_at": now + WEEK, "five_hour": None}, "agy/3p": {"used": 0, "resets_at": None, "five_hour": None}})
    assert says_of(own, "agy/3p") == "papers is next"
    assert "no reading gives the reset yet, so one item is to open the week" in own.says("status")


def test_hours_no_loop_ran_are_put_to_no_limit(desktop: Desktop) -> None:
    began = desktop.stand.now
    reset = began + 86400
    desktop.answers["meter"] = lambda command: (0, json.dumps({b: {
        "used": 0 if desktop.stand.now >= reset else 10 + 2 * len(desktop.paid), "resets_at": reset if desktop.stand.now < reset else reset + WEEK,
        "five_hour": None} for b in command[1:]}), "")
    desktop.own.says("set", BUDGET, "--rate", "1000000", "--until", "97")
    desktop.stand.run(lambda: desktop.stand.now > began + 4 * 3600)
    desktop.stand.now = reset + 60
    desktop.stand.run(lambda: desktop.stand.now > reset + 600)
    held = json.loads(desktop.own.says("status", "--json"))["budgets"][BUDGET]["last_week"]["held"]
    assert held["a loop that did not run"] == pytest.approx(20, abs=0.3) and held["no work"] == pytest.approx(4, abs=0.3)


def test_the_results_of_a_job_are_listed_the_last_first_and_printed_whole(own) -> None:
    kept = own.home / "state/results/posts"
    kept.mkdir(parents=True)
    for at, name in enumerate(("one", "two"), 1_800_000_000):
        (kept / f"{name}.md").write_text(f'---\nitem: "https://x/{name}"\ntitle: "Post: {name}"\nsaid: "a line\u2028 and one more"\n---\n\nIt says {name}.\n')
        os.utime(kept / f"{name}.md", (at, at))
    (kept / ".half-written").write_text("---\n")
    (kept / "notes.md").write_text("What somebody left here.\n")
    assert [json.loads(line)["title"] for line in own.says("results", "posts", "--json").splitlines()] == ["Post: two", "Post: one"]
    assert own.says("results", "posts").splitlines()[1].endswith("  https://x/one  Post: one")
    assert own.says("results", "posts", "https://x/two").endswith("\n\nIt says two.\n")
    assert "has no result of three" in own.refuses("results", "posts", "three")


RETROS = 'command = "retros"\nbudgets = ["claude/personal"]\npoints = 3.5\ndue = true\n'
DUE = {"new": 1, "backfill": 0, "waiting": ["the retro of dotfiles: 12 merges into its trunks"]}


def retros_of(own) -> dict:
    return json.loads(own.says("status", "--json"))["jobs"]["retros"]


def test_an_item_that_does_not_fit_under_the_cap_waits_and_the_next_job_goes_on(own) -> None:
    own.job("retros", RETROS)
    own.job("videos", 'command = "true"\nbudgets = ["claude/personal"]\n')
    own.says("set", "claude/personal", "--rate", "1000", "--until", "93")
    put("left", job="retros", budget="claude/personal", **DUE)
    read(90, budget="claude/personal")
    assert says_of(own, "claude/personal") == "videos is next"
    assert retros_of(own)["held"] == {"claude/personal": "at its cap: an item of retros, about 3.5 points, does not fit beside 90.0 used and 0.0 running, of 93"}
    read(92.5, budget="claude/personal")
    assert says_of(own, "claude/personal").startswith("at its cap: an item of retros, ")
    read(89.5, budget="claude/personal")
    assert says_of(own, "claude/personal") == "retros is next" and retros_of(own)["held"] == {"claude/personal": None}
    put("start", run="a", budget="claude/personal", job="retros", entry=None)
    put("left", job="retros", budget="claude/personal", new=0, backfill=0)
    assert says_of(own, "claude/personal") == "at its cap: an item of videos, about 1.0 points, does not fit beside 89.5 used and 3.5 running, of 93"


def test_what_is_due_says_what_it_waits_for_where_the_plan_puts_it_last_or_leaves_it_out(own) -> None:
    own.job("retros", RETROS)
    own.job("videos", 'command = "true"\nbudgets = ["claude/personal"]\n')
    own.says("set", "claude/personal", "--rate", "1000")
    read(10, budget="claude/personal")
    put("left", job="retros", budget="claude/personal", **DUE)
    for plan, why in (([{"job": "videos"}, {"job": "retros"}], "videos goes first"), ([{"job": "videos"}], "the plan has no turn for it"),
                      ([{"job": "retros", "items": 1}], None)):
        own.says("plan", json.dumps({"claude/personal": plan}))
        if why is None:  # its one turn is over
            put("start", run="one", budget="claude/personal", job="retros", entry=0)
            put("end", run="one", outcome="done", item="yapit", title="the retro of yapit", error=None)
            why = "the plan has no turn for it"
        assert f"  the retro of dotfiles: 12 merges into its trunks\n  held on claude/personal: {why}\n" in own.says("status")


def test_what_is_due_says_that_its_job_is_set_aside(own) -> None:
    own.job("retros", RETROS)
    own.says("set", "claude/personal", "--rate", "1000")
    read(10, budget="claude/personal")
    for i in range(15):
        put("start", run=str(i), budget="claude/personal", job="retros", entry=None)
        put("end", run=str(i), outcome="failed", item=str(i // 3), title=None, error="signed out")
    read(10, budget="claude/personal")
    put("left", job="retros", budget="claude/personal", **DUE)
    assert "  held on claude/personal: it is set aside\n" in own.says("status")


def test_what_falls_due_is_counted_and_shown_as_held_while_the_rate_is_0_and_starts_once_there_is_one(desktop: Desktop) -> None:
    own, runs = desktop.own, []
    own.job("retros", RETROS)
    desktop.answers["left"] = lambda command: (0, json.dumps({"new": 0, "backfill": 0, "waiting": []} if runs else DUE), "")
    desktop.answers["one"] = lambda command: (runs.append(command) or 0, '{"item": "dotfiles", "title": "the retro of dotfiles"}', "")
    desktop.stand.run(lambda: desktop.stand.now > 1_800_010_000)
    assert "  the retro of dotfiles: 12 merges into its trunks\n  held on claude/personal: off: its rate is 0\n" in own.says("status")
    assert desktop.log("start") == []
    assert {e["job"] for e in desktop.log("left")} == {"retros"}, "any other job is counted where its budget is open"
    own.says("set", "claude/personal", "--rate", "1000")
    desktop.stand.run(lambda: bool(runs) and "12 merges" not in own.says("status"))
    assert desktop.stand.now < 1_800_010_000 + drain.IDLE_POLL, "its end has it counted again"
    assert [e["job"] for e in desktop.log("start")][0] == "retros"


def test_what_was_due_stays_in_the_status_while_the_machine_it_is_on_does_not_answer(desktop: Desktop) -> None:
    desktop.own.job("retros", RETROS)
    answers = iter([(0, json.dumps(DUE), "")])
    desktop.answers["left"] = lambda command: next(answers, (4, "", "the laptop does not answer"))
    desktop.stand.run(lambda: desktop.stand.now > 1_800_020_000)
    assert "  the retro of dotfiles: 12 merges into its trunks\n  held on claude/personal: off: its rate is 0\n" in desktop.own.says("status")
    assert len(desktop.log("left")) == 2, "the same silence is one line"
    desktop.own.says("set", "claude/personal", "--rate", "1000")
    read(10, budget="claude/personal")
    assert "  held on claude/personal: the laptop does not answer\n" in desktop.own.says("status")


def test_the_first_item_of_a_job_keeps_no_other_job_waiting(own) -> None:
    own.job("retros", RETROS)
    own.job("videos", 'command = "true"\nbudgets = ["claude/personal"]\n')
    own.says("set", "claude/personal", "--rate", "1000000000")
    put("left", job="retros", budget="claude/personal", **DUE)
    put("start", run="a", budget="claude/personal", job="retros", entry=None)
    read(10, budget="claude/personal")
    assert says_of(own, "claude/personal") == "videos is next"


def test_a_machine_that_has_nothing_to_start_now_leaves_what_was_due_in_the_status(own) -> None:
    own.job("retros", RETROS)
    put("left", job="retros", budget="claude/personal", **DUE)
    put("start", run="a", budget="claude/personal", job="retros", entry=None)
    put("end", run="a", outcome="nothing", item=None, title=None, error=None)
    assert retros_of(own)["left"] == {"claude/personal": {**DUE, "new": 0}}


def test_every_job_of_this_repo_loads_and_those_on_antigravity_are_the_ones_cleared_for_it(own) -> None:
    own.monkeypatch.setattr(drain, "JOBS", drain.REPO / "drain/jobs")
    jobs, errors = drain.load_jobs()
    assert errors == []
    for job in jobs.values():
        assert all(os.access(part, os.X_OK) for part in job.command if part.startswith(str(drain.REPO)))
    # A name more is max's decision. What these read is public text, and of his private repos what drain/read-public reviews.
    assert {name for name, job in jobs.items() if BUDGET in job.budgets} == {"papers", "posts", "reviews", "talks", "videos"}
    assert {name for name, job in jobs.items() if "agy/3p" in job.budgets} == {"papers", "posts", "reviews"}


@pytest.mark.parametrize(("week", "why"), [*((week, "the meter said ") for week in (
    None, {"used": None, "resets_at": None}, {"used": 5}, {"used": float("nan"), "resets_at": None},
    {"used": 5, "resets_at": "Sunday"}, {"used": 5, "resets_at": None, "five_hour": {"resets_at": None}}, {"error": None}, {"used": 10**400, "resets_at": None},
)), ({"error": "signed \ud800"}, "signed ?")])
def test_a_reading_that_is_none_is_an_error_and_the_log_still_replays(desktop: Desktop, week: object, why: str) -> None:
    desktop.answers["meter"] = lambda command: (0, json.dumps({budget: week for budget in command[1:]}), "")
    desktop.own.says("set", BUDGET, "--rate", "10")
    desktop.stand.run(lambda: bool(desktop.log("reading")))
    assert "no reading of the week in the last 15 minutes: " + why in says_of(desktop.own)


def test_the_hypervisor_is_told_once_of_what_others_changed_and_once_a_plan_that_a_budget_ran_dry(desktop: Desktop) -> None:
    desktop.own.says("set", BUDGET, "--rate", "1000000", "--until", "97", "--who", "max")
    desktop.own.says("prompt", "mostly videos", "--who", "max")
    desktop.own.says("set", "agy/3p", "--rate", "3", "--who", "hypervisor")
    desktop.own.says("plan", json.dumps({BUDGET: [{"job": "stand-in", "items": 2}], "agy/3p": []}), "--who", "hypervisor")
    desktop.stand.run(lambda: len(desktop.told) > 1 and desktop.stand.now > 1_800_020_000)
    [change, dry] = desktop.told
    assert len(desktop.paid) == 2
    assert "max set agy/gemini: rate 0.0 -> 1000000.0" in change and 'max set the prompt to "mostly videos"' in change
    assert "rate 0.0 -> 3.0" not in change and f"{BUDGET} is open and nothing is left to do on it" in dry
    # The words by which the hypervisor's harness adds a skill's text to a message (hypervisor/extension/src/skills.ts).
    assert all(message.endswith(", by your skill drain.") for message in (change, dry))


def test_a_plan_written_while_the_hypervisor_is_told_of_the_one_before_is_told_dry_too(desktop: Desktop) -> None:
    def tell(command: list[str]) -> tuple[int, str, str]:
        desktop.told.append(command[-1])
        if len(desktop.told) == 1:
            desktop.own.says("plan", json.dumps({BUDGET: [{"job": "stand-in", "items": 2}]}), "--who", "hypervisor")
        return 0, "", ""

    desktop.answers["tell"] = tell
    desktop.own.says("set", BUDGET, "--rate", "1000000", "--until", "97", "--who", "hypervisor")
    desktop.own.says("plan", json.dumps({BUDGET: []}), "--who", "hypervisor")
    desktop.stand.run(lambda: desktop.stand.now > 1_800_020_000)
    assert len(desktop.paid) == 2 and len(desktop.told) == 2


def test_a_drain_whose_commands_all_fail_says_so_and_starts_nothing(desktop: Desktop) -> None:
    desktop.answers |= {"meter": (1, "", "signed out"), "left": None, "tell": (1, "", "")}
    desktop.own.job("unsaid", f'command = "job"\nbudgets = ["{BUDGET}"]\n')
    desktop.own.says("set", BUDGET, "--rate", "10")
    desktop.stand.run(lambda: desktop.stand.now > 1_800_005_000)
    desktop.answers |= {"meter": None, "left": (0, '{"new": Infinity, "backfill": 0}', ""), "tell": (127, "", "no hv")}
    desktop.stand.run(lambda: desktop.stand.now > 1_800_010_000)
    desktop.answers |= {"meter": (0, "[]", ""), "left": (4, "", "no route"), "tell": None}
    desktop.stand.run(lambda: desktop.stand.now > 1_800_015_000)
    said = json.loads(desktop.own.says("status", "--json"))
    assert said["errors"] == [*(f"{job} cannot count what is left on {BUDGET}: --left printed no count" for job in ("stand-in", "unsaid")),
                              "the hypervisor could not be told: no answer within 120 s"] and desktop.log("start") == []
    assert said["jobs"]["stand-in"]["left"] == {BUDGET: {"error": "--left printed no count"}}
    assert [e["error"] for e in desktop.log("untold")] == ["exit 1", "no hv", "no answer within 120 s"], "the same failure is one line"
    errors = list(dict.fromkeys(e["budgets"][BUDGET]["error"] for e in desktop.log("reading") if BUDGET in e["budgets"]))
    assert errors == ["signed out", "no answer within 120 s", "the meter exited 0 and said nothing of it"]


def test_nothing_starts_where_the_machine_takes_no_agents_work_now_and_the_status_says_why(desktop: Desktop) -> None:
    desktop.answers["room"] = (3, '{"others": ["pc", "xmg19"]}', "Refused on zephylux")
    desktop.own.says("set", BUDGET, "--rate", "1000000", "--until", "97")
    desktop.stand.run(lambda: desktop.stand.now > 1_800_001_000)
    assert says_of(desktop.own) == "this machine is closed for agents' work while pc or xmg19 answers"
    desktop.answers["room"] = None
    desktop.stand.run(lambda: desktop.stand.now > 1_800_002_000)
    assert says_of(desktop.own) == "it is not known whether this machine takes agents' work: no answer within 120 s"
    assert desktop.log("start") == [] and len(desktop.log("room")) == 2, "the same answer is one line"
    del desktop.answers["room"]
    opened = desktop.stand.now
    desktop.stand.run(lambda: len(desktop.paid) == 2)
    assert desktop.log("start")[0]["at"] <= opened + 2 * drain.POLL, "it looks again by itself"
    assert "this machine's room" in [e["by"] for e in desktop.log("held") if e["budget"] == BUDGET]


def test_a_command_that_is_not_there_is_an_answer_too(desktop: Desktop) -> None:
    def missing(command: list[str]):
        raise FileNotFoundError("no such meter")

    desktop.answers["meter"] = missing
    desktop.stand.run(lambda: len(desktop.log("reading")) == 2)
    assert desktop.log("reading")[0]["budgets"]["claude/personal"] == {"error": "no such meter"}


def test_a_second_loop_refuses_and_the_status_tells_whether_one_runs(own) -> None:
    loop = drain.Loop()
    assert json.loads(own.says("status", "--json"))["running"] is True
    assert "a loop runs already" in own.refuses("run")
    os.close(loop.held)
    assert json.loads(own.says("status", "--json"))["running"] is False


def test_a_loop_starts_while_another_command_looks_whether_one_runs(own) -> None:
    drain.Log()
    looks = (drain.DIR / "loop.lock").open("w")
    fcntl.flock(looks, fcntl.LOCK_SH)
    own.monkeypatch.setattr(drain.select, "select", lambda *_: looks.close())
    loop = drain.Loop()
    os.close(loop.held)


def test_a_watch_prints_a_line_a_change_and_none_where_nothing_changed(own, capsys) -> None:
    changes = iter([lambda: own.says("prompt", "videos"), lambda: put("left", job="x", budget=BUDGET, new=1, backfill=0)])
    seen = []

    def change(*_) -> None:
        seen.append(capsys.readouterr().out)
        if not (do := next(changes, None)):
            raise KeyboardInterrupt
        do()

    own.monkeypatch.setattr(drain, "readable", change)
    assert own.refuses("watch") == ""
    assert [json.loads(line)["prompt"] for said in seen for line in said.splitlines()] == ["", "videos"]


def test_the_points_of_the_last_hour_start_over_with_the_week(own) -> None:
    for used in (90, 95, 2, 3):
        read(used)
    assert json.loads(own.says("status", "--json"))["budgets"][BUDGET]["burn"] == 1


def test_a_run_whose_end_stands_in_the_log_twice_ended_once(own) -> None:
    own.job("videos", VIDEOS)
    put("start", run="a", budget=BUDGET, job="videos", entry=None)
    for _ in range(2):
        put("end", run="a", outcome="done", item="1", title="one", error=None)
    assert json.loads(own.says("status", "--json"))["jobs"]["videos"]["done"] == 1


def test_a_host_that_can_watch_no_more_directories_says_so(own, capsys) -> None:
    with pytest.raises(SystemExit):
        drain.Inotify(own.home / "none")
    assert "cannot watch" in capsys.readouterr().err


def test_the_script_run_by_its_path_is_the_command_line(own, capsys) -> None:
    own.monkeypatch.setenv("DRAIN_DIR", str(own.home / "state"))
    own.monkeypatch.setattr(sys, "argv", ["drain", "prompt"])
    runpy.run_path(str(DRAIN), run_name="__main__")
    assert capsys.readouterr().out == "none\n"


@pytest.mark.parametrize("by", ["file", "variable"])
def test_on_another_host_than_the_drains_a_command_becomes_the_same_one_there(own, by: str) -> None:
    if by == "file":
        (own.home / "host").write_text("pc\n")
    else:
        own.monkeypatch.setenv("DRAIN_HOST", "pc")
    own.monkeypatch.setattr(drain, "WHO", "an agent")
    own.monkeypatch.setattr(drain.Path, "home", lambda: DRAIN.parents[1])
    went = []
    own.monkeypatch.setattr(drain.subprocess, "call", lambda words: went.append(words) or 5)
    with pytest.raises(SystemExit) as ended:
        own.says("prompt", "it's $HOME; first")
    *_, host, order = went[0]
    assert (ended.value.code, host) == (5, "pc")
    *_, dashes, sh, c, line = shlex.split(order)
    assert (dashes, sh, c) == ("--", "sh", "-c")
    # What the far shell makes of the line, with `env` standing for the program it would start.
    words = shlex.split(line)
    assert words[1:] == ["env", "DRAIN_WHO=an agent", "bin/drain", "prompt", "it's $HOME; first"]
    own.monkeypatch.setattr(drain, "readable", lambda *_: sys.exit(1))
    assert "waits until this machine leads; pc" in own.refuses("run"), "a second loop would work beside the first"
    own.monkeypatch.setenv("DRAIN_DIR", str(own.home / "state"))
    assert own.says("prompt") == "none\n", "a log named by hand is read here"


def leads(own, name: str, number: int = 1) -> None:
    """Names the machine that leads, and lets this one have taken over whatever it is named for."""
    (own.home / "machines.json").write_text(json.dumps([{"name": one, "ssh": f"max@{one}", "queue": "/mx/bin/queue"} for one in (os.uname().nodename, "laptop")]))
    drain.leading.write("heard", f"{number} {name} pc")
    drain.leading.begin(drain.leading.Lead(number, name), 0, {})


def test_once_the_lead_has_moved_the_drain_is_where_it_is(own) -> None:
    (own.home / "host").write_text("elsewhere\n")
    leads(own, "laptop")
    assert drain.elsewhere() == "max@laptop" and not drain.may_run()
    leads(own, os.uname().nodename, 2)
    assert drain.elsewhere() is None and drain.may_run(), "whatever the file of before the first move says"


def test_a_command_refused_under_a_lead_that_is_over_goes_to_the_machine_that_leads_now(own) -> None:
    own.monkeypatch.setattr(drain.Path, "home", lambda: DRAIN.parents[1])
    leads(own, "laptop", 2)
    went = []

    def call(words: list[str]) -> int:
        order = shlex.split(words[-1])
        went.append(order[order.index("--") - 3:order.index("--")])
        return drain.leading.REFUSED

    moves = iter([("laptop", 3), (os.uname().nodename, 4)])
    own.monkeypatch.setattr(drain.subprocess, "call", call)
    own.monkeypatch.setattr(drain.leading, "ask_around", lambda *_: leads(own, *next(moves)))
    assert own.says("prompt") == "none\n", "that one is this machine"
    assert went == [["2", "laptop", "pc"], ["3", "laptop", "pc"]]


def test_a_command_broken_off_on_another_host_ends_quietly(own) -> None:
    own.monkeypatch.setattr(drain.Path, "home", lambda: DRAIN.parents[1])
    leads(own, "laptop")

    def interrupted(words: list[str]) -> int:
        raise KeyboardInterrupt

    own.monkeypatch.setattr(drain.subprocess, "call", interrupted)
    with pytest.raises(SystemExit) as ended:
        own.says("watch")
    assert ended.value.code == 130


@pytest.mark.parametrize("moves", ["as the loop starts", "in a step"])
def test_a_loop_ends_once_another_machine_leads_and_waits_until_this_one_does(own, moves: str) -> None:
    here, waited = os.uname().nodename, drain.wait_for_the_lead
    leads(own, here)
    own.monkeypatch.setattr(drain.leading, "ask_around", lambda *_: {})
    if moves == "in a step":
        own.monkeypatch.setattr(drain.Loop, "step", lambda self, now: leads(own, "laptop", 2))
    else:
        own.monkeypatch.setattr(drain.Loop, "step", lambda self, now: pytest.fail("it runs beside the new leader's"))
        own.monkeypatch.setattr(drain, "wait_for_the_lead", lambda: waited() or leads(own, "laptop", 2))
    own.monkeypatch.setattr(drain.signal, "signal", lambda *_: None)
    own.monkeypatch.setattr(drain.signal, "set_wakeup_fd", lambda *_: None)
    again = []
    own.monkeypatch.setattr(os, "execv", lambda *args: again.append(args[1]))
    own.says("run")
    assert len(again) == 1 and not drain.loop_runs()
    own.monkeypatch.setattr(drain, "wait_for_the_lead", waited)
    own.monkeypatch.setattr(drain, "readable", lambda *_: leads(own, here, 3))
    own.monkeypatch.setattr(drain, "Loop", lambda lead: SimpleNamespace(loop=lambda: again.append("runs"), led_away=False))
    own.says("run")
    assert again[1:] == ["runs"]


def test_a_loop_on_a_log_of_its_own_asks_nobody_who_leads(own) -> None:
    leads(own, "laptop")
    own.monkeypatch.setattr(drain.leading, "ask_around", lambda *_: pytest.fail("asked"))
    own.monkeypatch.setenv("DRAIN_DIR", str(drain.DIR))
    ran = []
    own.monkeypatch.setattr(drain, "Loop", lambda *_: SimpleNamespace(loop=lambda: ran.append("runs")))
    own.says("run")
    assert ran == ["runs"]


def test_a_machine_that_lets_go_of_the_lead_ends_what_its_drain_runs(own) -> None:
    own.says("_let-go")
    assert not drain.DIR.exists(), "none has run here"
    put("start", run="r1", job="videos", budget=BUDGET, entry="videos")
    ended = []
    own.monkeypatch.setattr(drain, "end", ended.append)
    asked = threading.Event()
    with (drain.DIR / "loop.lock").open("w") as loop:
        fcntl.flock(loop, fcntl.LOCK_EX)
        own.monkeypatch.setattr(drain, "fcntl", SimpleNamespace(**vars(fcntl) | {"flock": lambda *how: asked.set() or fcntl.flock(*how)}))
        lets_go = threading.Thread(target=drain.let_go, daemon=True)
        lets_go.start()
        assert asked.wait(60) and ended == [], "a loop that still runs may start another"
        put("start", run="r2", job="videos", budget="claude/personal", entry="videos")
    lets_go.join(60)
    assert not lets_go.is_alive() and sorted(ended) == ["r1", "r2"]


def test_a_drain_outside_the_home_directory_has_no_place_on_another_host(own) -> None:
    own.monkeypatch.setenv("DRAIN_HOST", "pc")
    own.monkeypatch.setattr(drain.Path, "home", lambda: own.home)
    assert "is not under the home directory" in own.refuses("status")


def test_a_reader_that_goes_away_is_no_error(own) -> None:
    def gone(*_) -> None:
        raise BrokenPipeError

    own.monkeypatch.setattr(drain, "described", gone)
    own.monkeypatch.setattr(os, "dup2", lambda *_: None)
    assert own.says("status") == ""
