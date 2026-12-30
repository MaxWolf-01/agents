"""bin/lead: the lead moves by one command, on machines that go down, are cut off and come back with an old state (queue_fleet.py).
Run: make test, or pytest on this file."""

import json
import os
import random
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from check import BIN, ROOT_BIN
from queue_fleet import LAPTOP, MACHINES, PC, TARGETS, Fleet, lead, leading, queue


@pytest.fixture
def fleet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fleet:
    monkeypatch.setattr(queue, "DIR", tmp_path / "pc")
    monkeypatch.chdir(tmp_path)
    fleet = Fleet(tmp_path, monkeypatch)
    fleet.full = set(TARGETS)
    fleet.add(PC, "a")
    fleet.now += 1
    fleet.add(LAPTOP, "x")
    with fleet.as_(PC):
        queue.First(("x",)).run([])
    fleet.remembers(PC, "as pc knew it")
    fleet.hypervisors = {"pc"}
    return fleet


def held_first(fleet: Fleet, on: str) -> tuple[str, ...]:
    with fleet.as_(on):
        return queue.load().first


def looks(fleet: Fleet, times: int = 3) -> None:
    for _ in range(times):
        for on in (PC, LAPTOP):
            if on.partition("@")[2] not in fleet.off:
                fleet.looks(on)
        fleet.now += queue.LOOK


# --- what the command does


def test_with_pc_up_it_lets_go_first_and_nothing_is_lost(fleet: Fleet) -> None:
    said = fleet.lead(LAPTOP)
    assert said.startswith("laptop leads\npc has let go, and laptop goes on from the state it left: nothing is missing")
    assert fleet.leaders() == ["laptop"] and fleet.hypervisors == {"laptop"}
    assert fleet.waits(LAPTOP) == ["x", "a"] and held_first(fleet, LAPTOP) == ("dispatch-lamp-x",), "the order and the moves"
    assert fleet.memory(LAPTOP).read_text() == "as pc knew it\n"
    fleet.looks(PC)
    assert fleet.waits(PC) == ["a"] and held_first(fleet, PC) == (), "pc keeps its own workers alone"
    fleet.full = set()
    looks(fleet)
    assert sorted(fleet.made.values()) == [1, 1]


def test_the_same_command_gives_it_back_with_what_changed_meanwhile(fleet: Fleet) -> None:
    fleet.lead(LAPTOP)
    looks(fleet)
    fleet.remembers(LAPTOP, "as the laptop knew it")
    with fleet.as_(LAPTOP):
        queue.Go(("x",)).run([])
        queue.First(("a",)).run([])
    fleet.lead(PC)
    assert fleet.leaders() == ["pc"] and fleet.hypervisors == {"pc"}
    assert held_first(fleet, PC) == ("dispatch-lamp-a",) and fleet.memory(PC).read_text() == "as pc knew it\nas the laptop knew it\n"
    aside = list((fleet.dir / "pc-home/.local/share").glob("hypervisor.before-lead-2-*"))
    assert len(aside) == 1 and (aside[0] / "optchat/profiles/hv/log").read_text() == "as pc knew it\n", "what it had is kept"


def test_a_dead_pc_is_gone_on_from_its_copy_and_what_may_be_missing_is_said(fleet: Fleet) -> None:
    with fleet.as_(LAPTOP):
        fleet.copies("pc")
    fleet.now += 120
    fleet.remembers(PC, "after the copy")
    fleet.goes_down("pc")
    with pytest.raises(SystemExit):
        fleet.lead(LAPTOP)
    assert fleet.leaders() == [], "nothing leads by itself, and an unanswered question moves nothing"
    said = fleet.lead(LAPTOP, off=True)
    assert "made 2 min ago" in said and "what changed on pc after that is missing" in said
    assert said.endswith("waiting for pc to be back, where they were asked for: lamp-a")
    assert fleet.leaders() == ["laptop"] and fleet.hypervisors == {"laptop"}
    assert fleet.waits(LAPTOP) == ["x", "a"] and fleet.memory(LAPTOP).read_text() == "as pc knew it\n"
    fleet.full = set()
    looks(fleet)
    assert [name for name, *_ in fleet.runs] == ["dispatch-lamp-x"], "what waited on pc does not start elsewhere"


def test_without_a_copy_it_says_so_and_goes_on_from_what_it_has(fleet: Fleet) -> None:
    fleet.goes_down("pc")
    assert "there is no copy of what pc held" in fleet.lead(LAPTOP, off=True)
    assert fleet.leaders() == ["laptop"] and fleet.waits(LAPTOP) == ["x"]


def test_a_hypervisor_that_ran_on_the_laptop_already_keeps_its_memory_at_the_first_move(fleet: Fleet) -> None:
    fleet.hypervisors = {"laptop"}
    fleet.memory(LAPTOP).parent.mkdir(parents=True)
    fleet.memory(LAPTOP).write_text("written since\n")
    fleet.lead(LAPTOP)
    assert fleet.memory(LAPTOP).read_text() == "written since\n" and fleet.hypervisors == {"laptop"}


# --- the cases of agent/research/48


def test_a_pc_that_reboots_leads_on_once_another_machine_answers(fleet: Fleet) -> None:
    fleet.goes_down("pc")
    fleet.boots_up("pc")
    fleet.cut(("pc", "laptop"), ("pc", "xmg19"))
    assert fleet.leaders() == []
    with fleet.as_(PC):
        fleet.start_hypervisor()
    assert fleet.hypervisors == set(), "it reaches nobody, so no hypervisor"
    fleet.full = {"agent@xmg19"}
    fleet.looks(PC)
    assert [name for name, *_ in fleet.runs] == ["dispatch-lamp-a"], "its own worker starts, and not the laptop's"
    fleet.cut(("pc", "laptop"))
    looks(fleet, 1)
    assert fleet.leaders() == ["pc"]


def test_a_pc_that_comes_back_learns_who_leads_before_it_orders_anything(fleet: Fleet) -> None:
    with fleet.as_(LAPTOP):
        fleet.copies("pc")
    fleet.goes_down("pc")
    fleet.lead(LAPTOP, off=True)
    fleet.boots_up("pc")
    with fleet.as_(PC):
        fleet.start_hypervisor()
    assert fleet.leaders() == ["laptop"] and fleet.hypervisors == {"laptop"}
    fleet.calls.clear()
    fleet.looks(PC)
    assert fleet.calls == ["told"] and fleet.waits(PC) == ["a"]


def test_two_that_cannot_reach_each_other_lead_until_a_third_reaches_both(fleet: Fleet) -> None:
    fleet.cut(("pc", "laptop"), ("laptop", "xmg19"))
    fleet.lead(LAPTOP, off=True)  # he was wrong
    assert fleet.leaders() == ["pc", "laptop"]
    fleet.cut(("pc", "laptop"))
    fleet.looks(LAPTOP)  # which tells xmg19, as pc's next look hears
    fleet.looks(PC)
    assert fleet.leaders() == ["laptop"] and fleet.hypervisors == {"laptop"}
    fleet.cut()
    fleet.looks(PC)
    kept = [json.loads(one.read_text()) for one in (fleet.dir / "pc").glob("led-until-*.json")]
    assert [one["first"] for one in kept] == [["dispatch-lamp-x"]], "the moves it made alone are kept beside"


def test_a_disk_put_back_to_before_the_move_does_not_lead_beside_the_new_leader(fleet: Fleet) -> None:
    fleet.full = {PC, "agent@pc", LAPTOP}
    shutil.copytree(fleet.dir / "pc", fleet.dir / "backup")
    shutil.copytree(fleet.dir / "pc-lead", fleet.dir / "backup-lead")
    looks(fleet)
    assert sorted(name for name, *_ in fleet.runs) == ["dispatch-lamp-a", "dispatch-lamp-x"]
    with fleet.as_(LAPTOP):
        fleet.copies("pc")
    fleet.goes_down("pc")
    fleet.lead(LAPTOP, off=True)
    for name in ("pc", "pc-lead"):
        shutil.rmtree(fleet.dir / name)
        (fleet.dir / name.replace("pc", "backup")).rename(fleet.dir / name)
    fleet.now += 3600
    fleet.boots_up("pc")
    assert fleet.waits(PC) == ["x", "a"], "the old state still lists what has started"
    looks(fleet)
    assert fleet.leaders() == ["laptop"] and set(fleet.made.values()) == {1}, "and starts none of it again"


def test_a_worker_that_may_have_started_before_the_disk_was_put_back_waits_for_its_machine_to_say(fleet: Fleet) -> None:
    fleet.full = {PC, "agent@pc", LAPTOP}
    shutil.copytree(fleet.dir / "pc", fleet.dir / "backup")
    looks(fleet)
    fleet.now += 3600
    fleet.goes_down("pc")
    shutil.rmtree(fleet.dir / "pc")
    (fleet.dir / "backup").rename(fleet.dir / "pc")
    fleet.boots_up("pc")
    fleet.full = set()
    fleet.looks(PC)
    assert set(fleet.made.values()) == {1} and "a" not in fleet.waits(PC)
    fleet.now += 1
    fleet.add(PC, "b")
    looks(fleet)
    assert "dispatch-lamp-b" in [name for name, *_ in fleet.runs], "and what is asked for since starts"


# --- moves that break off


def test_one_that_never_took_over_does_not_lead_and_gives_the_state_back_whole(fleet: Fleet, monkeypatch: pytest.MonkeyPatch) -> None:
    def breaks(entry: object) -> None:
        raise SystemExit(1)

    with monkeypatch.context() as patch, pytest.raises(SystemExit):
        patch.setattr(lead, "refresh", breaks)
        fleet.lead(LAPTOP)
    assert fleet.leaders() == [] and fleet.hypervisors == set()
    looks(fleet)
    assert fleet.waits(PC) == ["x", "a"], "pc drops nothing until another has it"
    assert "laptop never took over" in fleet.lead(PC)
    assert fleet.leaders() == ["pc"] and held_first(fleet, PC) == ("dispatch-lamp-x",) and fleet.hypervisors == {"pc"}


def test_the_command_typed_again_ends_a_move_that_broke_off(fleet: Fleet, monkeypatch: pytest.MonkeyPatch) -> None:
    with monkeypatch.context() as patch, pytest.raises(SystemExit):
        patch.setattr(lead, "install", lambda *_: lead.fail("no", 1))
        fleet.lead(LAPTOP)
    fleet.lead(LAPTOP)
    assert fleet.leaders() == ["laptop"] and fleet.waits(LAPTOP) == ["x", "a"] and fleet.memory(LAPTOP).read_text() == "as pc knew it\n"
    with fleet.as_(PC):
        assert leading.heard() == leading.Lead(1, "laptop")


# --- the command line


@pytest.fixture
def says(fleet: Fleet, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> Callable[..., tuple[int, str, str]]:
    def run(*args: str) -> tuple[int, str, str]:
        monkeypatch.setattr(sys, "argv", ["lead", *args])
        capsys.readouterr()
        try:
            lead.main()
            code = 0
        except SystemExit as ended:
            code = ended.code or 0
        return code, *capsys.readouterr()
    return run


def test_lead_alone_says_who_leads_who_answers_and_how_old_the_copies_are(fleet: Fleet, says: Callable) -> None:
    fleet.copies("laptop")
    fleet.now += 60
    fleet.off.add("xmg19")
    assert says() == (0, "pc leads\n  laptop: answers; its state was last copied here 60 s ago\n  xmg19: does not answer: no route\n", "")
    said = json.loads(says("--json")[1])
    assert said == {"leads": "pc", "number": 0, "here": "leads", "machines": {"laptop": None, "xmg19": "no route"}, "copies": {"laptop": fleet.now - 60}}


@pytest.mark.parametrize(("answer", "leads"), [("y\n", ["pc"]), ("\n", [])], ids=["yes", "nothing"])
def test_it_asks_once_whether_a_silent_leader_is_off(fleet: Fleet, says: Callable, monkeypatch: pytest.MonkeyPatch, answer: str, leads: list[str]) -> None:
    fleet.lead(LAPTOP)
    fleet.copies("laptop")
    fleet.goes_down("laptop")
    monkeypatch.setattr(lead.sys, "stdin", type("Typed", (), {"isatty": lambda self: True, "readline": lambda self: answer})())
    code, _, err = says("pc")
    assert err.count("Is laptop off? [y/N]") == 1 and fleet.leaders() == leads and code == (0 if leads else 1)


def test_a_machine_that_may_not_lead_is_refused_and_another_is_asked_over_ssh(says: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    assert says("xmg19") == (2, "", "lead: no machine xmg19 may lead (have: pc laptop)\n")
    went = []
    monkeypatch.setattr(lead.subprocess, "call", lambda words: went.append(words[-4:]) or 255)
    monkeypatch.setattr(lead.sys, "stdin", open(os.devnull))
    assert says("laptop", "--off")[0] == 255 and went == [[*lead.command_on(MACHINES[1])[1:], "laptop", "--off"]]


def test_what_may_run_only_where_the_lead_is_is_told_why_not(fleet: Fleet, says: Callable) -> None:
    assert says("_may")[0] == 0
    fleet.lead(LAPTOP)
    assert says("_may") == (3, "", "laptop leads, so this runs there; `lead pc` gives this machine the lead\n")
    fleet.boots_up("pc")
    fleet.lead(PC)
    fleet.boots_up("pc")
    fleet.cut(("pc", "laptop"), ("pc", "xmg19"))
    assert says("_may")[0] == 4


# --- the real thing


@pytest.mark.full_path
@pytest.mark.starts_process
def test_the_number_is_kept_as_the_simulation_has_it(tmp_path: Path) -> None:
    """The property is about the higher of two leads, and what runs is `lead-number`: both say the same through any order of calls."""
    draw, known, ran = random.Random(4), leading.Lead(), 0
    for _ in range(150):
        said = leading.Lead(draw.randint(0, 12) if draw.random() < 0.1 else max(0, known.number + draw.randint(-1, 1)), draw.choice(("pc", "laptop", "b-2")), draw.choice(("pc", "-")))
        known, order = max(known, said), draw.random() < 0.5
        done = subprocess.run([leading.SCRIPT, *said.words, *(["--", "echo", "ran"] if order else [])], env=os.environ | {"LEAD_DIR": str(tmp_path)}, capture_output=True, text=True)
        runs = order and (known.number, known.name) == (said.number, said.name)
        assert (done.returncode, done.stdout) == ((0, "ran\n") if runs else (leading.REFUSED if order else 0, f"lead={' '.join(known.words)}\n")), done.stderr
        assert leading.heard(tmp_path) == known
        ran += runs
    assert 20 < ran < 130


SSH = """#!/usr/bin/env bash
while [[ $1 == -* ]]; do [ "$1" = -l ] && shift; case $1 in -o) shift 2 ;; *) shift ;; esac; done
target=${1#*@}; shift
[ -e "$SCRATCH/$target.gone" ] && { echo "ssh: no route to $target" >&2; exit 255; }
exec "$SCRATCH/on" "$target" sh -c "$*"
"""
ON = """#!/usr/bin/env bash
name=$1; shift
mkdir -p "$SCRATCH/$name"
exec bwrap --dev-bind / / --unshare-uts --hostname "$name" --setenv HOME "$SCRATCH/$name" --chdir "$SCRATCH/$name" "$@"
"""


@pytest.mark.full_path
@pytest.mark.starts_process
def test_the_lead_goes_to_the_laptop_and_back_and_on_from_a_copy_once_pc_is_gone(tmp_path: Path) -> None:
    """Through the commands, two machines of this one with a home each: the queue's moves and the drain's log go along, and the drain waits where it is not."""
    for name, text in (("ssh", SSH), ("on", ON)):
        (tmp_path / name).write_text(text)
        (tmp_path / name).chmod(0o755)
    listed = [{"name": name, "ssh": name, "queue": str(BIN / "queue"), "workers": []} for name in ("pc", "laptop")]
    (tmp_path / "machines.json").write_text(json.dumps(listed))
    env = {key: value for key, value in os.environ.items() if not key.startswith(("DRAIN_", "QUEUE_", "LEAD_", "XDG_"))} | {
        "PATH": f"{tmp_path}:{os.environ['PATH']}", "SCRATCH": str(tmp_path), "MACHINES_FILE": str(tmp_path / "machines.json"),
        "DRAIN_METER": "echo {}", "DRAIN_JOBS": str(tmp_path / "jobs"), "DRAIN_TELL": "true",
        **{name: subprocess.run(["uv", what, "dir"], capture_output=True, text=True, check=True).stdout.strip() for name, what in (("UV_CACHE_DIR", "cache"), ("UV_PYTHON_INSTALL_DIR", "python"))}}

    def on(machine: str, command: Path, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([tmp_path / "on", machine, command, *args], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)

    def leads(machine: str) -> str:
        return json.loads(on(machine, ROOT_BIN / "lead", "--json").stdout)["leads"]

    home = {name: tmp_path / name for name in ("pc", "laptop")}
    state = home["pc"] / leading.QUEUE
    state.parent.mkdir(parents=True)
    checkout = "max@pc:/w/lamp"
    state.write_text(json.dumps(queue.asdict(queue.State(held={checkout: 9e9}, writes=3)), indent=1))
    assert on("pc", ROOT_BIN / "drain", "prompt", "the videos first").returncode == 0
    (home["laptop"] / ".config/drain").mkdir(parents=True)
    (home["laptop"] / ".config/drain/host").write_text("pc\n")
    drains = subprocess.Popen([tmp_path / "on", "laptop", ROOT_BIN / "drain", "run"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        assert "waits until this machine leads" in drains.stderr.readline()
        moved = on("pc", ROOT_BIN / "lead", "laptop")
        assert moved.returncode == 0 and "pc has let go" in moved.stdout, moved.stdout + moved.stderr
        assert leads("pc") == leads("laptop") == "laptop"
        assert list(json.loads((home["laptop"] / leading.QUEUE).read_text())["held"]) == [checkout]
        assert on("laptop", ROOT_BIN / "drain", "prompt").stdout == "the videos first\n"
        assert on("laptop", ROOT_BIN / "drain", "prompt", "the talks first").returncode == 0

        back = on("laptop", ROOT_BIN / "lead", "pc")
        assert back.returncode == 0 and leads("laptop") == "pc", back
        assert on("pc", ROOT_BIN / "drain", "prompt").stdout == "the talks first\n"

        (home["pc"] / ".claude/projects").mkdir(parents=True)
        pulled = on("laptop", BIN.parent / "services/session-copies", "--sources", "pc=pc")
        assert pulled.returncode == 0 and (home["laptop"] / ".local/share/session-copies/pc").is_dir(), pulled
        (tmp_path / "pc.gone").touch()
        assert on("laptop", ROOT_BIN / "lead", "laptop").returncode == 1, "nobody answered whether pc is off"
        taken = on("laptop", ROOT_BIN / "lead", "laptop", "--off")
        assert taken.returncode == 0 and "goes on from its copy" in taken.stdout and leads("laptop") == "laptop", taken
        (tmp_path / "pc.gone").unlink()
        on("pc", BIN.parent / "services/session-copies", "--sources", "laptop=laptop")
        assert (home["pc"] / leading.STATE / "heard").read_text().split()[:2] == ["3", "laptop"], "it hears so as it next copies"
    finally:
        os.killpg(drains.pid, signal.SIGTERM)
        drains.communicate()
