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
    print(json.dumps({"title": f"item {item}"}), flush=True)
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


@pytest.mark.full_path
@pytest.mark.starts_process
@pytest.mark.parametrize("goes", ["reader", "caller"])
def test_a_command_on_another_host_ends_with_its_reader_or_its_caller(tmp_path: Path, goes: str) -> None:
    (tmp_path / "ssh").write_text('#!/bin/sh\necho $$\nexec sleep 600\n')
    (tmp_path / "ssh").chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != "DRAIN_DIR"} | {"DRAIN_HOST": "pc", "XDG_STATE_HOME": str(tmp_path), "MACHINES_FILE": str(tmp_path / "none.json"), "PATH": f"{tmp_path}:{os.environ['PATH']}"}
    with subprocess.Popen([DRAIN, "watch"], stdout=subprocess.PIPE, text=True, env=env) as watch:
        try:
            with open(os.pidfd_open(int(watch.stdout.readline()))) as ssh:
                watch.stdout.close() if goes == "reader" else watch.terminate()
                assert select.select([ssh], [], [], 20)[0], "the ssh goes on"
        finally:
            watch.terminate()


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
        item, _, _ = desk.claim()
        desk.until(lambda s: [i["title"] for i in s["budgets"][BUDGET]["items"]] == [f"item {item}"], "the title of what runs")
        desk.drain("stop", "--why", "a game")
        assert desk.paid() == Counter()
        desk.until(running(0), "nothing running")
        lines = desk.log()
        assert [e["outcome"] for e in lines if e["type"] == "end"] == ["stopped"]
        assert [e["why"] for e in lines if e["type"] == "limit" and e["to"]["paused"]] == ["a game"] * len(drain.BUDGETS)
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
    points are used evenly over the part `during` of its time, and max uses `his` points an hour beside them until `gone`. The meter says nothing in
    `silent` and takes `lag` seconds to answer, and an item started in `offline` finds no connection when it is done and
    costs nothing. `before` points were used when it begins, and where `five` is given, so many fill a five-hour window."""

    def __init__(self, rate: float, until: float, costs: dict[str, tuple[float, float]], his: float = 0,
                 silent: tuple[float, float] = (0, 0), offline: tuple[float, float] = (0, 0), lag: float = 0,
                 before: float = 0, five: float | None = None, gone: float = float("inf"), during: tuple[float, float] = (0, 1)):
        self.state, self.jobs = drain.State(), {name: drain.Job(name, ("x",), (BUDGET,)) for name in costs}
        self.now, self.costs, self.his, self.silent, self.offline = 1000.0, costs, his, silent, offline
        self.his_end, self.during = gone, during
        self.lag, self.asked = lag, None  # the reading the meter has yet to give
        self.gone: set[str] = set()
        self.before, self.five, self.window = before, five, (self.now, before)  # when the five-hour window began, and what was used by then
        self.starts: list[tuple[str, float]] = []
        off = drain.asdict(drain.Limits())
        self.fold("limit", budget=BUDGET, **{"from": off, "to": {**off, "rate": rate, "until": until}})

    def fold(self, kind: str, **fields: object) -> None:
        self.state.fold({"at": self.now, "who": "loop", "type": kind, "why": "", **fields})

    def used(self) -> float:
        begins, ends = self.during
        return self.before + self.by_him() + sum(
            self.costs[job][0] * min(max((self.now - at) / self.costs[job][1] - begins, 0) / (ends - begins), 1) for job, at in self.starts)

    def by_him(self) -> float:
        return self.his * (min(self.now, self.his_end) - 1000) / 3600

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
DURING = st.sampled_from([(0, 1), (0, 0.1), (0.9, 1)])
SPANS = st.tuples(st.floats(1000, 10000), st.floats(0, 10000)).map(lambda a: (a[0], a[0] + a[1]))


@settings(max_examples=25, deadline=None)
@given(rate=st.floats(0.5, 200), until=st.floats(5, 100), cost=COSTS, his=st.floats(0, 5), silent=SPANS, offline=SPANS, lag=st.floats(0, 110), during=DURING)
@example(rate=28, until=11, cost=(1, 409), his=0, silent=(1000, 1000), offline=(1081, 1850), lag=0, during=(0, 1))  # items that stall
@example(rate=29, until=98.1796875, cost=(0.6293749857058938, 41), his=0, silent=(1000, 1000), offline=(1000, 1000), lag=0, during=(0, 1))  # readings that cut items unevenly
@example(rate=150, until=10, cost=(1, 1350), his=0, silent=(3500, 9500), offline=(1000, 1000), lag=0, during=(0.9, 1))  # items that use their points at their end
@example(rate=4, until=35.98, cost=(1, 600), his=0, silent=(1000, 1000), offline=(1000, 1000), lag=0, during=(0, 0.1))  # more readings than are kept
def test_no_start_takes_the_week_past_its_cap_or_the_rate_or_goes_without_a_fresh_reading(rate, until, cost, his, silent, offline, lag, during) -> None:
    week = Week(rate, until, {"stand-in": cost}, his, silent, offline, lag, during=during)
    for _ in range(2500):
        if not week.step():
            continue
        # The one thing the reading cannot hold is what max has used in the minutes since.
        assert his * (week.now - 1000) / 3600 + week.points() <= until + his * 900 / 3600 + 1e-6
        assert week.now - week.state.readings[BUDGET]["at"] < 900
        assert len(week.state.runs) <= 12
        if during != (0, 1):
            continue  # the pace goes by what a second costs, which an item that uses its points at one end shows late
        since = week.starts[1][1] if len(week.starts) > 1 else week.now
        # The points of what started since the second item, the last aside, are what the rate gave in that time. One that
        # will find no connection reads as cheap until it ends, which is worth less than two.
        slack = 2 * cost[0] if week.gone else 0
        assert week.points(since, week.now) <= rate * (week.now - since) / 3600 * 1.02 + slack + 1e-6


@settings(max_examples=15, deadline=None)
@given(rate=st.floats(2, 60), until=st.floats(5, 100), one=COSTS, other=COSTS, turns=st.lists(st.integers(1, 40), min_size=2, max_size=6), during=DURING)
@example(rate=140, until=7.5, one=(0.4756, 544), other=(0.97, 1041), turns=[2, 17, 15, 1], during=(0, 1))  # the dear one reads as cheap
def test_two_jobs_that_cost_unlike_amounts_keep_to_the_cap_and_the_rate_together(rate, until, one, other, turns, during) -> None:
    week = Week(rate, until, {"one": one, "other": other}, during=during)
    plan = [{"job": ("one", "other")[i % 2], "items": n} for i, n in enumerate(turns)] + [{"job": "one", "items": None}]
    week.fold("plan", **{"from": None, "to": {BUDGET: plan}})
    for _ in range(1500):
        week.step()
    assert week.points() <= until + 1e-6
    # An hour may hold beside its rate the item at each end of it, and what the readings had yet to tell apart.
    for _, at in week.starts if during == (0, 1) else ():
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
    asked and what starts. `his` is what max uses in points an hour, by the hour of the week or as one number for its first two days, an item is `cost` points in
    `lasts` seconds, and the meter fails while `fails` holds of the hours since the start."""

    def __init__(self, cost: float, his: float | Callable[[float], float], lasts: float = 900, fails: Callable[[float], bool] = lambda hours: False, tick: int = 60):
        self.log, self.state, self.now, self.asked = [], drain.State(), 0.0, float("-inf")
        self.jobs = {"reviews": drain.Job("reviews", ("x",), (BUDGET,))}
        self.cost, self.his, self.lasts, self.fails = cost, his if callable(his) else lambda hour: his if hour < 48 else 0, lasts, fails
        self.tick = tick  # seconds a step takes
        self.used, self.ended, self.daily = 0.0, [], []

    def append(self, kind: str, who: str, why: str = "", **fields: object) -> None:
        self.log.append({"at": self.now, "who": who, "type": kind, "why": why, **fields})
        self.state.fold(self.log[-1])

    def restart(self) -> None:
        """A loop started again has what the log gives it, and asks the meter at once."""
        self.state, self.asked = drain.State(), float("-inf")
        for event in self.log:
            self.state.fold(event)

    def run(self, hours: float) -> None:
        for _ in range(int(hours * 3600 / self.tick)):
            self.step()

    def step(self) -> None:
        self.now += self.tick
        self.used += self.cost * len(self.state.runs) * self.tick / self.lasts + self.his(self.now % WEEK / 3600) * self.tick / 3600
        if self.now % 86400 == 0:
            self.daily.append(self.used)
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
        if isinstance(found := drain.decide(self.state, self.jobs, BUDGET, self.now), drain.Start):
            self.append("start", "loop", run=str(self.now), budget=BUDGET, job=found.job, entry=found.entry)

    def starts(self) -> list[float]:
        """The hours at which items started."""
        return [e["at"] / 3600 for e in self.log if e["type"] == "start"]


@pytest.mark.parametrize(("cost", "dearer", "hour", "over"), [(0.4, 0.4, 0, 0), (4, 4, 0, 0), (0.4, 1.6, 100, 0), (0.4, 1.6, 166, 1)],
                         ids=["runs of 0.4 points", "a first run four times as dear as counted", "dearer from hour 100 on", "dearer in the last two hours, a point over"])
def test_a_limit_without_an_end_spends_each_week_evenly_to_just_below_its_cap(cost: float, dearer: float, hour: float, over: float) -> None:
    weeks = Weeks(cost, his=0.3)
    drain.limit(weeks, BUDGET, "hypervisor", "", until=90.0, words="up to 90 %")
    weeks.run(hour)
    weeks.cost = dearer
    weeks.run(168 - hour)
    assert 90 - 1.5 * dearer - 0.5 < weeks.ended[0] <= 90 + over + 1e-6
    if hour != 166:
        days = [b - a for a, b in zip([0, *weeks.daily], weeks.daily)]
        assert weeks.daily[2] < 90 * 3 / 7 + 0.3 * 48 and all(90 / 7 * 0.3 < day < 90 / 7 * 1.6 for day in days), "neither empty on its third day nor idle on any"
    weeks.restart()
    weeks.run(168)
    assert 90 - 1.5 * dearer - 0.5 < weeks.ended[1] <= 90 + 1e-6, "the limit holds over the reset"


def test_a_limit_with_an_end_is_spent_by_then_and_leaves_the_budget_off() -> None:
    weeks = Weeks(0.4, his=0)
    drain.limit(weeks, BUDGET, "hypervisor", "", until=60.0, by=100 * 3600.0, words="up to 60 %")
    weeks.run(50)
    assert weeks.used == pytest.approx(30, abs=1.5)
    weeks.run(50)
    assert 58.5 < weeks.used <= 60 + 1e-6
    weeks.run(100)
    assert max(weeks.starts()) < 100 and weeks.state.limits[BUDGET] == drain.Limits()


def test_a_limit_whose_end_lies_past_the_reset_is_spent_in_both_weeks() -> None:
    weeks = Weeks(0.4, his=0)
    drain.limit(weeks, BUDGET, "hypervisor", "", until=60.0, by=216 * 3600.0, words="up to 60 %")
    weeks.run(300)
    assert 58.5 < weeks.ended[0] <= 60 + 1e-6 and 58.5 < weeks.used <= 60 + 1e-6 and 214 < max(weeks.starts()) < 216


def test_what_an_outage_left_undone_is_spread_over_what_is_left() -> None:
    weeks = Weeks(0.4, his=0, fails=lambda hours: 50 < hours < 90)
    drain.limit(weeks, BUDGET, "max", "", until=97.0, words=None)
    weeks.run(90)
    left = 97 - weeks.used
    weeks.run(39)
    assert 97 - weeks.used == pytest.approx(left / 2, rel=0.05), "half the time that was left is over"
    weeks.run(39)
    assert not [h for h in weeks.starts() if 50.3 < h < 90] and 95.5 < weeks.ended[0] <= 97 + 1e-6


TEAM = st.lists(st.floats(0, 3), min_size=14, max_size=14)  # points an hour, by the half day


@settings(max_examples=10, deadline=None)
@given(team=TEAM, cost=st.floats(0.2, 3), lasts=st.sampled_from([300, 900, 3600]))
@example(team=[3] + [0] * 13, cost=1, lasts=900)
@example(team=[0] * 7 + [3] + [0] * 6, cost=1, lasts=900)
def test_a_limit_to_the_line_never_takes_the_week_above_the_share_of_it_that_has_passed(team: list[float], cost: float, lasts: int) -> None:
    his = lambda hour: team[int(hour // 12) % 14]
    weeks = Weeks(cost, his, lasts, tick=300)
    weeks.jobs = {"reviews": drain.Job("reviews", ("x",), (BUDGET,), points=cost)}
    drain.limit(weeks, BUDGET, "hypervisor", "", until=97.0, line=True, words="at or below the line")
    teams, started = 0.0, 0
    for step in range(1, 168 * 12):
        weeks.step()
        teams += his(step / 12) / 12
        if len(weeks.starts()) > started:
            started = len(weeks.starts())
            # What was started counts whole. The reading is of this step, so it holds all that the team used.
            assert weeks.state.readings[BUDGET]["at"] == weeks.now
            assert teams + started * cost <= min(100 * step / (168 * 12), 97) + 1e-6
    if teams < 80:
        assert weeks.used > 97 - 2 * cost - 1.5, "and what the team leaves is used"


def test_what_is_free_below_the_line_goes_at_once_and_what_is_above_it_waits_for_the_line() -> None:
    hour = lambda share: share * 1.68
    behind = Weeks(0.5, his=lambda h: 2 if h < 10 else 0)
    behind.run(hour(30))
    drain.limit(behind, BUDGET, "max", "", until=97.0, line=True, words=None)
    behind.run(6)
    assert behind.used == pytest.approx(100 * (hour(30) + 6) / 168, abs=1.5), "10 points were free"
    ahead = Weeks(0.5, his=lambda h: 4.5 if h < 10 else 0)
    drain.limit(ahead, BUDGET, "max", "", until=97.0, line=True, words=None)
    ahead.run(hour(30))
    assert ahead.starts() == [] and ahead.used == pytest.approx(45, abs=0.1)
    ahead.run(hour(20))
    assert hour(45) < ahead.starts()[0] < hour(46.5)


def test_a_budget_nothing_is_set_for_never_starts_though_its_week_goes_unused() -> None:
    weeks = Weeks(0.4, his=0)
    weeks.run(2 * 168)
    assert weeks.starts() == []


class Past:
    """What the log says of one job on one budget, each line at a second of its own."""

    def __init__(self, rate: float, resets_at: float = WEEK):
        self.state, self.jobs, self.resets_at = drain.State(), {"videos": drain.Job("videos", ("x",), (BUDGET,))}, resets_at
        off = drain.asdict(drain.Limits())
        self.fold(0, "limit", budget=BUDGET, **{"from": off, "to": {**off, "rate": rate, "until": 100.0}})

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


@settings(max_examples=15, deadline=None)
@given(rate=st.floats(5, 10), cost=COSTS, his=st.floats(5, 10), worked=st.floats(0.2, 0.4))
@example(rate=6, cost=(0.25, 1011), his=9, worked=0.375)  # he stopped partway through a stretch that holds most of the work
def test_the_points_max_used_beside_less_than_half_of_the_drains_work_are_not_the_drains(rate, cost, his, worked) -> None:
    hours = 30 / rate
    week = Week(rate, 100, {"stand-in": cost}, his, gone=1000 + worked * hours * 3600)
    while week.now < 1000 + hours * 3600 and week.used() < 95:
        week.step()
    by_drain = week.used() - week.by_him()
    # What an item costs is read over stretches of two points, and few points make few stretches, one of them partly his.
    assert abs(drain.whose(week.state, BUDGET, week.now)["drained"] - by_drain) <= 0.1 * by_drain + (2 if by_drain >= 8 else 6)


def test_two_jobs_side_by_side_split_what_the_week_rose_by() -> None:
    both = [drain.Span(at, 3, {f"v{at}": ("videos", 60), f"p{at}": ("pictures", 60)}) for at in range(10)]
    alone = [drain.Span(at, 1, {f"v{at}": ("videos", 60)}) for at in range(10, 20)]
    found = drain.told_apart([*both, *alone]).used(0)
    assert found == {"videos": pytest.approx(19, abs=1), "pictures": pytest.approx(18, abs=1)}  # the span at 0 is not since 0


def test_the_work_that_waits_is_what_was_counted_less_what_was_done_since_at_what_an_item_costs() -> None:
    week = Week(20, 100, {"videos": (0.5, 600)})
    waits = lambda: [w["points"] for w in drain.queued(week.state, week.jobs, BUDGET, week.now)]
    assert waits() == [None]  # nobody has counted yet
    week.fold("left", job="videos", budget=BUDGET, new=3, backfill=97)
    while week.state.done.get("videos", 0) < 20:
        week.step()
    assert waits() == [pytest.approx(80 * 0.5, rel=0.1)]
    week.fold("end", run=next(iter(week.state.runs)), outcome="failed", item="x", title=None, error="refused")
    assert waits() == [pytest.approx(80 * 0.5, rel=0.1)]
    week.fold("plan", **{"from": None, "to": {BUDGET: [{"job": "videos", "items": 30}, {"job": "videos", "items": 10}, {"job": "gone", "items": None}]}})
    assert waits() == [pytest.approx(40 * 0.5, rel=0.1)]
    week.fold("plan", **{"from": None, "to": {BUDGET: [{"job": "videos", "items": 30}, {"job": "videos", "items": None}]}})
    assert waits() == [pytest.approx(80 * 0.5, rel=0.1)], "no item counts twice"
    work = drain.queued(week.state, week.jobs, BUDGET, week.now)
    assert drain.top_speed(week.state, BUDGET, work) == pytest.approx(12 * 0.5 * 6, rel=0.1), "twelve at once, each six times an hour"
    week.fold("left", job="videos", budget=BUDGET, new=0, backfill=0)
    assert waits() == []


def test_a_job_that_got_dearer_is_counted_at_its_new_cost_once_most_of_a_week_ran_at_it() -> None:
    state, half_hour, used = drain.State(), 1800, 0.0
    state.fold({"at": 0, "who": "loop", "type": "start", "why": "", "run": "a", "budget": BUDGET, "job": "videos", "entry": None})
    for n in range(1, 781):
        used += 0.05 if n <= 600 else 0.25
        state.fold({"at": n * half_hour, "who": "loop", "type": "reading", "why": "", "read_at": n * half_hour,
                    "budgets": {BUDGET: {"used": used, "resets_at": None, "five_hour": None}}})
    assert drain.told_apart(state.spans[BUDGET]).used(732 * half_hour)["videos"] == pytest.approx(12)


def test_from_a_pause_on_nothing_starts_and_from_a_resume_on_it_goes_on() -> None:
    week = Week(50, 100, {"stand-in": (0.5, 60)})
    on, count = week.state.limits[BUDGET], []
    for paused in (False, True, False):
        week.fold("limit", budget=BUDGET, **{"from": drain.asdict(on), "to": {**drain.asdict(on), "paused": paused}})
        count.append(sum(week.step() for _ in range(200)))
    assert count[0] > 0 and count[1] == 0 and count[2] > 0


@pytest.mark.parametrize(("at", "to", "limit"), [
    (30, {"rate": 25.0, "until": 60.0, "every_week": False, "by_hand": True}, (60.0, 5000.0, 25.0, None)),
    (6000, {"rate": 25.0, "until": 60.0, "every_week": False, "by_hand": True}, (60.0, 6000 + WEEK, 25.0, None)),
    (30, {"rate": 5.0, "until": 97.0, "every_week": True, "by_hand": True, "lapse_hours": 24.0, "lapse_left": 80.0}, (97.0, None, 5.0, None)),
    (30, {"rate": 0.0, "until": 100.0, "every_week": False}, (0.0, None, None, "")),
], ids=["of one week", "of one week, set after the last reset a reading gave", "of every week", "off"])
def test_a_log_written_before_the_words_ruled_is_still_read(at: float, to: dict, limit: tuple) -> None:
    past = Past(rate=1, resets_at=5000.0)
    past.read(10, used=10)
    past.fold(20, "lapse", budget=BUDGET, used=10, resets_at=5000)
    past.fold(at, "limit", budget=BUDGET, **{"from": to, "to": {**to, "paused": False}})
    now = past.state.limits[BUDGET]
    assert (now.until, now.by, now.rate, now.words) == limit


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


def by_words(own, budget: str, until: float, rate: float) -> None:
    """A limit the hypervisor read from the prompt, whatever it says."""
    if own.says("prompt") == "none\n":
        own.says("prompt", "all of it", "--who", "hypervisor")
    own.says("set", budget, "--until", str(until), "--rate", str(rate), "--who", "hypervisor", "--words", own.says("prompt"))


def read(used: float, five_hour: dict | None = None, resets_in: float = 3600.0, budget: str = BUDGET) -> None:
    now = drain.time.time()
    put("reading", read_at=now, budgets={budget: {"used": used, "resets_at": now + resets_in, "five_hour": five_hour}})


def says_of(own, budget: str = BUDGET) -> str:
    return json.loads(own.says("status", "--json"))["budgets"][budget]["says"]


def test_a_watch_ends_once_nobody_reads_it(own) -> None:
    there, here = os.pipe()
    own.monkeypatch.setattr(sys, "stdout", os.fdopen(here, "w"))
    watch = threading.Thread(target=drain.Watch().run, daemon=True)
    watch.start()
    with os.fdopen(there) as lines:
        assert set(json.loads(lines.readline())["budgets"]) == set(drain.BUDGETS)
    watch.join(20)
    assert not watch.is_alive()


def test_every_change_is_a_line_that_says_who_changed_what_and_why(own) -> None:
    own.job("videos", VIDEOS)
    own.says("set", BUDGET, "--rate", "25", "--until", "60", "--who", "max", "--why", "a day off")
    own.says("prompt", "mostly videos", "--who", "max")
    own.says("plan", json.dumps({BUDGET: [{"job": "videos", "items": 4}]}), "--who", "hypervisor", "--why", "he said videos")
    read(9)
    lines = [line.split(" ", 2)[2] for line in own.says("log").splitlines()]
    assert lines == [f'max limit budget={BUDGET} until=0.0 -> 60.0 rate=None -> 25.0 words="" -> by hand (a day off)',
                     'max prompt "" -> "mostly videos"',
                     f'hypervisor plan null -> {{"{BUDGET}": [{{"job": "videos", "items": 4}}]}} (he said videos)']
    assert own.says("prompt") == "mostly videos\n"
    assert json.loads(own.says("log", "--json", "--every").splitlines()[-1])["type"] == "reading"
    own.says("plan", "null")
    assert own.says("plan") == "null\n"


@pytest.mark.parametrize(("args", "why"), [
    (("set", "agy/gemma", "--rate", "1", "--until", "100"), "no budget agy/gemma; the budgets are claude/personal, claude/helferline, agy/gemini, agy/3p"),
    (("set", BUDGET, "--rate", "0", "--until", "100"), "--rate is above 0, or none; --until 0 turns a budget off"),
    (("set", BUDGET, "--until", "101"), "--until is from 0 to 100"),
    (("set", BUDGET, "--until", "50", "--by", "Sunday"), '--by is a moment as "2027-01-08 18:00", not Sunday'),
    (("set", BUDGET, "--until", "50", "--by", ""), '--by is a moment as "2027-01-08 18:00", not '),
    (("set", BUDGET, "--until", "50", "--by", "2026-12-01 18:00"), "--by 2026-12-01 18:00 is over"),
    (("set", BUDGET, "--until", "50", "--words", "up to 50 %"), 'the prompt does not say "up to 50 %"'),
    (("set", BUDGET, "--until", "50", "--words", " "), "--words names the words of the prompt"),
    (("set", BUDGET, "--until", "50", "--who", "hypervisor"), "--words names the words of the prompt"),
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
    assert says_of(own) == "off: nothing is set for it"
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
    assert says_of(own) == "paused" and says_of(own, "agy/3p") == "off: nothing is set for it"
    assert own.says("log").count("paused=False -> True") == 1
    assert f"loop start run=a budget={BUDGET} job=videos" in own.says("log")


def test_his_words_become_a_limit_that_says_which_words_and_how_they_were_read(own) -> None:
    own.job("videos", VIDEOS)
    now = time.mktime((2027, 1, 7, 12, 0, 0, 0, 0, -1))
    own.monkeypatch.setattr(drain, "time", SimpleNamespace(time=lambda: now, strftime=time.strftime, localtime=time.localtime, monotonic=time.monotonic))
    read(10, resets_in=6 * 86400)
    own.says("prompt", "You may use up to 60 % of Gemini\nuntil Sunday evening, then leave it", "--who", "max")
    assert "  read as: the hypervisor has not said yet\n" in own.says("status")
    said = own.says("set", BUDGET, "--until", "60", "--by", "2027-01-10 18:00", "--who", "hypervisor", "--words", "up to 60 % of gemini until Sunday evening")
    assert said == f"{BUDGET}: up to 60 until 2027-01-10 18:00, spread evenly, now {50 / 78:.3g} points an hour\n"
    own.says("read-as", "Gemini up to 60 % until Sunday 18:00", "--who", "hypervisor")
    own.says("prompt", own.says("prompt").rstrip("\n"), "--who", "max")
    state = json.loads(own.says("status", "--json"))
    budget = state["budgets"][BUDGET]
    assert (budget["until"], budget["by"], budget["rate"], budget["from"]) == (60, now + 78 * 3600, None, "words")
    assert state["read_as"] == "Gemini up to 60 % until Sunday 18:00" and says_of(own) == "videos is next"
    assert '  from the words "up to 60 % of gemini until Sunday evening"\n' in own.says("status")
    own.says("set", BUDGET, "--until", "60", "--by", "2027-01-10T18:00+05:00", "--who", "hypervisor", "--words", "up to 60 %")
    assert json.loads(own.says("status", "--json"))["budgets"][BUDGET]["by"] == 1_799_586_000, "2027-01-10 13:00 UTC"
    now += 78 * 3600
    assert says_of(own) == "off: the time of its limit is over", "with no loop to end it, too"
    own.says("prompt", "leave it all")
    assert json.loads(own.says("status", "--json"))["read_as"] is None


def test_a_budget_above_the_line_says_so_and_when_its_next_item_may_start(own) -> None:
    own.job("videos", VIDEOS)
    now = time.mktime((2027, 1, 7, 12, 0, 0, 0, 0, -1))
    own.monkeypatch.setattr(drain, "time", SimpleNamespace(time=lambda: now, strftime=time.strftime, localtime=time.localtime))
    own.says("prompt", "let's keep it at or below the line of %week passed")
    said = own.says("set", BUDGET, "--until", "97", "--line", "--who", "hypervisor", "--words", "at or below the line of %week passed")
    assert said == f"{BUDGET}: up to 97 each week, never above the share of the week that has passed\n"
    day = WEEK / 7
    read(60, resets_in=3.5 * day)
    # 61 points are 11 above the half of the week that is gone: 18 h 28 min.
    assert says_of(own) == ("at the line: 60.0 points are used and 0.0 running, with 50.0 % of the week gone; "
                            "the next item, videos at up to 1.0 points, may start Fri 06:28")
    read(48, resets_in=3.5 * day)
    assert says_of(own) == "videos is next"
    put("start", run="a", budget=BUDGET, job="videos", entry=None)
    now += 60
    put("end", run="a", outcome="done", item="1", title="one", error=None)
    now += 120
    read(49.5, resets_in=3.5 * day)
    put("start", run="b", budget=BUDGET, job="videos", entry=None)
    # What one costs: the 1.5 points it rose by, and the 0.1 a reading of Gemini may leave unseen.
    # With both items 52.7 points, which the line is at 4 h 32 min after 12:03.
    assert "49.5 points are used and 1.6 running" in says_of(own) and "videos at up to 1.6 points, may start Thu 16:35" in says_of(own)
    put("reading", read_at=now, budgets={BUDGET: {"used": 0, "resets_at": None, "five_hour": None}})
    assert says_of(own) == "at the line, which stands at 0 until somebody's first use begins the week"
    own.says("set", BUDGET, "--until", "97", "--line", "--rate", "2", "--who", "max")
    assert "the week that has passed, 2 points an hour\n" in own.says("status")
    assert json.loads(own.says("status", "--json"))["budgets"][BUDGET]["line"] is True
    own.says("set", BUDGET, "--until", "97", "--who", "max")
    assert json.loads(own.says("status", "--json"))["budgets"][BUDGET]["line"] is False, "a limit is set whole"


def test_a_rate_still_paces_what_is_free_below_the_line() -> None:
    weeks = Weeks(0.5, his=0)
    weeks.run(84)
    drain.limit(weeks, BUDGET, "max", "", until=97.0, line=True, rate=1.0, words=None)
    weeks.run(20)
    assert 17 < weeks.used <= 20.5


def test_a_limit_set_by_hand_stands_until_the_words_or_the_limit_change(own) -> None:
    own.says("prompt", "up to 60 % of Gemini")
    words = ("set", BUDGET, "--until", "60", "--who", "hypervisor", "--words", "up to 60 % of Gemini")
    of = lambda: [json.loads(own.says("status", "--json"))["budgets"][BUDGET][k] for k in ("until", "from")]
    own.says(*words)
    own.says("set", BUDGET, "--until", "30", "--who", "max")
    own.says("prompt", "up to 60 % of Gemini")
    for refused in (words, ("set", BUDGET, "--until", "0", "--who", "hypervisor")):
        assert "was set by hand since the prompt last changed, and that stands" in own.refuses(*refused)
    own.says("pause", BUDGET)
    assert own.says("set", BUDGET, "--until", "30", "--who", "max").endswith(", paused\n")
    own.says("resume", BUDGET)
    assert of() == [30, "hand"] and "  set by hand\n" in own.says("status")
    own.says("prompt", "Up to 60 % of Gemini, papers first")
    assert of() == [30, "hand"], "until the hypervisor has read them"
    own.says("set", BUDGET, "--until", "30", "--who", "max")
    assert "that stands" in own.refuses(*words), "set again as it was, it is set since"
    own.says("prompt", "up to 60 % of Gemini, pictures first")
    own.says(*words)
    assert of() == [60, "words"]
    own.says("set", BUDGET, "--until", "0", "--who", "max")
    assert says_of(own) == "off: it was set to 0 by hand" and f"{BUDGET}: unread; off\n" in own.says("status")


IN_WORDS = [
    # the prompt, which of its words the limit was read from, and the prompt once Gemini is dragged
    ("", None, "{said}"),
    ("Videos first.", None, "Videos first.\n{said}"),
    ("Gemini down to a tenth\nby Friday evening. Videos first.", "gemini down to a tenth by friday evening.", "{said} Videos first."),
    ("Be quiet by night, gemini down to a tenth, videos first.", "gemini down to a tenth", "Be quiet by night, {said}, videos first."),
    ("Take gemini down to a tenth for the videos.", "gemini down to a tenth", "{said} for the videos."),
    ("Take Gemini down to 40% each week, at 2.5 points an hour. Videos first.\nLeave Gemini alone.", None, "{said} Videos first."),
    ("Leave agy Claude alone.", None, "Leave agy Claude alone.\n{said}"),
]


@pytest.mark.parametrize(("prompt", "quote", "after"), IN_WORDS)
def test_a_limit_set_in_words_stands_in_the_prompt_where_the_words_it_was_read_from_stood(own, prompt: str, quote: str | None, after: str) -> None:
    own.says("prompt", prompt)
    if quote:
        own.says("set", BUDGET, "--until", "90", "--words", quote, "--who", "hypervisor")
    own.says("set", BUDGET, "--until", "97", "--by", "2100-01-08 18:00", "--in-words")
    said = "Take Gemini down to 3% by Fri 8 Jan 18:00."
    if any(on in after for on in ("{said},", "{said} for")):  # within a sentence it goes on as one
        said = (said if after.startswith("{said}") else "t" + said[1:]).removesuffix(".")
    whole = after.format(said=said)
    assert own.says("prompt") == whole.rstrip() + "\n"
    budget = json.loads(own.says("status", "--json"))["budgets"][BUDGET]
    assert (budget["until"], budget["from"], budget["words"] in whole) == (97, "words", True)
    own.says("set", BUDGET, "--until", "97", "--by", "2100-01-08 18:00", "--in-words")
    assert own.says("prompt") == whole.rstrip() + "\n", "said again, it stands as it was"
    # The next one takes its place, and the words max wrote around it stay.
    own.says("set", BUDGET, "--until", "50", "--rate", "1000", "--in-words")
    assert own.says("prompt").strip() == whole.replace("3% by Fri 8 Jan 18:00", "50% each week, as fast as you can").strip()
    own.says("set", BUDGET, "--until", "0", "--in-words")
    assert own.says("prompt").count("eave Gemini alone") == 1 and "down to 50%" not in own.says("prompt")


def test_a_budget_whose_words_went_with_anothers_keeps_its_limit_in_a_sentence_of_its_own(own) -> None:
    own.says("prompt", "Everything down to a fifth each week. Videos first.")
    for budget in (BUDGET, "claude/personal"):
        own.says("set", budget, "--until", "80", "--words", "Everything down to a fifth each week.", "--who", "hypervisor")
    own.says("set", BUDGET, "--until", "97", "--in-words")
    assert own.says("prompt") == "Take Gemini down to 3% each week. Take Claude down to 20% each week. Videos first.\n"
    budgets = json.loads(own.says("status", "--json"))["budgets"]
    assert [(budgets[b]["until"], budgets[b]["words"]) for b in (BUDGET, "claude/personal")] == [
        (97, "Take Gemini down to 3% each week."), (80, "Take Claude down to 20% each week.")]
    assert [b for b in budgets if budgets[b]["shared"]] == ["claude/helferline"]
    own.says("set", "claude/personal", "--until", "80", "--line", "--in-words")
    own.says("set", "claude/personal", "--until", "70", "--line", "--in-words")
    assert own.says("prompt") == "Take Gemini down to 3% each week. Take Claude down to 30% each week, never ahead of the week. Videos first.\n"
    assert json.loads(own.says("status", "--json"))["budgets"]["claude/personal"]["line"]
    # The hypervisor may still read max's words anew.
    own.says("set", BUDGET, "--until", "90", "--words", "Take Gemini down to 3% each week.", "--who", "hypervisor")
    assert "give one of them" in own.refuses("set", BUDGET, "--until", "90", "--words", "Videos first.", "--in-words")


def test_a_plan_is_worked_through_in_its_order_and_a_job_without_one_runs_on_the_budget_it_prefers(own) -> None:
    own.job("pictures", VIDEOS)
    own.job("videos", VIDEOS)
    for budget in (BUDGET, "claude/personal"):
        own.says("set", budget, "--rate", "1000000000", "--until", "90")
        read(20, budget=budget)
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
    own.says("set", BUDGET, "--rate", "10", "--until", "50")
    own.says("plan", json.dumps({BUDGET: [{"job": "videos"}]}))
    own.job("videos", 'command = "true"\nbudgets = ["claude/personal"]\n')
    read(20)
    read(23)
    put("reading", read_at=0, budgets={BUDGET: {"error": "signed out"}})
    put("left", job="videos", budget="claude/personal", new=2, backfill=7)
    put("start", run="a", budget=BUDGET, job="videos", entry=0)
    put("untold", error="no hv here")
    said = own.says()
    for line in ("the loop does not run: `drain run` starts it", "; up to 50 each week, 10 points an hour", "3.0 points in the last hour",
                 "the last reading failed: signed out", "claude/personal: 2 new, 7 older left", "the hypervisor could not be told: no hv here",
                 f"the plan names videos on {BUDGET}, which no job file allows", "broken.toml: budgets are claude/personal", "  videos since "):
        assert line in said


def test_what_was_done_in_a_period_says_what_it_cost_what_failed_and_what_was_kept_of_it(own) -> None:
    clock = [drain.time.time() - 7200]
    own.monkeypatch.setattr(drain.time, "time", lambda: clock[0])
    own.job("videos", VIDEOS)
    done = lambda *args: json.loads(own.says("done", BUDGET, *args, "--json"))
    day = lambda at: drain.datetime.fromtimestamp(at).isoformat()

    def ran(run: str, item: str | None, outcome: str = "done", budget: str = BUDGET) -> None:
        put("start", run=run, budget=budget, job="videos", entry=None)
        clock[0] += 60
        put("end", run=run, outcome=outcome, item=item, title=item and f"title {item}", error=None if outcome == "done" else "no captions")

    read(10, resets_in=20000)
    ran("a", "early")
    read(11, resets_in=20000)
    clock[0] += 3600
    began = clock[0]
    assert own.says("done", BUDGET, "--since", day(began - 1800)).strip().endswith("nothing")
    read(13, resets_in=16000)
    ran("other", "elsewhere", budget="claude/personal")
    for i, (item, outcome) in enumerate([("one", "done"), ("bad", "failed"), ("again", "failed"), ("again", "done"), ("bad", "failed"), ("bad", "failed"), (None, "failed")]):
        ran(str(i), item, outcome)
    read(20, resets_in=15000)
    kept = own.home / "state/results/videos/one.md"
    kept.parent.mkdir(parents=True)
    kept.write_text('---\nitem: "one"\ntitle: "title one"\n---\n\nIts text.\n')
    found = done("--since", day(began - 1))
    assert found["jobs"] == [{"job": "videos", "done": 2, "points": 7}]
    assert sorted((b["job"] or "", b["points"]) for b in found["bins"]) == [("", 2), ("videos", 7)]
    assert found["failed"] == [{"job": "videos", "item": "bad", "title": "title bad", "error": "no captions", "times": 3, "aside": True},
                               {"job": "videos", "item": None, "title": None, "error": "no captions", "times": 1, "aside": False}]
    assert [(i["title"], i["result"]) for i in found["items"]] == [("title again", False), ("title one", True)]
    assert [i["title"] for i in done("--before", day(began))["items"]] == ["title early"]
    said = own.says("done", BUDGET)
    assert "videos: 3 done for 8.0 points" in said and "everybody else: 2.0 points" in said
    assert "failed 3 times, set aside: videos title bad: no captions" in said and "failed 1 times: videos: no captions" in said


def test_a_week_before_the_last_is_told_whole_and_by_when_it_was_used(own) -> None:
    began = drain.time.time() // 3600 * 3600 - 15 * 86400
    clock = [began]
    own.monkeypatch.setattr(drain.time, "time", lambda: clock[0])
    own.job("videos", VIDEOS)
    read(10, resets_in=began + 5 * 86400 - clock[0])
    for run, hours, used in (("a", 1, 13), ("b", 7, 18)):
        clock[0] = began + hours * 3600
        put("start", run=run, budget=BUDGET, job="videos", entry=None)
        clock[0] += 600
        put("end", run=run, outcome="done", item=run, title=run, error=None)
        read(used, resets_in=began + 5 * 86400 - clock[0])
    clock[0] = began + 15 * 86400
    read(1, resets_in=WEEK)
    day = lambda at: drain.datetime.fromtimestamp(at).isoformat()
    found = json.loads(own.says("done", BUDGET, "--since", day(began - 1), "--before", day(began + 86400), "--json"))
    assert ([i["title"] for i in found["items"]], [used for _, used in found["course"]]) == (["b", "a"], [10, 13, 18])
    assert [(round((b["at"] - began) / 3600), b["job"]) for b in found["bins"] if b["job"]] == [(0, "videos"), (6, "videos")]


def test_items_that_failed_before_they_said_their_id_are_told_apart_by_title(own) -> None:
    own.job("videos", VIDEOS)
    for run, title in (("a", "Kites"), ("b", "Maps"), ("c", "Kites")):
        put("start", run=run, budget=BUDGET, job="videos", entry=None)
        put("end", run=run, outcome="failed", item=None, title=title, error="still running after 60 minutes")
    failed = json.loads(own.says("done", BUDGET, "--json"))["failed"]
    assert [(f["title"], f["times"]) for f in failed] == [("Kites", 2), ("Maps", 1)]


def test_the_readings_of_a_week_are_kept_at_each_point_with_the_last_of_them(own) -> None:
    course = lambda: [used for _, used in json.loads(own.says("done", BUDGET, "--json"))["course"]]
    for used in (10, 10.4, 10.8, 11.2, 12.4, 12.9):
        read(used)
    assert course() == [10, 11.2, 12.4, 12.9]
    read(0, resets_in=WEEK)
    read(0.5, resets_in=WEEK)
    assert course() == [10, 11.2, 12.4, 12.9, 0, 0.5]


def test_a_week_whose_meter_goes_back_before_its_reset_is_kept_as_what_was_used_by_then(own) -> None:
    reset = drain.time.time() - 600
    at = lambda minutes, used, resets_at=reset: put("reading", read_at=reset + 60 * minutes, budgets={BUDGET: {"used": used, "resets_at": resets_at, "five_hour": None}})
    ended = lambda: (json.loads(own.says("status", "--json"))["budgets"][BUDGET]["last_week"] or {}).get("used")
    at(-3000, 3)
    at(-2990, 1.5)  # points used fall by themselves now and then
    at(-15, 96.71)
    assert ended() is None
    at(-13, 0)
    assert ended() == 96.71
    at(-1, 2.56)
    at(1, 2.6, reset + WEEK)
    assert ended() == 96.71 and "the week before ended at 96.7" in own.says("status")
    since, before = (drain.datetime.fromtimestamp(t).isoformat() for t in (reset - WEEK, reset))
    assert json.loads(own.says("done", BUDGET, "--since", since, "--before", before, "--json"))["used"] == 96.71
    at(5, 40, reset + WEEK)
    at(6, 0, reset + 2 * WEEK)
    assert ended() == 40, "the week after is kept in its turn"


@pytest.mark.parametrize("before", [90, 1])
def test_a_new_week_counts_only_what_the_drain_used_of_it(own, before: float) -> None:
    clock = [drain.time.time() - 60]
    own.monkeypatch.setattr(drain.time, "time", lambda: clock[0])
    read(before, resets_in=30)
    put("start", run="a", budget=BUDGET, job="videos", entry=None)
    clock[0] += 60
    put("end", run="a", outcome="done", item="a", title="a", error=None)
    read(2, resets_in=WEEK - 30)
    budget = json.loads(own.says("status", "--json"))["budgets"][BUDGET]
    assert (budget["drained"], budget["own"], budget["course"]) == (2, 0, [[round(clock[0]), 2]])
    assert "  2.0 of what is used is the drain's" in own.says("status")


def test_everybody_elses_pace_is_taken_over_a_day_at_least(own) -> None:
    read(12, resets_in=WEEK - 3600)
    assert json.loads(own.says("status", "--json"))["budgets"][BUDGET]["own"] == 0.5
    read(48, resets_in=WEEK - 4 * 86400)
    assert json.loads(own.says("status", "--json"))["budgets"][BUDGET]["own"] == 0.5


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


def test_an_account_this_host_has_a_token_of_and_no_profile_is_a_budget_too(own) -> None:
    sys.path.insert(0, str(drain.REPO / "mx/adapters"))
    import base_harness

    asked, spender = [], drain.quota_spender()
    spender.account_token = lambda account: account
    spender.read_week = lambda token: {"used": 62.5, "resets_at": "2027-01-08T12:00:00Z", "five_hour": {"unread": "no headers"}, "org": token}
    own.monkeypatch.setattr(drain, "quota_spender", lambda: spender)
    own.monkeypatch.setattr(base_harness, "implementing", lambda operation: [SimpleNamespace(name="claude", plans=lambda week_of: asked.append(1) or [base_harness.Plan("personal")])])
    assert json.loads(own.says("meter", "claude/helferline")) == {"claude/helferline": {"used": 62.5, "resets_at": 1_799_409_600, "five_hour": None}}
    assert len(asked) == 1, "what its profiles say of another account costs a request"
    assert json.loads((own.home / "mx/plan-use.jsonl").read_text())["plan"] == "claude/helferline", "for `plan-use`"

    def none(account: str) -> str:
        raise spender.UsageUnread("no credential file")

    spender.account_token = none
    assert json.loads(own.says("meter", "claude/helferline")) == {"claude/helferline": {"error": "no credential file"}}
    assert says_of(own, "claude/helferline") == "off: nothing is set for it"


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
        monkeypatch.setattr(drain, "time", SimpleNamespace(time=lambda: self.now, strftime=time.strftime, localtime=time.localtime, monotonic=lambda: self.now))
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
        name = "one" if "--one" in command else "left" if "--left" in command else Path(command[0]).name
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
    desktop.own.says("set", BUDGET, "--rate", "1", "--until", "100")
    desktop.stand.run(lambda: desktop.stand.now > 1_800_001_000)
    desktop.stand.now -= 20_000
    assert says_of(desktop.own).startswith("no reading of the week in the last 15 minutes")
    put("room", shut="closed")
    was = drain.Loop.loop

    def on(loop: drain.Loop) -> None:
        loop.asked = {("meter", budgets): 1_800_001_000.0 for budgets in drain.METERS}
        loop.room_said = 1_800_001_000.0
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
    desktop.own.says("set", BUDGET, "--rate", "1", "--until", "100")
    desktop.stand.run(lambda: bool(desktop.log("end")))
    end = desktop.log("end")[0]
    assert (end["outcome"], end["error"]) == (outcome, error)
    assert answer is not None or 3_600_000 in waits, "an hour, in poll's milliseconds"


def test_what_runs_is_named_once_it_has_said_its_title_and_by_its_job_until_then(desktop: Desktop) -> None:
    own, seen, waits, poll = desktop.own, [], [], select.poll
    says = iter(['reading the page\n[1]\n{"title": 7}\n{"title": "Kites of', ' the 1920s"}\n', '{"title": "Maps"}\n'])

    class Poll:
        """A poll(2) where the runner would wait: it is looked at, then the command says more, and at the end nothing."""

        def __init__(self):
            self.real = poll()
            self.register = self.real.register

        def poll(self, within: float | None) -> list:
            if (ready := self.real.poll(0)) or not within:
                return ready
            waits.append(within)
            desktop.stand.now += 60
            [item] = json.loads(own.says("status", "--json"))["budgets"][BUDGET]["items"]
            [line] = [line for line in own.says("status").splitlines() if " since " in line]
            seen.append((item["title"], line.split(" since ")[0].strip()))
            if (said := next(says, None)) is None:
                return []
            with (drain.DIR / "runs" / f"{item['run']}.out").open("a") as out:
                out.write(said)
            return self.poll(within)

    own.monkeypatch.setattr(drain.select, "poll", Poll)
    desktop.answers["one"] = None
    own.says("set", BUDGET, "--rate", "1", "--until", "97")
    desktop.stand.run(lambda: bool(desktop.log("end")))
    unnamed, named = (None, "stand-in"), ("Kites of the 1920s", "stand-in Kites of the 1920s")
    assert seen[:3] == [unnamed, unnamed, named]
    assert waits[:3] == [3_600_000, 3_540_000, 3_480_000], "what it says gives it no more time"
    [failed] = json.loads(own.says("done", BUDGET, "--json"))["failed"]
    assert failed["error"] == "still running after 60 minutes"


def test_an_item_is_done_on_a_host_that_can_watch_no_more_files(desktop: Desktop) -> None:
    watch = drain.watch_writes

    def full(path: Path, *mask: int) -> int:
        if path.suffix == ".out":
            raise OSError(24, "Too many open files")
        return watch(path, *mask)

    desktop.own.monkeypatch.setattr(drain, "watch_writes", full)
    desktop.own.says("set", BUDGET, "--rate", "1", "--until", "97")
    desktop.stand.run(lambda: bool(desktop.log("end")))
    assert desktop.log("end")[0]["outcome"] == "done"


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
    desktop.own.says("set", BUDGET, "--rate", "1", "--until", "100")
    desktop.stand.run(lambda: bool(desktop.log("end")))
    assert [e["outcome"] for e in desktop.log("end")] == ["done"]


def test_a_drain_that_is_over_holds_no_file(desktop: Desktop) -> None:
    before, threads = open_fds(), set(threading.enumerate())
    week = {"used": 10, "resets_at": None, "five_hour": None}
    desktop.answers["meter"] = lambda command: None if "claude/personal" in command else (
        0, json.dumps({budget: week for budget in command[1:]}), "")  # one still asked when the loop ends
    desktop.own.says("set", BUDGET, "--rate", "1", "--until", "100")
    desktop.stand.run(lambda: bool(desktop.log("end")))
    assert desktop.stand.hangs
    for pid in list(desktop.stand.hangs):
        os.killpg(pid, signal.SIGKILL)
    for waiting in set(threading.enumerate()) - threads:
        waiting.join(30)  # it holds the loop until its run is let go
    assert open_fds().items() <= before.items()  # one an earlier test left may be closed meanwhile


def test_failures_whose_item_is_null_name_no_item_and_set_the_job_aside(desktop: Desktop) -> None:
    desktop.answers["one"] = lambda command: (1, '{"item": null}', "signed out")
    desktop.own.says("set", BUDGET, "--rate", "1000000", "--until", "100")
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
    desktop.own.says("set", BUDGET, "--rate", "1", "--until", "100")
    desktop.stand.run(lambda: bool(desktop.log("end")))
    end = desktop.log("end")[0]
    assert (end["outcome"], end["item"], end["title"]) == ("done", "8", "one\u2028two\x85")


def test_a_connection_that_is_gone_is_no_failure_of_an_item(desktop: Desktop) -> None:
    desktop.answers["one"] = lambda command: (4, json.dumps({"item": "8"}), "no route")
    desktop.own.says("set", BUDGET, "--rate", "1000000", "--until", "100")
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
    desktop.own.says("set", BUDGET, "--rate", "1", "--until", "97")
    desktop.stand.run(lambda: len(desktop.log("end")) == 2)
    assert {(e["run"] == "gone", e["outcome"]) for e in desktop.log("end")} == {(True, "lost"), (False, "done")}


def test_a_launch_the_disk_has_no_room_for_leaves_no_runner_at_work(desktop: Desktop) -> None:
    write, refused = os.pwrite, iter([True])

    def pwrite(fd: int, data: bytes, at: int) -> int:
        if next(refused, False):
            raise OSError(28, "No space left on device")
        return write(fd, data, at)

    desktop.own.monkeypatch.setattr(os, "pwrite", pwrite)
    desktop.own.says("set", BUDGET, "--rate", "1", "--until", "100")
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
        by_words(desktop.own, budget, 100, 1000000)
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


def test_the_loop_ends_a_limit_at_its_time_and_tells_the_hypervisor(desktop: Desktop) -> None:
    ends = desktop.stand.now + 5000
    with drain.Log() as log:
        drain.limit(log, BUDGET, "hypervisor", "", until=12.0, by=ends, words="up to 12 %")
    desktop.stand.run(lambda: bool(desktop.told))
    [over] = desktop.log("limit")[1:]
    assert ends <= over["at"] < ends + 60 and over["who"] == "loop"
    assert f"loop set {BUDGET}: until 12.0 -> 0.0" in desktop.told[0] and "(the time of its limit is over)" in desktop.told[0]


def test_a_week_that_is_over_says_what_held_its_last_day(desktop: Desktop) -> None:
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


def test_a_week_nobody_has_used_is_spent_as_if_it_began_now(desktop: Desktop) -> None:
    desktop.answers["meter"] = lambda command: (0, json.dumps({b: {"used": 2 * len(desktop.paid), "resets_at": None, "five_hour": None} for b in command[1:]}), "")
    desktop.own.says("set", BUDGET, "--until", "84")
    desktop.stand.run(lambda: len(desktop.paid) == 3)
    first, second, _ = (e["at"] for e in desktop.log("start"))
    assert second - first == pytest.approx(4 * 3600, rel=0.1), "84 points a week are 2 in 4 hours"


def test_a_week_nobody_has_used_stays_unopened_where_nothing_is_set(desktop: Desktop) -> None:
    ends = desktop.stand.now + 86400
    desktop.answers["meter"] = lambda command: (0, json.dumps({b: {"used": 0, "resets_at": None, "five_hour": None} for b in command[1:]}), "")
    desktop.stand.run(lambda: desktop.stand.now > ends)
    assert desktop.log("start") == [] and desktop.told == []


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
    assert retros_of(own)["held"] == {"claude/personal": "at its cap: an item of retros, up to 3.5 points, does not fit beside 90.0 used and 0.0 running, of 93"}
    read(92.5, budget="claude/personal")
    assert says_of(own, "claude/personal").startswith("at its cap: an item of retros, ")
    read(89.5, budget="claude/personal")
    assert says_of(own, "claude/personal") == "retros is next" and retros_of(own)["held"] == {"claude/personal": None}
    put("start", run="a", budget="claude/personal", job="retros", entry=None)
    put("left", job="retros", budget="claude/personal", new=0, backfill=0)
    assert says_of(own, "claude/personal") == "at its cap: an item of videos, up to 1.0 points, does not fit beside 89.5 used and 3.5 running, of 93"


def test_what_is_due_says_what_it_waits_for_where_the_plan_puts_it_last_or_leaves_it_out(own) -> None:
    own.job("retros", RETROS)
    own.job("videos", 'command = "true"\nbudgets = ["claude/personal"]\n')
    own.says("set", "claude/personal", "--rate", "1000", "--until", "100")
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
    own.says("set", "claude/personal", "--rate", "1000", "--until", "100")
    read(10, budget="claude/personal")
    for i in range(15):
        put("start", run=str(i), budget="claude/personal", job="retros", entry=None)
        put("end", run=str(i), outcome="failed", item=str(i // 3), title=None, error="signed out")
    read(10, budget="claude/personal")
    put("left", job="retros", budget="claude/personal", **DUE)
    assert "  held on claude/personal: it is set aside\n" in own.says("status")


def test_what_falls_due_is_counted_and_shown_as_held_while_nothing_is_set_and_starts_once_there_is_one(desktop: Desktop) -> None:
    own, runs = desktop.own, []
    own.job("retros", RETROS)
    desktop.answers["left"] = lambda command: (0, json.dumps({"new": 0, "backfill": 0, "waiting": []} if runs else DUE), "")
    desktop.answers["one"] = lambda command: (runs.append(command) or 0, '{"item": "dotfiles", "title": "the retro of dotfiles"}', "")
    desktop.stand.run(lambda: desktop.stand.now > 1_800_010_000)
    assert "  the retro of dotfiles: 12 merges into its trunks\n  held on claude/personal: off: nothing is set for it\n" in own.says("status")
    assert desktop.log("start") == []
    assert {e["job"] for e in desktop.log("left")} == {"retros"}, "any other job is counted where its budget is open"
    own.says("set", "claude/personal", "--rate", "1000", "--until", "100")
    desktop.stand.run(lambda: bool(runs) and "12 merges" not in own.says("status"))
    assert desktop.stand.now < 1_800_010_000 + drain.IDLE_POLL, "its end has it counted again"
    assert [e["job"] for e in desktop.log("start")][0] == "retros"


def test_what_was_due_stays_in_the_status_while_the_machine_it_is_on_does_not_answer(desktop: Desktop) -> None:
    desktop.own.job("retros", RETROS)
    answers = iter([(0, json.dumps(DUE), "")])
    desktop.answers["left"] = lambda command: next(answers, (4, "", "the laptop does not answer"))
    desktop.stand.run(lambda: desktop.stand.now > 1_800_020_000)
    assert "  the retro of dotfiles: 12 merges into its trunks\n  held on claude/personal: off: nothing is set for it\n" in desktop.own.says("status")
    assert len(desktop.log("left")) == 2, "the same silence is one line"
    desktop.own.says("set", "claude/personal", "--rate", "1000", "--until", "100")
    read(10, budget="claude/personal")
    assert "  held on claude/personal: the laptop does not answer\n" in desktop.own.says("status")


def test_the_first_item_of_a_job_keeps_no_other_job_waiting(own) -> None:
    own.job("retros", RETROS)
    own.job("videos", 'command = "true"\nbudgets = ["claude/personal"]\n')
    own.says("set", "claude/personal", "--rate", "1000000000", "--until", "100")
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
    # A team's plan: public text alone, and last, once the budgets of max's own have nothing for it.
    assert {name: job.budgets for name, job in jobs.items() if "claude/helferline" in job.budgets} == dict.fromkeys(
        ("posts", "reviews"), ("agy/gemini", "agy/3p", "claude/helferline"))


@pytest.mark.parametrize(("week", "why"), [*((week, "the meter said ") for week in (
    None, {"used": None, "resets_at": None}, {"used": 5}, {"used": float("nan"), "resets_at": None},
    {"used": 5, "resets_at": "Sunday"}, {"used": 5, "resets_at": None, "five_hour": {"resets_at": None}}, {"error": None}, {"used": 10**400, "resets_at": None},
)), ({"error": "signed \ud800"}, "signed ?")])
def test_a_reading_that_is_none_is_an_error_and_the_log_still_replays(desktop: Desktop, week: object, why: str) -> None:
    desktop.answers["meter"] = lambda command: (0, json.dumps({budget: week for budget in command[1:]}), "")
    desktop.own.says("set", BUDGET, "--rate", "10", "--until", "100")
    desktop.stand.run(lambda: bool(desktop.log("reading")))
    assert "no reading of the week in the last 15 minutes: " + why in says_of(desktop.own)


def test_the_hypervisor_is_told_once_of_what_others_changed_and_once_a_plan_that_a_budget_ran_dry(desktop: Desktop) -> None:
    desktop.own.says("set", BUDGET, "--rate", "1000000", "--until", "97", "--who", "max")
    desktop.own.says("prompt", "mostly videos", "--who", "max")
    by_words(desktop.own, "agy/3p", 100, 3)
    desktop.own.says("plan", json.dumps({BUDGET: [{"job": "stand-in", "items": 2}], "agy/3p": []}), "--who", "hypervisor")
    desktop.stand.run(lambda: len(desktop.told) > 1 and desktop.stand.now > 1_800_020_000)
    [change, dry] = desktop.told
    assert len(desktop.paid) == 2
    assert desktop.log("told")[0]["at"] - desktop.log("prompt")[0]["at"] <= 60, "an item takes the stand-in clock a minute on"
    assert "max set agy/gemini: until 0.0 -> 97.0, rate None -> 1000000.0" in change and 'max set the prompt to "mostly videos"' in change
    assert "rate None -> 3" not in change and f"{BUDGET} is open and nothing is left to do on it" in dry
    # The words by which the hypervisor's harness adds a skill's text to a message (hypervisor/extension/src/skills.ts).
    assert all(message.endswith(", by your skill drain.") for message in (change, dry))


def test_a_plan_written_while_the_hypervisor_is_told_of_the_one_before_is_told_dry_too(desktop: Desktop) -> None:
    def tell(command: list[str]) -> tuple[int, str, str]:
        desktop.told.append(command[-1])
        if len(desktop.told) == 1:
            desktop.own.says("plan", json.dumps({BUDGET: [{"job": "stand-in", "items": 2}]}), "--who", "hypervisor")
        return 0, "", ""

    desktop.answers["tell"] = tell
    by_words(desktop.own, BUDGET, 97, 1000000)
    desktop.own.says("plan", json.dumps({BUDGET: []}), "--who", "hypervisor")
    desktop.stand.run(lambda: desktop.stand.now > 1_800_020_000)
    assert len(desktop.paid) == 2 and len(desktop.told) == 2


def test_a_drain_whose_commands_all_fail_says_so_and_starts_nothing(desktop: Desktop) -> None:
    desktop.answers |= {"meter": (1, "", "signed out"), "left": None, "tell": (1, "", "")}
    desktop.own.job("unsaid", f'command = "job"\nbudgets = ["{BUDGET}"]\n')
    desktop.own.says("set", BUDGET, "--rate", "10", "--until", "100")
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


def test_no_item_starts_while_a_heavy_run_waits_for_memory_and_the_status_says_so(desktop: Desktop) -> None:
    desktop.own.monkeypatch.delenv("DRAIN_ROOM")
    waits: list[float] = []

    def room(command: list[str]) -> tuple[int, str, str]:
        if "--background" in command and waits and desktop.stand.now < waits[0] + 8000:
            return 3, '{"others": [], "behind": "make check of lamp"}', "Refused on pc"
        return 0, "{}", ""

    def first_has_started() -> bool:
        if desktop.log("start") and not waits:
            waits.append(desktop.stand.now)
        return bool(waits) and desktop.stand.now > waits[0] + 7000

    desktop.answers["room"] = room
    desktop.own.says("set", BUDGET, "--rate", "1000000", "--until", "97")
    desktop.stand.run(first_has_started)
    assert says_of(desktop.own) == "it gives way to make check of lamp, which waits for memory on this machine"
    assert all(e["at"] <= waits[0] + 10 for e in desktop.log("start")), "a yes is no older than ten seconds"
    before = len(desktop.log("start"))
    desktop.stand.run(lambda: len(desktop.paid) == 8)
    assert before < 8 and desktop.log("start")[before]["at"] <= waits[0] + 8000 + drain.POLL, "it goes on by itself"


def test_the_status_says_that_a_week_will_end_short_while_it_can_still_be_helped(own) -> None:
    clock = [1_800_000_000.0]
    own.monkeypatch.setattr(drain, "time", SimpleNamespace(time=lambda: clock[0], strftime=time.strftime, localtime=time.localtime))
    own.job("videos", VIDEOS)
    own.says("set", BUDGET, "--until", "97")
    put("left", job="videos", budget=BUDGET, new=90, backfill=0)
    read(10, resets_in=20 * 3600)
    put("start", run="a", budget=BUDGET, job="videos", entry=None)
    clock[0] += 3600
    put("end", run="a", outcome="done", item="1", title="one", error=None)
    read(11, resets_in=19 * 3600)  # an item an hour at a point each, so twelve at once use about 12 an hour
    assert "short of" not in own.says("status")
    put("held", budget=BUDGET, by="this machine's room", since=clock[0])
    clock[0] += 12 * 3600
    read(11, resets_in=7 * 3600)
    [line] = [line for line in own.says("status").splitlines() if "short of" in line]
    assert line.startswith("  it ends at ") and line.endswith(" at the most, short of 97, if this machine goes on without room for it for 12 h a day, as in the last one")
    assert 11 + 12 * 3.5 <= float(line.split()[3]) < 97


@pytest.mark.parametrize(("limit", "used", "hours", "held", "own", "ends_at"), [
    pytest.param({}, 40, 12, 12, 0.0, 76, id="half of each hour at 6 points an hour"),
    pytest.param({}, 40, 12, 12, 1.0, 88, id="everybody else goes on at all hours"),
    pytest.param({}, 40, 40, 12, 0.0, None, id="what is left of the week is enough for that"),
    pytest.param({}, 40, 24, 0, 0.0, None, id="nothing held it"),
    pytest.param({}, 40, 24, 24, 0.0, 40, id="held all day"),
    pytest.param({"by": 6}, 40, 48, 12, 0.0, 58, id="the time of its limit comes first"),
    pytest.param({"rate": 2.0}, 40, 24, 12, 0.0, 64, id="its rate is slower than it could go"),
    pytest.param({"line": True, "by": 84}, 4, 168, 23, 0.0, 25, id="to the line, which stands at 50 by then"),
    pytest.param({"line": True, "by": 84}, 30, 168, 23, 0.0, None, id="above where the line stands by then"),
    pytest.param({"paused": True}, 40, 24, 12, 0.0, None, id="paused"),
])
def test_a_week_that_ends_short_as_the_machine_has_no_room_is_told_of(limit: dict, used: float, hours: float, held: float, own: float, ends_at: float | None) -> None:
    now, state = 1_800_000_000.0, drain.State()
    state.limits[BUDGET] = drain.Limits(until=97, **limit | ({"by": now + limit["by"] * 3600} if "by" in limit else {}))
    state.readings[BUDGET] = {"used": used, "resets_at": now + hours * 3600, "at": now}
    state.held[BUDGET].extend([(now - 30 * 3600, "the pace"), (now - held * 3600, drain.NO_ROOM)] if held else [(now - 30 * 3600, "the pace")])
    said = drain.short(state, BUDGET, now, own, 6.0)
    assert (said and said["ends_at"]) == ends_at


def test_a_command_that_is_not_there_is_an_answer_too(desktop: Desktop) -> None:
    def missing(command: list[str]):
        raise FileNotFoundError("no such meter")

    desktop.answers["meter"] = missing
    desktop.stand.run(lambda: len(desktop.log("reading")) == len(drain.METERS))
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

    def change(log: list[int], **_) -> list[int]:
        seen.append(capsys.readouterr().out)
        if not (do := next(changes, None)):
            raise KeyboardInterrupt
        do()
        return log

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
        put("title", run="a", title="one")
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
    own.monkeypatch.delenv("TZ", raising=False)
    (own.home / "localtime").write_bytes(b"TZif2\x00\n\xff\nCET-1CEST,M3.5.0,M10.5.0/3\n")
    own.monkeypatch.setattr(drain, "LOCALTIME", own.home / "localtime")
    own.monkeypatch.setattr(drain.Path, "home", lambda: DRAIN.parents[1])
    went = []
    own.monkeypatch.setattr(drain, "relayed", lambda words: went.append(words) or 5)
    with pytest.raises(SystemExit) as ended:
        own.says("prompt", "it's $HOME; first")
    *_, host, order = went[0]
    assert (ended.value.code, host) == (5, "pc")
    *_, dashes, sh, c, line = shlex.split(order)
    assert (dashes, sh, c) == ("--", "sh", "-c")
    # What the far shell makes of the line, with `env` standing for the program it would start.
    words = shlex.split(line)
    assert words[1:] == ["env", "DRAIN_WHO=an agent", "TZ=CET-1CEST,M3.5.0,M10.5.0/3", "bin/drain", "prompt", "it's $HOME; first"]
    (own.home / "zones/Europe").mkdir(parents=True)
    (own.home / "localtime").rename(own.home / "zones/Europe/Berlin")
    own.monkeypatch.setenv("TZDIR", str(own.home / "zones"))
    for named, rule in (("Europe/Berlin", "CET-1CEST,M3.5.0,M10.5.0/3"), ("EST5EDT,M3.2.0,M11.1.0", "EST5EDT,M3.2.0,M11.1.0"), ("", "UTC")):
        own.monkeypatch.setenv("TZ", named)
        assert drain.zone() == rule, "a machine without the list of zones takes a name for UTC"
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
    own.monkeypatch.setattr(drain, "relayed", call)
    own.monkeypatch.setattr(drain.leading, "ask_around", lambda *_: leads(own, *next(moves)))
    assert own.says("prompt") == "none\n", "that one is this machine"
    assert went == [["2", "laptop", "pc"], ["3", "laptop", "pc"]]


def test_a_command_broken_off_on_another_host_ends_quietly(own) -> None:
    own.monkeypatch.setattr(drain.Path, "home", lambda: DRAIN.parents[1])
    leads(own, "laptop")

    def interrupted(words: list[str]) -> int:
        raise KeyboardInterrupt

    own.monkeypatch.setattr(drain, "relayed", interrupted)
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
