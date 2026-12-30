"""What `keep` promises of a piece of work, a state, a damaged database and a copy, by calls. What takes a process that dies, a disk that is
cut, a filter that hangs or the watch is in test_keep_full_path.py. Run: pytest test_keep.py"""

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

import keep as module
from cut_checks import zeroed
from keep import CutOff, Keep, Work, main

NOON = 1_800_000_000.0


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Callable[[float], None]:
    """Sets the module's clock, which stands still."""
    def at(seconds: float) -> None:
        monkeypatch.setenv("KEEP_NOW", str(NOON + seconds))
    at(0)
    return at


@pytest.fixture(autouse=True)
def nothing_forced(monkeypatch: pytest.MonkeyPatch) -> None:
    """No call here waits for a disk: what a power cut leaves is test_keep_full_path.py's."""
    durable = module.connected
    monkeypatch.setattr(module, "connected", lambda *args: (db := durable(*args), db.execute("PRAGMA synchronous = OFF"))[0])
    monkeypatch.setattr(module, "on_disk", lambda at: None)


@pytest.fixture
def kept(tmp_path: Path, clock: Callable, monkeypatch: pytest.MonkeyPatch) -> Keep:
    monkeypatch.setenv("KEEP_DIR", str(tmp_path / "keep"))
    monkeypatch.delenv("KEEP_WORK", raising=False)
    return Keep()


def stand(kept: Keep) -> dict[str, str]:
    return {work["name"]: work["stands"] for work in kept.unfinished()}


# --- a piece of work


def test_a_name_is_taken_once_and_stays_known_after_its_work_has_ended(kept: Keep) -> None:
    assert kept.put("job:a", {"n": 1}) and not kept.put("job:a", {"n": 2})
    assert kept.done("job:a") and not kept.done("job:a") and not kept.put("job:a")
    assert kept.show("job:a")["about"] == {"n": 1} and kept.unfinished() == []


def test_a_finished_name_is_known_for_a_month(kept: Keep, clock: Callable) -> None:
    kept.put("job:a")
    kept.done("job:a")
    kept.put("job:waits")
    clock(29 * 86400)
    kept.copy_in_time()
    assert not kept.put("job:a")
    clock(31 * 86400)
    (kept.at / module.COPY).unlink()
    kept.copy_in_time()
    assert kept.put("job:a") and not kept.put("job:waits"), "what is unfinished is never forgotten"


@pytest.mark.parametrize("name", ["", "../up", "a b", "x" * 200])
def test_a_name_that_no_shell_takes_whole_is_refused(kept: Keep, name: str) -> None:
    with pytest.raises(ValueError, match="bad name"):
        kept.put(name)


def test_a_program_that_fails_is_tried_later_each_time_and_set_aside_after_five(kept: Keep, clock: Callable) -> None:
    kept.put("job:a", go=["prog"])
    at, waits = 0.0, []
    for _ in range(4):
        assert kept.go("job:a", lambda *_: (1, "no line")) == "put off"
        waits.append(kept.show("job:a")["due"] - NOON - at)
        at += waits[-1]
        clock(at)
        assert stand(kept) == {"job:a": "ready"}
    assert waits == [60, 300, 1800, 7200]
    assert kept.go("job:a", lambda *_: (1, "no line")) == "set aside" and kept.show("job:a")["why"] == "no line"
    assert kept.go("job:a", lambda *_: pytest.fail("ran")) == "set aside"
    assert kept.again("job:a") and stand(kept) == {"job:a": "ready"}
    assert kept.go("job:a", lambda *_: (0, "")) == "ended" and kept.go("job:a") == "ended" and not kept.again("job:a")


def test_a_program_that_says_not_now_is_tried_as_often_as_it_takes(kept: Keep, clock: Callable) -> None:
    kept.put("job:a", go=["prog"])
    at, waits = 0.0, []
    for _ in range(8):
        assert kept.go("job:a", lambda *_: (75, "pc is off")) == "put off"
        waits.append(kept.show("job:a")["due"] - NOON - at)
        at += waits[-1]
        clock(at)
    assert waits == [60, 300, 1800, *[7200] * 5]
    assert kept.go("job:a", lambda *_: (0, "")) == "ended"


def test_a_finished_step_starts_the_count_of_failures_anew(kept: Keep) -> None:
    kept.put("job:a", go=["prog"])
    for n in range(8):
        def stepped(work: dict, _: int, n: int = n) -> tuple[int, str]:
            Work(kept, work["name"]).step(f"part{n}", lambda: n)
            return 1, "then it failed"
        assert kept.go("job:a", stepped) == "put off"


def test_a_step_is_done_once_and_gives_the_same_again(kept: Keep) -> None:
    kept.put("job:a", {"n": 1})
    ran = []
    with kept.work("job:a") as work:
        for _ in range(3):
            assert work.step("one", lambda: ran.append(1) or "gave") == "gave"
        assert work.about == {"n": 1}
        work.done()
    assert ran == [1]
    with kept.work("job:a") as work:
        assert work is None, "it has ended"


def test_a_step_that_failed_can_be_done_again(kept: Keep) -> None:
    kept.put("job:a")
    with kept.work("job:a") as work:
        with pytest.raises(OSError, match="offline"):
            work.step("one", lambda: (_ for _ in ()).throw(OSError("offline")))
        assert work.step("one", lambda: "gave") == "gave"


def test_a_step_that_was_cut_off_is_asked_about_and_never_guessed(kept: Keep, tmp_path: Path) -> None:
    kept.put("job:a", go=["prog"])
    work = Work(kept, "job:a")
    assert work.begin("one") == (False, None)
    with pytest.raises(CutOff):
        work.step("one", lambda: pytest.fail("ran"))
    assert kept.go("job:a", lambda *_: (3, "")) == "set aside" and "`one` was cut off" in kept.show("job:a")["why"]
    (tmp_path / "log").write_text("said")
    assert work.step("one", lambda: pytest.fail("ran"), seen=lambda: "it happened", files=[tmp_path / "log"]) == "it happened"
    work.begin("two")
    assert work.step("two", lambda: "ran", seen=lambda: None, again=False) == "ran", "it is known not to have happened"
    work.begin("three", again=True)
    assert work.step("three", lambda: "ran again", again=True) == "ran again"
    work.begin("four")
    assert kept.again("job:a", cut=True) and work.step("four", lambda: "by the user's word") == "by the user's word"


def test_a_step_whose_command_was_killed_counts_as_cut_off(kept: Keep) -> None:
    def killed() -> None:
        raise CutOff("one")
    kept.put("job:a")
    with kept.work("job:a") as work:
        for _ in range(2):
            with pytest.raises(CutOff):
                work.step("one", killed)


def test_work_that_somebody_holds_is_nobody_elses(kept: Keep, monkeypatch: pytest.MonkeyPatch) -> None:
    kept.put("job:a", go=["prog"])
    with kept.work("job:a"):
        assert stand(kept) == {"job:a": "running"} and kept.go("job:a") == "running"
        with kept.work("job:a") as second:
            assert second is None
        monkeypatch.setenv("KEEP_WORK", "job:a")  # as in the program that `go` runs
        with kept.work("job:a") as own:
            assert own.about is None
    assert stand(kept) == {"job:a": "ready"}


def test_a_holder_that_died_counts_as_a_failure(kept: Keep) -> None:
    kept.put("job:a", go=["prog"])
    for _ in range(4):
        with pytest.raises(KeyboardInterrupt):
            kept.go("job:a", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
        assert stand(kept) == {"job:a": "cut off"}
    with pytest.raises(KeyboardInterrupt):
        kept.go("job:a", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    assert kept.go("job:a", lambda *_: pytest.fail("ran")) == "set aside"


def test_work_that_ends_while_its_program_runs_has_ended(kept: Keep) -> None:
    kept.put("job:a", go=["prog"])
    assert kept.go("job:a", lambda *_: (kept.done("job:a"), (1, "failed after"))[1]) == "ended"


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


def test_a_state_changed_by_many_at_once_loses_no_change(kept: Keep) -> None:
    each = [threading.Thread(target=lambda: [Keep().change("n", lambda old: (old or 0) + 1) for _ in range(10)]) for _ in range(6)]
    for one in each:
        one.start()
    for one in each:
        one.join()
    assert kept.state("n") == 60


def test_who_changes_a_state_slowly_holds_nobody_up_and_changes_what_they_left(kept: Keep) -> None:
    met = []

    def slow(old: int | None) -> int:
        met.append(old)
        if len(met) == 1:  # meanwhile, in one thread: whatever waited for this would wait for ever
            assert Keep().change("n", lambda _: 10) == 10 and Keep().put("job:other") and Keep().change("other", lambda _: 1) == 1
        return (old or 0) + 1
    assert kept.change("n", slow) == 11 and met == [None, 10]


def test_a_change_that_fails_leaves_the_state(kept: Keep) -> None:
    kept.change("n", lambda _: {"a": 1})
    with pytest.raises(ZeroDivisionError):
        kept.change("n", lambda _: 1 / 0)
    assert kept.state("n") == {"a": 1} and kept.state("none") is None


# --- a copy


def test_a_copy_holds_what_was_kept_and_is_made_again_only_where_something_changed(kept: Keep, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    kept.put("job:a", {"n": 1})
    assert kept.copy_in_time() == [] and module.set_aside(kept.at / module.COPY) == []
    kept.put("job:b")
    [due] = kept.copy_in_time()
    assert due == (kept.at / module.COPY).stat().st_ctime + 600
    monkeypatch.setattr(module, "COPY_EVERY", -1)
    assert kept.copy_in_time() == []
    shutil.copy(kept.at / module.COPY, tmp_path / "elsewhere.db")
    assert kept.store.copy(tmp_path / "given.db") == tmp_path / "given.db"
    for copy in ("elsewhere.db", "given.db"):
        (tmp_path / copy[:4] / "1").mkdir(parents=True)
        shutil.move(tmp_path / copy, tmp_path / copy[:4] / "1/keep.db")
        assert set(stand(Keep(tmp_path / copy[:4]))) == {"job:a", "job:b"}


def test_what_is_set_aside_is_read_as_it_stands_or_from_a_copy(kept: Keep) -> None:
    kept.put("job:a", go=["prog"])
    Work(kept, "job:a").begin("one")
    kept.go("job:a", lambda *_: (1, ""))
    kept.put("job:b", go=["prog"])
    kept.store.copy()
    assert [[work["name"] for work in module.set_aside(at)] for at in (kept.at / module.COPY, kept.at)] == [["job:a"]] * 2
    assert module.set_aside(kept.at / "none.db") == []


# --- a damaged database


def filled(kept: Keep, n: int = 60) -> dict[str, dict]:
    """Messages, work and a state, each of a length of its own."""
    for one in range(n):
        kept.put(f"mail:{one}", {"body": "x" * (one * 37 % 900)})
    kept.change("numbers", lambda _: {"highest": 7})
    return {name: kept.show(name) for name in (f"mail:{one}" for one in range(n))}


def there(kept: Keep, was: dict[str, dict]) -> set[str]:
    """Those of the records that are as they were; each other one is gone, and none is another than it was."""
    now = {name: kept.show(name) for name in was}
    assert all(one in (None, was[name]) for name, one in now.items())
    return {name for name, one in now.items() if one}


def test_whatever_block_is_damaged_nothing_older_than_the_copy_is_lost(kept: Keep, capsys: pytest.CaptureFixture) -> None:
    was = filled(kept)
    kept.store.copy()
    kept.put("mail:late", {"body": "y"})
    file = kept.store.number_file()
    whole, late, said = file.read_bytes(), 0, 0
    for block in range(len(whole) // 4096):
        shutil.rmtree(kept.at / "2", ignore_errors=True)
        file.write_bytes(whole)
        zeroed(file, block)
        assert there(kept, was) == set(was) and kept.state("numbers") == {"highest": 7}, f"block {block}"
        late += kept.show("mail:late") is not None
        assert kept.put(f"new:{block}"), "it goes on"
        noticed = [work for work in kept.unfinished("keep:damaged-")]
        said += bool(noticed)
        if noticed:
            assert noticed[0]["stands"] == "set aside" and str(kept.at / "1") in noticed[0]["why"]
            assert "the database was damaged" in capsys.readouterr().err
    assert said == len(whole) // 4096
    assert late > len(whole) // 4096 / 2, "what was written after the copy is read from what is whole"


@settings(max_examples=60, deadline=None)
@given(st.data())
def test_a_few_changed_bytes_never_make_a_record_another(tmp_path_factory: pytest.TempPathFactory, data: st.DataObject) -> None:
    kept = Keep(tmp_path_factory.mktemp("kept") / "keep")
    was = filled(kept, 12)
    kept.store.copy()
    file = kept.store.number_file()
    raw = bytearray(file.read_bytes())
    for at in data.draw(st.lists(st.integers(0, len(raw) - 1), min_size=1, max_size=5)):
        raw[at] ^= data.draw(st.integers(1, 255))
    file.write_bytes(raw)
    assert there(kept, was) == set(was) and kept.state("numbers") == {"highest": 7}


@pytest.mark.parametrize(("at", "bits"), [(16, 16), (18, 16), (19, 16), (47, 16), (59, 3)], ids=["page size", "write version", "read version", "schema format", "encoding"])
def test_a_header_that_says_something_else_is_noticed(kept: Keep, at: int, bits: int) -> None:
    was = filled(kept, 12)
    kept.store.copy()
    raw = bytearray(kept.store.number_file().read_bytes())
    raw[at] ^= bits
    kept.store.number_file().write_bytes(raw)
    assert there(kept, was) == set(was) and kept.put("mail:new") and kept.unfinished("keep:damaged-")


@pytest.mark.parametrize(("was", "now"), [(b"workmail:first", b"workmail:worst"), (b"workmail:first", b"wormmail:first")], ids=["name", "kind"])
@pytest.mark.parametrize("ask", [lambda kept: not kept.put("mail:first"), lambda kept: kept.unfinished("mail:"), lambda kept: kept.find("first")],
                         ids=["put", "list", "show"])
def test_a_damaged_record_is_not_taken_for_one_that_never_was(kept: Keep, was: bytes, now: bytes, ask: Callable) -> None:
    kept.put("mail:first")
    kept.store.copy()
    file = kept.store.number_file()
    raw = file.read_bytes()
    assert raw.count(was) == 1
    file.write_bytes(raw.replace(was, now))
    assert ask(kept)


def test_a_copy_that_was_killed_is_cleared_away_by_the_next(kept: Keep) -> None:
    kept.put("mail:a")
    for pid in (os.getpid(), 4194305):  # the second above the kernel's highest
        (kept.at / f".copy.db-{pid}-x").touch()
    kept.store.copy()
    assert [one.name for one in kept.at.glob(".copy.db-*")] == [f".copy.db-{os.getpid()}-x"], "another's that is still being made stays"


def test_a_record_that_is_there_twice_is_damage_and_is_one_again(kept: Keep) -> None:
    kept.put("job:a", go=["prog"])
    kept.store.using(lambda db: db.execute(f"INSERT INTO kept({module.ROW}) SELECT {module.ROW} FROM kept"), alone=True)
    assert kept.done("job:a") and kept.unfinished("job:") == [] and kept.unfinished("keep:")


def test_damage_that_the_error_itself_cannot_be_read_for_is_noticed(kept: Keep) -> None:
    was = filled(kept, 12)
    kept.store.copy()
    raw = bytearray(kept.store.number_file().read_bytes())
    raw[raw.index(b"CREATE TABLE kept") + 3] ^= 128  # SQLite's message quotes it
    kept.store.number_file().write_bytes(raw)
    assert there(kept, was) == set(was)
    [said] = kept.unfinished("keep:damaged-")
    assert "codec can't decode" in said["why"]


def test_without_a_copy_what_can_be_read_is_saved(kept: Keep) -> None:
    was = filled(kept)
    file = kept.store.number_file()
    zeroed(file, file.stat().st_size // 4096 // 2)
    left = there(kept, was)
    assert len(was) * 0.7 < len(left) <= len(was)
    [said] = kept.unfinished("keep:damaged-")
    assert "of which there was none" in said["why"]


def test_a_database_that_is_gone_comes_back_from_the_copy(kept: Keep) -> None:
    was = filled(kept, 5)
    kept.store.copy()
    kept.store.number_file().unlink()
    assert there(kept, was) == set(was)


def test_work_that_only_the_copy_has_waits_for_a_word_since_it_may_have_gone_on(kept: Keep) -> None:
    kept.put("job:a", go=["prog"])
    kept.put("mail:a")
    kept.put("job:ended", go=["prog"])
    kept.done("job:ended")
    kept.store.copy()
    kept.go("job:a", lambda *_: (0, ""))
    zeroed(kept.store.number_file(), 0)
    assert stand(kept) == {"job:a": "set aside", "mail:a": "message", "keep:damaged-1": "set aside"}
    assert kept.again("job:a") and stand(kept)["job:a"] == "ready"


def test_a_damaged_database_never_takes_the_place_of_the_copy(kept: Keep) -> None:
    was = filled(kept)
    kept.store.copy()
    file = kept.store.number_file()
    zeroed(file, file.stat().st_size // 4096 // 2)
    kept.store.copy()
    shutil.rmtree(kept.at / "2")
    shutil.rmtree(kept.at / "1")
    (kept.at / "1").mkdir()
    shutil.copy(kept.at / module.COPY, kept.at / "1/keep.db")
    assert there(kept, was) == set(was)


def test_two_that_find_the_damage_at_once_replace_the_database_once(kept: Keep, monkeypatch: pytest.MonkeyPatch) -> None:
    kept.put("mail:a")
    kept.store.copy()
    zeroed(kept.store.number_file(), 0)
    opened, both, first = module.connected, threading.Barrier(2, timeout=60), threading.local()

    def together(*how: object) -> sqlite3.Connection:
        if not hasattr(first, "is_past"):
            first.is_past = True
            both.wait()
        return opened(*how)
    monkeypatch.setattr(module, "connected", together)
    gave = []
    each = [threading.Thread(target=lambda: gave.append(kept.show("mail:a"))) for _ in range(2)]
    for one in each:
        one.start()
    for one in each:
        one.join()
    monkeypatch.setattr(module, "connected", opened)
    assert len(gave) == 2 and all(gave) and stand(kept) == {"mail:a": "message", "keep:damaged-1": "set aside"}


def test_only_the_last_damaged_one_is_left_beside(kept: Keep) -> None:
    for _ in range(3):
        kept.put("mail:a")
        zeroed(kept.store.number_file(), 0)
    kept.put("mail:a")
    left = [Path(work["why"].rpartition(" is in ")[2]).exists() for work in kept.unfinished("keep:damaged-")]
    assert left[-1] and not any(left[:-1])


def test_a_full_disk_is_an_error_and_replaces_nothing(kept: Keep, monkeypatch: pytest.MonkeyPatch) -> None:
    kept.put("mail:a")
    opened = module.connected
    monkeypatch.setattr(module, "connected", lambda *how: (db := opened(*how), db.execute("PRAGMA max_page_count = 1"))[0])
    with pytest.raises(sqlite3.OperationalError, match="full"):
        kept.put("mail:b", "x" * 100_000)
    monkeypatch.setattr(module, "connected", opened)
    assert stand(kept) == {"mail:a": "message"}, "with no word of damage"


def test_a_disk_that_damages_whatever_it_is_given_is_an_error(kept: Keep, monkeypatch: pytest.MonkeyPatch) -> None:
    kept.put("mail:a")
    opened = module.connected

    def damaged(at: Path, *how: str) -> sqlite3.Connection:
        if at.parent.name.isdigit():
            zeroed(at, 0)
        return opened(at, *how)
    monkeypatch.setattr(module, "connected", damaged)
    with pytest.raises(sqlite3.DatabaseError):
        kept.show("mail:a")


# --- the command


@pytest.fixture
def said(kept: Keep, capsys: pytest.CaptureFixture) -> Callable[..., tuple[int, str]]:
    def run(*args: str) -> tuple[int, str]:
        code = main(list(args))
        return code, capsys.readouterr().out.rstrip("\n")
    return run


def test_one_command_finds_a_piece_of_work_by_a_part_of_its_name(kept: Keep, said: Callable) -> None:
    kept.put("job:build-api", {"tell": "rkft"}, ["job-end", "go"], NOON + 100_000)
    kept.put("job:docs", go=["job-end", "go"])
    kept.change("starts:max@pc", lambda _: {"highest": 7})
    code, text = said("show", "api")
    assert code == 0 and "job:build-api  due 20" in text and "job-end go job:build-api" in text and '"tell": "rkft"' in text and "`keep done job:build-api`" in text
    assert json.loads(said("show", "docs", "--json")[1])["name"] == "job:docs"
    assert said("show", "max@pc") == (0, 'starts:max@pc  state\n{\n "highest": 7\n}')
    code, text = said("show", "job:")
    assert code == 1 and "job:build-api" in text and "job:docs" in text
    assert [one["name"] for one in json.loads(said("show", "s", "--json")[1])] == ["job:docs", "starts:max@pc"]
    assert "starts:max@pc  state" in said("show", "s")[1]
    assert said("show", "nothing") == (1, "")
    kept.done("job:docs")
    assert "job:docs  ended" in said("show", "docs")[1]


def test_a_filter_and_the_command_of_a_step_give_their_result_and_their_exit(kept: Keep, said: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    ends = lambda code, text: monkeypatch.setattr(module.subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, code, text))
    ends(0, "[1, 2]")
    assert said("change", "n", "--", "a-filter") == (0, "[1, 2]") and kept.state("n") == [1, 2]
    kept.put("job:a", go=["prog"])
    monkeypatch.setenv("KEEP_WORK", "job:a")
    monkeypatch.setenv("KEEP_FD", "0")
    ends(4, "")
    assert said("step", "job:a", "one", "--", "a-command") == (4, "") and kept.show("job:a")["steps"] == {}
    ends(0, "")
    assert said("step", "job:a", "one", "--", "a-command") == (0, "") and "ended" in kept.show("job:a")["steps"]["one"]


def test_a_change_wakes_the_watch(kept: Keep) -> None:
    os.mkfifo(kept.at / "poke")
    poked = os.open(kept.at / "poke", os.O_RDWR | os.O_NONBLOCK)
    kept.put("job:a")
    assert os.read(poked, 9) == b"."
    os.close(poked)


def test_a_whole_name_is_found_though_others_begin_with_it(kept: Keep, said: Callable) -> None:
    kept.put("job:a")
    kept.put("job:ab")
    assert said("show", "job:a")[1].startswith("job:a  message")


def test_the_steps_and_the_failures_of_a_piece_of_work_are_shown(kept: Keep, said: Callable) -> None:
    kept.put("job:a", go=["prog"])
    work = Work(kept, "job:a")
    work.step("one", lambda: "gave this")
    work.begin("two")
    kept.go("job:a", lambda *_: (1, "no line"))
    text = said("show", "a")[1]
    assert "set aside" in text and "finished, gave gave this" in text and "not finished" in text and "`keep again job:a --cut` runs `two`" in text
    kept.again("job:a", cut=True)
    for _ in range(5):
        kept.go("job:a", lambda *_: (1, "no line"))
    assert "`keep again job:a` takes it up" in said("show", "a")[1]
    kept.again("job:a")
    work.begin("two")
    assert "one two…" in said("list")[1]


def test_the_list_says_where_nothing_goes_on_by_itself(kept: Keep, capsys: pytest.CaptureFixture) -> None:
    assert main(["list"]) == 0 and capsys.readouterr() == ("nothing unfinished\n", "")
    kept.put("mail:a")
    main(["list"])
    assert capsys.readouterr().err == "", "a message waits for its receiver"
    kept.put("job:a", go=["prog"])
    main(["list", "job:"])
    assert "no `keep watch` runs here" in capsys.readouterr().err
    watch = kept.lock("watch")
    main(["list", "--json"])
    out, err = capsys.readouterr()
    assert err == "" and [work["name"] for work in json.loads(out)] == ["job:a", "mail:a"]
    os.close(watch)


def test_colours_are_for_a_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)
    assert module.painter(plain=False)("31", "x") == "\033[31mx\033[0m" and module.painter(plain=True)("31", "x") == "x"


def test_the_commands_of_a_shell_do_as_the_calls_do(kept: Keep, said: Callable, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert said("put", "job:a", "--go", "prog 'a b'", "--about", '{"n": 1}', "--due", "60") == (0, "new")
    assert said("put", "job:a") == (0, "known")
    assert kept.show("job:a").items() >= {"go": ["prog", "a b"], "about": {"n": 1}, "due": NOON + 60}.items()
    assert said("put", "job:b", "--due", f"@{NOON:.0f}")[0] == 0 and kept.show("job:b")["due"] == NOON
    with pytest.raises(SystemExit, match="is not held here"):
        main(["step", "job:a", "one", "--begin"])
    monkeypatch.setenv("KEEP_WORK", "job:a")
    assert said("step", "job:a", "one", "--begin") == (0, '{"finished": false, "gave": null}')
    assert said("step", "job:a", "one", "--begin")[0] == 97
    assert said("step", "job:a", "one", "--failed")[0] == 0
    assert said("step", "job:a", "one", "--begin")[0] == 0
    assert said("step", "job:a", "one", "--gave", "text") == (0, "")
    assert said("step", "job:a", "one") == (0, "text")
    assert said("done", "job:b")[0] == 0 and said("done", "job:b")[0] == 1
    assert said("again", "job:a")[0] == 0 and kept.show("job:a")["due"] is None
    with pytest.raises(SystemExit, match="no unfinished work job:b"):
        main(["again", "job:b"])
    assert said("go", "job:b") == (0, "job:b  ended")
    kept.change("n", lambda _: [1])
    assert said("state", "n") == (0, "[1]")
    assert said("copy") == (0, str(kept.at / "copy.db")) and said("copy", str(tmp_path / "to.db")) == (0, str(tmp_path / "to.db"))
    with pytest.raises(SystemExit, match="bad name"):
        main(["put", "a b"])


class AgainstADictionary(RuleBasedStateMachine):
    """The store against the simplest one there is. After damage each record is as it was, or as the last copy had it."""

    NAMES = st.sampled_from([f"mail:{n}" for n in range(6)])

    def __init__(self) -> None:
        super().__init__()
        self.at = Path(tempfile.mkdtemp())
        self.kept, self.now, self.copied = Keep(self.at / "keep"), {}, {}

    def teardown(self) -> None:
        shutil.rmtree(self.at)

    @rule(name=NAMES, about=st.integers(0, 3000))
    def put(self, name: str, about: int) -> None:
        assert self.kept.put(name, "x" * about) is (name not in self.now)
        self.now.setdefault(name, (about, False))

    @rule(name=NAMES)
    def done(self, name: str) -> None:
        about, ended = self.now.get(name, (0, True))
        assert self.kept.done(name) is not ended
        if name in self.now:
            self.now[name] = (about, True)

    @rule()
    def change(self) -> None:
        self.now["n"] = self.now.get("n", 0) + 1
        assert self.kept.change("n", lambda old: (old or 0) + 1) == self.now["n"]

    @rule()
    def copy(self) -> None:
        self.kept.store.copy()
        self.copied = dict(self.now)

    @rule(where=st.floats(0, 1, exclude_max=True))
    def ruin(self, where: float) -> None:
        if not (file := self.kept.store.number_file()).exists():
            return
        zeroed(file, int(where * (file.stat().st_size // 4096)))
        notices = len(self.kept.unfinished("keep:damaged-"))
        after = self.stands()
        for name in {*self.now, *after}:
            assert after.get(name) in (self.now.get(name), self.copied.get(name)), name
        if after != self.now:
            assert notices
        self.now = after
        self.copy()

    def stands(self) -> dict:
        works = {name: self.kept.show(name) for name in {*self.now, *self.copied} - {"n"}}
        count = self.kept.state("n")
        return {name: (len(work["about"]), bool(work["ended"])) for name, work in works.items() if work} | ({"n": count} if count else {})

    @invariant()
    def is_as_the_dictionary(self) -> None:
        assert self.stands() == self.now
        assert {work["name"] for work in self.kept.unfinished("mail:")} == {name for name, how in self.now.items() if name != "n" and not how[1]}


@pytest.mark.usefixtures("kept")
def test_a_run_of_calls_keeps_what_a_dictionary_would() -> None:
    run_state_machine_as_test(AgainstADictionary, settings=settings(max_examples=40, stateful_step_count=25, deadline=None))
