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
from types import SimpleNamespace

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
        os.mkfifo(home / "claims")
        self.claims = open(os.open(home / "claims", os.O_RDWR))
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
        deadline = signal.signal(signal.SIGALRM, lambda *_: watch.send_signal(signal.SIGINT))
        signal.alarm(30)
        try:
            for line in watch.stdout:
                if holds(state := json.loads(line)):
                    return state
            raise AssertionError(f"within 30 s the drain never came to {what}:\n{self.drain('status')}\n{self.drain('log')}")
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
        claimed = {item: (int(command), int(runner)) for item, command, runner in (desk.claims.readline().split() for _ in range(9))}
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
        # A runner killed leaves its command going, which a stop ends all the same.
        desk.claims.readline()
        desk.drain("resume")
        os.kill(int(desk.claims.readline().split()[2]), signal.SIGKILL)
        desk.drain("stop")
        desk.until(running(0), "nothing running again")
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
    assert "rate 0.0 -> 100000.0" in change and f"{BUDGET} is open and nothing is left to do on it" in end


WEEK = 7 * 86400.0


class Week:
    """A budget's week run forward by a stand-in clock: an item of each job costs its points and lasts its seconds, its
    points are used evenly while it runs, and max uses `his` points an hour beside them. The meter says nothing in
    `silent`, and an item started in `offline` finds no connection when it is done and costs nothing."""

    def __init__(self, rate: float, until: float, costs: dict[str, tuple[float, float]], his: float = 0,
                 silent: tuple[float, float] = (0, 0), offline: tuple[float, float] = (0, 0)):
        self.state, self.jobs = drain.State(), {name: drain.Job(name, ("x",), (BUDGET,)) for name in costs}
        self.now, self.costs, self.his, self.silent, self.offline = 1000.0, costs, his, silent, offline
        self.gone: set[str] = set()
        self.starts: list[tuple[str, float]] = []
        off = {"rate": 0.0, "until": 100.0, "paused": False, "every_week": False}
        self.fold("limit", budget=BUDGET, **{"from": off, "to": {**off, "rate": rate, "until": until}})

    def fold(self, kind: str, **fields: object) -> None:
        self.state.fold({"at": self.now, "who": "loop", "type": kind, "why": "", **fields})

    def used(self) -> float:
        return self.his * (self.now - 1000) / 3600 + sum(
            self.costs[job][0] * min((self.now - at) / self.costs[job][1], 1) for job, at in self.starts)

    def points(self, since: float = 0, until: float = float("inf")) -> float:
        """What the items started in a time cost once they have ended."""
        return sum(self.costs[job][0] for job, at in self.starts if since <= at < until)

    def step(self) -> bool:
        """Ten seconds on: whether an item started."""
        self.now += 10
        for run in [r for r in self.state.runs.values() if self.now - r.since >= self.costs[r.job][1]]:
            self.fold("end", run=run.run, outcome="offline" if run.run in self.gone else "done", item=run.run)
        if self.now % 120 == 0 and not self.silent[0] <= self.now <= self.silent[1]:
            week = {"used": self.used(), "resets_at": WEEK, "five_hour": None}
            self.fold("reading", read_at=self.now, budgets={BUDGET: week})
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


@settings(max_examples=60, deadline=None)
@given(rate=st.floats(0.5, 200), until=st.floats(5, 100), cost=COSTS, his=st.floats(0, 5), silent=SPANS, offline=SPANS)
def test_no_start_takes_the_week_past_its_cap_or_the_rate_or_goes_without_a_fresh_reading(rate, until, cost, his, silent, offline) -> None:
    week = Week(rate, until, {"stand-in": cost}, his, silent, offline)
    for _ in range(2500):
        if not week.step():
            continue
        # The one thing the reading cannot hold is what max has used in the minutes since.
        assert his * (week.now - 1000) / 3600 + week.points() <= until + his * 900 / 3600 + 1e-6
        assert week.now - week.state.readings[BUDGET]["at"] < 900
        assert len(week.state.runs) <= 12
        since = week.starts[1][1] if len(week.starts) > 1 else week.now
        # The points of what started since the second item, the last aside, are what the rate gave in that time. One that
        # will find no connection reads as cheap until it ends, which is worth less than an item.
        slack = cost[0] if week.gone else 0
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


# --- one process, a log of its own


@pytest.fixture
def own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys):
    """Runs the command line in this process on a log and jobs of its own; `own.says` gives what it printed, `own.refuses`
    why it refused, `own.job` files a job."""
    monkeypatch.setattr(drain, "DIR", tmp_path / "state")
    monkeypatch.setattr(drain, "LOG", tmp_path / "state/log.jsonl")
    monkeypatch.setattr(drain, "JOBS", tmp_path / "jobs")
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


def test_a_stop_passes_over_what_no_longer_runs(own) -> None:
    for run in "ab":
        put("start", run=run, budget=BUDGET, job="videos", entry=None)
    (drain.DIR / "runs").mkdir()
    (drain.DIR / "runs/b").write_text("1")
    own.says("stop")
    assert own.says("log").count("paused=False -> True") == 3


@pytest.mark.starts_process
def test_what_has_ended_does_not_count_as_running(own) -> None:
    own.says("status")
    (drain.DIR / "loop.lock").touch()
    assert json.loads(own.says("status", "--json"))["running"] is False
    ended = subprocess.Popen(["true"])
    ended.wait()
    assert not drain.alive(ended.pid)


def test_a_directory_that_is_not_there_cannot_be_watched(own) -> None:
    with pytest.raises(SystemExit):
        drain.Inotify(own.home / "none")


def test_a_plan_is_worked_through_in_its_order_and_a_job_without_one_runs_on_the_budget_it_prefers(own) -> None:
    own.job("pictures", VIDEOS)
    own.job("videos", VIDEOS)
    for budget in (BUDGET, "claude/personal"):
        own.says("set", budget, "--rate", "1000000", "--until", "90")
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


# --- the loop's own processes


@pytest.mark.starts_process
@pytest.mark.parametrize(("command", "minutes", "outcome", "error"), [
    (("true",), 1, "failed", "it exited 0 and printed no item"),
    (("sh", "-c", "echo '[]'; echo no route >&2; exit 4"), 1, "offline", "no route"),
    (("/no/such/command",), 1, "failed", "[Errno 2] No such file or directory: '/no/such/command'"),
    (("sh", "-c", "echo '{\"item\": 7}'; echo half; exec sleep 600"), 0.005, "failed", "still running after 0.005 minutes"),
])
def test_how_an_item_ended_is_in_the_log_whatever_its_command_did(own, awaited, command: tuple, minutes: float, outcome: str, error: str) -> None:
    own.monkeypatch.setenv("DRAIN_DIR", str(drain.DIR))
    (drain.DIR / "runs").mkdir(parents=True)
    drain.launch("a", drain.Job("x", command, (BUDGET,), minutes), BUDGET, [])
    drain.released("a")
    awaited(" _item ")
    [end] = [json.loads(line) for line in own.says("log", "--json").splitlines()]
    assert (end["outcome"], end["error"]) == (outcome, error)


@pytest.mark.starts_process
def test_a_loop_whose_meter_job_and_hypervisor_all_fail_says_so_and_starts_nothing(desk: Desk) -> None:
    (desk.home / "jobs/stand-in.toml").write_text(f'command = "false"\nbudgets = ["{BUDGET}"]\n')
    (desk.home / "jobs/broken.toml").write_text("")
    desk.env |= {"DRAIN_METER": "sh -c 'echo signed out >&2; exit 1'", "DRAIN_TELL": "/no/such/hv"}
    desk.drain("set", BUDGET, "--rate", "10")
    desk.start()
    state = desk.until(lambda s: len(s["errors"]) == 2 and s["budgets"][BUDGET]["error"] and s["jobs"]["stand-in"]["left"][BUDGET],
                       "its failures")
    assert state["budgets"][BUDGET]["error"] == "signed out"
    assert state["jobs"]["stand-in"]["left"][BUDGET] == {"error": "--left exited 1"}
    assert any("/no/such/hv" in error for error in state["errors"])
    assert not [e for e in desk.log() if e["type"] == "start"]
    reader, writer = os.pipe()
    os.close(reader)
    unread = subprocess.run([sys.executable, DRAIN, "log"], env=desk.env, stdout=writer, stderr=subprocess.PIPE, text=True)
    os.close(writer)
    assert unread.stderr == ""
    second = subprocess.run([sys.executable, DRAIN, "run"], env=desk.env, capture_output=True, text=True)
    assert (second.returncode, second.stderr) == (2, "drain: a loop runs already; `drain status` shows what it does\n")


@pytest.mark.starts_process
def test_a_command_that_never_answers_is_ended_and_what_says_the_same_again_is_logged_once(own) -> None:
    own.monkeypatch.setenv("DRAIN_METER", "sh -c 'exec sleep 600'")
    own.monkeypatch.setenv("DRAIN_TELL", "false")
    for name in ("LEFT_EVERY", "SETTLE", "TELL_AGAIN"):
        own.monkeypatch.setattr(drain, name, 0)
    own.job("gone", f'command = "sh -c \'exit 4\'"\nbudgets = ["{BUDGET}"]\n')
    own.job("some", f"""command = "sh -c 'echo {{\\\\\\"new\\\\\\": 0, \\\\\\"backfill\\\\\\": 0}}'"\nbudgets = ["{BUDGET}"]\n""")
    own.says("set", BUDGET, "--rate", "10")
    loop = drain.Loop()
    for _ in range(2):
        loop.step(drain.time.time())
        for key in [k for k in loop.probes if k[0] != "meter"]:
            while key in loop.probes:
                loop.hear(key)
    loop.WITHIN = 0
    loop.step(drain.time.time())
    for key in list(loop.probes):
        while key in loop.probes:
            loop.hear(key)
    lines = [json.loads(line) for line in own.says("log", "--json", "--every").splitlines()]
    assert [e["job"] for e in lines if e["type"] == "left"] == ["some"]
    assert [e["error"] for e in lines if e["type"] == "untold"] == ["exit 1"]
    assert [e["budgets"][BUDGET]["error"] for e in lines if e["type"] == "reading" and BUDGET in e["budgets"]] == ["no answer within 0 s"]
