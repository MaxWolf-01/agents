"""What waits in the queue, who starts next and where, and what is said of each that waits.

What an orchestrator relies on: a worker handed over starts once, on the first machine that has room, in the order it
came, whatever its own session does meanwhile, and `queue wait` says how that went. What each machine answers is given
here as `hosts` reads it; mx/bin/queue itself, driven as a command with a stand-in ssh, is the full-path check at the end.
"""

import json
import os
import subprocess
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from check import BIN, bin_module

queue = bin_module("queue", "queue_command")  # `queue` is the standard library's
hosts = queue.hosts
HERE = hosts.here()
FAR = "max@laptop"


def reads(target: str, *, room: str | None = None, runs: tuple[str, ...] = (), state: str = "up", account: str | None = "personal",
          offers: tuple[str, ...] = (), pressure: float = 1, **said: object):
    """A machine as `hosts` reads it; <room> is why it takes no worker now."""
    listed = {"worker": room, "battery": False, "now": [], "next": [], "running": 6, "threads": 12, "most": 24.0, "free": 14.0, **said}
    return hosts.Reading(target, target.split("@")[1], account, True, state, None, None, list(offers), None, None, pressure, [], None, None,
                         list(runs), listed if state == "up" else None)


def item(name: str, *, needs: tuple[str, ...] = (), source: str = HERE, command: tuple[str, ...] = ("start", "{}")):
    return queue.Item(f"dispatch-lamp-{name}", 1000, source, "/w/lamp", "", "personal", needs, command)


def waiting(*items) -> object:
    return queue.State(waiting=items)


PC, XMG = reads("agent@pc", pressure=9), reads("agent@xmg19")


# --- who starts next


@pytest.mark.parametrize(("items", "readings", "start", "why"), [
    pytest.param([item("a"), item("b")], [PC, XMG], ("a", "agent@xmg19"), {"a": "it starts", "b": "after the one before it"},
                 id="the first in the queue, on the machine `hosts place` would name first"),
    pytest.param([item("a", needs=("gpu",)), item("b")], [reads("agent@pc", offers=("gpu",), room="2 heavy runs wait here already"), XMG],
                 ("b", "agent@xmg19"), {"a": "pc: 2 heavy runs wait here already", "b": "it starts"},
                 id="one that finds no room lets the next one past"),
    pytest.param([item("a")], [reads("agent@pc", room="held"), reads("agent@xmg19", state="unreachable")], None,
                 {"a": "pc: held; xmg19: unreachable"}, id="each machine says why it takes none"),
    pytest.param([item("a", source=FAR), item("b")], [XMG, reads(FAR, account=None, state="unreachable")], ("b", "agent@xmg19"),
                 {"a": f"{FAR}, where it was asked from, does not answer", "b": "it starts"}, id="one asked for on a laptop that sleeps waits for the laptop"),
])
def test_the_next_worker_is_the_first_that_finds_room(items: list, readings: list, start: tuple[str, str] | None, why: dict[str, str]) -> None:
    now = queue.turns(waiting(*items), readings)
    assert now.start == (start and (next(one for one in items if one.name.endswith(f"-{start[0]}")), start[1]))
    assert {name.rpartition("-")[2]: said for name, said in now.why.items()} == why and now.never == ()


def test_a_worker_no_machine_could_ever_take_is_told_from_one_that_waits() -> None:
    never, waits = item("a", needs=("gpu",)), item("b", needs=("gpu",))
    assert queue.turns(waiting(never), [PC, XMG]).never == (never,)
    assert queue.turns(waiting(waits), [PC, reads("agent@xmg19", state="unreachable")]).never == ()


# --- what becomes of a start


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(queue, "DIR", tmp_path / "queue")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(queue, "at_work", lambda within=0: True)
    return tmp_path


def put(*items) -> None:
    with queue.changing() as change:
        change.to(waiting(*items))


@pytest.fixture
def machines(monkeypatch: pytest.MonkeyPatch) -> Callable:
    """Sets what the machines answer, and what each start exits with; answers with the starts made."""
    def given(readings: list, *codes: int) -> list[tuple[str, str]]:
        starts, left = [], iter(codes)

        def start(one, target: str) -> tuple[int, str]:
            assert queue.load().starting == (one.name, target), "written down before it starts"
            starts.append((one.name.rpartition("-")[2], target))
            return next(left), "no such setup\n"
        monkeypatch.setattr(queue, "look", lambda: readings)
        monkeypatch.setattr(queue, "start", start)
        return starts
    return given


def test_a_worker_leaves_the_queue_as_it_starts_and_its_wait_says_where(home: Path, machines: Callable, capsys: pytest.CaptureFixture[str]) -> None:
    put(item("a"), item("b"))
    starts = machines([XMG], 0, 7)
    assert queue.one_look() and queue.one_look() and not queue.one_look()
    assert starts == [("a", "agent@xmg19"), ("b", "agent@xmg19")] and queue.load().waiting == ()
    assert queue.Wait("a").run([]) == 0 and "lamp-a started on agent@xmg19, after " in capsys.readouterr().out
    assert queue.Wait("b").run([]) == 1 and capsys.readouterr().out == "lamp-b did not start on agent@xmg19, exit 7:\nno such setup\n\n"
    assert not (home / "queue/open").exists(), "nothing is left for the service to do"


def test_a_machine_that_turns_a_worker_away_is_asked_no_more_until_the_next_look(home: Path, machines: Callable) -> None:
    put(item("a"), item("b"))
    starts = machines([PC, XMG], queue.FULL, queue.FULL)
    assert not queue.one_look()
    assert starts == [("a", "agent@xmg19"), ("a", "agent@pc")]
    assert [one.name for one in queue.load().waiting] == ["dispatch-lamp-a", "dispatch-lamp-b"] and queue.load().starting is None
    assert (home / "queue/open").exists()


def test_a_laptop_that_falls_asleep_during_a_start_holds_up_nobody_else(home: Path, machines: Callable) -> None:
    put(item("a", source=FAR), item("b"))
    assert machines([XMG], queue.NO_SSH, 0) == [] and queue.one_look()
    assert [one.name for one in queue.load().waiting] == ["dispatch-lamp-a"]


def test_a_worker_no_machine_could_take_leaves_with_what_it_lacked(home: Path, machines: Callable, capsys: pytest.CaptureFixture[str]) -> None:
    put(item("a", needs=("gpu",)))
    machines([XMG])
    assert not queue.one_look()
    assert queue.Wait("a").run([]) == 1
    assert capsys.readouterr().out == "no machine could ever take lamp-a: none on account personal offers gpu\n"


@pytest.mark.parametrize(("reading", "becomes"), [
    pytest.param(reads("agent@xmg19", runs=("dispatch-lamp-a",)), "started", id="it runs there: it started"),
    pytest.param(XMG, "waits", id="it does not: it waits as before"),
    pytest.param(reads("agent@xmg19", state="unreachable"), "unknown", id="nobody says yet: nothing else starts"),
])
def test_a_start_the_queue_was_cut_off_in_is_made_once(home: Path, machines: Callable, reading, becomes: str) -> None:
    with queue.changing() as change:
        change.to(replace(waiting(item("a"), item("b")), starting=("dispatch-lamp-a", "agent@xmg19")))
    starts = machines([reading, PC], 0)
    assert queue.one_look() == (becomes != "unknown")
    assert [name for name, _ in starts] == {"started": ["b"], "waits": ["a"], "unknown": []}[becomes]


# --- the commands


def test_a_worker_is_added_once_and_dropped_by_the_end_of_its_name(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    add = queue.Add("dispatch-lamp-hub", needs=("gpu",), source=HERE, at="/w/lamp", agent="")
    assert add.run(["start", "{}"]) == 0 and capsys.readouterr().out == "lamp-hub is number 1 in the queue; `queue` shows what it waits for\n"
    assert add.run(["start", "{}"]) == 1 and len(queue.load().waiting) == 1
    assert queue.Wait("hub", deadline=0).run([]) == 5
    assert queue.Drop("hub").run([]) == 0 and queue.Drop("hub").run([]) == 1
    assert queue.Wait("hub").run([]) == 1 and capsys.readouterr().out == "lamp-hub was taken out of the queue\n"
    assert queue.Wait("nosuch").run([]) == 3
    assert add.run(["start", "{}"]) == 0, "one that left may come back"


def test_one_that_starts_is_not_dropped_and_a_name_that_fits_two_is_refused(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with queue.changing() as change:
        change.to(replace(waiting(item("hub")), starting=("dispatch-lamp-hub", "agent@pc")))
    assert queue.Drop("hub").run([]) == 1 and "hub is starting" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        queue.known("hub", {"dispatch-lamp-hub", "dispatch-barn-hub"})
    assert "hub may be dispatch-barn-hub or dispatch-lamp-hub" in capsys.readouterr().err


def test_what_left_a_week_ago_is_forgotten() -> None:
    old, new = (queue.Ended(at, 0, "") for at in (0, queue.REMEMBERED + 5))
    assert set(queue.left(replace(waiting(), ended={"old": old}), "new", new).ended) == {"new"}


# --- what a reader sees


def test_the_view_shows_each_machine_and_what_each_worker_waits_for(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hosts.time, "time", lambda: 6000)
    busy = reads("agent@xmg19", runs=("dispatch-lamp-hub",), room="2 heavy runs wait here already",
                 now=[{"label": "make test", "project": "lamp", "of": "dispatch-lamp-hub", "since": 5400, "holds": 3.0}])
    state = replace(waiting(item("a"), item("later")), starting=("dispatch-lamp-a", "agent@pc"))
    readings = [busy, reads("agent-hl@xmg19", account="helferline", runs=("dispatch-barn-x", "dispatch-barn-y")), reads("max@laptop", state="unreachable")]
    assert queue.as_text(state, readings, False, 1120).splitlines()[:-1] == [
        "xmg19     6 processes on 12 threads   10.0G of 24G held   3 workers   takes no worker: 2 heavy runs wait here already",
        "            heavy now   make test of lamp-hub, for 10 min, 3G held",
        "laptop    unreachable",
        "",
        "waiting to start",
        "  1  lamp-a       2 min   starting on agent@pc",
        "  2  lamp-later   2 min   xmg19: 2 heavy runs wait here already; laptop: unreachable",
        ""]
    said = queue.as_data(state, readings, True)
    assert (said["runs"], said["starting"], [one["why"] for one in said["waiting"]]) == (
        True, "dispatch-lamp-a", ["starting on agent@pc", "xmg19: 2 heavy runs wait here already; laptop: unreachable"])
    assert queue.as_text(queue.State(), [XMG], False, 0).endswith("\nnothing waits to start")


# --- the command


SSH = """#!/usr/bin/env bash
while [[ $1 == -o ]]; do shift 2; done
target=$1; shift
echo "$target $*" >> "$SCRATCH/ssh.calls"
[ "$target" = gone ] && exit 255
[ "$*" = "bash -s" ] && { cat > /dev/null; [ "$target" = "$TAKES" ] && printf 'held=0\\nslots=2\\nmemtotal_kb=9000000\\nmemavail_kb=9000000\\npressure=1\\n'; exit 0; }
exec bash -c "$*"
"""


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_worker_asked_for_on_another_machine_starts_from_there_once_there_is_room(tmp_path: Path) -> None:
    """Through the command, ssh stood in for: `add` on a laptop goes to the queue's machine, `queue run` there starts it by the
    command the laptop gave, on the laptop, in its directory; a wait begun before hears of it at once."""
    (tmp_path / "ssh").write_text(SSH)
    (tmp_path / "ssh").chmod(0o755)
    machines = tmp_path / "machines.json"
    keeper = {"name": os.uname().nodename, "ssh": "keeper", "queue": str(BIN / "queue"), "workers": [{"user": "agent", "account": "personal"}]}
    laptop = {"name": "laptop", "ssh": "laptop"}
    env = {**{k: v for k, v in os.environ.items() if "TOKEN" not in k}, "PATH": f"{tmp_path}:{os.environ['PATH']}", "SCRATCH": str(tmp_path),
           "MACHINES_FILE": str(machines), "QUEUE_DIR": str(tmp_path / "queue"), "TAKES": f"agent@{keeper['name']}"}
    (tmp_path / "lamp").mkdir()

    def run(*args: str, **also: str) -> subprocess.CompletedProcess:
        return subprocess.run([BIN / "queue", *args], cwd=tmp_path / "lamp", env=env | also, capture_output=True, text=True, timeout=60)

    # As on the laptop, whose name is not that of the queue's machine.
    machines.write_text(json.dumps([keeper | {"name": "keeper"}, laptop]))
    added = run("add", "dispatch-lamp-hub", "--source", FAR, "--", "sh", "-c", 'echo "$0 $PWD" > started', "{}")
    assert added.returncode == 0 and "nothing starts it" in added.stderr, added
    assert (tmp_path / "ssh.calls").read_text().startswith("keeper env QUEUE_HERE=1 "), "it went there, and once"
    machines.write_text(json.dumps([keeper, laptop]))
    waits = subprocess.Popen([BIN / "queue", "wait", "hub", "--deadline", "50"], env=env, stdout=subprocess.PIPE, text=True)
    ran = run("run")
    assert ran.returncode == 0, ran
    assert waits.communicate(timeout=30)[0].startswith("lamp-hub started on agent@") and waits.returncode == 0
    assert (tmp_path / "lamp/started").read_text() == f"agent@{keeper['name']} {tmp_path / 'lamp'}\n"

    machines.write_text(json.dumps([{**keeper, "name": "keeper", "ssh": "gone"}]))
    gone = run("wait", "hub")
    assert (gone.returncode, gone.stderr) == (255, "queue: keeper, which keeps the queue, does not answer\n")
    machines.write_text(json.dumps([laptop]))
    assert run().returncode == 4
