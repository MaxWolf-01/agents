"""A job's end and a session's mail between machines: several stand-ins for one in this process, each with a home of its own, and lines
between them that break anywhere.

Run: make test TESTS=mx/adapters/test_crossing.py
"""

import json
import os
import tempfile
import time
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import crossing
import mailbox
import operation_record
from crossing_checks import CI, LAP, PC, STATUS, Machine, World, silent, world_of
from mailbox_checks import CONTEXT, SESSION, msg
from operation_record import gone_to, is_here, let_go_to, machine


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    with world_of(tmp_path, LAP, PC, CI) as made:
        yield made


# ---- anything in any order ------------------------------------------------------


STEPS = st.lists(st.tuples(st.sampled_from(["run", "run", "end", "end", "kill", "power", "say", "say", "say", "talk", "talk", "cut", "give", "give", "take", "take",
                                            "read", "shown", "silent", "sweep"]), st.integers(0, 5), st.integers(0, 5)), min_size=25, max_size=60)


@settings(deadline=None, max_examples=int(os.environ.get("CROSSINGS", 60)))
@given(STEPS)
def test_each_end_reaches_the_session_once_whatever_breaks_and_one_machine_has_it(steps: list[tuple[str, int, int]]) -> None:
    with tempfile.TemporaryDirectory() as root, world_of(Path(root), LAP, PC, CI) as world:
        names = list(world.machines)
        running: list[tuple[str, str, str]] = []  # machine, job, id
        ended: list[tuple[str, str, str, str]] = []  # and its status, nothing where it was cut off
        read: list[str] = []
        shown: dict[str, str] = {}  # the status line of each, by the job's id
        giving: tuple[str, str] | None = None
        for step, x, y in steps:
            [holder] = world.holders() or [""]
            match step:
                case "run" if holder:
                    at, job = names[x % 3], f"job{len(running) + len(ended)}"
                    running.append((at, job, world[at].runs_job(job) if at == holder else world.asks(holder, at, job)))
                case "end" | "kill" if running:
                    at, job, id = running.pop(x % len(running))
                    status = STATUS.replace("secs=9", f"secs={len(ended)}") if step == "end" else ""
                    world[at].ends_job(job, status)
                    ended.append((at, job, id, status))
                case "power":
                    world[at := names[x % 3]].loses_power()
                    ended += [(*job, "") for job in running if job[0] == at]
                    running = [job for job in running if job[0] != at]
                case "say":
                    world.step(*world.pairs()[x % 3], y % 2)
                case "talk":
                    world.talks(*world.pairs()[x % 3])
                case "cut":
                    world.cut(*world.pairs()[x % 3])
                case "give" if holder and names[x % 3] != holder:
                    giving = (holder, names[x % 3])
                    world.gives(*giving)
                case "take" if giving:
                    world.takes(giving[1], giving[0])
                    giving = None
                case "read" if holder:
                    new = world[holder].reads()
                    read += new
                    for id in shown.keys() & new:  # only as long as the machine that showed it has not passed that on
                        assert world.marked(shown.pop(id))
                case "shown" if holder and [e for e in ended if e[3] and e[0] != holder]:
                    at, job, id, status = [e for e in ended if e[3] and e[0] != holder][x % len([e for e in ended if e[3] and e[0] != holder])]
                    if id not in read:
                        shown[id] = status
                    with world[holder].here():
                        crossing.shown(SESSION, at, [job, "done"], status)
                case "silent" if holder:
                    with world[holder].here():
                        crossing.tell_silent(names[x % 3], lambda *_: None)
                case "sweep":
                    with world[names[x % 3]].here():
                        mailbox.sweep_jobs()
            assert len(world.holders()) == (0 if giving else 1)
        if giving:
            world.takes(giving[1], giving[0])
        for at, job, id in running:
            world[at].ends_job(job)
        ended += [(*job, STATUS) for job in running]
        for m in world.machines.values():
            with m.here():
                mailbox.sweep_jobs()
        world.talks()
        [holder] = world.holders()
        read += world[holder].reads()
        world.talks()
        assert Counter(id for id in read if not mailbox.is_reminder(id)) == Counter(e[2] for e in ended if e[2] not in shown)
        reminders = Counter(id for id in read if mailbox.is_reminder(id))
        assert all(count == 1 for count in reminders.values())
        assert not world.owed()
        assert not any(m.mail() for m in world.machines.values())


# ---- where something fails ------------------------------------------------------


def subjects(m: Machine) -> list[str]:
    return [found["subject"] for found in m.mail()]


def test_a_job_whose_machine_loses_power_is_out_of_reach_once_and_then_cut_off(world: World) -> None:
    id = world.asks(LAP, PC, "build")
    world.talks(LAP, PC)
    world[PC].loses_power()
    for _ in range(3):
        silent(world, LAP, PC)
    assert subjects(world[LAP]) == [f"Job build on {PC} is out of reach"]
    assert world.woken == [(LAP, SESSION, f"{id}:remind:silent")]
    world.talks(LAP, PC)
    assert subjects(world[LAP]) == [f"Job build on {PC} was cut off"]  # in place of the first, which nobody read
    assert world[LAP].reads() == [id]
    assert not world.owed()


def test_a_job_that_goes_on_out_of_reach_tells_its_real_end_once_back(world: World) -> None:
    id = world.asks(LAP, PC, "build")
    world.talks(LAP, PC)
    world.cut(LAP, PC)
    silent(world, LAP, PC)
    assert world[LAP].reads() == [f"{id}:remind:silent"]
    world[PC].ends_job("build")
    silent(world, LAP, PC)
    world.talks(LAP, PC)
    assert subjects(world[LAP]) == [f"Job build on {PC} ended with exit 3"]
    assert world[LAP].reads() == [id]
    world.cut(LAP, PC)
    world.talks(LAP, PC)
    assert not world[LAP].mail()


def test_an_end_waits_on_the_disk_of_its_machine_until_the_sessions_is_back(world: World) -> None:
    id = world.asks(LAP, PC, "build")
    world.cut_all(LAP)
    world[PC].ends_job("build")
    with world[PC].here():
        mailbox.sweep_jobs()
        assert [item["why"] for item in mailbox.waiting_mail()["waiting"]] == [f"the session is on {LAP}"]
    world[PC].loses_power()
    world.talks(LAP, PC)
    assert world[LAP].reads() == [id]
    with world[PC].here():
        assert json.loads((mailbox.jobs_root() / "build/mailed").read_text())["host"] == LAP


@pytest.mark.parametrize("lines", range(14))
def test_a_hand_over_cut_after_any_line_is_done_once_when_both_are_back(world: World, lines: int) -> None:
    id = world.asks(LAP, PC, "build")
    world[PC].ends_job("build")
    for turn in range(lines):
        world.step(LAP, PC, turn % 2)
    read = world[LAP].reads()
    world.cut(LAP, PC)
    world.talks(LAP, PC)
    assert [*read, *world[LAP].reads()] == [id]
    assert not world.owed()


def test_a_job_the_session_moves_away_from_and_unread_mail_follow_it(world: World) -> None:
    elsewhere, here = world.asks(LAP, CI, "elsewhere"), world[LAP].runs_job("here")
    with world[LAP].here():
        mailbox.deposit(SESSION, msg("note", about="note", sender="max", subject="lunch"))
    world.talks()
    world.gives(LAP, PC)
    assert world.holders() == []
    world.talks()
    assert not world[LAP].mail() and not world[LAP].reads()
    world.takes(PC, LAP)
    world.talks()
    assert world.holders() == [PC]
    assert world[PC].reads() == ["note"]
    world[LAP].ends_job("here")
    world[CI].ends_job("elsewhere")
    world.talks()
    assert sorted(world[PC].reads()) == sorted([here, elsewhere])
    assert not world.owed()


def test_a_move_broken_off_before_it_was_released_is_taken_back(world: World) -> None:
    job = world.asks(LAP, CI, "build")
    world.talks()
    world.gives(LAP, PC)
    with world[LAP].here():
        operation_record.stays(CONTEXT)
        operation_record.stays(CONTEXT)
    assert world.holders() == [LAP]
    world[CI].ends_job("build")
    world.talks()
    assert world[LAP].reads() == [job]


def test_a_session_taken_from_a_machine_that_was_off_is_let_go_of_there_once_it_is_back(world: World) -> None:
    here = world[LAP].runs_job("here")
    world.takes(PC, LAP)
    world.talks()
    assert world.holders() == [PC]
    world[LAP].ends_job("here")
    world.talks()
    assert world[PC].reads() == [here]


# ---- what a session is told, and when --------------------------------------------


def test_stopped_deliveries_keep_the_end_where_it_was_made_and_go_on_after(world: World) -> None:
    id = world.asks(LAP, PC, "build")
    world.talks(LAP, PC)
    for at in (LAP, PC):
        with world[at].here():
            mailbox.stop_deliveries()
        world[PC].ends_job("build")
        world.talks(LAP, PC)
        assert not world[LAP].mail()
        with world[at].here():
            mailbox.start_deliveries()
    world.talks(LAP, PC)
    assert world[LAP].reads() == [id]


def test_an_end_older_than_the_sessions_process_waits_for_its_next_word(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    ended = mailbox.parse_iso("2026-12-29T17:04:00+01:00")
    for job, started, wakes in (("old", ended + 60, []), ("new", ended - 60, [(LAP, SESSION, "new-2")])):
        monkeypatch.setattr(mailbox, "session_process_started_at", lambda *_, started=started: started)
        world.asks(LAP, PC, job)
        world[PC].ends_job(job)
        world.talks(LAP, PC)
        assert [w for w in world.woken if w[0] == LAP and w[1] == SESSION] == wakes


def test_a_job_that_owes_no_message_is_dropped_with_what_was_said_of_it(world: World) -> None:
    world.asks(LAP, PC, "quiet")
    with world[PC].here():
        meta = mailbox.jobs_root() / "quiet/meta"
        meta.write_text(meta.read_text().replace("only_failure=0", "only_failure=1"))
    world.talks(LAP, PC)
    silent(world, LAP, PC)
    world[PC].ends_job("quiet", STATUS.replace("exit=3", "exit=0"))
    world.talks(LAP, PC)
    assert not world[LAP].mail()
    assert not world.owed()


def test_an_end_shown_on_the_screen_is_not_told(world: World) -> None:
    said = {"build": f"build done on {PC}  {STATUS}\n", "lint": f"lint on {PC}  ended\n{STATUS}\n", "mine": f"mine done  {STATUS}\n",
            "both": f"both done on {LAP}  {STATUS}\n"}
    for job in ("build", "lint", "mine"):
        world.asks(LAP, PC, job)
        world[PC].ends_job(job)
    with world[LAP].here():
        for text in said.values():
            crossing.shown_in(SESSION, text)
    world.talks(LAP, PC)
    assert world[LAP].reads() == ["mine-3"]


def test_jobs_no_message_is_sent_of_hold_no_link(world: World) -> None:
    with world[PC].here():
        let_go_to(SESSION, LAP, 0)
    world[PC].runs_job("worker", agent={"unattended": True, "session": SESSION})
    world[PC].runs_job("returns", call=1)
    world[PC].runs_job("nobodys", session="")
    with world[PC].here():
        assert crossing.owed() == {}
        (mailbox.jobs_root() / "returns/claim").mkdir()
        assert [job["job"] for job in crossing.owed()[LAP].running] == ["returns"]


def test_what_was_told_long_ago_is_forgotten(world: World) -> None:
    world.asks(LAP, PC, "build")
    with world[LAP].here():
        crossing.shown(SESSION, PC, ["build"], STATUS)
        crossing.forget_old(time.time())
        assert len(crossing.marks()) == 1
        crossing.forget_old(time.time() + mailbox.MAIL_TTL + 60)
        assert not crossing.marks()


# ---- lines of another mx, and of nobody ------------------------------------------


@pytest.mark.parametrize("line", [
    {"weather": {"sun": 1}},
    {"here": {"session": "../../x", "ids": [], "moves": 1, "jobs": []}},
    {"here": {"session": SESSION, "ids": [], "moves": 1, "jobs": ["a/b"]}},
    {"moved": {"session": SESSION, "at": "-oProxyCommand=x@y", "moves": 9}},
    {"put": {"session": SESSION, "message": msg("../../x"), "status": ""}},
])
def test_a_line_that_is_none_changes_nothing(world: World, line: dict) -> None:
    with world[LAP].here():
        assert crossing.Side(PC, lambda *_: None).hear(line) == []
        assert is_here(SESSION) and gone_to(SESSION) is None and machine() == LAP
        assert not list(Path.home().rglob("x*.json"))


def test_damaged_files_owe_nothing(world: World) -> None:
    with world[LAP].here():
        for path in (crossing.awaited_root() / "a.json", crossing.shown_root() / "d", operation_record.records() / "claims/b.json", operation_record.records() / "away/c.json"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{")
        assert crossing.owed() == {} and gone_to("c") is None
