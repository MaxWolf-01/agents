"""bin/drain: its loop with a stand-in job and a stand-in meter, killed among its items, and its decisions over simulated weeks.
Run: make test, or pytest on this file."""

import fcntl
import importlib.machinery
import importlib.util
import json
import os
import signal
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

DRAIN = Path(__file__).resolve().parents[1] / "bin/drain"
BUDGET = "agy/gemini"

# Does the items 1 to `count`, the highest first, one a call: it claims one by a lock, waits for the gate, and writes the
# item to `paid`. An item in `bad` fails.
JOB = """
import fcntl, json, os, sys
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
week = {"used": used, "resets_at": time.time() + 86400, "five_hour": None}
print(json.dumps({budget: week for budget in sys.argv[2:]}))
"""
TELL = """
import sys
from pathlib import Path
with open(Path(sys.argv[1]) / "told", "a") as out:
    out.write(sys.stdin.read() + "\\n")
"""

_loader = importlib.machinery.SourceFileLoader("drain", str(DRAIN))
drain = importlib.util.module_from_spec(importlib.util.spec_from_loader("drain", _loader))
sys.modules["drain"] = drain
sys.dont_write_bytecode = True  # its cache would land in bin/
_loader.exec_module(drain)


class Desk:
    """A drain of its own, with its job and meter, and the loops started on it."""

    def __init__(self, home: Path):
        self.home, self.loops = home, []
        for name, text in {"paid": "", "bad": "", "count": "8", "gate": "", "job.py": JOB, "meter.py": METER, "tell.py": TELL, "told": ""}.items():
            (home / name).write_text(text)
        (home / "jobs").mkdir()
        (home / "jobs/stand-in.toml").write_text(
            f'command = "{sys.executable} {home}/job.py {home}"\nbudgets = ["{BUDGET}"]\n')
        self.env = {**os.environ, "DRAIN_DIR": str(home / "state"), "DRAIN_JOBS": str(home / "jobs"), "DRAIN_POLL": "0.3",
                    "DRAIN_METER": f"{sys.executable} {home}/meter.py {home}", "DRAIN_SETTLE": "0",
                    "DRAIN_TELL": f"{sys.executable} {home}/tell.py {home}"}

    def drain(self, *args: str) -> str:
        return subprocess.run([sys.executable, DRAIN, *args], env=self.env, capture_output=True, text=True, check=True).stdout

    def start(self) -> subprocess.Popen:
        self.loops.append(subprocess.Popen([sys.executable, DRAIN, "run"], env=self.env))
        return self.loops[-1]

    def log(self) -> list[dict]:
        return [json.loads(line) for line in self.drain("log", "--json", "--every").splitlines()]

    def paid(self) -> Counter:
        return Counter((self.home / "paid").read_text().split())

    def until(self, holds, what: str) -> dict:
        """The first state, as `drain watch` tells of them, that `holds`."""
        watch = subprocess.Popen([sys.executable, DRAIN, "watch"], env=self.env, stdout=subprocess.PIPE, text=True)
        deadline = signal.signal(signal.SIGALRM, lambda *_: watch.kill())
        signal.alarm(30)
        try:
            for line in watch.stdout:
                if holds(state := json.loads(line)):
                    return state
            raise AssertionError(f"within 30 s the drain never came to {what}:\n{self.drain('status')}\n{self.drain('log')}")
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, deadline)
            watch.kill()
            watch.wait()
            watch.stdout.close()


@pytest.fixture
def desk(tmp_path: Path):
    desk = Desk(tmp_path)
    yield desk
    for loop in desk.loops:
        loop.terminate()
        loop.wait()
    desk.drain("stop")


def running(n: int):
    return lambda state: len(state["budgets"][BUDGET]["items"]) == n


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
        # Two runners die too, so nothing is left to say how their items ended.
        for run in sorted((desk.home / "state/runs").glob("*.out"))[:2]:
            os.killpg(int(run.with_suffix("").read_text()), signal.SIGKILL)
        desk.start()
        desk.until(lambda s: s["running"], "a second loop")
        fcntl.flock(gate, fcntl.LOCK_UN)
    state = desk.until(lambda s: running(0)(s) and s["jobs"]["stand-in"]["done"] == 9, "nine items done")
    assert desk.paid() == Counter(str(i) for i in range(1, 10))
    assert state["aside"] == []
    ends = Counter(e["outcome"] for e in desk.log() if e["type"] == "end")
    assert (ends["done"], ends["lost"]) == (9, 2)


@pytest.mark.starts_process
def test_an_item_that_fails_three_times_is_set_aside_with_its_error_and_the_others_get_done(desk: Desk) -> None:
    (desk.home / "bad").write_text("8 5")
    desk.drain("set", BUDGET, "--rate", "100000", "--until", "97")
    desk.start()
    state = desk.until(lambda s: running(0)(s) and s["jobs"]["stand-in"]["done"] == 6, "six items done")
    assert sorted((a["item"], a["error"]) for a in state["aside"]) == [("5", "it is bad"), ("8", "it is bad")]
    assert desk.paid() == Counter("123467")
    # The eleven others that run at once may each claim an item before its third failure is written.
    assert 6 <= sum(e.get("outcome") == "failed" for e in desk.log()) <= 2 * (3 + 11)
    (desk.home / "bad").write_text("")
    desk.drain("retry", "stand-in", "8")
    desk.until(lambda s: s["jobs"]["stand-in"]["done"] == 7, "the item tried again")


@pytest.mark.starts_process
def test_a_pause_starts_nothing_more_and_a_stop_ends_what_runs_until_it_is_resumed(desk: Desk) -> None:
    with (desk.home / "gate").open() as gate:
        fcntl.flock(gate, fcntl.LOCK_EX)
        desk.drain("set", BUDGET, "--rate", "100000", "--until", "97")
        desk.start()
        desk.until(running(1), "a first item")
        desk.drain("stop", "--why", "a game")
        assert desk.paid() == Counter()
        desk.until(running(0), "nothing running")
        lines = desk.log()
        assert [e["outcome"] for e in lines if e["type"] == "end"] == ["stopped"]
        assert [e["why"] for e in lines if e["type"] == "limit" and e["to"]["paused"]] == ["a game"] * 3
        desk.drain("resume")
    state = desk.until(lambda s: running(0)(s) and s["jobs"]["stand-in"]["done"] == 8, "eight items done")
    assert desk.paid() == Counter("12345678") and state["aside"] == []


@pytest.mark.starts_process
def test_the_hypervisor_is_told_once_of_a_change_by_somebody_else_and_once_that_a_plan_has_run_dry(desk: Desk) -> None:
    desk.drain("set", BUDGET, "--rate", "100000", "--until", "97")
    desk.drain("plan", json.dumps({BUDGET: [{"job": "stand-in", "items": 2}]}), "--who", "hypervisor")
    desk.start()
    dry = lambda s: any(e["type"] == "told" and e["about"] == "dry" for e in desk.log())
    desk.until(dry, "a dry plan told")
    assert len(desk.paid()) == 2
    change, end = (desk.home / "told").read_text().splitlines()
    assert "rate 0.0 -> 100000.0" in change and f"nothing is left to do on {BUDGET}" in end


WEEK = 7 * 86400.0


class Week:
    """A budget's week run forward by a stand-in clock: every item costs `points` and lasts `lasts` seconds, its points
    are used evenly while it runs, and max uses `his` points an hour beside it."""

    def __init__(self, rate: float, until: float, points: float, lasts: float, his: float, silent: tuple[float, float]):
        self.state, self.jobs = drain.State(), {"stand-in": drain.Job("stand-in", ("x",), (BUDGET,))}
        self.now, self.points, self.lasts, self.his, self.silent = 1000.0, points, lasts, his, silent
        self.starts: list[float] = []
        off = {"rate": 0.0, "until": 100.0, "paused": False, "every_week": False}
        self.fold("limit", budget=BUDGET, **{"from": off, "to": {**off, "rate": rate, "until": until}})

    def fold(self, kind: str, **fields: object) -> None:
        self.state.fold({"at": self.now, "who": "loop", "type": kind, "why": "", **fields})

    def used(self) -> float:
        return self.his * (self.now - 1000) / 3600 + sum(self.points * min((self.now - at) / self.lasts, 1) for at in self.starts)

    def coming(self) -> float:
        """The points used once everything that runs has ended."""
        return self.his * (self.now - 1000) / 3600 + self.points * len(self.starts)

    def step(self) -> bool:
        """Ten seconds on: whether an item started."""
        self.now += 10
        for run in [r for r in self.state.runs.values() if self.now - r.since >= self.lasts]:
            self.fold("end", run=run.run, outcome="done", item=run.run)
        if self.now % 120 == 0 and not self.silent[0] <= self.now <= self.silent[1]:
            week = {"used": self.used(), "resets_at": WEEK, "five_hour": None}
            self.fold("reading", read_at=self.now, budgets={BUDGET: week})
        if not isinstance(drain.decide(self.state, self.jobs, BUDGET, self.now), drain.Start):
            return False
        self.fold("start", run=str(len(self.starts)), budget=BUDGET, job="stand-in", entry=None)
        self.starts.append(self.now)
        return True


@settings(max_examples=60, deadline=None)
@given(rate=st.floats(0.5, 200), until=st.floats(5, 100), points=st.floats(0.05, 1), lasts=st.floats(30, 1500),
       his=st.floats(0, 5), silent=st.floats(1000, 20000).map(lambda at: (at, at + 5000)))
def test_no_start_takes_the_week_past_its_cap_or_the_rate_or_goes_without_a_fresh_reading(rate, until, points, lasts, his, silent) -> None:
    week = Week(rate, until, points, lasts, his, silent)
    for _ in range(2500):
        if not week.step():
            continue
        # The one thing the reading cannot hold is what max has used in the minutes since.
        assert week.coming() <= until + his * 900 / 3600 + 1e-6
        assert week.now - week.state.readings[BUDGET]["at"] < 900
        assert len(week.state.runs) <= 12
        since = week.starts[1] if len(week.starts) > 1 else week.now
        # The points of what started since the second item, the last aside, are what the rate gave in that time.
        assert points * (len(week.starts) - 2) <= rate * (week.now - since) / 3600 * 1.02 + 1e-6


def test_from_a_pause_on_nothing_starts_and_from_a_resume_on_it_goes_on() -> None:
    week = Week(rate=50, until=100, points=0.5, lasts=60, his=0, silent=(0, 0))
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
