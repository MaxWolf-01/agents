"""bin/drain: a loop killed among its items, with a stand-in job and a stand-in meter. Run: make test, or pytest on this file."""

import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import pytest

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


class Desk:
    """A drain of its own, with its job and meter, and the loops started on it."""

    def __init__(self, home: Path):
        self.home, self.loops = home, []
        for name, text in {"paid": "", "bad": "", "count": "8", "gate": "", "job.py": JOB, "meter.py": METER}.items():
            (home / name).write_text(text)
        (home / "jobs").mkdir()
        (home / "jobs/stand-in.toml").write_text(
            f'command = "{sys.executable} {home}/job.py {home}"\nbudgets = ["{BUDGET}"]\n')
        self.env = {**os.environ, "DRAIN_DIR": str(home / "state"), "DRAIN_JOBS": str(home / "jobs"), "DRAIN_POLL": "0.3",
                    "DRAIN_METER": f"{sys.executable} {home}/meter.py {home}", "DRAIN_TELL": "true"}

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
        desk.until(lambda s: running(0)(s) and s["jobs"]["stand-in"]["done"] == 1 or running(1)(s), "a first item")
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
