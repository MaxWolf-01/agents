"""bin/leader: the lead moves by one command, on machines that go down, are cut off and come back with an old state (queue_fleet.py).
Run: make test, or pytest on this file."""

import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from check import BIN, ROOT_BIN
from queue_fleet import LAPTOP, MACHINES, PC, TARGETS, Fleet, leader, leading, machine, queue, superseded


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
    fleet.hypervisors, fleet.drains = {"pc"}, {"pc"}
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
    said = fleet.types_leader(LAPTOP)
    assert said.startswith("laptop leads\npc has let go, and laptop goes on from the state it left: nothing is missing")
    assert fleet.leaders() == ["laptop"] and (fleet.hypervisors, fleet.drains, fleet.sessions) == ({"laptop"}, set(), ["laptop"])
    assert fleet.waits(LAPTOP) == ["x", "a"] and held_first(fleet, LAPTOP) == ("dispatch-lamp-x",), "the order and the moves"
    assert fleet.memory(LAPTOP).read_text() == "as pc knew it\n"
    fleet.looks(PC)
    assert fleet.waits(PC) == ["a"] and held_first(fleet, PC) == (), "pc keeps its own workers alone"
    fleet.full = set()
    looks(fleet)
    assert sorted(fleet.made.values()) == [1, 1]


def test_the_same_command_gives_it_back_with_what_changed_meanwhile(fleet: Fleet) -> None:
    fleet.types_leader(LAPTOP)
    looks(fleet)
    fleet.remembers(LAPTOP, "as the laptop knew it")
    with fleet.as_(LAPTOP):
        queue.Go(("x",)).run([])
        queue.First(("a",)).run([])
    fleet.types_leader(PC)
    assert fleet.leaders() == ["pc"] and fleet.hypervisors == {"pc"}
    assert held_first(fleet, PC) == ("dispatch-lamp-a",) and fleet.memory(PC).read_text() == "as pc knew it\nas the laptop knew it\n"
    (aside, _), = superseded.lying(fleet.dir / "pc-home").items()
    assert (aside / leading.HYPERVISOR / "optchat/profiles/hv/log").read_text() == "as pc knew it\n", "what it had is kept"


def test_a_dead_pc_is_gone_on_from_its_copy_and_what_may_be_missing_is_said(fleet: Fleet) -> None:
    with fleet.as_(LAPTOP):
        fleet.copies("pc")
    fleet.now += 120
    fleet.remembers(PC, "after the copy")
    fleet.goes_down("pc")
    with pytest.raises(SystemExit):
        fleet.types_leader(LAPTOP)
    assert fleet.leaders() == [], "nothing leads by itself, and an unanswered question moves nothing"
    said = fleet.types_leader(LAPTOP, off=True)
    assert "made 2 min ago" in said and "what changed on pc after that is missing" in said
    assert said.endswith("waiting for pc to be back, where they were asked for: lamp-a")
    assert fleet.leaders() == ["laptop"] and fleet.hypervisors == {"laptop"}
    assert fleet.waits(LAPTOP) == ["x", "a"] and fleet.memory(LAPTOP).read_text() == "as pc knew it\n"
    fleet.full = set()
    looks(fleet)
    assert [name for name, *_ in fleet.runs] == ["dispatch-lamp-x"], "what waited on pc does not start elsewhere"


@pytest.mark.parametrize("began", [0, 1], ids=["before the first move", "later"])
def test_without_a_copy_it_says_so_and_goes_on_from_what_it_has(fleet: Fleet, began: int) -> None:
    with fleet.as_(LAPTOP):
        fleet.copies("pc")
        copy = leader.copy_of("pc")
        copy.with_name(f"{copy.name}.pulled.json").unlink()  # as a first pull that was cut off leaves it
        (copy / leading.STATE).mkdir(parents=True, exist_ok=True)
        (copy / leading.STATE / "began").write_text(str(began))
    fleet.goes_down("pc")
    assert "there is no copy of what pc held" in fleet.types_leader(LAPTOP, off=True)
    assert not fleet.memory(LAPTOP).exists()
    assert fleet.leaders() == ["laptop"] and fleet.waits(LAPTOP) == ["x"]


def test_a_hypervisor_that_ran_on_the_laptop_already_keeps_its_memory_at_the_first_move(fleet: Fleet) -> None:
    fleet.hypervisors = {"laptop"}
    fleet.now += 1
    fleet.remembers(LAPTOP, "written since")
    fleet.types_leader(LAPTOP)
    assert fleet.memory(LAPTOP).read_text() == "written since\n" and fleet.hypervisors == {"laptop"}


@pytest.fixture
def before_any_move(fleet: Fleet) -> Fleet:
    """The hypervisor runs on the laptop, and pc leads by default."""
    fleet.hypervisors = {"laptop"}
    fleet.remembers(LAPTOP, "written since")
    os.utime(fleet.memory(PC), (1, 1))
    return fleet


def test_leader_pc_before_any_move_brings_the_hypervisor_from_the_laptop(before_any_move: Fleet) -> None:
    fleet = before_any_move
    said = fleet.types_leader(PC)
    assert (fleet.hypervisors, fleet.memory(PC).read_text()) == ({"pc"}, "written since\n"), said
    assert "the hypervisor ran on laptop, which has let go" in said
    assert fleet.leaders() == ["pc"] and fleet.waits(PC) == ["x", "a"] and held_first(fleet, PC) == ("dispatch-lamp-x",)
    assert fleet.types_leader(PC) == "pc leads already\nthe hypervisor runs"


def test_a_pc_that_booted_and_heard_nobody_takes_the_first_lead_once_he_says_the_laptop_is_off(before_any_move: Fleet) -> None:
    fleet = before_any_move
    fleet.copies("laptop")
    fleet.now += 7200
    fleet.boots_up("pc")
    fleet.cut(("pc", "laptop"), ("pc", "xmg19"))
    with pytest.raises(SystemExit):
        fleet.types_leader(PC)
    asked = fleet.failed_with.getvalue()
    assert "made 2 hours ago. If laptop still runs, a hypervisor there goes on beside the one here" in asked and "Nothing has changed" in asked
    with fleet.as_(PC):
        assert leading.heard().number == 0 and queue.standing() == "nobody said"
    said = fleet.types_leader(PC, off=True)
    assert "goes on from the copy of what it remembered on laptop" in said and "made 2 hours ago" in said
    assert fleet.leaders() == ["pc"] and fleet.hypervisors == {"pc", "laptop"} and fleet.memory(PC).read_text() == "written since\n"
    fleet.cut()
    looks(fleet, 1)
    assert fleet.hypervisors == {"pc"}


@pytest.mark.parametrize(("copied", "says"), [
    (None, "there is no copy here of what a hypervisor on laptop remembers"),
    ("no hypervisor", "no hypervisor had run on laptop when it was last copied, 60 s ago"),
    ("an older one", "had written nothing newer than what this one goes on from when it was last copied, 60 s ago")])
def test_what_is_not_known_of_a_silent_machines_hypervisor_is_said_at_the_first_move(fleet: Fleet, copied: str | None, says: str) -> None:
    if copied == "an older one":
        fleet.remembers(LAPTOP, "long ago")
        os.utime(fleet.memory(LAPTOP), (1, 1))
    if copied:
        fleet.copies("laptop")
    fleet.now += 60
    fleet.goes_down("laptop")
    said = fleet.types_leader(PC, off=True)
    assert "laptop does not answer: " in said and says in said and "If laptop still runs, a hypervisor there goes on" in said
    assert fleet.memory(PC).read_text() == "as pc knew it\n" and fleet.hypervisors == {"pc"}


# --- the cases of agent/research/48


def test_a_pc_that_reboots_leads_on_once_another_machine_answers(fleet: Fleet) -> None:
    fleet.goes_down("pc")
    fleet.boots_up("pc")
    fleet.cut(("pc", "laptop"), ("pc", "xmg19"))
    assert fleet.leaders() == []
    with fleet.as_(PC):
        fleet.starts_hypervisor()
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
    fleet.types_leader(LAPTOP, off=True)
    fleet.boots_up("pc")
    with fleet.as_(PC):
        fleet.starts_hypervisor()
    assert fleet.leaders() == ["laptop"] and fleet.hypervisors == {"laptop"}
    fleet.calls.clear()
    fleet.looks(PC)
    assert fleet.calls == ["told"] and fleet.waits(PC) == ["a"]


def test_two_that_cannot_reach_each_other_lead_until_a_third_reaches_both(fleet: Fleet) -> None:
    with fleet.as_(LAPTOP):
        fleet.copies("pc")
    fleet.cut(("pc", "laptop"), ("laptop", "xmg19"))
    fleet.types_leader(LAPTOP, off=True)  # he was wrong
    assert fleet.leaders() == ["pc", "laptop"]
    fleet.cut(("pc", "laptop"))
    fleet.looks(LAPTOP)  # which tells xmg19, as pc's next look hears
    fleet.looks(PC)
    assert fleet.leaders() == ["laptop"] and fleet.hypervisors == {"laptop"}
    fleet.cut()
    fleet.looks(PC)
    kept = [json.loads((one / leading.QUEUE).read_text()) for one in superseded.lying(fleet.dir / "pc-home")]
    assert [one["first"] for one in kept] == [["dispatch-lamp-x"]], "the moves it made alone are kept beside"


def test_a_worker_the_old_leader_dropped_does_not_come_back_with_the_lead(fleet: Fleet) -> None:
    with fleet.as_(PC):
        assert queue.Drop("dispatch-lamp-x").run([]) == 0
    assert fleet.waits(LAPTOP) == ["x"], "which has not looked since"
    fleet.types_leader(LAPTOP)
    assert fleet.waits(LAPTOP) == ["a"]
    fleet.full = set()
    looks(fleet)
    assert [name for name, *_ in fleet.runs] == ["dispatch-lamp-a"]


def test_a_disk_put_back_to_before_the_move_does_not_lead_beside_the_new_leader(fleet: Fleet) -> None:
    fleet.full = {PC, "agent@pc", LAPTOP}
    shutil.copytree(fleet.dir / "pc", fleet.dir / "backup")
    shutil.copytree(fleet.dir / "pc-lead", fleet.dir / "backup-lead")
    looks(fleet)
    assert sorted(name for name, *_ in fleet.runs) == ["dispatch-lamp-a", "dispatch-lamp-x"]
    with fleet.as_(LAPTOP):
        fleet.copies("pc")
    fleet.goes_down("pc")
    fleet.types_leader(LAPTOP, off=True)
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


def test_a_worker_in_doubt_is_not_taken_for_a_later_one_that_started_where_it_may_have(fleet: Fleet) -> None:
    fleet.full = set(TARGETS)
    fleet.add(PC, "b")
    shutil.copytree(fleet.dir / "pc", fleet.dir / "backup")
    with fleet.as_(PC):
        queue.Drop("dispatch-lamp-b").run([])
    fleet.full = {PC, "agent@pc", LAPTOP}
    looks(fleet)
    fleet.goes_down("pc")
    shutil.rmtree(fleet.dir / "pc")
    (fleet.dir / "backup").rename(fleet.dir / "pc")
    fleet.now += 3600
    fleet.boots_up("pc")
    fleet.unheard = [True] * 99
    fleet.now += 1
    fleet.add(PC, "c")
    with fleet.as_(PC):
        queue.First(("c",)).run([])
    fleet.looks(PC)
    assert "dispatch-lamp-c" in [name for name, *_ in fleet.runs] and fleet.unheard, "c starts while xmg19 has not said what became of b"
    fleet.full = set(TARGETS)
    fleet.unheard = []
    fleet.looks(PC)
    assert "b" in fleet.waits(PC), "it has started nowhere"
    fleet.full = set()
    looks(fleet)
    assert set(fleet.made.values()) == {1} and [name for name, *_ in fleet.runs].count("dispatch-lamp-b") == 1


# --- moves that break off


def test_one_that_never_took_over_does_not_lead_and_gives_the_state_back_whole(fleet: Fleet) -> None:
    fleet.breaks = {"session-copies --led": "no route"}
    with pytest.raises(SystemExit):
        fleet.types_leader(LAPTOP)
    assert "Nobody leads until it does. `leader laptop` tries again, and `leader pc` gives it back" in fleet.failed_with.getvalue()
    fleet.breaks = {}
    assert fleet.leaders() == [] and fleet.hypervisors == set()
    looks(fleet)
    assert fleet.waits(PC) == ["x", "a"], "pc drops nothing until another has it"
    assert "no other machine has taken over since pc led" in fleet.types_leader(PC)
    assert fleet.leaders() == ["pc"] and held_first(fleet, PC) == ("dispatch-lamp-x",) and fleet.hypervisors == {"pc"}


def test_the_command_typed_again_ends_a_move_that_broke_off(fleet: Fleet, monkeypatch: pytest.MonkeyPatch) -> None:
    with monkeypatch.context() as patch, pytest.raises(SystemExit):
        patch.setattr(leader, "install", lambda *_: leader.fail("no", 1))
        fleet.types_leader(LAPTOP)
    fleet.types_leader(LAPTOP)
    assert fleet.leaders() == ["laptop"] and fleet.waits(LAPTOP) == ["x", "a"] and fleet.memory(LAPTOP).read_text() == "as pc knew it\n"
    with fleet.as_(PC):
        assert leading.heard() == leading.Lead(1, "laptop")


# --- what an old leader did meanwhile


@pytest.fixture
def both_led(fleet: Fleet) -> Fleet:
    """pc was copied, cut off and thought to be off. It led on for ten minutes beside the laptop, and has not heard yet."""
    with fleet.as_(LAPTOP):
        fleet.copies("pc")
    fleet.cut(("pc", "laptop"), ("laptop", "xmg19"), ("pc", "xmg19"))
    fleet.now += 60
    fleet.types_leader(LAPTOP, off=True)
    fleet.now += 600
    fleet.remembers(PC, "while both led")
    with fleet.as_(PC):
        queue.First(("a",)).run([])
    fleet.now += 60  # until it hears
    fleet.cut()
    return fleet


def lying(fleet: Fleet, on: str) -> dict[Path, "superseded.Superseded"]:
    return superseded.lying(fleet.dir / f"{on.partition('@')[2]}-home")


def test_what_an_old_leader_did_while_both_led_is_moved_aside_once_with_a_note(both_led: Fleet) -> None:
    fleet, copied = both_led, both_led.now - 720
    fleet.looks(PC)
    worked, stepped_down = fleet.now - 60, fleet.dir / "pc-home" / superseded.AT / "lead-1"
    assert superseded.holds(stepped_down) == ["queue"] and fleet.memory(PC).exists(), "until it has a copy of what the laptop took over"
    fleet.now += 60
    assert len(fleet.pulls(PC)) == 1 and fleet.pulls(PC) == []
    (aside, note), = lying(fleet, PC).items()
    assert (aside, superseded.holds(aside)) == (stepped_down, ["queue", "hypervisor"])
    assert (note.led_by, note.by, note.lead, note.since, note.to, note.goes) == ("pc", "laptop", 1, copied, worked, fleet.now + 30 * 24 * 3600)
    assert json.loads((aside / leading.QUEUE).read_text())["first"][0] == "dispatch-lamp-a"
    assert (aside / leading.HYPERVISOR / "optchat/profiles/hv/log").read_text().endswith("while both led\n")
    said = json.loads((aside / superseded.NOTE).read_text())["note"]
    assert said == (f"Superseded by lead 1, which laptop took over. This is what pc held, and nothing reads it. What was written from {superseded.clock(copied)} to {superseded.clock(worked)} is in no other place. "
                    f"It is never joined to the lead, and deletes itself on {superseded.day(note.goes)}: there is nothing to decide.")
    fleet.now += 3600
    for to in (PC, LAPTOP):
        fleet.types_leader(to)
    assert lying(fleet, PC)[aside] == note, "a later move does not change what it was"
    assert not any("while both led" in one.read_text() for home in ("pc-home", "laptop-home") for one in (fleet.dir / home).rglob("*") if one.is_file() and aside not in one.parents), "it is never joined"


def test_nothing_that_is_read_as_live_holds_what_an_old_leader_did(both_led: Fleet) -> None:
    fleet, home = both_led, both_led.dir / "pc-home"
    for part in (leading.INPUTS / "451.txt", leading.DRAIN, *(one / "papers/a.md" for one in leading.DRAIN_KEEPS), leading.HYPERVISOR / "judgments.json"):
        (home / part).parent.mkdir(parents=True, exist_ok=True)
        (home / part).write_text("while both led")
    (home / leading.HYPERVISOR / "optchat-pi").mkdir()
    (home / leading.HYPERVISOR / "optchat-pi/auth.json").write_text("a sign-in")
    fleet.pulls(PC)
    aside, = lying(fleet, PC)
    assert superseded.holds(aside) == ["queue", "hypervisor", "drain"]
    assert {one.relative_to(home) for part in superseded.WHAT for one in [home / part, *(home / part).rglob("*")] if one.is_file()} == {Path(leading.NOT_LED[0])}, "its sign-in alone"
    with fleet.as_(PC):
        state = queue.load()
    assert (state.first, state.held, state.only, {one.source for one in state.waiting}) == ((), {}, {}, {PC})


@pytest.mark.parametrize("off", [False, True], ids=["on all the time", "off that day"])
def test_what_is_superseded_is_gone_once_its_day_has_come(both_led: Fleet, off: bool) -> None:
    fleet = both_led
    fleet.pulls(PC)
    fleet.now += superseded.STAYS - 1
    assert fleet.pulls(PC) == [] and len(lying(fleet, PC)) == 1
    if off:
        fleet.goes_down("pc")
        fleet.now += 10 * 24 * 3600
        fleet.boots_up("pc")
    fleet.now += 1
    said, = fleet.pulls(PC)
    assert said.startswith("deleted, as its day had come") and not lying(fleet, PC)
    assert not [one for one in (fleet.dir / "pc-home" / superseded.AT).iterdir() if one.is_dir()] and fleet.waits(PC) == ["a"]


def test_a_deletion_that_broke_off_is_gone_on_with(both_led: Fleet, monkeypatch: pytest.MonkeyPatch) -> None:
    both_led.pulls(PC)
    both_led.now += superseded.STAYS
    def is_cut_off(at: Path) -> None:
        (at / superseded.NOTE).unlink()
        raise OSError("the power is cut")
    with monkeypatch.context() as patch, pytest.raises(OSError):
        patch.setattr(superseded.shutil, "rmtree", is_cut_off)
        with both_led.as_(PC):
            leader.tidy()
    both_led.pulls(PC)
    assert not [one for one in (both_led.dir / "pc-home" / superseded.AT).iterdir() if one.is_dir()]


@pytest.mark.parametrize("breaks", ["hv stop", "drain _let-go"])
def test_nothing_is_moved_from_under_what_still_writes_it(both_led: Fleet, breaks: str) -> None:
    both_led.breaks = {breaks: "it hangs"}
    with pytest.raises(SystemExit):
        both_led.pulls(PC)
    assert both_led.memory(PC).exists()
    both_led.breaks = {}
    assert both_led.pulls(PC) and not both_led.memory(PC).exists()


def test_nothing_is_moved_before_the_new_leader_was_copied_whole(both_led: Fleet) -> None:
    fleet = both_led
    fleet.now += 60
    with fleet.as_(PC):
        leading.ask_around(leader.hosts.machines(), "pc")
        assert leader.tidy() == [], "with no copy of what the laptop holds"
        fleet.copies("laptop")
        copy = leader.copy_of("laptop")
        copy.with_name(f"{copy.name}.pulled.json").write_text(json.dumps({"at": 0}))  # as a pull that broke off leaves it
        assert leader.tidy() == [] and fleet.memory(PC).exists()
    assert len(fleet.pulls(PC)) == 1 and not fleet.memory(PC).exists()


def test_a_machine_that_leads_or_was_named_and_never_took_over_moves_nothing_of_the_leaders(fleet: Fleet) -> None:
    fleet.types_leader(LAPTOP)
    fleet.pulls(PC)
    fleet.types_leader(PC)
    assert fleet.pulls(PC) == [] and fleet.memory(PC).exists()
    with fleet.as_(PC):
        leading.hear(leading.Lead(3, "laptop", "pc"))
    assert fleet.pulls(PC) == [] and fleet.memory(PC).exists(), "what pc holds is the newest there is"


def test_an_old_leader_that_leads_again_before_it_has_stepped_down_keeps_the_moves_it_made(both_led: Fleet) -> None:
    both_led.types_leader(PC)
    (aside, note), = lying(both_led, PC).items()
    assert json.loads((aside / leading.QUEUE).read_text())["first"][0] == "dispatch-lamp-a" and (note.since, note.to) == (both_led.now - 720, both_led.now - 60)


def test_two_messages_of_one_number_typed_on_either_side_are_not_mixed_up(both_led: Fleet) -> None:
    fleet = both_led
    for on in ("pc", "laptop"):
        at = fleet.dir / f"{on}-home" / leading.INPUTS / "451.txt"
        at.parent.mkdir(parents=True)
        at.write_text(f"typed on {on}")
    fleet.types_leader(PC)
    aside, = lying(fleet, PC)
    assert [(at / leading.INPUTS / "451.txt").read_text() for at in (fleet.dir / "pc-home", aside)] == ["typed on laptop", "typed on pc"]


def test_a_lead_given_there_and_back_supersedes_nothing_that_the_lead_lacks(fleet: Fleet, says: Callable) -> None:
    for to in (LAPTOP, PC, LAPTOP, PC):
        fleet.now += 60
        fleet.remembers(PC if to == LAPTOP else LAPTOP, "led")
        fleet.now += 60
        fleet.types_leader(to)
        looks(fleet)
        fleet.pulls(LAPTOP if to == PC else PC)
    lies = [*lying(fleet, PC).values(), *lying(fleet, LAPTOP).values()]
    assert len(lies) == 4 and not [one for one in lies if one.new]
    assert says()[1].count("nothing the lead lacks") == 4


def test_what_a_machine_that_is_passed_over_did_as_leader_is_superseded_once_it_is_back(fleet: Fleet) -> None:
    for to in (LAPTOP, PC, LAPTOP):
        fleet.types_leader(to)
    with fleet.as_(PC):
        shutil.rmtree(Path.home() / leader.COPIES)
    fleet.now += 60
    fleet.remembers(LAPTOP, "led here alone")
    wrote = fleet.now
    fleet.goes_down("laptop")
    fleet.types_leader(PC, off=True)
    fleet.boots_up("laptop")
    fleet.now += 60
    fleet.looks(LAPTOP)
    fleet.pulls(LAPTOP)
    note = lying(fleet, LAPTOP)[fleet.dir / "laptop-home" / superseded.AT / "lead-4"]
    assert (note.since, note.to >= wrote, note.new) == (None, True, True) and "The lead does not have all of it" in note.said


def test_leader_alone_lists_what_is_superseded_in_a_line_each_and_names_the_machine_it_could_not_ask(both_led: Fleet, says: Callable) -> None:
    fleet = both_led
    fleet.looks(PC)
    fleet.types_leader(PC)
    fleet.goes_down("laptop")
    kept = superseded.add("laptop-max-12-writes", superseded.Superseded("laptop", "laptop", None, None, fleet.now, 0))
    aside, day = kept.with_name("lead-1"), superseded.day(fleet.now + superseded.STAYS)
    said = says()[1].splitlines()
    assert said[-4:-2] == ["what is superseded on laptop is not known: no route", "superseded, read by nothing, and deleted by itself:"]
    assert said[-2:] == [f"  on pc: nothing of laptop, before its disk was put back or replaced, written to {leader.clock(fleet.now)} without the lead; goes {day}; {kept}",
                         f"  on pc: queue, hypervisor of pc, before lead 1 (laptop), written from {leader.clock(fleet.now - 720)} to {leader.clock(fleet.now - 60)} without the lead; goes {day}; {aside}"]
    listed = json.loads(says("--json")[1])
    assert listed["unlisted"] == {"laptop": "no route"}
    assert listed["superseded"][1] == {"on": "pc", "path": str(aside), "holds": ["queue", "hypervisor"], "led_by": "pc", "by": "laptop", "lead": 1,
                                       "from": fleet.now - 720, "to": fleet.now - 60, "goes": fleet.now + superseded.STAYS, "new": True}


def test_a_dead_leader_that_did_nothing_since_its_copy_is_not_said_to_have(fleet: Fleet) -> None:
    fleet.now += 60
    with fleet.as_(LAPTOP):
        fleet.copies("pc")
    fleet.goes_down("pc")
    fleet.now += 60
    fleet.types_leader(LAPTOP, off=True)
    fleet.now += 3 * 24 * 3600
    fleet.boots_up("pc")
    fleet.looks(PC)
    fleet.pulls(PC)
    note, = lying(fleet, PC).values()
    assert not note.new and "Nothing in it is missing there" in note.said


def test_what_is_written_on_an_old_leader_later_is_its_own_and_stays(both_led: Fleet) -> None:
    both_led.pulls(PC)
    talk = both_led.dir / "pc-home" / leading.HYPERVISOR / "talks/a.jsonl"
    talk.parent.mkdir(parents=True)
    talk.write_text("said by voice")
    both_led.now += 120
    assert both_led.pulls(PC) == [] and talk.exists()


def test_a_machine_that_never_led_has_nothing_that_is_superseded(fleet: Fleet, request: pytest.FixtureRequest) -> None:
    fleet.types_leader(LAPTOP)
    attic = request.getfixturevalue("attic")  # comes into the list after the first move
    fleet.remembers(attic, "its own")
    assert fleet.pulls(attic) == [] and fleet.memory(attic).exists()


def test_of_two_leads_with_one_number_the_one_that_loses_is_superseded(fleet: Fleet) -> None:
    with fleet.as_(LAPTOP):
        fleet.copies("pc")
    fleet.cut(("pc", "laptop"), ("pc", "xmg19"), ("laptop", "xmg19"))
    fleet.types_leader(LAPTOP, off=True)
    fleet.types_leader(PC, off=True)
    fleet.now += 60
    fleet.remembers(LAPTOP, "while both led")
    fleet.cut()
    fleet.pulls(LAPTOP)
    assert fleet.leaders() == ["pc"] and not fleet.memory(LAPTOP).exists()
    aside, = lying(fleet, LAPTOP)
    assert "while both led" in (aside / leading.HYPERVISOR / "optchat/profiles/hv/log").read_text()


def test_of_two_that_went_on_from_a_third_the_one_that_loses_is_superseded(fleet: Fleet, attic: str) -> None:
    fleet.types_leader(attic)
    fleet.goes_down("attic")
    for one in (PC, LAPTOP):
        with fleet.as_(one):
            fleet.copies("attic")
    fleet.cut(("pc", "laptop"), ("pc", "xmg19"), ("laptop", "xmg19"))
    fleet.types_leader(LAPTOP, off=True)
    fleet.types_leader(PC, off=True)
    fleet.now += 60
    fleet.remembers(LAPTOP, "while both led")
    fleet.cut()
    fleet.pulls(LAPTOP)
    note = lying(fleet, LAPTOP)[fleet.dir / "laptop-home" / superseded.AT / "lead-2"]
    assert not fleet.memory(LAPTOP).exists() and note.by == "pc" and note.new


def test_a_memory_that_the_first_move_passed_over_is_not_said_to_be_part_of_the_lead(before_any_move: Fleet) -> None:
    fleet = before_any_move
    fleet.types_leader(LAPTOP)
    fleet.pulls(PC)
    note, = lying(fleet, PC).values()
    assert note.new and "The lead does not have all of it" in note.said


@pytest.fixture
def attic(fleet: Fleet, monkeypatch: pytest.MonkeyPatch) -> str:
    """A third machine that may lead."""
    monkeypatch.setattr(leader.hosts, "machines", lambda: [*MACHINES, ATTIC])
    return "max@attic"


@pytest.fixture
def put_back(fleet: Fleet) -> Fleet:
    """pc led by lead 2, was copied and tidied up after, and then its disk was put back to before that."""
    others = [f"max@{one['name']}" for one in leader.may_lead() if one["name"] != "pc"]
    fleet.types_leader(LAPTOP)
    for one in (PC, *others):
        fleet.pulls(one)
    backup = fleet.dir / "backup"
    for one in ("pc", "pc-lead", "pc-home"):
        shutil.copytree(fleet.dir / one, backup / one)
    fleet.now += 60
    fleet.types_leader(PC)
    fleet.now += 600
    fleet.remembers(PC, "by lead 2")
    with fleet.as_(PC):
        queue.First(("a",)).run([])
    for one in others:
        fleet.pulls(one)
    assert not fleet.memory(LAPTOP).exists()
    fleet.goes_down("pc")
    for one in ("pc", "pc-lead", "pc-home"):
        shutil.rmtree(fleet.dir / one)
        shutil.copytree(backup / one, fleet.dir / one)
    fleet.now += 3600
    fleet.boots_up("pc")
    fleet.looks(PC)
    return fleet


@pytest.mark.parametrize("pulled", [False, True], ids=["before the next copy", "after it"])
@pytest.mark.parametrize("off", [False, True], ids=["pc answers", "pc is off again"])
def test_what_a_leader_led_before_its_disk_was_put_back_is_gone_on_from_where_it_was_copied(put_back: Fleet, pulled: bool, off: bool) -> None:
    fleet = put_back
    if pulled:
        fleet.pulls(LAPTOP)
    assert fleet.leaders() == []
    if off:
        fleet.goes_down("pc")
    else:
        with pytest.raises(SystemExit):
            fleet.types_leader(PC)
        assert "pc took over by lead 2 already, and its disk was put back since. Nobody leads. `leader laptop` goes on from the copy" in fleet.failed_with.getvalue()
    said = fleet.types_leader(LAPTOP, off=off)
    assert fleet.leaders() == ["laptop"] and "nothing is missing" not in said, said
    assert fleet.memory(LAPTOP).read_text().endswith("by lead 2\n") and held_first(fleet, LAPTOP)[0] == "dispatch-lamp-a"
    if not off:
        fleet.types_leader(PC)
        assert fleet.leaders() == ["pc"] and fleet.memory(PC).read_text().endswith("by lead 2\n")


@pytest.mark.parametrize("pulled", [False, True], ids=["before the next copy", "after it"])
def test_what_the_lead_went_on_from_after_a_disk_was_put_back_is_not_said_to_be_missing(put_back: Fleet, pulled: bool) -> None:
    if pulled:
        put_back.pulls(LAPTOP)
    put_back.types_leader(LAPTOP)
    put_back.pulls(LAPTOP)
    (note,) = [one for one in lying(put_back, LAPTOP).values() if one.led_by == "pc"]
    assert not note.new and (note.by, note.lead) == ("laptop", 3) and "Nothing in it is missing there" in note.said


def test_a_leader_whose_disk_was_put_back_does_not_go_on_from_a_silent_machine_that_has_what_it_led(put_back: Fleet) -> None:
    put_back.pulls(LAPTOP)
    put_back.pulls(PC)
    put_back.goes_down("laptop")
    with pytest.raises(SystemExit):
        put_back.types_leader(PC, off=True)
    said = put_back.failed_with.getvalue()
    assert put_back.leaders() == [] and "laptop has to be up first: `leader laptop` goes on from the copy laptop has of what pc led" in said
    Path(re.search(r"`rm (\S+)`", said)[1]).unlink()
    assert "laptop is off, and pc goes on from its copy" in put_back.types_leader(PC, off=True) and put_back.leaders() == ["pc"]


@pytest.mark.parametrize("alone", [False, True], ids=["the laptop answers", "no other knows that pc led"])
def test_a_third_machine_goes_on_from_its_copy_of_what_a_leader_led_before_its_disk_was_put_back(attic: str, put_back: Fleet, alone: bool) -> None:
    """pc names the laptop, which led before by what it knows, and the laptop names pc, which it let go for."""
    put_back.pulls(attic)
    if alone:
        put_back.goes_down("laptop")
        shutil.rmtree(put_back.dir / "attic-home/.local/share/session-copies/laptop")
    said = put_back.types_leader(attic, off=alone)
    assert "attic goes on from the copy of what it led" in said and put_back.memory(attic).read_text().endswith("by lead 2\n")


def test_a_leader_whose_disk_was_put_back_and_of_which_no_copy_is_left_is_said_to_be_missing(put_back: Fleet) -> None:
    put_back.pulls(LAPTOP)
    shutil.rmtree(put_back.dir / "laptop-home" / superseded.AT)
    assert "there is no copy of what it led here: that is missing" in put_back.types_leader(LAPTOP)


def test_tidy_goes_alone(says: Callable) -> None:
    for more in ("laptop", "--json", "--off"):
        assert says("--tidy", more) == (2, "", "leader: --tidy goes alone: it is about this machine\n")


def test_tidy_says_what_it_did_and_nothing_where_there_was_nothing(both_led: Fleet, says: Callable) -> None:
    with both_led.as_(PC):
        leading.ask_around(leader.hosts.machines(), "pc")
        both_led.copies("laptop")
    code, said, _ = says("--tidy")
    assert code == 0 and "is superseded by lead 1" in said and says("--tidy") == (0, "", "")
    lies, = json.loads(says("_superseded")[1])  # what another machine asks for its list
    assert lies["on"] == lies["led_by"] == "pc" and lies["by"] == "laptop" and "hypervisor" in lies["holds"]


# --- the command line


@pytest.fixture
def says(fleet: Fleet, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> Callable[..., tuple[int, str, str]]:
    def run(*args: str) -> tuple[int, str, str]:
        monkeypatch.setattr(sys, "argv", ["leader", *args])
        capsys.readouterr()
        try:
            leader.main()
            code = 0
        except SystemExit as ended:
            code = ended.code or 0
        return code, *capsys.readouterr()
    return run


def test_leader_alone_says_who_leads_who_answers_and_how_old_the_copies_are(fleet: Fleet, says: Callable) -> None:
    fleet.copies("laptop")
    fleet.now += 60
    fleet.off.add("xmg19")
    assert says() == (0, "pc leads\n  laptop: answers; its state was last copied here 60 s ago\n  xmg19: does not answer: no route\nnothing superseded lies on any machine\n", "")
    said = json.loads(says("--json")[1])
    assert said == {"leads": "pc", "number": 0, "here": "leads", "machines": {"laptop": None, "xmg19": "no route"}, "copies": {"laptop": fleet.now - 60}, "superseded": [], "unlisted": {}}


@pytest.mark.parametrize(("answer", "leads"), [("y\n", ["pc"]), ("\n", [])], ids=["yes", "nothing"])
def test_it_asks_once_whether_a_silent_leader_is_off(fleet: Fleet, says: Callable, monkeypatch: pytest.MonkeyPatch, answer: str, leads: list[str]) -> None:
    fleet.types_leader(LAPTOP)
    fleet.copies("laptop")
    fleet.goes_down("laptop")
    monkeypatch.setattr(leader.sys, "stdin", type("Typed", (), {"isatty": lambda self: True, "readline": lambda self: answer})())
    code, _, err = says("pc")
    assert err.count("Is laptop off? [y/N]") == 1 and fleet.leaders() == leads and code == (0 if leads else 1)


def test_a_machine_that_may_not_lead_is_refused_and_another_is_asked_over_ssh(says: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    assert says("xmg19") == (2, "", "leader: no machine xmg19 may lead (have: pc laptop)\n")
    went = []
    monkeypatch.setattr(leader.subprocess, "call", lambda words: went.append(words[-4:]) or 255)
    monkeypatch.setattr(leader.sys, "stdin", open(os.devnull))
    assert says("laptop", "--off")[0] == 255 and went == [['PATH="$HOME/.nix-profile/bin:/etc/profiles/per-user/$USER/bin:$PATH"', "/bin/leader", "laptop", "--off"]]


def test_before_the_first_move_the_hypervisor_may_run_only_where_it_is_set_up(before_any_move: Fleet, says: Callable) -> None:
    named = before_any_move.dir / "pc-home/.config/hypervisor/host"
    named.parent.mkdir(parents=True)
    named.write_text("laptop\n")
    assert says("_may") == (3, "", "the hypervisor runs on laptop until the lead has first moved; `leader pc` brings it here\n")
    before_any_move.types_leader(PC)
    assert says("_may")[0] == 0


def test_a_leader_that_slept_through_a_move_hears_of_it_where_it_asks_first(fleet: Fleet, says: Callable) -> None:
    fleet.cut(("pc", "laptop"), ("pc", "xmg19"))
    fleet.types_leader(LAPTOP, off=True)
    fleet.down.clear()
    assert says("_may")[0] == 0
    assert says("_may", "--ask")[0] == 3


def test_what_may_run_only_where_the_lead_is_is_told_why_not(fleet: Fleet, says: Callable) -> None:
    assert says("_may")[0] == 0
    fleet.types_leader(LAPTOP)
    assert says("_may") == (3, "", "laptop leads, so this runs there; `leader pc` gives this machine the lead\n")
    fleet.boots_up("pc")
    fleet.types_leader(PC)
    fleet.boots_up("pc")
    fleet.cut(("pc", "laptop"), ("pc", "xmg19"))
    assert says("_may")[0] == 4


# --- what the command runs


@pytest.mark.parametrize(("breaks", "why"), [({"hv stop": "pi hangs"}, "the hypervisor on pc did not end: pi hangs"), ({"drain _let-go": None}, "the drain on pc did not end: it did not within 120 s")], ids=["fails", "hangs"])
def test_a_leader_that_does_not_let_go_is_not_led_on_from_and_the_same_command_ends_the_move(fleet: Fleet, breaks: dict, why: str) -> None:
    fleet.breaks = breaks
    with pytest.raises(SystemExit):
        fleet.types_leader(LAPTOP)
    said = fleet.failed_with.getvalue()
    assert why in said and "It may have given up the lead already" in said and fleet.leaders() == []
    fleet.breaks = {}
    fleet.types_leader(LAPTOP)
    assert fleet.leaders() == ["laptop"] and fleet.hypervisors == {"laptop"}


ATTIC = {"name": "attic", "ssh": "attic", "queue": "/mx/bin/queue"}


@pytest.fixture
def three(fleet: Fleet, monkeypatch: pytest.MonkeyPatch) -> Callable[[dict], list[str]]:
    """Three machines may lead, and each says of the state what it is given; answers with what is asked of them."""
    def given(holds: dict[str, str | None]) -> list[str]:
        asked = []
        monkeypatch.setattr(leader.hosts, "machines", lambda: [*MACHINES, ATTIC])
        monkeypatch.setattr(leader, "run_on", lambda entry, words: asked.append(entry["name"]) or ((0, json.dumps({"holds": says})) if (says := holds[entry["name"]]) else (255, "no route")))
        monkeypatch.setattr(leader, "refresh", lambda entry: asked.append(f"copies {entry['name']}"))
        return asked
    return given


def test_each_that_never_took_over_names_the_one_before_until_one_holds_the_state(fleet: Fleet, three: Callable) -> None:
    asked = three({"pc": "attic", "attic": "attic"})
    assert "attic has let go" in fleet.types_leader(LAPTOP) and "copies attic" in asked


@pytest.mark.parametrize("dies", [False, True], ids=["pc answers", "pc is off"])
def test_a_third_machine_goes_on_from_the_one_that_let_go_for_a_move_that_broke_off(fleet: Fleet, attic: str, dies: bool) -> None:
    fleet.types_leader(LAPTOP)
    fleet.breaks = {"session-copies --led": "no route"}
    with pytest.raises(SystemExit):
        fleet.types_leader(PC)
    fleet.breaks = {}
    if dies:
        fleet.goes_down("pc")
    said = fleet.types_leader(attic, off=dies)
    assert "laptop has let go, and attic goes on from the state it left" in said and ("nothing is missing" in said) != dies


def test_one_that_let_go_before_another_was_silent_is_said_to_lead_no_more(fleet: Fleet, three: Callable) -> None:
    three({"pc": "attic", "attic": None})
    with pytest.raises(SystemExit):
        fleet.types_leader(LAPTOP)
    assert "pc has let go, so nobody leads now; `leader pc` gives it back. If attic is off" in fleet.failed_with.getvalue()


def test_a_last_leader_whose_copy_is_from_before_it_took_over_is_said_to_have_led_unseen(fleet: Fleet) -> None:
    with fleet.as_(PC):
        fleet.copies("laptop")
    fleet.types_leader(LAPTOP)
    fleet.now += 3 * 86400
    fleet.goes_down("laptop")
    assert "the newest copy here of what laptop held, made 3 days ago, does not show that it took over: what it led since then, if it did, is missing" in fleet.types_leader(PC, off=True)
    fleet.boots_up("laptop")
    shutil.rmtree(fleet.dir / "pc-home/.local/share/session-copies")
    fleet.types_leader(LAPTOP)
    fleet.goes_down("laptop")
    assert "there is no copy of what laptop held to show that it took over" in fleet.types_leader(PC, off=True)


def test_two_machines_that_do_not_reach_each_other_take_the_lead_in_turn(fleet: Fleet) -> None:
    fleet.cut(("pc", "laptop"))
    for on in (LAPTOP, PC, LAPTOP):
        fleet.types_leader(on, off=True)
        looks(fleet, 1)
        assert fleet.leaders() == [machine(on)]


@pytest.mark.parametrize("to", [PC, ATTIC], ids=["given back", "a third machine"])
def test_a_hypervisor_that_ran_beside_the_leader_is_found_by_whoever_leads_first(fleet: Fleet, monkeypatch: pytest.MonkeyPatch, to: object) -> None:
    """Until the lead has moved once it may run on a machine that does not lead."""
    fleet.hypervisors = {"laptop"}
    os.utime(fleet.memory(PC), (1, 1))
    fleet.remembers(LAPTOP, "written since")
    if to == PC:
        fleet.breaks = {"session-copies --led": "no route"}
        with pytest.raises(SystemExit):
            fleet.types_leader(LAPTOP)
        fleet.breaks = {}
    else:
        monkeypatch.setattr(leader.hosts, "machines", lambda: [*MACHINES, ATTIC])
        to = "max@attic"
    fleet.types_leader(to)
    assert fleet.hypervisors == {machine(to)} and fleet.memory(to).read_text() == "written since\n"


def test_a_later_move_is_not_undone_by_an_older_one(fleet: Fleet, says: Callable) -> None:
    fleet.told(PC, leading.Lead(1, "pc", "laptop"))
    code, _, err = says("_let-go", "1", "laptop")
    assert (code, err) == (1, "leader: pc leads, by a later move\n")


def test_the_machine_that_leads_is_asked_to_let_go_by_the_command_itself(fleet: Fleet, says: Callable) -> None:
    assert says("_let-go", "1", "laptop") == (0, '{"holds": "pc"}\n', "") and fleet.leaders() == []


def test_the_hypervisor_starts_where_one_has_run_and_what_keeps_it_is_said(fleet: Fleet) -> None:
    fleet.breaks = {"hv start": "no tmux\n"}
    assert "the hypervisor did not start: no tmux. `hv` starts it" in fleet.types_leader(LAPTOP)
    fleet.breaks = {}
    assert "the hypervisor runs" in fleet.types_leader(PC) and fleet.hypervisors == {"pc"}
    shutil.rmtree(fleet.dir / "pc-home")
    fleet.hypervisors = set()
    assert "none was started" in fleet.types_leader(PC) and fleet.hypervisors == set()


def test_the_drains_log_and_results_and_the_hypervisors_inputs_go_along_and_each_machine_keeps_its_sign_in(fleet: Fleet) -> None:
    with fleet.as_(LAPTOP):
        home = Path(os.environ["HOME"])
    theirs = fleet.dir / "pc-home"
    for at, text in ((theirs / leading.DRAIN, "pc's"), (home / leading.DRAIN, "the laptop's"), (theirs / leading.DRAIN_KEEPS[0] / "papers/a.md", "a paper"), (theirs / leading.DRAIN_KEEPS[1] / "reviews/list.json", "[]"), (theirs / leading.INPUTS / "a.md", "read this"), (home / leading.HYPERVISOR / "optchat-pi/auth.json", "a sign-in")):
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(text)
    os.utime(theirs / leading.DRAIN_KEEPS[0] / "papers/a.md", (1000, 1000))
    said = fleet.types_leader(LAPTOP)
    result = home / leading.DRAIN_KEEPS[0] / "papers/a.md"
    assert (home / leading.DRAIN_KEEPS[1] / "reviews/list.json").exists()
    assert (result.read_text(), result.stat().st_mtime) == ("a paper", 1000), "a job reads an item again by the time of its result"
    assert (home / leading.DRAIN).read_text() == "pc's" and (home / leading.INPUTS / "a.md").read_text() == "read this"
    assert (home / leading.HYPERVISOR / "optchat-pi/auth.json").read_text() == "a sign-in"
    (aside, note), = superseded.lying(home).items()
    assert (aside / leading.DRAIN).read_text() == "the laptop's" and str(aside) in said and note.since is None
    assert not list(aside.rglob("auth.json"))


def test_a_leader_on_a_newer_version_is_gone_on_from_without_what_this_one_does_not_know(fleet: Fleet) -> None:
    at = fleet.dir / "pc/state.json"
    newer = json.loads(at.read_text())
    newer["line"]["new"] = newer["booted"]["new"] = newer["new"] = 1
    for one in newer["waiting"]:
        one["new"] = 1
    newer["starting"] = {"dispatch-lamp-gone": {"on": "agent@xmg19", "at": 1, "new": 1}}
    newer["ended"] = {"dispatch-lamp-b": {**queue.asdict(queue.Ended(fleet.now, 0, "b started")), "new": 1}}
    at.write_text(json.dumps(newer))
    (fleet.dir / "pc-lead/moves").write_text(json.dumps([{"number": 0, "name": "pc", "at": 1, "took": {}, "new": 1}]))
    with fleet.as_(LAPTOP):
        fleet.copies("pc")
    fleet.goes_down("pc")
    fleet.types_leader(LAPTOP, off=True)
    assert fleet.leaders() == ["laptop"] and fleet.waits(LAPTOP) == ["x", "a"] and held_first(fleet, LAPTOP) == ("dispatch-lamp-x",)


def test_a_disk_put_back_before_the_copy_is_named_with_what_it_led(fleet: Fleet) -> None:
    with fleet.as_(LAPTOP):
        fleet.copies("pc")
        kept = superseded.add("pc-max-12-writes", superseded.Superseded("pc", "pc", None, None, fleet.now, 0))
    fleet.goes_down("pc")
    assert f"what it had led until then is in {kept}" in fleet.types_leader(LAPTOP, off=True)


def test_the_hypervisors_session_is_here_from_then_on_by_the_id_it_has_everywhere(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HOME", "/home/max")
    monkeypatch.setattr(sys, "path", [*sys.path, str(BIN.parent / "adapters"), str(BIN.parent / "skills/model-runs")])
    from front_end import base_harness

    arrived = []
    monkeypatch.setattr(base_harness, "arrived", lambda *args: arrived.append(args))
    leader.bring_session(tmp_path)
    assert arrived == [("hypervisor-a344f2b97096", tmp_path / ".local/state/mx/sessions")], "as `sessionOf` in the extension's config.ts gives it"


def test_a_list_in_which_no_machine_may_lead_says_so(says: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(leader.hosts, "machines", lambda: [{"name": "pc", "ssh": "pc"}])
    assert says() == (2, "", 'leader: no machine in the list may lead (`hosts --help`: "queue")\n')


# --- the number


def test_what_lead_number_says_is_what_is_known(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(leading, "DIR", tmp_path)
    monkeypatch.setattr(leading.subprocess, "run", lambda words, **_: subprocess.CompletedProcess(words, 0, "a login's greeting\nlead=3 laptop pc\n", ""))
    assert leading.hear(leading.Lead(1, "pc")) == leading.Lead(3, "laptop", "pc") and leading.parsed("a login's greeting") is None


def test_all_that_are_asked_learn_the_highest_and_a_name_no_list_has_is_no_leader(fleet: Fleet) -> None:
    fleet.told(LAPTOP, leading.Lead(2, "laptop", "pc"))
    fleet.told("max@xmg19", leading.Lead(9, "a-machine-that-went", "pc"))
    with fleet.as_(PC):
        assert queue.standing() == "leads"
        assert leading.ask_around(MACHINES, "pc") == {"laptop": None, "xmg19": None} and leading.heard().name == "laptop"
        assert leading.ask_around(MACHINES[:1], "pc") == {}


def test_a_machine_that_booted_takes_in_who_leads_before_it_counts_as_told(fleet: Fleet, monkeypatch: pytest.MonkeyPatch) -> None:
    fleet.goes_down("pc")
    fleet.types_leader(LAPTOP, off=True)
    fleet.boots_up("pc")
    stood = []
    with fleet.as_(PC):
        monkeypatch.setattr(leading, "hear", lambda said: stood.append(queue.standing()) or fleet.hear(said))
        leading.ask_around(MACHINES, "pc")
        assert stood == ["nobody said"] and queue.standing() == "follows"


# --- what one machine did that another has to hear


def test_a_drop_on_the_machine_that_led_reaches_the_one_that_leads(fleet: Fleet) -> None:
    fleet.types_leader(LAPTOP)
    fleet.types_leader(PC)
    with fleet.as_(LAPTOP):
        assert queue.for_the_keeper(queue.Drop("a")), "pc's own worker, which the laptop still lists"
        assert not queue.for_the_keeper(queue.Drop("x"))


def test_a_leader_of_a_later_number_hears_what_a_machine_had_told_the_one_before(fleet: Fleet) -> None:
    with fleet.as_(LAPTOP):
        queue.leave("dispatch-lamp-x", queue.Ended(fleet.now, 0, "lamp-x started", asked=1, checkout=f"{LAPTOP}:/w/lamp"))
    fleet.looks(LAPTOP)
    with fleet.as_(PC):
        with queue.changing() as change:  # as one that goes on from a copy made before that
            change.to(queue.replace(change.state, ended={}))
        leading.hear(leading.Lead(1, "pc", "pc"))
        leading.begin(leading.Lead(1, "pc"), 0, {})
    fleet.told(LAPTOP, leading.Lead(1, "pc", "pc"))
    fleet.looks(LAPTOP)
    with fleet.as_(PC):
        assert "dispatch-lamp-x" in queue.load().ended


def test_a_target_that_answers_later_that_it_had_a_start_puts_what_waits_in_doubt_then(fleet: Fleet) -> None:
    fleet.full = {PC, "agent@pc", LAPTOP}
    shutil.copytree(fleet.dir / "pc", fleet.dir / "backup")
    looks(fleet)
    fleet.now += 3600
    fleet.goes_down("pc")
    shutil.rmtree(fleet.dir / "pc")
    (fleet.dir / "backup").rename(fleet.dir / "pc")
    fleet.boots_up("pc")
    fleet.full = set(TARGETS)
    fleet.cut(("pc", "xmg19"))
    fleet.looks(PC)
    fleet.cut()
    fleet.full = set()
    looks(fleet)
    assert set(fleet.made.values()) == {1}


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
        lead_is = f"lead={' '.join(known.words)}\n"
        assert (done.returncode, done.stdout, done.stderr) == ((0, "ran\n", "") if runs else (leading.REFUSED, "", lead_is) if order else (0, lead_is, ""))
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
    env = {key: value for key, value in os.environ.items() if not key.startswith(("DRAIN_", "QUEUE_", "LEAD_", "XDG_", "HV_"))} | {
        "TMUX_TMPDIR": str(tmp_path),  # a move stops the hypervisor, and not the one of whoever runs this
        "PATH": f"{tmp_path}:{os.environ['PATH']}", "SCRATCH": str(tmp_path), "MACHINES_FILE": str(tmp_path / "machines.json"),
        "DRAIN_METER": "echo {}", "DRAIN_JOBS": str(tmp_path / "jobs"), "DRAIN_TELL": "true",
        **{name: subprocess.run(["uv", what, "dir"], capture_output=True, text=True, check=True).stdout.strip() for name, what in (("UV_CACHE_DIR", "cache"), ("UV_PYTHON_INSTALL_DIR", "python"))}}

    def on(machine: str, command: Path | str, *args: str, typed: str = "") -> subprocess.CompletedProcess:
        return subprocess.run([tmp_path / "on", machine, command, *args], env=env, input=typed, capture_output=True, text=True, timeout=120)

    def leads(machine: str) -> str:
        return json.loads(on(machine, ROOT_BIN / "leader", "--json").stdout)["leads"]

    home = {name: tmp_path / name for name in ("pc", "laptop")}
    state = home["pc"] / leading.QUEUE
    state.parent.mkdir(parents=True)
    checkout = "max@pc:/w/lamp"
    state.write_text(json.dumps(queue.asdict(queue.State(held={checkout: 9e9}, writes=3)), indent=1))
    assert on("pc", ROOT_BIN / "drain", "prompt", "the videos first").returncode == 0
    hv = ROOT_BIN.parent / "hypervisor/hv"
    assert on("pc", hv, "matters", "keep", "--told-by", "a check", typed="the thesis first").returncode == 0
    (home["laptop"] / ".config/drain").mkdir(parents=True)
    (home["laptop"] / ".config/drain/host").write_text("pc\n")
    drains = {name: subprocess.Popen([tmp_path / "on", name, ROOT_BIN / "drain", "run"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, start_new_session=True) for name in ("laptop", "pc")}
    try:
        assert "waits until this machine leads" in drains["laptop"].stderr.readline()
        while not json.loads(on("pc", ROOT_BIN / "drain", "status", "--json").stdout)["running"]:
            assert drains["pc"].poll() is None
        moved = on("pc", ROOT_BIN / "leader", "laptop")
        assert moved.returncode == 0 and "pc has let go" in moved.stdout, moved.stdout + moved.stderr
        assert leads("pc") == leads("laptop") == "laptop"
        assert "waits until this machine leads; laptop" in drains["pc"].stderr.readline(), "its loop has ended"
        assert list(json.loads((home["laptop"] / leading.QUEUE).read_text())["held"]) == [checkout]
        assert on("laptop", ROOT_BIN / "drain", "prompt").stdout == "the videos first\n"
        assert on("laptop", ROOT_BIN / "drain", "prompt", "the talks first").returncode == 0

        back = on("laptop", ROOT_BIN / "leader", "pc")
        assert back.returncode == 0 and leads("laptop") == "pc", back
        assert on("pc", ROOT_BIN / "drain", "prompt").stdout == "the talks first\n"

        (home["pc"] / ".claude/projects").mkdir(parents=True)
        pulled = on("laptop", BIN.parent / "services/session-copies", "--sources", "pc=pc")
        assert pulled.returncode == 0 and (home["laptop"] / ".local/share/session-copies/pc").is_dir(), pulled
        (tmp_path / "pc.gone").touch()
        assert on("laptop", ROOT_BIN / "leader", "laptop").returncode == 1, "nobody answered whether pc is off"
        taken = on("laptop", ROOT_BIN / "leader", "laptop", "--off")
        assert taken.returncode == 0 and "goes on from its copy" in taken.stdout and leads("laptop") == "laptop", taken
        (tmp_path / "pc.gone").unlink()
        (home["laptop"] / ".claude/projects").mkdir(parents=True)
        on("pc", BIN.parent / "services/session-copies", "--sources", "laptop=laptop")
        assert (home["pc"] / leading.STATE / "heard").read_text().split()[:2] == ["3", "laptop"], "it hears so as it next copies"

        tidied = on("pc", ROOT_BIN / "leader", "--tidy")
        aside = home["pc"] / superseded.AT / "lead-3"
        assert tidied.returncode == 0 and superseded.holds(aside) == ["queue", "hypervisor", "drain"], tidied
        listed = json.loads(on("laptop", ROOT_BIN / "leader", "--json").stdout)
        assert (listed["unlisted"], [(one["on"], one["path"], one["lead"]) for one in listed["superseded"] if one["lead"] == 3]) == ({}, [("pc", str(aside), 3)])
        on("laptop", BIN.parent / "services/session-copies", "--sources", "pc=pc")
        copy, = (home["laptop"] / ".local/share/session-copies/pc").glob("*/")
        assert not (copy / superseded.AT).exists() and not (copy / leading.DRAIN).exists(), "no other machine gets a copy of it, or keeps one"
        assert ("the thesis first" in on("laptop", hv, "matters").stdout, on("pc", hv, "matters").stdout) == (True, "Nothing is kept of what max said matters now.\n")
        assert "the talks first" not in on("pc", "env", f"DRAIN_DIR={(home['pc'] / leading.DRAIN).parent}", str(ROOT_BIN / "drain"), "prompt").stdout
        assert on("laptop", ROOT_BIN / "drain", "prompt").stdout == "the talks first\n"
        note = json.loads((aside / superseded.NOTE).read_text())
        (aside / superseded.NOTE).write_text(json.dumps(note | {"goes": 1}))
        assert on("pc", ROOT_BIN / "leader", "--tidy").stdout.startswith("deleted, as its day had come") and not aside.exists()
    finally:
        for one in drains.values():
            os.killpg(one.pid, signal.SIGTERM)
            one.communicate()
