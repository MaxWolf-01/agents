"""Checks for the record mx keeps of each session (`operation_record.py`): what an adapter owes it, once for every base
harness, and each row of decisions/0005's table of failures. Run: make test, or pytest on this file.

The base harnesses are stand-ins (`record_checks.py`); `test_record_full_path.py` has the real ones.
"""

import fcntl
import json
import os
import re
import runpy
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from itertools import count
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import base_harness
import crossing
import front_end
import mailbox
import operation_record
import operation_send
import other_machines
import record_hook
from mailbox_checks import jobs_read, make_meta, make_record, notes_open
from record_checks import HARNESSES, Agy, Claude, Harness, Machine, Pi, lines, script

sessions = script("sessions")


@pytest.fixture
def machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[str], Machine]:
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setattr(tempfile, "tempdir", None)
    monkeypatch.setattr(crossing, "started", lambda *_: None)  # these machines have no line to each other
    return lambda host: Machine(host, tmp_path / host / "max", monkeypatch)


@pytest.fixture
def here(machine: Callable[[str], Machine]) -> Machine:
    here = machine("lamp")
    here.sits()
    return here


@pytest.fixture(params=HARNESSES, ids=lambda kind: kind.name)
def kind(request: pytest.FixtureRequest) -> type[Harness]:
    return request.param


def every() -> list[dict]:
    return base_harness.every_session(time.time())[1]


def one(which: str) -> dict:
    [record] = base_harness.meant(which, every())
    return record


def contexts(record: dict) -> list[tuple[str, str]]:
    return [(c["id"], c["why"]) for c in record["contexts"]]


# ---- what an adapter owes ---------------------------------------------------------


def test_a_session_keeps_its_id_through_a_clear_a_compaction_a_crash_a_resume_and_a_handoff(here: Machine, kind: type[Harness]) -> None:
    first = here.start(kind)
    said, began = first.turn(), first.context
    session, code = one(began)["id"], one(began)["code"]
    assert f"as {code}, the start of its id {session}" in said.told
    assert first.turn().told == ""  # told once
    told = first.clear().told
    cleared = first.context
    assert session in told + first.turn().told
    assert session in first.compact().told
    first.ends_turn()
    first.killed()
    assert one(session)["state"] == "ended"
    resumed = here.start(kind, cleared, ago=-1)
    assert resumed.turn().refused == ""
    fresh = here.start(kind, ago=-1)
    fresh.turn()
    given_up = one(fresh.context)
    assert given_up["id"] != session
    assert session in fresh.picks_up(cleared)
    assert fresh.turn().refused == ""

    [record] = every()
    assert contexts(record) == [(began, "new"), (cleared, "clear"), (cleared, "compact"), (fresh.context, "handoff")]
    for which in (session, code, given_up["id"], given_up["code"], given_up["id"][:9], began, cleared[:8], fresh.context):
        assert (one(which)["id"], one(which)["code"]) == (session, code)


def test_a_second_process_is_refused_told_where_the_session_is_open_and_goes_on_once_that_lets_go(here: Machine, kind: type[Harness]) -> None:
    first = here.start(kind)
    first.turn()
    second = here.start(kind, first.context)
    before = one(first.context)
    said = second.say("in the second")
    assert f"`tmux switch-client -t {first.pane}`" in said.refused
    assert here.start(kind).turn().refused == ""  # another session is not kept from anything
    assert one(first.context) == before
    assert first.turn().refused == ""
    base_harness.let_go(before["id"])
    assert second.turn().refused == ""
    assert f"-t {second.pane}`" in first.say().refused


def test_a_second_window_is_told_as_it_opens_the_session_where_it_is_open(here: Machine, kind: type[Harness]) -> None:
    first, second = here.start(kind), here.start(kind)
    first.turn()
    code = one(first.context)["code"]
    assert "another window" not in first.resume(first.context).shown
    told = second.resume(first.context).shown
    assert code in told and f"open in another window: `tmux switch-client -t {first.pane}` goes there" in told, told
    second.pane = ""
    assert f"`tmux attach -t {first.pane}` goes there" in second.resume(first.context).shown
    first.pane = ""
    first.turn()
    assert "open in another window, outside tmux" in second.resume(first.context).shown
    first.killed()
    assert "another window" not in second.resume(first.context).shown


def test_a_second_window_is_told_so_too_where_another_program_went_on_with_the_session(here: Machine, kind: type[Harness]) -> None:
    wrote = here.start(kind)
    wrote.turn()
    wrote.killed()
    for other in HARNESSES:
        goes_on = here.start(other)
        goes_on.turn()
        goes_on.picks_up(one(wrote.context)["contexts"][-1]["id"])
        assert f"-t {goes_on.pane}`" in here.start(kind).resume(wrote.context).shown
        goes_on.killed()


def test_a_refusal_says_the_message_is_back_in_the_input_box_only_where_there_is_one(here: Machine, kind: type[Harness]) -> None:
    first = here.start(kind)
    first.turn()
    typed, scripted = (here.start(kind, first.context, prints=prints).say().refused for prints in (False, True))
    assert ("into the input box" in typed or "in the input box" in typed, "input box" in scripted) == (True, False)
    assert typed.startswith(base_harness.NOT_ANSWERED) and scripted.startswith(base_harness.NOT_ANSWERED)


def test_what_a_process_says_of_a_session_another_has_open_changes_nothing(here: Machine, kind: type[Harness]) -> None:
    first = here.start(kind)
    first.turn()
    second = here.start(kind, first.context)
    before = one(first.context)
    second.compact()
    second.ends_turn()
    assert one(first.context) == before


def test_a_process_that_went_on_without_the_newest_turns_is_told_once(here: Machine, kind: type[Harness]) -> None:
    first = here.start(kind)
    first.turn()
    second = here.start(kind, first.context)
    first.turn()
    first.killed()
    assert "is missing here" in second.say().refused
    assert second.turn().refused == ""
    second.killed()
    assert here.start(kind, first.context, ago=-1).turn().refused == ""


@pytest.mark.parametrize("tells", [Claude, Pi], ids=lambda kind: kind.name)
def test_a_session_resumed_in_a_running_process_misses_none_of_its_turns(here: Machine, tells: type[Harness]) -> None:
    """agy says nothing of a /resume."""
    window, other = here.start(tells), here.start(tells)
    window.turn()
    other.turn()
    other.killed()
    window.resume(other.context)
    assert window.turn().refused == ""


def test_a_process_that_went_to_another_conversation_has_the_one_it_left_open_no_more(here: Machine, kind: type[Harness]) -> None:
    first = here.start(kind)
    first.turn()
    left = first.context
    second = here.start(kind, left, ago=-1)
    first.opens("elsewhere")
    assert second.turn().refused == ""


def test_a_process_that_has_the_pid_of_one_that_ended_is_another(here: Machine) -> None:
    ended = here.start(Agy)
    ended.turn()
    ended.killed()
    session = one(ended.context)["id"]
    here.pids = iter([ended.pid])
    agy = here.start(Agy, ago=0)
    agy.turn()
    assert one(agy.context)["id"] != session


def test_a_session_an_older_mx_has_open_is_refused_to_the_second_process(here: Machine, kind: type[Harness]) -> None:
    """The older one kept no record, so its base harness's registry alone says so."""
    first = here.start(kind)
    first.turn()
    context = first.context
    for path in base_harness.records().rglob("*"):
        if path.is_file():
            path.unlink()
    second = here.start(kind, context)
    assert "open in another window" in second.say().refused
    base_harness.let_go(one(context)["id"])
    assert second.turn().refused == ""


def test_a_fork_is_a_session_of_its_own_that_names_its_origin(here: Machine, kind: type[Harness]) -> None:
    process = here.start(kind)
    process.turn()
    origin = one(process.context)
    process.fork()
    process.turn()
    fork = one(process.context)
    assert fork["id"] != origin["id"]
    assert fork["origin"] == {"session": origin["id"], "context": origin["contexts"][0]["id"]}


def test_a_record_says_what_the_session_is_called_where_it_works_and_what_it_runs_on(here: Machine, kind: type[Harness]) -> None:
    process = here.start(kind)
    process.say()
    assert one(process.context)["state"] == "busy"
    process.uses("a-model", "high", 42, 84000)
    process.named("Ledger import")
    process.ends_turn()
    record = one("ledger IMPORT")
    assert (record["cwd"], record["runs_on"], record["context"]) == (str(here.cwd), {"model": "a-model", "effort": "high"}, {"used": 42, "tokens": 84000})
    assert (record["machine"]["host"], record["contexts"][0]["harness"]) == ("lamp", kind.name)
    process.titles(process.context, "Two banks")
    process.turn()
    process.clear()
    process.named("Untitled chat")
    process.turn()
    assert one("ledger import")["names"] == ["Two banks", "Ledger import"]


def test_a_run_in_print_mode_says_what_it_runs_on_though_it_draws_no_status_line(here: Machine, kind: type[Harness]) -> None:
    window = here.start(kind)
    window.turn()
    window.uses("another", "high", 42, 84000)
    window.turn()
    window.killed()
    assert one(window.context)["runs_on"] == {"model": "another", "effort": "high"}
    run = here.start(kind, window.context, ago=-1, prints=True)
    run.say()
    asked = one(run.context)["runs_on"]
    assert (asked["model"].startswith("a-model"), asked["effort"]) == (True, "low")
    run.ends_turn()
    record = one(run.context)
    assert record["runs_on"] == {"model": "a-model-5", "effort": "low"}
    assert record["context"] != {"used": 42, "tokens": 84000}, "that was the window's"


def test_a_worker_and_a_run_in_print_mode_have_an_id_as_any_session_does(here: Machine) -> None:
    here.patch.setenv("DISPATCH_WORKLOG", "/tmp/worklog")
    here.patch.setenv("CLAUDE_CODE_SESSION_ATTENDED", "0")
    worker = here.start(Claude)
    worker.turn()
    assert one(worker.context)["state"] == "idle"


def test_what_a_subagent_does_is_its_sessions(here: Machine) -> None:
    claude = here.start(Claude)
    claude.event("UserPromptSubmit", prompt="go on", agent_id="a-1")
    assert every() == []


def test_a_session_cleared_twice_before_a_prompt_goes_on(here: Machine, kind: type[Harness]) -> None:
    process = here.start(kind)
    process.turn()
    first = process.context
    process.clear()
    process.clear()
    process.turn()
    said = contexts(one(first))
    assert (said[0], said[-1]) == ((first, "new"), (process.context, "clear"))


def test_a_clear_before_a_first_prompt_begins_no_session_and_a_turn_that_ends_in_a_context_left_is_not_the_sessions(here: Machine) -> None:
    claude = here.start(Claude)
    claude.clear()
    assert every() == []
    claude.turn()
    left = claude.context
    claude.clear()
    before = one(left)
    claude.context = left  # a command it left running there ends
    claude.event("Stop", stop_hook_active=False)
    assert one(left) == before


def test_a_handoff_picked_up_after_a_clear_of_the_session_that_wrote_it_goes_on_as_it(here: Machine, kind: type[Harness]) -> None:
    process = here.start(kind)
    process.turn()
    wrote, session = process.context, one(process.context)["id"]
    process.clear()
    process.say()
    assert session in process.picks_up(wrote)
    [record] = every()
    assert (record["id"], contexts(record)) == (session, [(wrote, "new"), (process.context, "clear")])


def test_a_conversation_agy_resumes_that_no_record_has_is_a_session_of_its_own(here: Machine) -> None:
    earlier, agy = here.start(Agy), here.start(Agy)
    earlier.ends_turn()
    earlier.killed()
    agy.turn()
    began = agy.context
    agy.opens(earlier.context)
    agy.turn()
    assert (contexts(one(agy.context)), one(agy.context)["origin"], contexts(one(began))) == ([(agy.context, "new")], None, [(began, "new")])


def test_a_fork_begun_from_a_shell_names_its_origin(here: Machine) -> None:
    wrote = here.start(Claude)
    wrote.turn()
    fork, picked = here.start(Claude), here.start(Claude)
    for process, resumed in ((fork, f"--resume\0{wrote.context}\0"), (picked, "--resume\0")):
        (process.proc / "cmdline").write_text(f"claude\0{resumed}--fork-session\0")
        process.turn()
        process.turn()
    assert one(fork.context)["origin"] == {"session": one(wrote.context)["id"], "context": wrote.context}
    assert one(picked.context)["origin"] == {"session": "", "context": ""}
    fork.clear()
    fork.turn()
    assert contexts(one(fork.context))[-1] == (fork.context, "clear")


def test_a_session_resumed_in_a_running_process_goes_on_there(here: Machine) -> None:
    claude, other = here.start(Claude), here.start(Claude)
    claude.turn()
    first = claude.context
    claude.clear()
    claude.turn()
    other.turn()
    other.resume(first)
    assert contexts(one(first))[-1] == (claude.context, "clear")  # it is open there
    claude.killed()
    other.resume(first)
    assert other.turn().refused == ""
    assert contexts(one(first))[-1] == (first, "resume")


# ---- a handoff picked up otherwise ------------------------------------------------


def test_only_the_first_to_pick_a_handoff_up_goes_on_as_its_session(here: Machine) -> None:
    wrote, first, second = (here.start(Claude) for _ in range(3))
    for process in (wrote, first, second):
        process.turn()
    session = one(wrote.context)["id"]
    assert session in first.picks_up(wrote.context) and session in first.picks_up(wrote.context)
    assert f"comes from {session}" in second.picks_up(wrote.context)
    assert one(second.context)["id"] != session
    assert f"-t {first.pane}`" in wrote.say().refused


@pytest.mark.parametrize(("first", "then"), [(a, b) for a in HARNESSES for b in HARNESSES if a is not b], ids=lambda kind: kind.name)
def test_a_session_handed_to_another_program_and_back_stays_itself(here: Machine, first: type[Harness], then: type[Harness]) -> None:
    wrote = here.start(first)
    wrote.titles(wrote.context, "Ledger import")
    wrote.turn()
    began = one(wrote.context)
    other = here.start(then)
    other.turn()
    given_up = one(other.context)["id"]
    assert began["id"] in other.picks_up(wrote.context)
    assert f"-t {other.pane}`" in wrote.say().refused
    other.titles(other.context, "Two banks")
    other.turn()
    back = here.start(first)
    back.turn()
    assert began["id"] in back.picks_up(other.context)
    [record] = every()
    assert contexts(record) == [(wrote.context, "new"), (other.context, "handoff"), (back.context, "handoff")]
    assert [c["harness"] for c in record["contexts"]] == [first.name, then.name, first.name]
    assert (record["id"], record["code"], record["names"]) == (began["id"], began["code"], ["Two banks", "Ledger import"])
    assert one(given_up)["id"] == one("ledger import")["id"] == began["id"]


def test_a_handoff_picked_up_after_a_clear_leaves_the_session_cleared_from_as_it_was(here: Machine) -> None:
    wrote, other = here.start(Claude), here.start(Claude)
    wrote.turn()
    other.turn()
    left = other.context
    other.clear()
    other.turn()
    other.picks_up(wrote.context)
    assert contexts(one(left)) == [(left, "new")]
    assert contexts(one(wrote.context)) == [(wrote.context, "new"), (other.context, "handoff")]


def test_a_context_cleared_from_a_session_that_picks_up_a_handoff_it_cannot_join_is_a_session_with_a_code_of_its_own(here: Machine) -> None:
    claude = here.start(Claude)
    claude.titles(claude.context, "Ledger import")
    claude.turn()
    left = one(claude.context)
    claude.clear()
    claude.turn()
    claude.picks_up("c-unknown")
    own = one(claude.context)
    assert own["id"] != left["id"] and own["id"].startswith(own["code"])
    assert (own["names"], one("Ledger import")["id"]) == ([], left["id"])
    assert contexts(one(left["id"])) == contexts(left)


def test_a_handoff_of_a_session_with_no_record_is_named_and_one_of_its_own_changes_nothing(here: Machine) -> None:
    claude = here.start(Claude)
    claude.turn()
    session = one(claude.context)["id"]
    assert session in claude.picks_up(claude.context)
    assert one(session)["origin"] is None
    assert "comes from c-unknown" in claude.picks_up("c-unknown")
    assert claude.picks_up("no id") == "nothing: the handoff continues no session, this runs in none, or mx's records are off"


# ---- what a session is found by -----------------------------------------------------


def test_an_id_holds_no_two_signs_that_look_or_sound_alike_and_starts_with_a_letter(here: Machine) -> None:
    alike = ("0oq", "1il", "2z", "5s", "8b3", "6g", "9gq", "uvw", "mn", "sf", "ceptgbdvz", "ahk", "jy")
    drawn = "".join(base_harness.new_id() for _ in range(200))
    assert [group for group in alike if len(set(group) & set(drawn)) > 1] == []
    assert all(base_harness.new_id()[0].isalpha() for _ in range(50))


def ids_drawn(monkeypatch: pytest.MonkeyPatch, *starts: str) -> None:
    """The next sessions get ids that start so."""
    drawn = iter(starts)
    monkeypatch.setattr(operation_record, "new_id", lambda: next(drawn).ljust(16, "2"))


def test_a_session_is_called_by_the_shortest_start_of_its_id_that_no_other_is_called_by(here: Machine, monkeypatch: pytest.MonkeyPatch) -> None:
    ids_drawn(monkeypatch, "k7m4x", "k7m4yf", "k7m4yk", "k7m4xf")
    first, second, third, fourth = (here.start(Claude) for _ in range(4))
    for process in (first, second, third):
        process.turn()
    assert [one(process.context)["code"] for process in (first, second, third)] == ["k7m4", "k7m4y", "k7m4yk"]
    assert [one(code)["contexts"][0]["id"] for code in ("K7M4", "k7m4y", "k7m4yk", "k7m4x")] == [first.context, second.context, third.context, first.context]
    second.picks_up(first.context)
    fourth.turn()
    assert one(fourth.context)["code"] == "k7m4x", "the code given up at the pickup is not given again"
    assert one("k7m4y")["id"] == one(first.context)["id"]


ID = st.text("km47", min_size=16, max_size=16).filter(lambda id: id[0] in "km")


@settings(deadline=None)  # each example writes its records to the disk
@given(st.lists(ID, min_size=1, max_size=12, unique=True), st.integers(1, 16), st.data())
def test_a_code_names_its_session_alone_and_any_other_start_of_an_id_every_session_it_fits(ids: list[str], length: int, data: st.DataObject) -> None:
    with tempfile.TemporaryDirectory() as state, pytest.MonkeyPatch.context() as patch:
        patch.setenv("HOME", state)
        patch.delenv("XDG_STATE_HOME", raising=False)
        for id in ids:
            base_harness.save(base_harness.DEFAULTS | {"id": id, "code": base_harness.code_of(id), "contexts": [{"id": f"0-{id}", "harness": "pi", "since": 0, "why": "new"}]})
        known = [record | {"was": {}} for record in base_harness.recorded_under(base_harness.records())]
    codes = {r["code"]: r["id"] for r in known}
    assert len(codes) == len(ids)
    for code, id in codes.items():
        assert id.startswith(code) and len(code) >= 4
        assert all(id[:shorter] in codes for shorter in range(4, len(code))), "a shorter one was free"
    wanted = data.draw(st.sampled_from(ids))[:length]
    assert {r["id"] for r in base_harness.meant(wanted.upper(), known)} == ({codes[wanted]} if wanted in codes else {id for id in ids if id.startswith(wanted)})


def test_two_sessions_two_machines_gave_one_code_are_both_named_and_one_more_sign_decides(
        machine: Callable[[str], Machine], monkeypatch: pytest.MonkeyPatch, run: Callable[..., subprocess.CompletedProcess]) -> None:
    ids_drawn(monkeypatch, "k7m4x", "k7m4y", "k7m4yf")
    lamp, desk = machine("lamp"), machine("desk")
    there = lamp.start(Claude)
    there.turn()
    here = desk.start(Claude)
    here.turn()
    desk.pulls(lamp)
    later = desk.start(Claude)
    later.turn()
    base_harness.arrived(there.context, base_harness.roots()[1])
    assert [one(process.context)["code"] for process in (there, here, later)] == ["k7m4", "k7m4", "k7m4y"]
    assert {r["contexts"][0]["id"] for r in base_harness.meant("k7m4", every())} == {there.context, here.context}
    assert "names 2 sessions, say which by more of its id" in run("records", "k7m4").stderr
    assert one("k7m4x")["contexts"][0]["id"] == there.context
    (base_harness.records() / f"{one(here.context)['id']}.json").write_text("{")
    here.turn()
    assert one(here.context)["code"] == "k7m4", "though the one that moved here has it too"
    desk.start(Claude, there.context, ago=-1).picks_up(later.context)
    both = {one(here.context)["id"], one(later.context)["id"]}
    assert {r["id"] for r in base_harness.meant("k7m4", every())} == both, "one of them given up"
    tower = machine("tower")
    tower.pulls(desk)
    tower.sits()
    base_harness.arrived(later.context, base_harness.roots()[1])
    assert {r["id"] for r in base_harness.meant("k7m4", every())} == both


# ---- the table of failures: decisions/0005 -------------------------------------------


STEPS = {
    "its first prompt": lambda process, wrote: process.say(),
    "the first prompt after a clear": lambda process, wrote: (process.turn(), process.clear(), process.say())[-1],
    "a pickup": lambda process, wrote: process.picks_up(wrote),
    "a pickup after a clear": lambda process, wrote: (process.clear(), process.say(), process.picks_up(wrote))[-1],
}


class Died(BaseException):
    pass


@pytest.mark.parametrize("does", STEPS.values(), ids=STEPS)
def test_a_process_that_dies_between_any_two_writes_leaves_what_the_next_prompt_finishes(here: Machine, does: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    replace, unlink, writes = Path.replace, Path.unlink, 0

    def counted(real: Callable) -> Callable:
        def write(path: Path, *args: object, **kwargs: object) -> object:
            nonlocal writes
            if path.is_relative_to(base_harness.records()):
                writes += 1
                if writes == dies_at:
                    raise Died
            return real(path, *args, **kwargs)
        return write

    for dies_at in range(1, 30):
        wrote, process = here.start(Claude), here.start(Claude)
        dies, dies_at = dies_at, 0
        wrote.turn()
        if "pickup" in next(name for name, step in STEPS.items() if step is does):
            process.turn()
        writes, dies_at = 0, dies
        monkeypatch.setattr(Path, "replace", counted(replace))
        monkeypatch.setattr(Path, "unlink", counted(unlink))
        try:
            does(process, wrote.context)
            finished = True
        except Died:
            finished = False
        monkeypatch.setattr(Path, "replace", replace)
        monkeypatch.setattr(Path, "unlink", unlink)
        process.killed()
        again = here.start(Claude, process.context, ago=-1)
        assert again.turn().refused == "", f"after write {dies}"
        if does is STEPS["a pickup"] and dies > 1:
            assert one(process.context)["id"] == one(wrote.context)["id"]
        assert one(process.context)["contexts"][-1]["id"] == process.context
        wrote.killed()
        if finished:
            assert dies > 1, "it wrote nothing"
            return
    raise AssertionError("it never finished")


def test_a_damaged_record_is_begun_anew_with_its_id(here: Machine, kind: type[Harness]) -> None:
    process = here.start(kind)
    process.turn()
    session, code = one(process.context)["id"], one(process.context)["code"]
    (base_harness.records() / f"{session}.json").write_text('{"id": "k7')
    said = process.turn()
    assert (said.refused, "is begun anew" in said.shown) == ("", True)
    assert (one(process.context)["id"], one(process.context)["code"]) == (session, code)
    (base_harness.records() / "ids" / process.context).write_bytes(b"\0\xff\0")
    assert process.turn().refused == ""
    assert one(process.context)["id"] == session


def test_a_session_whose_record_is_damaged_keeps_its_code_from_a_new_one(machine: Callable[[str], Machine], monkeypatch: pytest.MonkeyPatch) -> None:
    ids_drawn(monkeypatch, "k7m4x", "k7m4y", "k7m4yf")
    lamp, desk = machine("lamp"), machine("desk")
    first, second, there = lamp.start(Claude), lamp.start(Claude), desk.start(Claude)
    there.turn()
    lamp.sits()
    first.turn()
    (base_harness.records() / f"{one(first.context)['id']}.json").write_text("{")
    second.turn()
    lamp.pulls(desk)
    first.turn()
    assert [one(process.context)["code"] for process in (first, second)] == ["k7m4", "k7m4y"]


def places(value: object, at: tuple = ()) -> Iterator[tuple]:
    """The way to every value inside a JSON value."""
    for key, inside in value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ():
        yield (*at, key)
        yield from places(inside, (*at, key))


def test_a_record_whose_content_is_wrong_anywhere_is_begun_anew_as_a_damaged_one_is(here: Machine) -> None:
    origin = here.start(Claude)
    origin.turn()
    origin.fork()
    origin.uses("a-model", "high", 42, 84000)
    origin.named("Ledger import")
    origin.turn()
    path = base_harness.records() / f"{one(origin.context)['id']}.json"
    whole = json.loads(path.read_text())
    for way in (every_place := list(places(whole))):
        for wrong in (None, 7, "x", whole["id"][:3], "", [], {}, [None], {"began": "1"}):
            record = json.loads(json.dumps(whole))
            holds = record
            for key in way[:-1]:
                holds = holds[key]
            if isinstance(wrong, int | str) and type(holds[way[-1]]) is type(wrong) and not (way[-1] == "id" and wrong == "" or way[-1] == "code"):
                continue  # another value of the right kind
            holds[way[-1]] = wrong
            path.write_text(json.dumps(record))
            said = origin.turn()
            assert (said.refused, "goes on without" in said.shown) == ("", False), (way, wrong, said)
            assert (one(origin.context)["id"], one(origin.context)["code"]) == (whole["id"], whole["code"]), (way, wrong)
            assert f"-t {origin.pane}`" in here.start(Claude, origin.context).say().refused, (way, wrong)
    assert {way[0] for way in every_place} == whole.keys()


def fails(here: Machine, how: str) -> Callable[[], None]:
    """Has every write of a record fail, and returns what mends it."""
    records = base_harness.records()
    if how == "a file is in the directory's place":
        records.parent.mkdir(parents=True, exist_ok=True)
        records.write_text("")
        return records.unlink
    records.mkdir(parents=True)
    held = os.open(records, os.O_RDONLY)
    fcntl.flock(held, fcntl.LOCK_EX)
    return lambda: os.close(held)


@pytest.mark.parametrize("how", ["a file is in the directory's place", "a lock hangs"])
def test_where_the_record_fails_the_session_goes_on_and_is_told_once(here: Machine, kind: type[Harness], how: str) -> None:
    process = here.start(kind)
    mended = fails(here, how)
    said = process.say(deadline=0.05)
    assert (said.refused, "goes on without" in said.shown) == ("", True)
    if how != "a lock hangs":
        assert process.picks_up("c-1").startswith("nothing: FileExistsError")
    assert process.say(deadline=0.05).shown == ""
    mended()
    told = process.say().told
    assert one(process.context)["id"] in told


def test_a_limit_holds_where_its_first_alarm_is_missed() -> None:
    with pytest.raises(operation_record.TookTooLong), base_harness.within(0.05):
        signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGALRM})
        signal.sigwait({signal.SIGALRM})  # takes the alarm, as one is lost that comes just before a call blocks
        signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGALRM})
        time.sleep(2)
    assert signal.getitimer(signal.ITIMER_REAL) == (0, 0)


def test_a_limit_ends_a_read_that_goes_on_past_an_error() -> None:
    with pytest.raises(operation_record.TookTooLong), base_harness.within(0.05):
        try:
            time.sleep(2)
        except OSError:
            pytest.fail("the read took the end of its time for a file that is missing")


def test_a_file_off_beside_the_records_stops_all_that_writes_them(machine: Callable[[str], Machine], kind: type[Harness]) -> None:
    lamp, desk = machine("lamp"), machine("desk")
    elsewhere = desk.start(kind)
    elsewhere.turn()
    lamp.sits()
    lamp.pulls(desk)
    first, reader = lamp.start(kind), lamp.start(kind)
    first.turn()
    second = lamp.start(kind, first.context)
    (base_harness.records() / "off").touch()
    held = lambda: {path: path.read_bytes() for path in base_harness.records().rglob("*") if path.is_file()}
    before = held()
    assert second.turn().refused == ""
    assert "records are off" in reader.picks_up(first.context)
    assert base_harness.arrived(elsewhere.context, base_harness.roots()[1]) is None
    assert held() == before
    (base_harness.records() / "off").unlink()
    assert one(first.context)["id"] in reader.picks_up(first.context)


def test_an_older_and_a_newer_mx_leave_each_others_fields_of_a_record_alone(here: Machine) -> None:
    claude = here.start(Claude)
    claude.turn()
    path = base_harness.records() / f"{one(claude.context)['id']}.json"
    record = json.loads(path.read_text())
    path.write_text(json.dumps({"id": record["id"], "contexts": record["contexts"], "mood": "bright"}))
    assert one(claude.context)["names"] == []
    assert claude.turn().refused == ""
    assert json.loads(path.read_text())["mood"] == "bright"


def test_of_two_machines_that_went_on_apart_the_one_it_was_moved_to_has_it_and_the_other_forks(machine: Callable[[str], Machine], kind: type[Harness]) -> None:
    lamp, desk = machine("lamp"), machine("desk")
    process = lamp.start(kind)
    process.turn()
    session = one(process.context)
    desk.pulls(lamp)
    desk.sits()
    base_harness.arrived(process.context, base_harness.roots()[1])
    there = desk.start(kind, process.context)
    assert there.turn().refused == ""
    lamp.sits()
    assert process.turn().shown == ""  # it has not heard of the move
    lamp.pulls(desk)
    left = base_harness.by_context(process.context)
    process.killed()
    process = lamp.start(kind, process.context)
    process.resume(process.context)
    assert base_harness.by_context(process.context) == left, "opening it here takes nothing from desk"
    said = process.turn()
    assert (said.refused, "is on desk" in said.shown) == ("", True)
    fork = base_harness.by_context(process.context)
    assert (fork["id"] != session["id"], fork["origin"]["session"]) == (True, session["id"])
    assert one(session["id"])["machine"] == {"host": "desk", "moves": 1}
    assert process.turn().shown == ""


def test_an_id_given_up_at_a_pickup_finds_its_session_through_every_move(machine: Callable[[str], Machine], kind: type[Harness]) -> None:
    lamp, desk, tower = machine("lamp"), machine("desk"), machine("tower")
    wrote, reader = lamp.start(kind), lamp.start(kind)
    wrote.turn()
    reader.turn()
    session, given_up = one(wrote.context)["id"], one(reader.context)
    reader.picks_up(wrote.context)
    for before, after in ((lamp, desk), (desk, tower)):
        after.sits()
        after.pulls(before)
        base_harness.arrived(session, base_harness.roots()[1])
        assert base_harness.arrived("a session an older mx kept no record of", base_harness.roots()[1]) is None
        for which in (given_up["id"], given_up["code"]):
            assert (one(which)["id"], one(which)["machine"]["host"]) == (session, after.host)


def test_a_code_given_up_on_another_machine_is_not_given_here_and_names_its_session_once_moved(machine: Callable[[str], Machine], monkeypatch: pytest.MonkeyPatch) -> None:
    ids_drawn(monkeypatch, "k7m4x", "k7m4y", "k7m4yf", "k7m4yk")
    lamp, desk = machine("lamp"), machine("desk")
    reader, wrote, second = (lamp.start(Claude) for _ in range(3))
    for process in (reader, wrote, second):
        process.turn()
    reader.picks_up(wrote.context)
    second.picks_up(reader.context)
    desk.pulls(lamp)
    here = desk.start(Claude)
    here.turn()
    assert one(here.context)["code"] == "k7m4yk"
    base_harness.arrived(wrote.context, base_harness.roots()[1])
    moved = one("k7m4")
    assert (moved["code"], base_harness.code_of(moved["id"])) == ("k7m4y", "k7m4y"), "and not the one given up, which its id starts with too"
    assert set(moved["was"].values()) == {"k7m4", "k7m4yf"}


def test_two_sessions_joined_to_each_other_on_two_machines_apart_lead_to_one(machine: Callable[[str], Machine]) -> None:
    lamp, desk = machine("lamp"), machine("desk")
    one_, two = lamp.start(Claude), lamp.start(Claude)
    one_.turn()
    two.turn()
    desk.sits()
    desk.pulls(lamp)
    for context in (one_.context, two.context):
        base_harness.arrived(context, base_harness.roots()[1])
    desk.start(Claude, two.context, ago=-1).picks_up(one_.context)
    lamp.sits()
    one_.picks_up(two.context)  # it has not heard of the move
    lamp.pulls(desk)
    with base_harness.within(2):
        moved = base_harness.arrived(one_.context, base_harness.roots()[1])
        assert {one(one_.context)["id"], one(two.context)["id"]} == {moved["id"]}


def test_from_the_copy_of_another_machine_a_session_goes_on_as_a_fork(machine: Callable[[str], Machine], kind: type[Harness]) -> None:
    lamp, desk = machine("lamp"), machine("desk")
    process = lamp.start(kind)
    process.turn()
    session = one(process.context)["id"]
    desk.sits()
    desk.pulls(lamp)
    here = desk.start(kind, process.context)
    assert "session of its own" in here.turn().shown
    assert base_harness.by_context(here.context)["origin"]["session"] == session


def test_a_fork_from_the_copy_of_another_machine_names_its_origin(machine: Callable[[str], Machine]) -> None:
    lamp, desk = machine("lamp"), machine("desk")
    wrote = lamp.start(Claude)
    wrote.turn()
    session = one(wrote.context)["id"]
    desk.sits()
    desk.pulls(lamp)
    fork = desk.start(Claude)
    (fork.proc / "cmdline").write_text(f"claude\0--resume\0{wrote.context}\0--fork-session\0")
    fork.turn()
    assert base_harness.by_context(fork.context)["origin"] == {"session": session, "context": wrote.context}


def test_a_handoff_written_on_another_machine_takes_the_session_over_from_there_and_back(
        machine: Callable[[str], Machine], monkeypatch: pytest.MonkeyPatch) -> None:
    lamp, desk, links = machine("lamp"), machine("desk"), []
    monkeypatch.setattr(crossing, "started", lambda *args: links.append(args))
    before, wrote, back, reader = lamp.start(Claude), lamp.start(Claude), lamp.start(Claude), desk.start(Claude)
    lamp.sits()
    before.titles(before.context, "Ledger import")
    before.turn()
    wrote.turn()
    given_up = one(wrote.context)["id"]
    wrote.picks_up(before.context)
    session = one(wrote.context)
    desk.pulls(lamp)
    desk.sits()
    reader.turn()
    assert links == []
    assert session["id"] in reader.picks_up(wrote.context)
    assert links == [("keep", "max@lamp")], "so that lamp lets go of it"
    links.clear()
    reader.turn()
    assert set(links) == {("keep", "max@lamp")}, "as after a restart, which left no process to go on with it"
    record = one(given_up)
    assert (record["id"], record["code"], record["names"], record["machine"]) == (session["id"], session["code"], ["Ledger import"], {"host": "desk", "moves": 1})
    assert contexts(record) == [(before.context, "new"), (wrote.context, "handoff"), (reader.context, "handoff")]
    assert reader.turn().refused == ""
    handed = contexts(record)
    lamp.sits()
    wrote.clear()
    assert wrote.turn().shown == ""  # it has not heard of it
    assert one(wrote.context)["id"] == session["id"]
    lamp.pulls(desk)
    assert "is on desk" in wrote.turn().shown, "though in a context the desk never heard of"
    assert base_harness.by_context(wrote.context)["origin"]["session"] == session["id"]
    back.turn()
    assert session["id"] in back.picks_up(reader.context)
    record = one(given_up)
    assert (record["id"], record["code"], record["machine"]) == (session["id"], session["code"], {"host": "lamp", "moves": 2})
    assert contexts(record) == [*handed, (back.context, "handoff")]


@pytest.mark.parametrize("how", ["does not answer", "went on since"])
def test_a_handoff_of_a_machine_that_does_not_answer_or_of_a_session_that_went_on_there_is_gone_on_from_as_a_fork(
        machine: Callable[[str], Machine], how: str) -> None:
    lamp, desk = machine("lamp"), machine("desk")
    wrote, reader = lamp.start(Claude), desk.start(Claude)
    lamp.sits()
    wrote.turn()
    handed, session = wrote.context, one(wrote.context)["id"]
    if how == "went on since":
        wrote.clear()
        wrote.turn()
    desk.pulls(lamp, at=time.time() - 3600 if how == "does not answer" else None)
    desk.sits()
    reader.turn()
    assert f"comes from {session}" in reader.picks_up(handed)
    assert one(session)["machine"] == {"host": "lamp", "moves": 0}


def test_of_two_machines_that_took_a_session_over_at_once_every_machine_says_the_same_one_has_it(machine: Callable[[str], Machine]) -> None:
    lamp, desk, tower = machine("lamp"), machine("desk"), machine("tower")
    wrote, at_desk, at_tower = lamp.start(Claude), desk.start(Claude), tower.start(Claude)
    lamp.sits()
    wrote.turn()
    session = one(wrote.context)["id"]
    for there, reader in ((desk, at_desk), (tower, at_tower)):
        there.pulls(lamp)
        there.sits()
        reader.turn()
        assert session in reader.picks_up(wrote.context)
    desk.pulls(tower)
    tower.pulls(desk)
    lamp.pulls(desk)
    lamp.pulls(tower)
    went_on = []
    for there, process in ((desk, at_desk), (tower, at_tower), (lamp, wrote)):
        there.sits()
        assert one(session)["machine"]["host"] == "tower"
        went_on.append("a session of its own" not in process.turn().shown)
    assert went_on == [False, True, False]


def test_a_session_moved_and_then_joined_to_another_is_not_gone_on_with_where_it_came_from(machine: Callable[[str], Machine]) -> None:
    desk, tower = machine("desk"), machine("tower")
    process = tower.start(Claude)
    process.turn()
    desk.pulls(tower)
    other = desk.start(Claude)
    other.turn()
    base_harness.arrived(process.context, base_harness.roots()[1])
    moved = one(process.context)["id"]
    desk.start(Claude, process.context, ago=-1).picks_up(other.context)
    assert one(moved)["id"] == one(other.context)["id"], "whatever the older copy says"
    tower.pulls(desk)
    tower.sits()
    assert "is on desk" in process.turn().shown


def test_a_reader_on_any_machine_has_the_same_answer_or_is_told_which_did_not_answer(machine: Callable[[str], Machine], kind: type[Harness]) -> None:
    lamp, desk = machine("lamp"), machine("desk")
    process = lamp.start(kind)
    process.say()
    there = every()
    desk.sits()
    desk.pulls(lamp)
    assert every() == there
    desk.pulls(lamp, at=time.time() - 3600)
    places, _ = base_harness.every_session(time.time())
    assert [(p["host"], p["answered"]) for p in places] == [("desk", True), ("lamp", False)]
    base_harness.arrived(process.context, base_harness.roots()[1])
    assert one(process.context)["machine"]["host"] == "desk"  # though the copy of the lamp has it still
    (base_harness.records() / f"{one(process.context)['id']}.json").unlink()
    front_end.drop_ended(desk.home / base_harness.COPIES / "lamp" / "max", lambda pid, began: False)
    assert [r["state"] for r in every()] == ["ended"]


@pytest.mark.parametrize("lists", [Claude, Pi], ids=lambda kind: kind.name)
def test_a_process_that_has_the_pid_of_one_that_ended_elsewhere_does_not_hold_its_session(machine: Callable[[str], Machine], lists: type[Harness]) -> None:
    """agy is listed from its first prompt on, which takes the session."""
    lamp, desk = machine("lamp"), machine("desk")
    ended = lamp.start(lists)
    ended.turn()
    ended.killed()
    lamp.pids = iter([ended.pid])
    lamp.start(lists, ended.context, ago=0)
    desk.sits()
    desk.pulls(lamp)
    assert one(ended.context)["state"] == "ended"


def test_an_ended_process_leaves_the_entry_of_another_harness_that_has_its_pid_now(machine: Callable[[str], Machine]) -> None:
    lamp, desk = machine("lamp"), machine("desk")
    agy = lamp.start(Agy)
    agy.turn()
    base_harness.write_whole(lamp.home / ".local/state/mx/pi/running" / f"{agy.pid}.json", {
        "session": "ended", "state": "idle", "changed": 1, "cwd": "/", "began": "1", "mode": "tui"})
    desk.sits()
    desk.pulls(lamp)
    copied = desk.home / base_harness.COPIES / "lamp" / "max"
    front_end.drop_ended(copied, lambda pid, began: began == agy.began)
    assert [s.id for s in base_harness.running_in(copied)] == [agy.context]


# ---- a session that no copy holds yet ------------------------------------------------------


class Net:
    """ssh between machines of the check: each answers with its own `sessions`, but for one that is off or runs an older mx."""

    def __init__(self, run: Callable[..., subprocess.CompletedProcess], *machines: Machine) -> None:
        self.run, self.by_login, self.off, self.older, self.dialled = run, {f"max@{m.host}": m for m in machines}, set(), set(), []

    def asked(self, here: Machine) -> Callable[..., tuple[list[dict], list[str]]]:
        def ssh(argv: list[str], given: str) -> tuple[int, str, str]:
            self.dialled.append(argv[-2])
            there, words = self.by_login.get(argv[-2]), shlex.split(argv[-1])
            if there is None or there.host in self.off:
                return 255, "", "ssh: No route to host\n"
            if there.host in self.older:
                return 2, "job answers\n", "job answers\nUnrecognized options: --here\n"
            there.sits()
            stdin = sys.stdin
            done = self.run(*words[words.index("sessions") + 1 :])
            sys.stdin = stdin
            here.sits()
            return done.returncode, f"job answers\na word of the login\njob answers\n{done.stdout}", f"job answers\n{done.stderr}"
        return lambda which, machines: real_asked(which, machines, ssh)


real_asked = other_machines.asked


@pytest.fixture
def net(run: Callable[..., subprocess.CompletedProcess], monkeypatch: pytest.MonkeyPatch) -> Callable[..., Net]:
    """Has the first of the machines, where the check goes on, reach the others, one at a time."""
    monkeypatch.setattr(other_machines, "ThreadPoolExecutor", lambda max_workers: ThreadPoolExecutor(1))

    def joined(here: Machine, *others: Machine) -> Net:
        net = Net(run, *others)
        monkeypatch.setattr(other_machines, "asked", net.asked(here))
        here.sits()
        return net
    return joined


def test_a_message_reaches_a_session_that_began_elsewhere_after_the_last_copy(
        machine: Callable[[str], Machine], net: Callable[..., Net], run: Callable[..., subprocess.CompletedProcess], monkeypatch: pytest.MonkeyPatch) -> None:
    desk, lamp = machine("desk"), machine("lamp")
    lamp.sits()
    desk.sits()
    desk.pulls(lamp)
    began = lamp.start(Claude)
    base_harness.starts(began.pid, "board", "")
    began.turn()
    session = one("board")
    reach = net(desk, lamp)
    assert every() == [], "the copy is older than the session"
    for which in (session["code"], "board"):
        links = []
        monkeypatch.setattr(crossing, "started", lambda *args: links.append(args))
        assert run("tell", "--to", which, "--sender", "hypervisor", stdin=f"to {which}").stdout == f"on its way to {session['code']} (board), which is on max@lamp\n"
        assert links == [("keep", "max@lamp")]
    waits = [message["body"] for _, message in mailbox.list_messages([base_harness.state() / "links/out" / session["id"]])]
    assert waits == [f"to {session['code']}", "to board"]
    [found] = json.loads(run("records", "board").stdout)["sessions"]
    assert (found["id"], found["login"]) == (session["id"], "max@lamp")
    desk.pulls(lamp)
    reach.dialled.clear()
    assert run("records", "board").returncode == 0 and reach.dialled == [], "a copy that holds it is enough"


def test_a_name_found_nowhere_is_refused_with_each_machine_that_did_not_answer_once(
        machine: Callable[[str], Machine], net: Callable[..., Net], run: Callable[..., subprocess.CompletedProcess]) -> None:
    desk, lamp, attic, tower = (machine(name) for name in ("desk", "lamp", "attic", "tower"))
    for there in (lamp, attic, tower):
        desk.pulls(there)
    worker = desk.home / base_harness.COPIES / "attic" / "agent"
    worker.mkdir()
    worker.with_name("agent.pulled.json").write_text(json.dumps({"at": time.time(), "home": "/home/agent"}))
    (listed := desk.home / ".config/machines.json").parent.mkdir()
    listed.write_text(json.dumps([
        {"name": "desk", "ssh": "desk", "sessions": True}, {"name": "lamp", "ssh": "lamp-alias", "sessions": True},
        {"name": "shed", "ssh": "max@shed", "sessions": True}, {"name": "vps", "ssh": "vps"}]))
    reach = net(desk, lamp, attic, tower)
    reach.off, reach.older = {"attic"}, {"tower"}
    assert run("tell", "--to", "nobody", stdin="merged").stderr == "no session is nobody; it may be on attic, tower, shed, which did not say\n"
    assert sorted(reach.dialled) == ["agent@attic", "max@attic", "max@lamp", "max@shed", "max@tower"], "no machine by two names, nor one that runs no sessions"
    reach.off, reach.older = set(), set()
    worker.with_name("agent.pulled.json").unlink()
    listed.write_text("[]")
    desk.pulls(attic, at=1)
    assert run("records", "nobody").stderr == "no session is nobody\n", "every machine said so, whatever the age of its copy"


def test_a_session_asked_of_two_machines_is_where_it_moved_to(
        machine: Callable[[str], Machine], net: Callable[..., Net], run: Callable[..., subprocess.CompletedProcess]) -> None:
    desk, lamp, tower = machine("desk"), machine("lamp"), machine("tower")
    for there in (lamp, tower):
        there.sits()
        desk.pulls(there)
    began = tower.start(Claude)
    began.turn()
    code = one(began.context)["code"]
    lamp.sits()
    lamp.pulls(tower)
    base_harness.arrived(began.context, base_harness.roots()[1])
    net(desk, lamp, tower)
    [found] = json.loads(run("records", code).stdout)["sessions"]
    assert (found["machine"]["host"], found["login"]) == ("lamp", "max@lamp"), "though tower, asked last, still has its own record"
    tower.sits()
    base_harness.let_go_to(found["id"], "max@lamp")
    assert json.loads(run("records", "--here").stdout)["sessions"] == [], "tower has it no more"


def test_a_name_that_an_ended_session_has_too_is_asked_of_the_others_and_a_code_is_not(
        machine: Callable[[str], Machine], net: Callable[..., Net], run: Callable[..., subprocess.CompletedProcess]) -> None:
    desk, lamp = machine("desk"), machine("lamp")
    codes = []
    for _ in range(2):
        process = lamp.start(Claude)
        base_harness.starts(process.pid, "board", "")
        process.turn()
        codes.append(one(process.context)["code"])
        if len(codes) == 1:
            process.killed()
            desk.pulls(lamp)
            front_end.drop_ended(desk.home / base_harness.COPIES / "lamp" / "max", lambda pid, began: False)
    reach = net(desk, lamp)
    refused = run("tell", "--to", "board", stdin="merged").stderr
    assert refused.startswith("board names 2 sessions") and all(f"  {code}" in refused for code in codes)
    reach.dialled.clear()
    assert "max@lamp" in run("tell", "--to", codes[0], stdin="merged").stdout and reach.dialled == []


# ---- the commands ----------------------------------------------------------------------


@pytest.fixture
def run(in_process: Callable[..., subprocess.CompletedProcess]) -> Callable[..., subprocess.CompletedProcess]:
    """The command `sessions` on the arguments given, with `stdin`."""
    return partial(in_process, sessions.main)


def test_a_shell_of_a_session_prints_its_id(here: Machine, kind: type[Harness]) -> None:
    process = here.start(kind)
    process.turn()
    session = one(process.context)["id"]
    assert process.calls(sessions.id) == f"{session}\n"
    assert process.calls(lambda: sessions.id(code=True)) == f"{one(session)['code']}\n"
    unknown = here.start(kind)
    with pytest.raises(SystemExit, match=f"mx keeps no record of the context {unknown.context}"):
        unknown.calls(sessions.id)


def test_the_hook_runs_as_the_program_the_manifests_name(here: Machine) -> None:
    claude = here.start(Claude)
    here.patch.setattr(record_hook, "main", lambda deadline: runpy.run_path(record_hook.__file__, run_name="__main__"))
    assert claude.say().told


def test_a_pi_another_program_drives_is_in_print_mode_and_none_has_an_account(here: Machine) -> None:
    pi, seen = here.start(Pi), []
    looks = lambda: seen.append((base_harness.print_mode(), base_harness.named_account(), base_harness.on_the_hub(), base_harness.ADAPTERS["pi"].account_of(here.home)))
    pi.calls(looks)
    pi.calls(looks, MX_PI_MODE="rpc")
    assert seen == [(False, "", False, ""), (True, "", False, "")]


def test_a_damaged_entry_names_no_running_pi(here: Machine) -> None:
    """Nor does any transcript name one: nothing in mx reads pi's."""
    pi = here.start(Pi)
    (base_harness.state() / "pi" / "running" / f"{pi.pid + 1}.json").write_text("{")
    assert [s.id for s in base_harness.live_sessions()] == [pi.context]
    adapter, home = base_harness.ADAPTERS["pi"], base_harness.state() / "pi"
    assert (adapter.owns_line({"type": "session"}), [*adapter.recorded(home)], adapter.transcript_of(home, pi.context), adapter.title(home, [])) == (False, [], None, "")


def test_a_pi_is_in_no_front_end_and_finds_a_message_in_its_mailbox(here: Machine, run: Callable[..., subprocess.CompletedProcess]) -> None:
    pi, claude = here.start(Pi), here.start(Claude)
    assert [s.id for s in front_end.live_sessions()] == [claude.context]
    assert run("tell", "--pid", str(pi.pid), "--sender", "hypervisor", stdin="merged").stderr == ""
    [message] = (base_harness.state() / "mail" / pi.context).glob("*.json")
    assert {key: json.loads(message.read_text())[key] for key in ("from", "body")} == {"from": "hypervisor", "body": "merged"}
    assert [waits["why"] for waits in mailbox.waiting_mail()["waiting"]] == ["session has yet to open it"]


def test_an_agy_session_is_listed_beside_a_claude_code_one_and_has_a_message_that_was_to_wake_it_whole_at_its_next_prompt(here: Machine, run: Callable[..., subprocess.CompletedProcess]) -> None:
    claude, agy = here.start(Claude), here.start(Agy)
    claude.turn()
    agy.turn()
    listed = {session["harness"]: session for session in json.loads(run("list").stdout)}
    assert {name: (session["ids"][-1], session["pid"]) for name, session in listed.items()} == {
        "claude": (claude.context, claude.pid), "agy": (agy.context, agy.pid)}
    here.patch.setattr(base_harness.ADAPTERS["agy"], "wake", lambda *_, **__: (False, "it is busy"))
    code = one(agy.context)["code"]
    assert run("tell", "--to", code, "--sender", "hypervisor", "--wake", stdin="merged").stdout == f"did not wake {code}, which has it at its next step or prompt: it is busy\n"
    assert "[hypervisor] merged\n[mx-mail:" in agy.say("go on").told
    mailbox.stop_deliveries()
    assert run("tell", "--to", code, "--sender", "hypervisor", "--wake", stdin="and pushed").stdout == f"kept for {code} until `job mail start`, since deliveries are stopped\n"
    assert "pushed" not in agy.say("go on").told


def test_the_status_line_opens_on_the_code(here: Machine) -> None:
    claude = here.start(Claude)
    assert claude.uses("a-model", "high", 1, 100)["drawn"].startswith(claude.context)
    claude.turn()
    assert claude.uses("a-model", "high", 1, 100)["drawn"].startswith(f"{one(claude.context)['code']} │ {claude.context}")


def test_the_command_finds_frees_and_messages_a_session_of_this_host(machine: Callable[[str], Machine], run: Callable[..., subprocess.CompletedProcess]) -> None:
    lamp, desk = machine("lamp"), machine("desk")
    claude = lamp.start(Claude)
    claude.turn()
    code = one(claude.context)["code"]
    [found] = json.loads(run("records", code).stdout)["sessions"]
    assert (found["code"], found["state"], len(json.loads(run("records").stdout)["sessions"])) == (code, "idle", 1)
    assert run("free", code).stdout == f"{code} is free: send the message again\n"
    assert one(code)["held"] is None
    claude.turn()
    lamp.patch.setattr(base_harness.ADAPTERS["claude"], "wake", lambda *_, **__: (False, "it is busy"))
    assert run("tell", "--to", code, "--sender", "hypervisor", "--wake", stdin="merged").stdout == f"did not wake {code}, which has it at its next step or prompt: it is busy\n"
    assert "[hypervisor] merged\n[mx-mail:" in claude.say("go on").told
    wrote = lamp.start(Claude)
    wrote.turn()
    session, given_up = one(wrote.context), one(code)
    claude.picks_up(wrote.context)
    wrote.killed()
    [listed] = json.loads(run("list").stdout)
    assert (listed["session"], listed["code"], listed["names"]) == (session["id"], session["code"], [])
    assert set(listed["ids"]) == {session["id"], session["code"], given_up["id"], code, wrote.context, claude.context}
    claude.killed()
    assert run("tell", "--to", code, "--sender", "hypervisor", stdin="merged").stdout == f"{session['code']} has ended, and finds it when it is resumed\n"
    assert run("tell", "--sender", "hypervisor", stdin="merged").stderr == "say which session, by --to or by --pid\n"
    desk.sits()
    desk.pulls(lamp, at=1)
    assert "is on lamp, and this reaches the sessions of this host alone" in run("free", code).stderr
    other = desk.start(Claude)
    other.turn()
    several = run("records", "0000").stderr
    assert re.search(r"names 2 sessions, say which by more of its id:\n  \w{16}    idle on desk\n", several)


def test_a_prompt_reads_no_job_that_ended_long_ago_though_a_session_is_elsewhere(here: Machine, tmp_path: Path, kind: type[Harness]) -> None:
    jobs = tmp_path / "jobs"
    here.patch.setenv("JOB_STATE_DIR", str(jobs))
    process = here.start(kind)
    process.turn()
    make_record(gone := "y6m6w6kymk7k779w", "elsewhere")
    base_harness.let_go_to(gone, "agent@desk")
    for n in range(30):
        make_meta(jobs / f"ended-{n}", job_id=f"e{n}", started=mailbox.iso(time.time()), session=gone)
        (jobs / f"ended-{n}/status").write_text(f"exit=0 ended={mailbox.iso(time.time())} secs=1\n")
    process.turn()
    make_meta(jobs / "runs", pid=os.getpid(), born=f"{mailbox.boot_id()} {base_harness.began(os.getpid())}", job_id="runs", session=gone)
    with jobs_read(jobs) as read:
        assert process.turn().refused == ""
        assert [job["job"] for job in crossing.owed()["agent@desk"].running] == ["runs"]
    assert read == {"runs"}


def test_record_hook_delivers_mail_on_prompt_and_turn_end_and_sweeps_for_pi_and_off(here: Machine, tmp_path: Path) -> None:
    jobs = tmp_path / "jobs"
    here.patch.setenv("JOB_STATE_DIR", str(jobs))
    now = time.time()
    claude = here.start(Claude)
    claude.turn()
    session_id = one(claude.context)["id"]

    # Deposit mail while closed; resume shows waiting summary (no context) and prompt delivers with mark.
    claude.killed()
    resumed = here.start(Claude)
    mailbox.deposit(session_id, {
        "id": "j-1", "about": "job:j-1", "from": "job build",
        "subject": "Job build ended with exit 0", "body": "Job build ended with exit 0.", "at": now, "wake": True,
    })
    said_resume = resumed.resume(claude.context)
    assert "Mail waiting" in said_resume.shown and "Job build ended with exit 0" in said_resume.shown and said_resume.told == ""
    said_prompt = resumed.say("hello")
    assert "Job build ended with exit 0." in said_prompt.told and "[mx-mail:j-1]" in said_prompt.told

    # Recording the mark in transcript clears it at turn end; a second mail arriving mid-turn is returned on turn end.
    tpath = base_harness.transcript_of(here.home / ".claude", resumed.context)
    with tpath.open("a") as f:
        f.write(json.dumps({"content": "[mx-mail:j-1]"}) + "\n")
    mailbox.deposit(session_id, {
        "id": "j-2", "about": "job:j-2", "from": "job lint",
        "subject": "Job lint ended with exit 1", "body": "Job lint ended with exit 1.", "at": now + 1, "wake": True,
    })
    said_end = resumed.event("Stop")
    assert "Job lint ended with exit 1." in said_end.told and "[mx-mail:j-2]" in said_end.told
    assert [m["id"] for _, m in mailbox.list_messages([mailbox.mail_dir(session_id)])] == ["j-2"]

    # pi hook sweeps cut-off jobs (waking other idle sessions for a runner that died on this boot beside them,
    # ignoring wake exceptions) without returning mail context.
    pi = here.start(Pi)
    pi.turn()
    other = jobs / "other-cut"
    other.mkdir(parents=True)
    (other / "meta").write_text(
        f"pid={2**22 + 1}\nborn={mailbox.boot_id()} 1\nid=j-other\nstarted={mailbox.iso(now - 10)}\ncwd={other}\n"
        f"awake=0\nwaits=\nasks=\ntty=0\nuntil_stopped=0\nonly_failure=0\nsession={session_id}\nagent=\nunknown=\norigin=\ncall=0\nas=\ncmd=true\n"
    )
    notes_open(jobs, "other-cut", "j-other")
    woken: list[str] = []
    def fails_to_start(_what: str, sid: str, *_: str) -> None:
        woken.append(sid)
        raise RuntimeError("no process could be started")
    here.patch.setattr(record_hook.crossing, "started", fails_to_start)
    pi_said = pi.say("hi")
    assert "other-cut" not in pi_said.told
    assert woken == [session_id] and (other / "mailed").exists()

    # Stopped deliveries skip pi sweep; records `off` still delivers mail using event.session.
    mailbox.stop_deliveries()
    pi.say("while stopped")
    mailbox.start_deliveries()
    (base_harness.records() / "off").write_text("")
    off_claude = here.start(Claude)
    mailbox.deposit(off_claude.context, {
        "id": "j-off", "about": "job:j-off", "from": "job test",
        "subject": "Job test ended", "body": "Job test ended.", "at": now + 2, "wake": True,
    })
    off_said = off_claude.say("ping")
    assert "Job test ended." in off_said.told and "[mx-mail:j-off]" in off_said.told


@pytest.mark.parametrize("kind", HARNESSES)
@pytest.mark.parametrize("dies", ["before the turn ends", "after it"])
def test_an_end_printed_to_a_session_that_dies_is_told_once_it_is_resumed_but_where_its_transcript_has_it(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: type[Harness], dies: str) -> None:
    machine, jobs = Machine("desk", tmp_path / "desk" / "home", monkeypatch), tmp_path / "jobs"
    callers = tmp_path / "callers" / ".claude"  # whose registry still lists a killed session under the pid that the first process gets
    (callers / "sessions").mkdir(parents=True)
    pid = os.getpid() + 1
    (callers / "sessions" / f"{pid}.json").write_text(json.dumps({"pid": pid, "sessionId": "another", "status": "idle"}))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(callers))
    machine.sits()
    monkeypatch.setenv("JOB_STATE_DIR", str(jobs))
    process = machine.start(kind)
    process.turn()
    process.say("wait for build")
    address = process.calls(lambda: print(base_harness.address())).strip()
    session, now = base_harness.by_context(process.context)["id"], time.time()
    make_meta(jobs / "build", job_id="j-1", session=session, started=mailbox.iso(now - 9), agent=json.loads(address))
    (jobs / "build/status").write_text(status := f"exit=3 ended={mailbox.iso(now)} secs=9\n")
    process.calls(lambda: script("session-message").mark_shown(jobs / "build", address, "j-1", False))
    if dies == "after it":
        at = tmp_path / "pi.jsonl" if kind is Pi else process.transcript()
        lines(at, {"stdout": f"done build  {status}"})
        if kind is Pi:
            process.about["transcript"] = str(at)
        process.ends_turn()
    process.killed()
    again = machine.start(kind)
    again.resume(process.context)
    if again.say("continue").refused:  # agy tells no hook of a resume
        again.say("continue")
    waits = [m["id"] for _, m in mailbox.list_messages(mailbox.mailboxes_for(session))]
    assert waits == ([] if dies == "after it" else ["j-1"])


# ---- what one session has to do with another --------------------------------------


ANSWER_WAITS = "An answer waits until this session's next turn; `sessions tell --answer-wakes` has it start one.\n"


def tells(sender: Harness, text: str, **to: object) -> str:
    return sender.calls(lambda: sessions.tell(**to), text)


def test_a_message_to_a_session_that_ended_waits_for_the_process_that_resumes_it_and_says_whose_it_is(here: Machine) -> None:
    board, pi = here.start(Claude), here.start(Pi)
    board.turn()
    pi.turn()
    pi.killed()
    code, mine = one(pi.context)["code"], one(board.context)["code"]
    assert tells(board, "merged", to=(code,)) == f"{code} has ended, and finds it when it is resumed\n{ANSWER_WAITS}"
    again = here.start(Pi, pi.context)
    assert re.fullmatch(rf'\w+  {mine} to {code}  \d+ B  0 min old  "merged"\n', again.calls(lambda: sessions.inbox()))
    opened = again.calls(lambda: sessions.inbox(again.calls(lambda: sessions.inbox()).split()[0]))
    assert re.match(rf"{re.escape(mailbox.NOT_TYPED)}\n\[mx-mail:\S+\]\n\n\[{mine} to {code}\] \(sent ", opened) and opened.endswith(f') "merged"\n\n(To answer: `sessions tell --to {mine}`, with the message on stdin.)\n')
    assert again.calls(lambda: sessions.inbox()) == "Nothing waits in the mailbox.\n"
    with pytest.raises(SystemExit, match="no unread message k7m4: `sessions inbox` lists what waits"):
        again.calls(lambda: sessions.inbox("k7m4"))
    board.killed()
    tells(again, "thanks", to=(mine,))
    assert f', from {code} to {mine}: "thanks"' in here.start(Claude, board.context, ago=-1).say("go on").told


@pytest.mark.parametrize("written", [True, False], ids=["and has it", "and dies before it is in the transcript"])
@pytest.mark.parametrize("kind", [Claude, Agy])
def test_a_message_starts_no_turn_and_the_session_opens_it_when_it_chooses(here: Machine, monkeypatch: pytest.MonkeyPatch, kind: type[Harness], written: bool) -> None:
    board, other = here.start(Claude), here.start(kind)
    board.turn()
    other.turn()
    monkeypatch.setattr(operation_send, "wake_session", lambda *_, **__: pytest.fail("nobody asked to wake it"))
    code = one(other.context)["code"]
    assert "is told of it at its next turn" in tells(board, f"merged {'x' * 80} all of it", to=(code,))
    told = other.say("go on").told
    [short] = re.findall(r"- (\w+), from ", told)
    assert "all of it" not in told
    opened = other.calls(lambda: sessions.inbox(short))
    assert "all of it" in opened
    assert other.calls(lambda: sessions.inbox()) == "Nothing waits in the mailbox.\n"
    if written:
        lines(other.transcript(), {"stdout": opened})
    other.killed()
    assert (here.start(kind, other.context).calls(lambda: sessions.inbox()) == "Nothing waits in the mailbox.\n") == written


def test_a_letter_opened_in_pi_stays_read_once_that_ends_though_the_session_began_in_claude(here: Machine) -> None:
    board, first = here.start(Claude), here.start(Claude)
    for each in (board, first):
        each.turn()
    pi = here.start(Pi)
    pi.picks_up(first.context)
    pi.turn()
    tells(board, "merged", to=(one(pi.context)["code"],))
    assert "merged" in pi.calls(lambda: sessions.inbox(all=True))
    pi.killed()
    assert here.start(Pi, pi.context).calls(lambda: sessions.inbox()) == "Nothing waits in the mailbox.\n"


@pytest.mark.parametrize("apart", [False, True], ids=["on one machine", "on two"])
@pytest.mark.parametrize("flags, wakes", [({"answer_wakes": True}, True), ({}, False)], ids=["flag", "no flag"])
def test_an_answer_by_the_line_a_question_ends_in_wakes_who_asked_where_they_wanted_it(
        machine: Callable[[str], Machine], monkeypatch: pytest.MonkeyPatch, kind: type[Harness], apart: bool, flags: dict, wakes: bool) -> None:
    woken: list[str] = []
    monkeypatch.setattr(operation_send, "wake_session", lambda session, *_, **__: woken.append(session) or (True, ""))
    monkeypatch.setattr(operation_send, "kept_from", lambda _: "")
    desk = machine("desk")
    lamp = machine("lamp") if apart else desk

    def cross(at: Machine, peer: str, session: str) -> None:
        """What waits here for the session reaches the machine that has it."""
        [(_, sent)] = mailbox.list_messages([base_harness.state() / "links/out" / session])
        at.sits()
        crossing.Side(peer, lambda to, _: woken.append(to)).put({"session": session, "message": crossing.from_here(sent)})

    other = lamp.start(Claude)
    other.turn()
    answerer = one(other.context)
    asker = desk.start(kind)
    asker.turn()
    asks = one(asker.context)
    if apart:
        desk.pulls(lamp)
    assert ("--answer-wakes" in tells(asker, "which port?", to=(answerer["code"],), **flags)) != wakes, "the flag is named where it was left out"
    if apart:
        cross(lamp, "max@desk", answerer["id"])
        lamp.pulls(desk)
    assert woken == [], "the question itself wakes nobody"
    [line] = re.findall(r"\(To answer: `sessions (.*)`, with the message on stdin", other.calls(lambda: sessions.inbox(all=True)))
    other.calls(lambda: sessions.app.cli(args=shlex.split(line)), "8080")
    if apart:
        cross(desk, "max@lamp", asks["id"])
    assert woken == [asks["id"]] * wakes
    assert [msg["body"].partition("\n")[0] for _, msg in mailbox.list_messages([mailbox.mail_dir(asks["id"])])] == ['"8080"']


def test_a_message_to_several_reaches_all_or_none_and_names_who_is_nobody(here: Machine, tmp_path: Path) -> None:
    board, docs, pi = here.start(Claude), here.start(Claude), here.start(Pi)
    for each in (board, docs, pi):
        each.turn()
    codes = [one(each.context)["code"] for each in (docs, pi)]
    waits = lambda: [(msg["to"], msg["body"].partition("\n")[0]) for each in (docs, pi) for _, msg in mailbox.list_messages(mailbox.mailboxes_for("", each.context))]
    with pytest.raises(SystemExit, match="^no session is zoo\nno session is moon\nso none of those named was given anything$"):
        tells(board, "merged", to=(codes[0], "zoo", "moon", codes[1]))
    assert waits() == []
    (taken := mailbox.mail_dir(one(pi.context)["id"])).parent.mkdir(parents=True, exist_ok=True)
    taken.write_text("a file where the second mailbox would be")
    (report := tmp_path / "report.csv").write_text("loss")
    with pytest.raises(SystemExit, match="^nobody was given the message: "):
        tells(board, "merged", to=tuple(codes), attach=(report,))
    taken.unlink()
    assert (waits(), list(mailbox.files_root().glob("*"))) == ([], [])
    assert len(tells(board, "merged", to=(*codes, one(docs.context)["id"])).splitlines()) == 2 + 1, "one named twice has it once"
    assert waits() == [(codes, '"merged"')] * 2


def test_a_message_that_is_too_long_is_refused_and_what_is_attached_reaches_the_session_wherever_it_is(
        machine: Callable[[str], Machine], monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    lamp, desk = machine("lamp"), machine("desk")
    pi = lamp.start(Pi)
    pi.turn()
    session = one(pi.context)
    board = desk.start(Claude)
    board.turn()
    desk.pulls(lamp)
    (report := tmp_path / "report.bin").write_bytes(bytes(range(256)))
    (tmp_path / "other").mkdir()
    (twin := tmp_path / "other/report.bin").write_text("x")
    to = {"to": (session["code"],)}
    for text, attach, why in (("x" * 9000, (), "put it in a file, and send a short one with `--attach FILE`"), ("see", (tmp_path / "gone",), "cannot attach .*gone: No such file"),
                              ("see", (report, twin), "two attached files are called report.bin")):
        with pytest.raises(SystemExit, match=why):
            tells(board, text, **to, attach=attach)
    monkeypatch.setattr(operation_send, "FILES_MOST", 300)
    tells(board, "see", **to, attach=(report,))
    [(_, sent)] = mailbox.list_messages([base_harness.state() / "links/out" / session["id"]])
    report.unlink()
    lamp.sits()
    crossing.Side("max@desk", lambda *_: None).put({"session": session["id"], "message": crossing.from_here(sent)})
    [place] = re.findall(r"Attached: `(.*)`", pi.calls(lambda: sessions.inbox(all=True)))
    assert Path(place).expanduser().read_bytes() == bytes(range(256))
    monkeypatch.setattr(operation_send, "FILES_MOST", 200)
    with pytest.raises(SystemExit, match="have 256 bytes, and at most 200 go with a message"):
        pi.calls(lambda: sessions.tell(to=(session["code"],), attach=(Path(place).expanduser(),)), "see")


def test_a_message_that_is_to_wake_a_session_that_ended_starts_the_one_that_has_a_command_for_it(here: Machine, monkeypatch: pytest.MonkeyPatch) -> None:
    board, pi = here.start(Claude), here.start(Pi)
    board.turn()
    pi.about["start"] = ["hv", "start"]
    pi.turn()
    pi.killed()
    ran: list[list[str]] = []
    exits = 0
    monkeypatch.setattr(operation_send, "subprocess", SimpleNamespace(DEVNULL=None, run=lambda argv, **_: ran.append(argv) or SimpleNamespace(returncode=exits)))
    code = one(pi.context)["code"]
    assert "when it is resumed" in tells(board, "merged", to=(code,)) and ran == []
    assert (tells(board, "needs you", to=(code,), wake=True), ran) == (f"{code} was started on it\n{ANSWER_WAITS}", [["hv", "start"]])
    exits = 3
    other = one(board.context)["code"]
    monkeypatch.setattr(operation_send, "wake_session", lambda *_, **__: (False, "it is busy"))
    with pytest.raises(SystemExit, match=f"^{code} has ended, did not wake, and finds the message when it is resumed: hv start exited 3\ndid not wake {other}, which has it at its next step or prompt: it is busy$"):
        tells(board, "needs you", to=(code, other), wake=True)


@pytest.mark.parametrize("wake", [False, True])
def test_a_message_to_a_session_on_another_machine_goes_to_its_mailbox_there(machine: Callable[[str], Machine], monkeypatch: pytest.MonkeyPatch, wake: bool) -> None:
    lamp, desk, links = machine("lamp"), machine("desk"), []
    pi = lamp.start(Pi)
    pi.turn()
    session = one(pi.context)
    board = desk.start(Claude)
    board.turn()
    desk.pulls(lamp)
    monkeypatch.setattr(crossing, "started", lambda *args: links.append(args))
    assert tells(board, "merged", to=(session["code"],), wake=wake) == f"on its way to {session['code']}, which is on max@lamp{'; whether it wakes there is not known here' * wake}\n{ANSWER_WAITS}"
    assert links == [("keep", "max@lamp")]
    [(_, waits)] = mailbox.list_messages([base_harness.state() / "links/out" / session["id"]])
    assert (waits["body"].partition("\n")[0], waits["wake"], waits.get("letter", False)) == ('"merged"', wake, not wake)
    assert not mailbox.mail_dir(session["id"]).exists(), "no session here has it"


def test_a_start_hears_of_the_record_as_the_first_prompt_begins_it(here: Machine, kind: type[Harness], monkeypatch: pytest.MonkeyPatch) -> None:
    started, waits, select = here.start(kind), threading.Event(), operation_send.select.select
    base_harness.starts(started.pid, "board", "")
    assert base_harness.first_prompted(started.pid, 0) is None
    monkeypatch.setattr(operation_send, "select", SimpleNamespace(select=lambda *args: waits.set() or select(*args)))
    with ThreadPoolExecutor(1) as pool:
        heard = pool.submit(base_harness.first_prompted, started.pid, 600)
        assert waits.wait(60), "it waits for the prompt"
        started.say()
        assert heard.result(60)["id"] == one("board")["id"]
    assert one("board")["state"] != "ended", "so that a message finds it running"


def test_a_start_waits_no_longer_than_it_says_however_much_goes_on_beside_it(here: Machine, monkeypatch: pytest.MonkeyPatch) -> None:
    started, now = here.start(Claude), [100.0]

    def select(*_: object) -> tuple[list[int], list, list]:
        now[0] += 4
        return [1], [], []
    monkeypatch.setattr(operation_send, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(operation_send, "select", SimpleNamespace(select=select))
    assert base_harness.first_prompted(started.pid, 15) is None
    assert 115 <= now[0] < 120


def test_a_start_hears_of_no_record_where_the_session_has_ended(here: Machine) -> None:
    ended = here.start(Claude)
    ended.killed()
    assert base_harness.first_prompted(ended.pid, 600) is None


def test_a_session_is_found_by_the_name_it_was_started_with_whatever_its_work_is_called_later(here: Machine, kind: type[Harness]) -> None:
    started = here.start(kind)
    base_harness.starts(started.pid, "Trial from laptop", "")
    started.say()
    assert one("trial from laptop")["contexts"][0]["id"] == started.context, "before its first turn ends"
    started.titles(started.context, "Mend the lamp")
    started.ends_turn()
    assert one("trial from laptop")["id"] == one("mend the lamp")["id"]


def test_a_session_started_to_pick_up_a_handoff_answers_to_the_name_it_was_given(here: Machine, kind: type[Harness]) -> None:
    wrote = here.start(kind)
    wrote.turn()
    wrote.killed()
    started = here.start(kind)
    base_harness.starts(started.pid, "board", "")
    started.named("noted")
    started.turn()
    started.picks_up(wrote.context)
    assert (one("board")["id"], one("board")["names"]) == (one(wrote.context)["id"], ["board"]), "and not to the title of what it did before"


def test_a_record_names_the_session_that_started_its_own_and_a_later_process_of_that_number_has_none(here: Machine, kind: type[Harness]) -> None:
    by, started = here.start(Claude), here.start(kind)
    by.turn()
    base_harness.starts(started.pid, "board", one(by.context)["id"])
    started.turn()
    assert one(started.context)["started_by"] == one(by.context)["id"]
    base_harness.starts(started.pid, "board", one(by.context)["id"])
    started.killed()
    here.pids = count(started.pid)
    later = here.start(kind, ago=5)
    later.turn()
    assert (later.pid, one(later.context)["started_by"]) == (started.pid, "")
