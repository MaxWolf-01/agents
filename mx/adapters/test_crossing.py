"""A job's end and a session's mail between machines: several stand-ins for one in this process, each with a home of its own, and lines
between them that break anywhere.

Run: make test TESTS=mx/adapters/test_crossing.py
"""

import itertools
import json
import os
import runpy
import shutil
import tempfile
import time
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

import base_harness
import crossing
import mailbox
import operation_record
from crossing_checks import CI, LAP, PC, STATUS, Machine, World, silent, world_of
from mailbox_checks import CONTEXT, DEAD_PID, SESSION, msg
from operation_record import gone_to, is_here, let_go_to, machine


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    with world_of(tmp_path, LAP, PC, CI) as made:
        yield made


# ---- anything in any order ------------------------------------------------------


STEPS = st.lists(st.tuples(st.sampled_from(["run", "run", "end", "end", "kill", "power", "say", "say", "say", "talk", "talk", "cut", "give", "give", "take", "take",
                                            "read", "shown", "silent", "sweep", "remind", "stop", "start", "turn", "die", "die"]), st.integers(0, 5), st.integers(0, 5)), min_size=25, max_size=60)


@settings(deadline=None, max_examples=int(os.environ.get("CROSSINGS", 60)))
@given(STEPS)
@example([("run", 0, 0), ("end", 0, 0), ("shown", 0, 0), ("give", 1, 0), ("take", 0, 0), ("shown", 0, 0)])
# The session comes to a machine that has just sent an end of it on to where it was.
@example([*[("run", 0, 0)] * 17, ("run", 1, 0), ("end", 0, 0), ("give", 2, 0), ("take", 0, 0), ("say", 0, 0), ("give", 1, 0), ("talk", 1, 0), ("talk", 0, 0)])
def test_each_end_reaches_the_session_once_whatever_breaks_and_one_machine_has_it(steps: list[tuple[str, int, int]]) -> None:
    with tempfile.TemporaryDirectory() as root, world_of(Path(root), LAP, PC, CI) as world, pytest.MonkeyPatch.context() as mp:
        names = list(world.machines)
        running: list[tuple[str, str, str]] = []  # machine, job, id
        ended: list[tuple[str, str, str, str]] = []  # and its status, nothing where it was cut off
        read: list[str] = []
        shown: dict[str, str] = {}  # the status line of each, by the job's id
        printed: dict[str, str] = {}  # those of them that no transcript holds yet, each as `job` prints it
        lives, processes = {}, itertools.count(1)  # when the session's process began, by its machine

        def reader(at: str) -> dict:
            return {"pid": 1, "began": lives.setdefault(at, str(next(processes)))}

        def dies(at: str) -> None:
            lives.pop(at, None)
            for id in printed:
                shown.pop(id, None)
            printed.clear()

        def ends_turn(at: str) -> None:
            with transcript.open("a") as file:
                file.writelines(json.dumps(text) + "\n" for text in printed.values())
            printed.clear()
            with world[at].here():
                crossing.settle_shown(SESSION, (1, lives.get(at, "")), transcript)

        (transcript := Path(root) / "transcript.jsonl").touch()  # it goes where the session goes
        mp.setattr(mailbox, "session_transcripts", lambda *_: [transcript])
        mp.setattr(crossing, "began", lambda pid: lives.get(machine()) if pid == 1 else base_harness.began(pid))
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
                    if at == holder:
                        dies(at)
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
                    dies(holder)
                    world.gives(*giving)
                case "take" if giving:
                    world.takes(giving[1], giving[0])
                    giving = None
                case "read" if holder:
                    new = world[holder].reads()
                    read += new
                    for id in shown.keys() & new:  # only as long as the machine that showed it has not passed that on
                        assert world.marked(shown.pop(id))
                case "remind" if running:
                    at, job, id = running[x % len(running)]
                    with world[at].here():
                        mailbox.deposit(SESSION, msg(f"{id}:remind:{len(read)}-{y}", about=f"job:{id}", sender=f"job {job}", subject="still running"))
                case "shown" if (whole := [e for e in ended if e[3]]) and holder:
                    at, job, id, status = whole[x % len(whole)]
                    if new := id not in read and json.dumps(status)[1:-1] not in transcript.read_text():
                        shown[id], printed[id] = status, f"{job} done on {at}  make\n{status}"
                    with world[holder].here():
                        crossing.shown(SESSION, at, [job, "done"], status, reader(holder) if new else None)
                case "turn" if holder:
                    ends_turn(holder)
                case "die" if holder:
                    dies(holder)
                case "silent" if holder:
                    with world[holder].here():
                        crossing.tell_silent(names[x % 3], lambda *_: None)
                case "sweep":
                    with world[names[x % 3]].here():
                        mailbox.sweep_jobs()
                case "stop" | "start":
                    with world[names[x % 3]].here():
                        mailbox.stop_deliveries() if step == "stop" else mailbox.start_deliveries()
            assert len(world.holders()) == (0 if giving else 1)
        if giving:
            world.takes(giving[1], giving[0])
        for at, job, id in running:
            world[at].ends_job(job)
        ended += [(*job, STATUS) for job in running]
        for m in world.machines.values():
            with m.here():
                mailbox.start_deliveries()
                mailbox.sweep_jobs()
        world.talks()
        [holder] = world.holders()
        ends_turn(holder)
        read += world[holder].reads()
        world.talks()
        assert Counter(id for id in read if not mailbox.is_reminder(id)) == Counter(e[2] for e in ended if e[2] not in shown)
        assert all(count == 1 for count in Counter(id for id in read if mailbox.is_reminder(id)).values())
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
    assert (LAP, SESSION, id) in world.woken
    assert world[LAP].reads() == [id]
    assert not world.owed()


def test_a_job_whose_machine_goes_away_before_the_first_link_stands_is_out_of_reach_once(world: World) -> None:
    id = world.asks(LAP, PC, "build")
    for _ in range(3):
        silent(world, LAP, PC)
    assert subjects(world[LAP]) == [f"Job build on {PC} is out of reach"]
    world[LAP].reads()
    world.talks(LAP, PC)
    world.cut(LAP, PC)
    silent(world, LAP, PC)
    assert not world[LAP].mail()
    world[PC].ends_job("build")
    world.talks(LAP, PC)
    assert world[LAP].reads() == [id]
    assert not world.owed()


def test_a_job_asked_for_that_never_started_is_owed_nothing(world: World) -> None:
    world.asks(LAP, PC, "build")
    silent(world, LAP, PC)
    with world[PC].here():
        shutil.rmtree(mailbox.jobs_root() / "build")
    world.talks(LAP, PC)
    assert not world[LAP].mail()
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
        (mailbox.jobs_root() / "build/left").write_text("1 process running, now ended: `sleep 60` (pid 7)\n")
        mailbox.sweep_jobs()
        assert [item["why"] for item in mailbox.waiting_mail()["waiting"]] == [f"the session is on {LAP}"]
    world[PC].loses_power()
    world.talks(LAP, PC)
    assert " It left 1 process running, now ended: `sleep 60` (pid 7). " in world[LAP].mail()[0]["body"]
    assert world[LAP].reads() == [id]
    with world[PC].here():
        assert json.loads((mailbox.jobs_root() / "build/mailed").read_text())["host"] == LAP


@pytest.mark.parametrize("lines", range(16))
def test_a_hand_over_cut_after_any_line_is_done_once_when_both_are_back(world: World, lines: int) -> None:
    id = world.asks(LAP, PC, "build")
    world[PC].ends_job("build")
    said = [world.step(LAP, PC, turn % 2) for turn in range(lines)]
    assert lines < 15 or not any(said[-2:]), "every line of the exchange has been cut after"
    read = world[LAP].reads()
    world.cut(LAP, PC)
    world.talks(LAP, PC)
    assert [*read, *world[LAP].reads()] == [id]
    assert not world.owed()


def test_a_job_the_session_moves_away_from_and_unread_mail_follow_it(world: World) -> None:
    elsewhere, here = world.asks(LAP, CI, "elsewhere"), world[LAP].runs_job("here")
    unread = world.asks(LAP, CI, "unread")
    world[CI].ends_job("unread")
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
    assert sorted(subjects(world[PC])) == [f"Job unread on {CI} ended with exit 3", "lunch"]
    assert sorted(world[PC].reads()) == sorted(["note", unread])
    world[LAP].ends_job("here")
    world[CI].ends_job("elsewhere")
    world.talks()
    assert sorted(world[PC].reads()) == sorted([here, elsewhere])
    assert not world.owed()


def test_a_field_of_a_newer_mx_stays_in_a_message_wherever_its_session_goes(world: World) -> None:
    newer = {"later": {"by": ["max", 1.5, None]}, "off": False}
    with world[LAP].here():
        mailbox.deposit(SESSION, msg("note", about="", sender="max") | newer)
    world.gives(LAP, PC)
    world.talks()
    world.takes(PC, LAP)
    world.talks()
    [there] = world[PC].mail()
    assert there == msg("note", about="", sender="max") | newer | {"machine": LAP}


def test_an_end_shown_just_before_a_move_is_not_told_where_the_session_went(world: World) -> None:
    world.asks(LAP, PC, "build")
    world.talks(LAP, PC)
    world.cut(LAP, PC)
    world[PC].ends_job("build")
    with world[LAP].here():
        crossing.shown(SESSION, PC, ["build"], STATUS)
    world.gives(LAP, CI)
    world.talks()  # and CI cannot take that in before it has the session
    world.takes(CI, LAP)
    world.talks()
    assert world[CI].reads() == []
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


def test_a_session_taken_with_a_handoff_is_let_go_of_where_it_was_once_that_machine_hears_of_it(world: World) -> None:
    here = world[LAP].runs_job("here")
    world.takes(PC, LAP)
    assert world.holders() == [LAP, PC]  # nobody asked LAP first
    elsewhere = world.asks(PC, CI, "elsewhere")
    world.talks(PC, CI)
    world.talks()
    assert world.holders() == [PC]
    world[LAP].ends_job("here")
    world[CI].ends_job("elsewhere")
    world.talks()
    assert sorted(world[PC].reads()) == sorted([here, elsewhere])
    assert not world.owed()


def test_a_session_that_went_on_before_the_machine_it_was_taken_from_heard_of_it_is_let_go_of_there(world: World) -> None:
    world.takes(PC, LAP)
    world.gives(PC, CI)
    world.takes(CI, PC)
    world.talks()
    assert world.holders() == [CI]
    assert not world.owed()


@pytest.mark.parametrize("order", [(PC, CI), (CI, PC)])
def test_of_two_machines_that_took_a_session_at_once_every_other_calls_the_same_one_its_holder(world: World, order: tuple[str, str]) -> None:
    for at in order:
        world.takes(at, LAP)
    for at in order:
        world.talks(LAP, at)
    with world[LAP].here():
        assert gone_to(SESSION).at == PC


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
    both = world[LAP].runs_job("both")
    world[LAP].ends_job("both")
    with world[LAP].here():
        for text in said.values():
            crossing.shown_in(SESSION, text)
        mailbox.sweep_jobs()
    world.talks(LAP, PC)
    assert sorted(world[LAP].reads()) == sorted([both, "mine-3"])


@pytest.mark.parametrize("at", [LAP, PC])
@pytest.mark.parametrize("told_first", [True, False])
def test_an_end_printed_to_a_process_that_died_before_its_transcript_held_it_is_told_after_all(
        world: World, monkeypatch: pytest.MonkeyPatch, at: str, told_first: bool) -> None:
    """A power cut or a kill takes what the base harness had not written yet, and `job` marks an end as told as it prints it."""
    ids = {job: world[LAP].runs_job(job) if at == LAP else world.asks(LAP, at, job) for job in ("lost", "removed", "held", "turn", "lives")}
    transcript = world.root / "transcript.jsonl"
    transcript.write_text("".join(json.dumps({"stdout": f"{job} done on {at}  make\n{STATUS}\n-- log"}) + "\n" for job in ("held", "turn")))
    monkeypatch.setattr(mailbox, "session_transcripts", lambda *_: [world.root / "deleted.jsonl", transcript])
    me, dead = (os.getpid(), base_harness.began(os.getpid())), (DEAD_PID, "1")

    def tells() -> None:
        with world[at].here():
            mailbox.sweep_jobs()
        world.talks(LAP, PC)

    for job in ids:
        world[at].ends_job(job)
    if told_first:
        tells()
    with world[LAP].here():
        for job, (pid, began) in {"lost": dead, "removed": dead, "held": dead, "turn": me, "lives": me}.items():
            crossing.shown(SESSION, at, ["done", job], STATUS, {"pid": pid, "began": began})
    with world[at].here():
        shutil.rmtree(mailbox.jobs_root() / "removed") if at == LAP or told_first else None
    with world[LAP].here():
        crossing.settle_shown(SESSION, me, transcript)  # the turn that printed them is over, and "lives" not written yet
    tells()
    assert sorted(world[LAP].reads()) == sorted([ids["lost"], ids["removed"]])
    with world[LAP].here():
        monkeypatch.setattr(crossing, "began", lambda _: None)
        crossing.settle_shown()
    tells()
    assert world[LAP].reads() == [ids["lives"]]
    assert not world.owed()


def test_an_end_already_shown_whose_job_was_removed_is_not_told(world: World) -> None:
    world.asks(LAP, PC, "build")
    world.talks(LAP, PC)
    world.cut(LAP, PC)
    world[PC].ends_job("build")
    with world[PC].here():
        mailbox.sweep_jobs()
        shutil.rmtree(mailbox.jobs_root() / "build")
    with world[LAP].here():
        crossing.shown(SESSION, PC, ["build"], STATUS)
    world.talks(LAP, PC)
    assert world[LAP].reads() == []


def test_an_end_the_session_reads_on_the_jobs_machine_after_moving_there_is_not_told(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    id = world.asks(LAP, PC, "build")
    world[PC].ends_job("build")
    world.talks()
    world.gives(LAP, PC)
    world.takes(PC, LAP)
    with world[PC].here():
        script = runpy.run_path(str(Path(__file__).with_name("session-message")))
        monkeypatch.setattr(base_harness, "is_at", lambda *_: True)  # the session itself runs the command
        assert script["mark_shown"](mailbox.jobs_root() / "build", json.dumps({"base": "claude", "session": SESSION}), id, False) == 0
    world.talks()
    assert world[PC].reads() == []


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
        long_ago = time.time() - mailbox.MAIL_TTL - 60
        for path in (*crossing.awaited_root().iterdir(), *crossing.shown_root().glob("[!.]*"), *(operation_record.records() / "claims").iterdir()):
            os.utime(path, (long_ago, long_ago))
        crossing.heard(PC)
        crossing.forget_old(time.time())
        assert (crossing.marks(), len(crossing.owed()[PC].claims), len(crossing.owed()[PC].awaited)) == ([], 1, 1)
        crossing.forget_old(time.time() + mailbox.MAIL_TTL + 60)
        assert crossing.owed() == {}, "it is not dialled for good"


def test_an_answer_settles_only_what_it_names(world: World) -> None:
    ids = [world.asks(LAP, PC, job) for job in ("build", "lint")]
    for job in ("build", "lint"):
        world[PC].ends_job(job)
    with world[PC].here():
        mailbox.sweep_jobs()
        crossing.Side(LAP, lambda *_: None).hear({"got": {"id": ids[1]}})
        assert [message["id"] for _, message in crossing.owed()[LAP].mail] == [ids[0]]


def test_a_late_answer_for_a_job_whose_session_is_back_drops_nothing(world: World) -> None:
    world.asks(LAP, PC, "build")
    with world[LAP].here():
        [entry] = crossing.awaited()
        crossing.Side(CI, lambda *_: None).hear({"expecting": {"id": entry["id"]}})
        assert crossing.awaited() == [entry]


# ---- lines of another mx, and of nobody ------------------------------------------


@pytest.mark.parametrize("line", [
    {"weather": {"sun": 1}},
    {"here": {"session": "../../x", "ids": [], "moves": 1, "jobs": []}},
    {"here": {"session": SESSION, "ids": [], "moves": 1, "jobs": ["a/b"]}},
    {"moved": {"session": SESSION, "at": "-oProxyCommand=x@y", "moves": 9}},
    {"put": {"session": SESSION, "message": msg("../../x")}},
    {"put": {"session": SESSION, "message": msg("1-ab") | {"files": [{"name": "../../x.json", "base64": "eA=="}]}}},
    {"put": {"session": SESSION, "message": msg("1-ab") | {"files": [{"name": "..", "base64": "eA=="}]}}},
])
def test_a_line_that_is_none_changes_nothing(world: World, line: dict) -> None:
    with world[LAP].here():
        assert crossing.Side(PC, lambda *_: None).hear(line) == []
        assert is_here(SESSION) and gone_to(SESSION) is None and machine() == LAP
        assert not list(Path.home().rglob("x*.json"))


def test_a_machine_told_that_it_has_a_session_itself_keeps_what_it_knows(world: World) -> None:
    with world[LAP].here():
        crossing.Side(PC, lambda *_: None).hear({"moved": {"session": SESSION, "at": LAP, "moves": 9}})
        assert is_here(SESSION)


def test_a_message_replaced_while_the_older_is_put_where_its_session_went_is_not_lost(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    older, newer = (msg(id, about="job:build", sender="job build", subject=id) for id in ("build:remind:1", "build:remind:2"))
    newer["at"] = older["at"] + 1
    box = mailbox.box
    with world[LAP].here():
        mailbox.deposit(SESSION, older)
        let_go_to(SESSION, PC)

        def slowly(session: str) -> Path:
            (mailbox.mail_dir(SESSION) / "about-job%3Abuild.json").write_text(json.dumps(newer))  # by an older mx that had looked before the session was let go of
            return box(session)

        with monkeypatch.context() as meanwhile:
            meanwhile.setattr(mailbox, "box", slowly)
            mailbox.settle()
        mailbox.settle()
        assert [message["subject"] for _, message in crossing.owed()[PC].mail] == ["build:remind:2"]


def test_damaged_files_owe_nothing(world: World) -> None:
    with world[LAP].here():
        for path in (crossing.awaited_root() / "a.json", crossing.shown_root() / "d", operation_record.records() / "claims/b.json", operation_record.records() / "away/c.json"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{")
        assert crossing.owed() == {} and gone_to("c") is None
