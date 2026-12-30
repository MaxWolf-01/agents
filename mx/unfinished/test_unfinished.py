"""What `unfinished` promises of a piece of work, a state, a damaged database and a copy, by calls. What takes a process that dies, a disk that is
cut, a filter that hangs or the watch is in test_unfinished_full_path.py. Run: pytest test_unfinished.py"""

import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule, run_state_machine_as_test

import unfinished as module
from cut_checks import zeroed
from unfinished import CutOff, States, Unfinished, Work, main, state_main

NOON = 1_800_000_000.0


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Callable[[float], None]:
    """Sets the module's clock, which stands still."""
    def at(seconds: float) -> None:
        monkeypatch.setenv("UNFINISHED_NOW", str(NOON + seconds))
    at(0)
    return at


@pytest.fixture(autouse=True)
def nothing_forced(monkeypatch: pytest.MonkeyPatch) -> None:
    """No call here waits for a disk: what a power cut leaves is test_unfinished_full_path.py's."""
    durable = module.connected
    monkeypatch.setattr(module, "connected", lambda *args: (db := durable(*args), db.execute("PRAGMA synchronous = OFF"))[0])
    monkeypatch.setattr(module, "on_disk", lambda at: None)


@pytest.fixture
def unfinished(tmp_path: Path, clock: Callable, monkeypatch: pytest.MonkeyPatch) -> Unfinished:
    monkeypatch.setenv("UNFINISHED_DIR", str(tmp_path / "unfinished"))
    monkeypatch.delenv("UNFINISHED_WORK", raising=False)
    return Unfinished()


@pytest.fixture
def states(unfinished: Unfinished) -> States:
    return States()


def stand(unfinished: Unfinished) -> dict[str, str]:
    return {work["name"]: work["stands"] for work in unfinished.all()}


# --- a piece of work


def test_a_name_is_taken_once_and_stays_known_after_its_work_has_ended(unfinished: Unfinished) -> None:
    assert unfinished.put("job:a", {"n": 1}) and not unfinished.put("job:a", {"n": 2})
    assert unfinished.end("job:a") and not unfinished.end("job:a") and not unfinished.put("job:a")
    assert unfinished.show("job:a")["about"] == {"n": 1} and unfinished.all() == []


def test_a_finished_name_is_known_for_a_month(unfinished: Unfinished, clock: Callable) -> None:
    unfinished.put("job:a")
    unfinished.end("job:a")
    unfinished.put("job:waits")
    clock(29 * 86400)
    unfinished.copy_in_time()
    assert not unfinished.put("job:a")
    clock(31 * 86400)
    (unfinished.at / module.COPY).unlink()
    unfinished.copy_in_time()
    assert unfinished.put("job:a") and not unfinished.put("job:waits"), "what is unfinished is never forgotten"


@pytest.mark.parametrize("name", ["", "../up", "a b", "x" * 200])
def test_a_name_that_no_shell_takes_whole_is_refused(unfinished: Unfinished, name: str) -> None:
    with pytest.raises(ValueError, match="bad name"):
        unfinished.put(name)


def test_a_program_that_fails_is_tried_later_each_time_and_set_aside_after_five(unfinished: Unfinished, clock: Callable) -> None:
    unfinished.put("job:a", go=["prog"])
    at, waits = 0.0, []
    for _ in range(4):
        assert unfinished.go("job:a", lambda *_: (1, "no line")) == "put off"
        waits.append(unfinished.show("job:a")["due"] - NOON - at)
        at += waits[-1]
        clock(at)
        assert stand(unfinished) == {"job:a": "ready"}
    assert waits == [60, 300, 1800, 7200]
    assert unfinished.go("job:a", lambda *_: (1, "no line")) == "set aside" and unfinished.show("job:a")["why"] == "no line"
    assert unfinished.go("job:a", lambda *_: pytest.fail("ran")) == "set aside"
    assert unfinished.resume("job:a") and stand(unfinished) == {"job:a": "ready"}
    assert unfinished.go("job:a", lambda *_: (0, "")) == "ended" and unfinished.go("job:a") == "ended" and not unfinished.resume("job:a")


def test_a_program_that_says_not_now_is_tried_as_often_as_it_takes(unfinished: Unfinished, clock: Callable) -> None:
    unfinished.put("job:a", go=["prog"])
    at, waits = 0.0, []
    for _ in range(8):
        assert unfinished.go("job:a", lambda *_: (75, "pc is off")) == "put off"
        waits.append(unfinished.show("job:a")["due"] - NOON - at)
        at += waits[-1]
        clock(at)
    assert waits == [60, 300, 1800, *[7200] * 5]
    assert unfinished.go("job:a", lambda *_: (0, "")) == "ended"


def test_a_finished_step_starts_the_count_of_failures_anew(unfinished: Unfinished) -> None:
    unfinished.put("job:a", go=["prog"])
    for n in range(8):
        def stepped(work: dict, _: int, n: int = n) -> tuple[int, str]:
            Work(unfinished, work["name"]).step(f"part{n}", lambda: n)
            return 1, "then it failed"
        assert unfinished.go("job:a", stepped) == "put off"


def test_a_step_is_done_once_and_gives_the_same_again(unfinished: Unfinished) -> None:
    unfinished.put("job:a", {"n": 1})
    ran = []
    with unfinished.work("job:a") as work:
        for _ in range(3):
            assert work.step("one", lambda: ran.append(1) or "gave") == "gave"
        assert work.about == {"n": 1}
        work.end()
    assert ran == [1]
    with unfinished.work("job:a") as work:
        assert work is None, "it has ended"


def test_a_step_that_failed_can_be_done_again(unfinished: Unfinished) -> None:
    unfinished.put("job:a")
    with unfinished.work("job:a") as work:
        with pytest.raises(OSError, match="offline"):
            work.step("one", lambda: (_ for _ in ()).throw(OSError("offline")))
        assert work.step("one", lambda: "gave") == "gave"


def test_a_step_that_was_cut_off_is_asked_about_and_never_guessed(unfinished: Unfinished, tmp_path: Path) -> None:
    unfinished.put("job:a", go=["prog"])
    work = Work(unfinished, "job:a")
    assert work.begin("one") == (False, None)
    with pytest.raises(CutOff):
        work.step("one", lambda: pytest.fail("ran"))
    assert unfinished.go("job:a", lambda *_: (3, "")) == "set aside" and "`one` was cut off" in unfinished.show("job:a")["why"]
    (tmp_path / "log").write_text("said")
    assert work.step("one", lambda: pytest.fail("ran"), seen=lambda: "it happened", files=[tmp_path / "log"]) == "it happened"
    work.begin("two")
    assert work.step("two", lambda: "ran", seen=lambda: None, again=False) == "ran", "it is known not to have happened"
    work.begin("three", again=True)
    assert work.step("three", lambda: "ran again", again=True) == "ran again"
    work.begin("four")
    assert unfinished.resume("job:a", cut=True) and work.step("four", lambda: "by the user's word") == "by the user's word"


def test_a_step_whose_command_was_killed_counts_as_cut_off(unfinished: Unfinished) -> None:
    def killed() -> None:
        raise CutOff("one")
    unfinished.put("job:a")
    with unfinished.work("job:a") as work:
        for _ in range(2):
            with pytest.raises(CutOff):
                work.step("one", killed)


def test_work_that_somebody_holds_is_nobody_elses(unfinished: Unfinished, monkeypatch: pytest.MonkeyPatch) -> None:
    unfinished.put("job:a", go=["prog"])
    with unfinished.work("job:a"):
        assert stand(unfinished) == {"job:a": "running"} and unfinished.go("job:a") == "running"
        with unfinished.work("job:a") as second:
            assert second is None
        monkeypatch.setenv("UNFINISHED_WORK", "job:a")  # as in the program that `go` runs
        with unfinished.work("job:a") as own:
            assert own.about is None
    assert stand(unfinished) == {"job:a": "ready"}


def test_only_work_that_is_set_aside_is_resumed(unfinished: Unfinished, said: Callable) -> None:
    unfinished.put("job:later", go=["prog"], due=NOON + 60)
    unfinished.put("mail:a")
    for name in ("job:later", "mail:a", "none"):
        with pytest.raises(SystemExit, match=f"nothing named {name} is set aside here"):
            main(["resume", name])
    assert stand(unfinished) == {"job:later": "due", "mail:a": "message"}
    zeroed(unfinished.store.number_file(), 0)
    [notice] = unfinished.all("unfinished-work:damaged-")
    assert not unfinished.resume(notice["name"]) and module.ways_on(notice) == "`unfinished end unfinished-work:damaged-1` ends it."


def test_a_message_has_nothing_to_go_on_with(unfinished: Unfinished) -> None:
    unfinished.put("mail:a")
    assert unfinished.go("mail:a", lambda *_: pytest.fail("ran")) == "message" and unfinished.show("mail:a")["fails"] == 0


def test_a_holder_that_died_counts_as_a_failure(unfinished: Unfinished) -> None:
    unfinished.put("job:a", go=["prog"])
    for _ in range(4):
        with pytest.raises(KeyboardInterrupt):
            unfinished.go("job:a", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
        assert stand(unfinished) == {"job:a": "cut off"}
    with pytest.raises(KeyboardInterrupt):
        unfinished.go("job:a", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    assert unfinished.go("job:a", lambda *_: pytest.fail("ran")) == "set aside"


def test_work_that_ends_while_its_program_runs_has_ended(unfinished: Unfinished) -> None:
    unfinished.put("job:a", go=["prog"])
    assert unfinished.go("job:a", lambda *_: (unfinished.end("job:a"), (1, "failed after"))[1]) == "ended"


# --- what the watch does next

WORK = {"go": ["prog"], "by": None, "due": None}


def test_the_watch_starts_what_can_go_on_and_wakes_for_the_rest(clock: Callable) -> None:
    works = [{**WORK, "name": "ready", "stands": "ready"}, {**WORK, "name": "cut", "stands": "cut off"}, {**WORK, "name": "due", "stands": "due", "due": NOON + 60},
             {**WORK, "name": "message", "stands": "message", "go": []}, {**WORK, "name": "aside", "stands": "set aside"},
             {**WORK, "name": "mine", "stands": "running"}, {**WORK, "name": "rests", "stands": "ready"},
             {**WORK, "name": "another's", "stands": "running", "by": {"pid": 7, "born": "x"}}]
    said = module.next_of(works, {"mine": 5}, {"rests": NOON + 10}, lambda by: True)
    assert (said.start, sorted(said.wake), said.ends) == (["ready", "cut"], [NOON + 10, NOON + 60], [5, 7])


def test_the_watch_looks_again_where_nothing_tells_of_an_end(clock: Callable) -> None:
    left_behind = {**WORK, "name": "a", "stands": "running"}
    died = {**WORK, "name": "b", "stands": "running", "by": {"pid": 7, "born": "x"}}
    assert module.next_of([left_behind, died], {}, {}, lambda by: False) == ([], [NOON + module.RECHECK], [])


def test_the_watch_runs_eight_at_once() -> None:
    works = [{**WORK, "name": str(n), "stands": "ready"} for n in range(20)]
    assert len(module.next_of(works, {"x": 1, "y": 2}, {}, lambda by: True).start) == 6
    assert module.next_of(works, {str(100 + n): n for n in range(8)}, {}, lambda by: True).start == []


# --- a state


def test_a_state_changed_by_many_at_once_loses_no_change(states: States) -> None:
    each = [threading.Thread(target=lambda: [States().change("n", lambda old: (old or 0) + 1) for _ in range(10)]) for _ in range(6)]
    for one in each:
        one.start()
    for one in each:
        one.join()
    assert states.show("n") == 60


def test_who_changes_a_state_slowly_holds_nobody_up_and_changes_what_they_left(states: States) -> None:
    met = []

    def slow(old: int | None) -> int:
        met.append(old)
        if len(met) == 1:  # meanwhile, in one thread: whatever waited for this would wait for ever
            assert States().change("n", lambda _: 10) == 10 and Unfinished().put("job:other") and States().change("other", lambda _: 1) == 1
        return (old or 0) + 1
    assert states.change("n", slow) == 11 and met == [None, 10]


def test_a_change_that_fails_leaves_the_state(states: States) -> None:
    states.change("n", lambda _: {"a": 1})
    with pytest.raises(ZeroDivisionError):
        states.change("n", lambda _: 1 / 0)
    assert states.show("n") == {"a": 1} and states.show("none") is None


# --- a copy


def test_a_copy_holds_what_was_there_and_is_made_again_only_where_something_changed(unfinished: Unfinished, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    unfinished.put("job:a", {"n": 1})
    assert unfinished.copy_in_time() == [] and module.set_aside(unfinished.at / module.COPY) == []
    unfinished.put("job:b")
    [due] = unfinished.copy_in_time()
    assert due == (unfinished.at / module.COPY).stat().st_ctime + 600
    monkeypatch.setattr(module, "COPY_EVERY", -1)
    assert unfinished.copy_in_time() == []
    shutil.copy(unfinished.at / module.COPY, tmp_path / "elsewhere.db")
    assert unfinished.store.copy(tmp_path / "given.db") == tmp_path / "given.db"
    for copy in ("elsewhere.db", "given.db"):
        (tmp_path / copy[:4] / "1").mkdir(parents=True)
        shutil.move(tmp_path / copy, tmp_path / copy[:4] / "1/unfinished.db")
        assert set(stand(Unfinished(tmp_path / copy[:4]))) == {"job:a", "job:b"}


def test_what_is_set_aside_is_read_as_it_stands_or_from_a_copy(unfinished: Unfinished) -> None:
    unfinished.put("job:a", go=["prog"])
    Work(unfinished, "job:a").begin("one")
    unfinished.go("job:a", lambda *_: (1, ""))
    unfinished.put("job:b", go=["prog"])
    unfinished.store.copy()
    assert [[work["name"] for work in module.set_aside(at)] for at in (unfinished.at / module.COPY, unfinished.at)] == [["job:a"]] * 2
    assert module.set_aside(unfinished.at / "none.db") == []


# --- a damaged database


def filled(unfinished: Unfinished, n: int = 60) -> dict[str, dict]:
    """Messages, work and a state, each of a length of its own."""
    for one in range(n):
        unfinished.put(f"mail:{one}", {"body": "x" * (one * 37 % 900)})
    States(unfinished.at).change("numbers", lambda _: {"highest": 7})
    return {name: unfinished.show(name) for name in (f"mail:{one}" for one in range(n))}


def there(unfinished: Unfinished, was: dict[str, dict]) -> set[str]:
    """Those of the records that are as they were; each other one is gone, and none is another than it was."""
    now = {name: unfinished.show(name) for name in was}
    assert all(one in (None, was[name]) for name, one in now.items())
    return {name for name, one in now.items() if one}


def test_whatever_block_is_damaged_nothing_older_than_the_copy_is_lost(unfinished: Unfinished, capsys: pytest.CaptureFixture) -> None:
    was = filled(unfinished)
    unfinished.store.copy()
    unfinished.put("mail:late", {"body": "y"})
    file = unfinished.store.number_file()
    whole, late, said = file.read_bytes(), 0, 0
    for block in range(len(whole) // 4096):
        shutil.rmtree(unfinished.at / "2", ignore_errors=True)
        file.write_bytes(whole)
        zeroed(file, block)
        assert there(unfinished, was) == set(was) and States(unfinished.at).show("numbers") == {"highest": 7}, f"block {block}"
        late += unfinished.show("mail:late") is not None
        assert unfinished.put(f"new:{block}"), "it goes on"
        noticed = [work for work in unfinished.all("unfinished-work:damaged-")]
        said += bool(noticed)
        if noticed:
            assert noticed[0]["stands"] == "set aside" and str(unfinished.at / "1") in noticed[0]["why"]
            assert "the database of unfinished work was damaged" in capsys.readouterr().err
    assert said == len(whole) // 4096
    assert late > len(whole) // 4096 / 2, "what was written after the copy is read from what is whole"


@settings(max_examples=60, deadline=None)
@given(st.data())
def test_a_few_changed_bytes_never_make_a_record_another(tmp_path_factory: pytest.TempPathFactory, data: st.DataObject) -> None:
    unfinished = Unfinished(tmp_path_factory.mktemp("unfinished") / "unfinished")
    was = filled(unfinished, 12)
    unfinished.store.copy()
    file = unfinished.store.number_file()
    raw = bytearray(file.read_bytes())
    for at in data.draw(st.lists(st.integers(0, len(raw) - 1), min_size=1, max_size=5)):
        raw[at] ^= data.draw(st.integers(1, 255))
    file.write_bytes(raw)
    assert there(unfinished, was) == set(was) and States(unfinished.at).show("numbers") == {"highest": 7}


@pytest.mark.parametrize(("at", "bits"), [(16, 16), (18, 16), (19, 16), (47, 16), (59, 3)], ids=["page size", "write version", "read version", "schema format", "encoding"])
def test_a_header_that_says_something_else_is_noticed(unfinished: Unfinished, at: int, bits: int) -> None:
    was = filled(unfinished, 12)
    unfinished.store.copy()
    raw = bytearray(unfinished.store.number_file().read_bytes())
    raw[at] ^= bits
    unfinished.store.number_file().write_bytes(raw)
    assert there(unfinished, was) == set(was) and unfinished.put("mail:new") and unfinished.all("unfinished-work:damaged-")


@pytest.mark.parametrize(("was", "now"), [(b"workmail:first", b"workmail:worst"), (b"workmail:first", b"wormmail:first")], ids=["name", "kind"])
@pytest.mark.parametrize("ask", [lambda unfinished: not unfinished.put("mail:first"), lambda unfinished: unfinished.all("mail:"), lambda unfinished: unfinished.find("first")],
                         ids=["put", "list", "show"])
def test_a_damaged_record_is_not_taken_for_one_that_never_was(unfinished: Unfinished, was: bytes, now: bytes, ask: Callable) -> None:
    unfinished.put("mail:first")
    unfinished.store.copy()
    file = unfinished.store.number_file()
    raw = file.read_bytes()
    assert raw.count(was) == 1
    file.write_bytes(raw.replace(was, now))
    assert ask(unfinished)


def test_a_copy_that_was_killed_is_cleared_away_by_the_next(unfinished: Unfinished) -> None:
    unfinished.put("mail:a")
    for pid in (os.getpid(), 4194305):  # the second above the kernel's highest
        (unfinished.at / f".copy.db-{pid}-x").touch()
    unfinished.store.copy()
    assert [one.name for one in unfinished.at.glob(".copy.db-*")] == [f".copy.db-{os.getpid()}-x"], "another's that is still being made stays"


def test_a_record_that_is_there_twice_is_damage_and_is_one_again(unfinished: Unfinished) -> None:
    unfinished.put("job:a", go=["prog"])
    unfinished.store.using(lambda db: db.execute(f"INSERT INTO records({module.ROW}) SELECT {module.ROW} FROM records"), alone=True)
    assert unfinished.end("job:a") and unfinished.all("job:") == [] and unfinished.all("unfinished-work:")


def test_damage_that_the_error_itself_cannot_be_read_for_is_noticed(unfinished: Unfinished) -> None:
    was = filled(unfinished, 12)
    unfinished.store.copy()
    raw = bytearray(unfinished.store.number_file().read_bytes())
    raw[raw.index(b"CREATE TABLE records") + 3] ^= 128  # SQLite's message quotes it
    unfinished.store.number_file().write_bytes(raw)
    assert there(unfinished, was) == set(was)
    [said] = unfinished.all("unfinished-work:damaged-")
    assert "codec can't decode" in said["why"]


def test_without_a_copy_what_can_be_read_is_saved(unfinished: Unfinished) -> None:
    was = filled(unfinished)
    file = unfinished.store.number_file()
    zeroed(file, file.stat().st_size // 4096 // 2)
    left = there(unfinished, was)
    assert len(was) * 0.7 < len(left) <= len(was)
    [said] = unfinished.all("unfinished-work:damaged-")
    assert "of which there was none" in said["why"]


def test_a_database_that_is_gone_comes_back_from_the_copy(unfinished: Unfinished) -> None:
    was = filled(unfinished, 5)
    unfinished.store.copy()
    unfinished.store.number_file().unlink()
    assert there(unfinished, was) == set(was)


def test_work_that_only_the_copy_has_waits_for_a_word_since_it_may_have_gone_on(unfinished: Unfinished) -> None:
    unfinished.put("job:a", go=["prog"])
    unfinished.put("mail:a")
    unfinished.put("job:ended", go=["prog"])
    unfinished.end("job:ended")
    unfinished.store.copy()
    unfinished.go("job:a", lambda *_: (0, ""))
    zeroed(unfinished.store.number_file(), 0)
    assert stand(unfinished) == {"job:a": "set aside", "mail:a": "message", "unfinished-work:damaged-1": "set aside"}
    assert unfinished.resume("job:a") and stand(unfinished)["job:a"] == "ready"


def test_a_damaged_database_never_takes_the_place_of_the_copy(unfinished: Unfinished) -> None:
    was = filled(unfinished)
    unfinished.store.copy()
    file = unfinished.store.number_file()
    zeroed(file, file.stat().st_size // 4096 // 2)
    unfinished.store.copy()
    shutil.rmtree(unfinished.at / "2")
    shutil.rmtree(unfinished.at / "1")
    (unfinished.at / "1").mkdir()
    shutil.copy(unfinished.at / module.COPY, unfinished.at / "1/unfinished.db")
    assert there(unfinished, was) == set(was)


def test_two_that_find_the_damage_at_once_replace_the_database_once(unfinished: Unfinished, monkeypatch: pytest.MonkeyPatch) -> None:
    unfinished.put("mail:a")
    unfinished.store.copy()
    zeroed(unfinished.store.number_file(), 0)
    opened, both, first = module.connected, threading.Barrier(2, timeout=60), threading.local()

    def together(*how: object) -> sqlite3.Connection:
        if not hasattr(first, "is_past"):
            first.is_past = True
            both.wait()
        return opened(*how)
    monkeypatch.setattr(module, "connected", together)
    gave = []
    each = [threading.Thread(target=lambda: gave.append(unfinished.show("mail:a"))) for _ in range(2)]
    for one in each:
        one.start()
    for one in each:
        one.join()
    monkeypatch.setattr(module, "connected", opened)
    assert len(gave) == 2 and all(gave) and stand(unfinished) == {"mail:a": "message", "unfinished-work:damaged-1": "set aside"}


def test_only_the_last_damaged_one_is_left_beside(unfinished: Unfinished) -> None:
    for _ in range(3):
        unfinished.put("mail:a")
        zeroed(unfinished.store.number_file(), 0)
    unfinished.put("mail:a")
    left = [Path(work["why"].rpartition(" is in ")[2]).exists() for work in unfinished.all("unfinished-work:damaged-")]
    assert left[-1] and not any(left[:-1])


def test_a_full_disk_is_an_error_and_replaces_nothing(unfinished: Unfinished, monkeypatch: pytest.MonkeyPatch) -> None:
    unfinished.put("mail:a")
    opened = module.connected
    monkeypatch.setattr(module, "connected", lambda *how: (db := opened(*how), db.execute("PRAGMA max_page_count = 1"))[0])
    with pytest.raises(sqlite3.OperationalError, match="full"):
        unfinished.put("mail:b", "x" * 100_000)
    monkeypatch.setattr(module, "connected", opened)
    assert stand(unfinished) == {"mail:a": "message"}, "with no word of damage"


def test_a_disk_that_damages_whatever_it_is_given_is_an_error(unfinished: Unfinished, monkeypatch: pytest.MonkeyPatch) -> None:
    unfinished.put("mail:a")
    opened = module.connected

    def damaged(at: Path, *how: str) -> sqlite3.Connection:
        if at.parent.name.isdigit():
            zeroed(at, 0)
        return opened(at, *how)
    monkeypatch.setattr(module, "connected", damaged)
    with pytest.raises(sqlite3.DatabaseError):
        unfinished.show("mail:a")


# --- the command


def test_states_are_shown_and_changed_by_a_command_of_their_own_and_are_no_work(unfinished: Unfinished, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    def told(*args: str) -> object:
        assert state_main(list(args)) == 0
        return json.loads(capsys.readouterr().out)
    filters = lambda code, text: monkeypatch.setattr(module.subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, code, text))
    unfinished.put("starts:job")
    assert told("show") == {} and told("show", "starts") is None
    filters(0, "[1, 2]")
    assert told("change", "starts", "--", "a-filter") == [1, 2] == told("show", "starts") and told("show") == {"starts": [1, 2]}
    filters(4, "[3]")
    with pytest.raises(SystemExit) as left:
        state_main(["change", "starts", "--", "a-filter"])
    assert left.value.code == 4 and told("show", "starts") == [1, 2]
    filters(0, "1")
    with pytest.raises(SystemExit, match="mx-state: bad name 'a b'"):
        state_main(["change", "a b", "--", "a-filter"])
    with pytest.raises(SystemExit):
        state_main(["change", "starts"])
    assert "change takes a FILTER after `--`" in capsys.readouterr().err
    monkeypatch.setattr(module.subprocess, "run", lambda command, **_: (_ for _ in ()).throw(FileNotFoundError(2, "No such file", command[0])))
    with pytest.raises(SystemExit, match="mx-state: .*'a-filter'"):
        state_main(["change", "starts", "--", "a-filter"])
    assert told("show") == {"starts": [1, 2]} and [work["name"] for work in unfinished.find("starts")] == ["starts:job"]


@pytest.fixture
def said(unfinished: Unfinished, capsys: pytest.CaptureFixture) -> Callable[..., tuple[int, str]]:
    def run(*args: str) -> tuple[int, str]:
        code = main(list(args))
        return code, capsys.readouterr().out.rstrip("\n")
    return run


def test_one_command_finds_a_piece_of_work_by_a_part_of_its_name(unfinished: Unfinished, said: Callable) -> None:
    unfinished.put("job:build-api", {"tell": "rkft"}, ["job-end", "go"], NOON + 100_000)
    unfinished.put("job:docs", go=["job-end", "go"])
    code, text = said("show", "api")
    assert code == 0 and "job:build-api  due 20" in text and "job-end go job:build-api" in text and '"tell": "rkft"' in text and "`unfinished end job:build-api`" in text
    assert json.loads(said("show", "docs", "--json")[1])["name"] == "job:docs"
    code, text = said("show", "job:")
    assert code == 1 and "job:build-api" in text and "job:docs" in text
    assert [one["name"] for one in json.loads(said("show", "job:", "--json")[1])] == ["job:build-api", "job:docs"]
    assert said("show", "nothing") == (1, "")
    unfinished.end("job:docs")
    assert "job:docs  ended" in said("show", "docs")[1]


def test_the_command_of_a_step_gives_its_result_and_its_exit(unfinished: Unfinished, said: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    ends = lambda code, text: monkeypatch.setattr(module.subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, code, text))
    unfinished.put("job:a", go=["prog"])
    monkeypatch.setenv("UNFINISHED_WORK", "job:a")
    monkeypatch.setenv("UNFINISHED_FD", "0")
    ends(4, "")
    assert said("step", "job:a", "one", "--", "a-command") == (4, "") and unfinished.show("job:a")["steps"] == {}
    ends(0, "")
    assert said("step", "job:a", "one", "--", "a-command") == (0, "") and "ended" in unfinished.show("job:a")["steps"]["one"]


def test_a_change_wakes_the_watch(unfinished: Unfinished) -> None:
    os.mkfifo(unfinished.at / "poke")
    poked = os.open(unfinished.at / "poke", os.O_RDWR | os.O_NONBLOCK)
    unfinished.put("job:a")
    assert os.read(poked, 9) == b"."
    os.close(poked)


def test_a_whole_name_is_found_though_others_begin_with_it(unfinished: Unfinished, said: Callable) -> None:
    unfinished.put("job:a")
    unfinished.put("job:ab")
    assert said("show", "job:a")[1].startswith("job:a  message")


def test_the_steps_and_the_failures_of_a_piece_of_work_are_shown(unfinished: Unfinished, said: Callable) -> None:
    unfinished.put("job:a", go=["prog"])
    work = Work(unfinished, "job:a")
    work.step("one", lambda: "gave this")
    work.begin("two")
    unfinished.go("job:a", lambda *_: (1, "no line"))
    text = said("show", "a")[1]
    assert "set aside" in text and "finished, gave gave this" in text and "not finished" in text and "`unfinished resume job:a --cut` runs `two`" in text
    unfinished.resume("job:a", cut=True)
    for _ in range(5):
        unfinished.go("job:a", lambda *_: (1, "no line"))
    assert "`unfinished resume job:a` takes it up" in said("show", "a")[1]
    assert said("resume", "job:a") == (0, "") and stand(unfinished) == {"job:a": "ready"}
    work.begin("two")
    assert "one two…" in said("list")[1]


def test_the_list_says_where_nothing_goes_on_by_itself(unfinished: Unfinished, capsys: pytest.CaptureFixture) -> None:
    assert main(["list"]) == 0 and capsys.readouterr() == ("no unfinished work\n", "")
    unfinished.put("mail:a")
    main(["list"])
    assert capsys.readouterr().err == "", "a message waits for its receiver"
    unfinished.put("job:a", go=["prog"])
    main(["list", "job:"])
    assert "no `unfinished watch` runs here" in capsys.readouterr().err
    watch = unfinished.lock("watch")
    main(["list", "--json"])
    out, err = capsys.readouterr()
    assert err == "" and [work["name"] for work in json.loads(out)] == ["job:a", "mail:a"]
    os.close(watch)


def test_colours_are_for_a_terminal(unfinished: Unfinished, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    def coloured(terminal: bool, *args: str) -> bool:
        monkeypatch.setattr("sys.stdout.isatty", lambda: terminal, raising=False)
        main([*args])
        return "\033[" in capsys.readouterr().out
    monkeypatch.delenv("NO_COLOR", raising=False)
    unfinished.put("mail:a")
    for command in (["list"], ["show", "mail:a"]):
        assert [coloured(True, *command), coloured(False, *command), coloured(True, *command, "--plain")] == [True, False, False]
    monkeypatch.setenv("NO_COLOR", "1")
    assert not coloured(True, "list")


def test_the_commands_of_a_shell_do_as_the_calls_do(unfinished: Unfinished, said: Callable, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert said("put", "job:a", "--go", "prog 'a b'", "--about", '{"n": 1}', "--due", "60") == (0, "new")
    assert said("put", "job:a") == (0, "known")
    assert unfinished.show("job:a").items() >= {"go": ["prog", "a b"], "about": {"n": 1}, "due": NOON + 60}.items()
    assert said("put", "job:b", "--due", f"@{NOON:.0f}")[0] == 0 and unfinished.show("job:b")["due"] == NOON
    with pytest.raises(SystemExit, match="is not held here"):
        main(["step", "job:a", "one", "--begin"])
    monkeypatch.setenv("UNFINISHED_WORK", "job:a")
    assert said("step", "job:a", "one", "--begin") == (0, '{"finished": false, "gave": null}')
    assert said("step", "job:a", "one", "--begin")[0] == 97
    assert said("step", "job:a", "one", "--failed")[0] == 0
    assert said("step", "job:a", "one", "--begin")[0] == 0
    assert said("step", "job:a", "one", "--gave", "text") == (0, "")
    assert said("step", "job:a", "one") == (0, "text")
    assert said("end", "job:b")[0] == 0 and said("end", "job:b")[0] == 1
    assert said("go", "job:b") == (0, "job:b  ended")
    assert said("copy") == (0, str(unfinished.at / "copy.db")) and said("copy", str(tmp_path / "to.db")) == (0, str(tmp_path / "to.db"))
    with pytest.raises(SystemExit, match="bad name"):
        main(["put", "a b"])


class AgainstADictionary(RuleBasedStateMachine):
    """The store against the simplest one there is. After damage each record is as it was, or as the last copy had it."""

    NAMES = st.sampled_from([f"mail:{n}" for n in range(6)])

    def __init__(self) -> None:
        super().__init__()
        self.at = Path(tempfile.mkdtemp())
        self.unfinished, self.now, self.copied = Unfinished(self.at / "unfinished"), {}, {}

    def teardown(self) -> None:
        shutil.rmtree(self.at)

    @rule(name=NAMES, about=st.integers(0, 3000))
    def put(self, name: str, about: int) -> None:
        assert self.unfinished.put(name, "x" * about) is (name not in self.now)
        self.now.setdefault(name, (about, False))

    @rule(name=NAMES)
    def end(self, name: str) -> None:
        about, ended = self.now.get(name, (0, True))
        assert self.unfinished.end(name) is not ended
        if name in self.now:
            self.now[name] = (about, True)

    @rule()
    def change(self) -> None:
        self.now["n"] = self.now.get("n", 0) + 1
        assert States(self.unfinished.at).change("n", lambda old: (old or 0) + 1) == self.now["n"]

    @rule()
    def copy(self) -> None:
        self.unfinished.store.copy()
        self.copied = dict(self.now)

    @rule(where=st.floats(0, 1, exclude_max=True))
    def ruin(self, where: float) -> None:
        if not (file := self.unfinished.store.number_file()).exists():
            return
        zeroed(file, int(where * (file.stat().st_size // 4096)))
        notices = len(self.unfinished.all("unfinished-work:damaged-"))
        after = self.stands()
        for name in {*self.now, *after}:
            assert after.get(name) in (self.now.get(name), self.copied.get(name)), name
        if after != self.now:
            assert notices
        self.now = after
        self.copy()

    def stands(self) -> dict:
        works = {name: self.unfinished.show(name) for name in {*self.now, *self.copied} - {"n"}}
        count = States(self.unfinished.at).show("n")
        return {name: (len(work["about"]), bool(work["ended"])) for name, work in works.items() if work} | ({"n": count} if count else {})

    @invariant()
    def is_as_the_dictionary(self) -> None:
        assert self.stands() == self.now
        assert {work["name"] for work in self.unfinished.all("mail:")} == {name for name, how in self.now.items() if name != "n" and not how[1]}


@pytest.mark.usefixtures("unfinished")
def test_a_run_of_calls_keeps_what_a_dictionary_would() -> None:
    run_state_machine_as_test(AgainstADictionary, settings=settings(max_examples=40, stateful_step_count=25, deadline=None))
