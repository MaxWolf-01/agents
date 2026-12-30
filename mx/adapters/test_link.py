"""The process that holds a link: its clocks, its lock, and what it makes of each way a line ends, with the machine at the other end
in this process and ssh and time stood in for.

Run: make test TESTS=mx/adapters/test_link.py
"""

import contextlib
import io
import itertools
import json
import os
import runpy
import signal
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import IO

import pytest

import base_harness
import crossing
import job_mail
import link
import mailbox
import operation_send
import record_hook
from crossing_checks import CI, LAP, PC, World, silent, world_of
from mailbox_checks import CONTEXT, DEAD_PID, SESSION, msg

select_real = link.select.select


class Clock:
    """Time that passes only while the link waits."""

    def __init__(self) -> None:
        self.now = self.slept = 0.0
        self.pauses: list[float] = []
        self.during: Callable[[], None] = lambda: None  # what happens in a pause
        self.wakes = False  # the next pause is cut short, as by `keep` called again

    def monotonic(self) -> float:
        return self.now

    def clock_gettime(self, which: int) -> float:
        return self.now + (self.slept if which == time.CLOCK_BOOTTIME else 0)

    def select(self, read: list, write: list, errors: list, within: float) -> tuple[list, list, list]:
        ready = select_real(read, write, errors, 0)
        if not ready[0]:
            self.now += within
        return ready

    def pause(self, signals: set, seconds: float) -> None:
        self.pauses.append(seconds)
        self.now += 0 if self.wakes else seconds
        self.during()


class There:
    """`job __link serve` at the end of an ssh line: the peer's side, in this process."""

    def __init__(self, world: World, at: str, to: str, first: bytes = b"Welcome\njob answers\n{\"hello\": {}}\n"):
        self.world, self.at = world, at
        self.side = crossing.Side(to, lambda session, message: world.woken.append((at, session, message)))
        self.out, self.feed = os.pipe()
        os.write(self.feed, first)
        self.stdin, self.stdout = self, SimpleNamespace(fileno=lambda: self.out)
        self.complains, self.returncode = b"motd\njob answers\n", 0
        self.heard: list[dict] = []

    def write(self, text: bytes) -> None:
        for raw in text.splitlines():
            line = json.loads(raw)
            self.heard.append(line)
            with self.world[self.at].here():
                said = [{"bye": {}}] if "bye" in line else [*self.side.hear(line), *self.side.look()] if "ping" not in line else []
            os.write(self.feed, b"".join(json.dumps(each).encode() + b"\n" for each in said))

    def flush(self) -> None: ...
    def close(self) -> None: ...
    def kill(self) -> None: ...

    def wait(self, within: float = 0) -> int:
        return self.returncode


def failed(code: int, said: bytes) -> SimpleNamespace:
    """An ssh that ends without the other end's first line."""
    out, feed = os.pipe()
    os.close(feed)
    return SimpleNamespace(stdin=io.BytesIO(), stdout=SimpleNamespace(fileno=lambda: out), complains=said, returncode=code, wait=lambda _=0: code, kill=lambda: None)


NO_ROUTE = b"ssh: connect to host pc port 22: No route to host\n"


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    with world_of(tmp_path, LAP, PC, CI) as made:
        yield made


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(link, "time", SimpleNamespace(monotonic=clock.monotonic, time=time.time, clock_gettime=clock.clock_gettime,
                                                       CLOCK_BOOTTIME=time.CLOCK_BOOTTIME, CLOCK_MONOTONIC=time.CLOCK_MONOTONIC))
    monkeypatch.setattr(link.select, "select", clock.select)
    monkeypatch.setattr(link.signal, "sigtimedwait", clock.pause)
    monkeypatch.setattr(link.signal, "signal", lambda *_: None)
    monkeypatch.setattr(link.signal, "pthread_sigmask", lambda *_: None)
    return clock


@pytest.fixture
def dials(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list]:
    """The lines that ssh gives, one after the other: each a stand-in for the process or what makes one."""

    def of(*lines: object) -> list[list[str]]:
        asked, left = [], list(lines)

        def popen(command: list[str], **how: IO[bytes]) -> object:
            asked.append(command)
            line = left.pop(0) if len(left) > 1 else left[0]
            line = line() if callable(line) else line
            how["stderr"].write(line.complains)
            return line

        monkeypatch.setattr(link.subprocess, "Popen", popen)
        return asked

    return of


def state_of(peer: str) -> dict:
    return json.loads(crossing.link_file(peer).read_text())


# ---- the end that dials ------------------------------------------------------------


def test_a_link_brings_the_end_and_is_gone_once_nothing_is_owed(world: World, clock: Clock, dials: Callable) -> None:
    id = world.asks(LAP, PC, "build")
    world[PC].ends_job("build")
    asked = dials(lambda: There(world, PC, LAP))
    with world[LAP].here():
        link.main(["keep", PC])
        assert not crossing.owed()
    assert world[LAP].reads() == [id]
    assert len(asked) == 1 and PC in asked[0] and LAP in asked[0][-1]
    assert clock.pauses == []


def test_a_machine_out_of_reach_is_told_after_ten_minutes_and_then_tried_seldom(world: World, clock: Clock, dials: Callable) -> None:
    id = world.asks(LAP, PC, "build")
    world.talks(LAP, PC)
    dials(lambda: failed(255, NO_ROUTE))
    told_at = []

    def during() -> None:
        with world[LAP].here():
            assert state_of(PC) | {"pid": 0, "began": "", "since": 0} == {"pid": 0, "began": "", "since": 0, "state": "waiting",
                                                                            "why": NO_ROUTE.decode().strip()}
        if world[LAP].mail():
            told_at.append(clock.now)
        if len(told_at) == 3:
            world[PC].ends_job("build")
            dials(lambda: There(world, PC, LAP))

    clock.during = during
    with world[LAP].here():
        link.main(["keep", PC])
    assert clock.pauses[:8] == [1, 2, 4, 8, 15, 30, 60, 60]
    assert told_at[0] - 300 == 600  # looked at as the pause after it is over
    assert clock.pauses[-3:] == [300, 300, 300]
    assert [w for w in world.woken if "silent" in w[-1]] == [(LAP, "wake", SESSION, f"{id}:remind:silent")]
    assert world[LAP].reads() == [id]


def test_a_machine_not_heard_from_for_thirty_days_is_given_up_by_the_link_that_waits_for_it(
        world: World, clock: Clock, dials: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    world.asks(LAP, PC, "build")
    days = itertools.count()
    monkeypatch.setattr(link.time, "time", lambda: time.time() + clock.now)
    clock.during = lambda: setattr(clock, "now", 86400 * next(days))
    dials(lambda: failed(255, NO_ROUTE))
    with world[LAP].here():
        link.main(["keep", PC])
        assert crossing.owed() == {}
    assert next(days) - 1 == 30


def taken_over(world: World) -> dict:
    """PC has the session from LAP, which has not heard of it, and what it is to be told should LAP not answer."""
    world.takes(PC, LAP)
    told = {"id": "pickup.1", "about": "", "from": "pickup", "subject": f"{LAP} does not answer", "body": "- job `build`", "at": 1.0, "wake": True}
    with world[PC].here():
        base_harness.unless_answered(SESSION, LAP, told)
    return told


def test_a_session_taken_from_a_machine_that_does_not_answer_is_told_so_after_ten_seconds_and_once(world: World, clock: Clock, dials: Callable) -> None:
    told, mail, told_at = taken_over(world), [], []
    dials(lambda: failed(255, NO_ROUTE))

    def during() -> None:
        mail.append(world[PC].reads())
        told_at.extend([clock.now] * bool(mail[-1]))
        if len(mail) == 8:
            dials(lambda: There(world, LAP, PC))

    clock.during = during
    with world[PC].here():
        link.main(["keep", LAP])
        assert base_harness.claims() == []
    assert sum(mail, []) == [told["id"]]
    assert told_at == [15 + 15]  # the fifth try, seen as the pause after it is over
    assert world.woken.count((PC, "wake", SESSION, told["id"])) == 1


@pytest.mark.parametrize("answers", ["with a link", "with an older mx", "at the third try", "once this machine is awake"])
def test_a_session_taken_from_a_machine_that_answers_is_told_nothing_of_it(world: World, clock: Clock, dials: Callable, answers: str) -> None:
    taken_over(world)
    heard = lambda: There(world, LAP, PC)
    old = lambda: failed(link.USAGE, b"job answers\n")
    no_route = lambda: failed(255, NO_ROUTE)

    def suspended() -> SimpleNamespace:
        clock.now, clock.slept = clock.now + 60, clock.slept + 3600
        return no_route()

    dials(*{"with a link": [heard], "with an older mx": [old, heard], "at the third try": [no_route, no_route, heard],
            "once this machine is awake": [suspended, heard]}[answers])
    with world[PC].here():
        link.main(["keep", LAP])
        base_harness.unless_answered(SESSION, LAP, {"id": "late"})  # as from a pickup the link was quicker than
        assert base_harness.claims() == []
    assert world[PC].mail() == []


def test_a_suspended_machine_counts_no_silence(world: World, clock: Clock, dials: Callable) -> None:
    world.asks(LAP, PC, "build")
    world.talks(LAP, PC)
    dials(lambda: failed(255, NO_ROUTE))
    naps = iter(range(40))

    def during() -> None:
        if next(naps, None) is None:
            with world[LAP].here():
                mailbox.stop_deliveries()
        elif len(clock.pauses) % 5 == 0:
            clock.slept += 3600

    clock.during = during
    with world[LAP].here():
        link.main(["keep", PC])
    assert clock.now > 1000
    assert not world[LAP].mail()


def test_a_machine_that_answers_without_a_link_is_no_silent_one(world: World, clock: Clock, dials: Callable) -> None:
    world.asks(LAP, PC, "build")
    world.talks(LAP, PC)
    states = []

    def during() -> None:
        with world[LAP].here():
            states.append((state_of(PC)["state"], state_of(PC)["why"], clock.pauses[-1]))
            if len(states) == 8:
                mailbox.stop_deliveries()

    clock.during = during
    dials(lambda: failed(64, b"motd\njob answers\nusage: job\n"), lambda: failed(1, b"job answers\nit is dialling this machine itself\n"))
    with world[LAP].here():
        link.main(["keep", PC])
    assert states[0] == ("old", "its mx knows no link yet", 300)
    assert states[1] == ("waiting", "it is dialling this machine itself", 2)
    assert not world[LAP].mail()


def test_a_line_that_says_nothing_is_lost_and_one_that_stands_is_kept_awake(world: World, clock: Clock, dials: Callable) -> None:
    world.asks(LAP, PC, "build")
    line = There(world, PC, LAP)
    dials(line)
    clock.during = lambda: mailbox.stop_deliveries()
    with world[LAP].here():
        link.main(["keep", PC])
    assert line.heard.count({"ping": {}}) == 2  # and the third minute is past the 150 seconds
    assert clock.now == pytest.approx(150 + 1)


def test_a_line_is_lost_with_the_machine_suspended_or_the_pipe_closed(world: World, clock: Clock, dials: Callable) -> None:
    world.asks(LAP, PC, "build")

    class Broken(There):
        def write(self, text: bytes) -> None:
            raise BrokenPipeError

    line = There(world, PC, LAP)
    write = line.write

    def sleeps(text: bytes) -> None:
        clock.slept += 60
        write(text)

    line.write = sleeps
    dials(Broken(world, PC, LAP), line)
    clock.during = lambda: len(clock.pauses) == 2 and mailbox.stop_deliveries()
    with world[LAP].here():
        link.main(["keep", PC])
    assert clock.pauses == [1, 2]


def test_a_link_with_no_notice_of_a_change_to_be_had_looks_at_each_sign_of_life(world: World, clock: Clock, dials: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(operation_send, "_inotify_init", lambda _: -1)
    id = world.asks(LAP, PC, "build")
    world[PC].ends_job("build")
    dials(lambda: There(world, PC, LAP))
    with world[LAP].here():
        link.main(["keep", PC])
    assert world[LAP].reads() == [id]


def test_a_link_given_up_as_deliveries_are_stopped_leaves_no_line_open(world: World, clock: Clock, dials: Callable) -> None:
    world.asks(LAP, PC, "build")
    line = There(world, PC, LAP)
    write = line.write

    def write_then_stop(text: bytes) -> None:
        write(text)
        mailbox.stop_deliveries()

    line.write = write_then_stop
    asked = dials(line)
    with world[LAP].here():
        link.main(["keep", PC])
    assert (len(asked), clock.pauses) == (1, [])


def test_a_second_keeper_has_the_first_try_again_at_once(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    signs = []
    monkeypatch.setattr(link.os, "kill", lambda pid, sign: signs.append((pid, sign)))
    with world[LAP].here():
        first = link.Hold(PC)
        assert first.taken()
        link.main(["keep", PC])
        assert signs == []  # it has not said yet who it is
        first.says("waiting")
        link.main(["keep", PC])
    assert signs == [(os.getpid(), signal.SIGUSR1)]


def test_what_was_written_down_as_a_keeper_ended_is_taken_up(world: World, clock: Clock, dials: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    asked = dials(lambda: There(world, PC, LAP))
    free, ids = link.Hold.free, []

    def frees(hold: link.Hold) -> None:
        if not ids:  # after the last look at what is owed, and before another keeper could have the lock
            ids.append(world.asks(LAP, PC, "late"))
            world[PC].ends_job("late")
        free(hold)

    monkeypatch.setattr(link.Hold, "free", frees)
    world.asks(LAP, PC, "build")
    world[PC].ends_job("build")
    with world[LAP].here():
        link.main(["keep", PC])
    assert len(asked) == 2
    assert ids[0] in world[LAP].reads()


# ---- the end that is dialled ---------------------------------------------------------


def serves(world: World, monkeypatch: pytest.MonkeyPatch, at: str, peer: str, *lines: dict) -> list[dict]:
    """What `serve` answers these lines of the peer, which then hangs up."""
    out, feed = os.pipe()
    os.write(feed, b"".join(json.dumps(line).encode() + b"\n" for line in lines))
    os.close(feed)
    said = io.StringIO()
    monkeypatch.setattr(link.sys, "stdin", SimpleNamespace(fileno=lambda: out))
    monkeypatch.setattr(link.sys, "stdout", said)
    monkeypatch.setattr(link.signal, "signal", lambda *_: None)
    with world[at].here():
        link.main(["serve", peer])
    return [json.loads(line) for line in said.getvalue().splitlines()]


def test_the_end_that_is_dialled_says_what_it_owes_and_goes_with_the_other(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    id = world.asks(LAP, PC, "build")
    said = serves(world, monkeypatch, PC, LAP, {"owes": False}, {"bye": {}})
    assert [next(iter(line)) for line in said] == ["hello", "expect", "owes", "owes"]  # it still owes, so it does not say bye
    assert ("agent@pc", "keep", LAP) in world.woken  # the line was lost, so this end dials
    world[PC].ends_job("build")
    said = serves(world, monkeypatch, PC, LAP, {"here": {"session": SESSION, "ids": [SESSION], "moves": 0, "jobs": [id]}}, {"got": {"id": id}}, {"bye": {}})
    assert [next(iter(line)) for line in said][-1] == "bye"


def test_what_a_login_or_a_newer_mx_says_between_lines_is_passed_over(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.asks(LAP, PC, "build")
    out, feed = os.pipe()
    os.write(feed, b'half a li\n[1, 2]\n{"two": 1, "keys": 2}\n{"weather": "fine"}\n{"owes": false}\n')
    os.close(feed)
    said = []
    with world[PC].here():
        assert link.talk(crossing.Side(LAP, link.wake), out, said.append, False) == "lost"
    assert [next(iter(json.loads(line))) for line in said] == ["hello", "expect", "owes"]


def test_a_keeper_that_finds_the_dialled_end_holding_the_link_leaves_it_standing(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    killed = []
    before = signal.signal(signal.SIGUSR1, lambda *_: killed.append(True))
    ends = {sign: signal.getsignal(sign) for sign in (signal.SIGTERM, signal.SIGHUP)}
    out, feed = os.pipe()
    os.write(feed, b'{"bye": {}}\n')
    os.close(feed)

    def write(_: str) -> None:
        with contextlib.suppress(TypeError):  # as from the `keep` that the end of a job starts here
            link.main(["keep", LAP])

    monkeypatch.setattr(link.sys, "stdin", SimpleNamespace(fileno=lambda: out))
    monkeypatch.setattr(link.sys, "stdout", SimpleNamespace(write=write, flush=lambda: None))
    world.asks(LAP, PC, "build")
    try:
        with world[PC].here():
            link.main(["serve", LAP])
        assert killed == []
    finally:
        for sign, does in (ends | {signal.SIGUSR1: before}).items():
            signal.signal(sign, does)


def test_a_session_heard_of_on_a_third_machine_gets_a_link_there(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.asks(LAP, PC, "build")
    serves(world, monkeypatch, PC, LAP, {"moved": {"session": SESSION, "at": CI, "moves": 1}})
    assert ("agent@pc", "keep", CI) in world.woken


def test_of_two_machines_that_dial_at_once_the_line_of_the_first_by_name_stands(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    signs = []
    keepers = {}

    def kill(pid: int, sign: int) -> None:
        signs.append(sign)
        keepers.pop("held").free()

    monkeypatch.setattr(link.os, "kill", kill)
    for at, peer in ((PC, LAP), (LAP, PC)):
        with world[at].here():
            keepers["held"] = link.Hold(peer)
            assert keepers["held"].taken()
            keepers["held"].says("dialing")
        if at < peer:
            with pytest.raises(SystemExit, match="dialling"):
                serves(world, monkeypatch, at, peer)
            assert signs == []
        else:
            assert serves(world, monkeypatch, at, peer, {"bye": {}})[-1] == {"bye": {}}
            assert signs == [signal.SIGTERM]


# ---- the session that asks, and the rest of the command --------------------------------


def test_a_session_that_asks_a_machine_for_a_job_has_a_claim_there(world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    address = {"base": "claude", "unattended": False, "session": CONTEXT, "pid": 7}
    monkeypatch.setattr(link.base_harness, "address", lambda: json.dumps(address))
    with world[LAP].here():
        link.main(["asks", PC])
        assert json.loads(capsys.readouterr().out) == address | {"session": SESSION, "machine": LAP, "moves": 0}
        assert [(claim.session, claim.to) for claim in base_harness.claims()] == [(SESSION, PC)]
        assert world.woken == []
        link.main(["asks", PC, "--start"])
        assert world.woken == [(LAP, "keep", PC)]
        assert crossing.awaited() == []
        link.main(["asks", PC, "--start", "build"])
        assert [(entry["session"], entry["machine"], entry["job"]) for entry in crossing.awaited()] == [(SESSION, PC, "build")]


@pytest.mark.parametrize("address", [{}, {"unattended": True, "session": CONTEXT}, {"unattended": False, "terminal": False, "session": CONTEXT},
                                     {"unattended": False, "session": "unknown"}])
def test_a_session_no_message_reaches_claims_nothing(world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, address: dict) -> None:
    monkeypatch.setattr(link.base_harness, "address", lambda: json.dumps(address) if address else "")
    with world[LAP].here():
        link.main(["asks", PC, "--start"])
        assert base_harness.claims() == []
    assert capsys.readouterr().out == "" and world.woken == []


def test_a_session_is_woken_with_the_message_it_has_and_not_for_one_it_read(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    woken = []
    monkeypatch.setattr(operation_send, "wake_session", lambda *args, **_: woken.append(args))
    id = world.asks(LAP, PC, "build")
    world.talks(LAP, PC)
    silent(world, LAP, PC)
    with world[LAP].here():
        link.main(["wake", SESSION, f"{id}:remind:silent"])
        link.main(["wake", SESSION, "gone"])
    assert [(session, message) for session, _, _, message in woken] == [(SESSION, f"{id}:remind:silent")]


def test_a_message_from_a_session_starts_the_one_that_ended_where_it_has_a_command_for_it_and_a_jobs_end_does_not(
        world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[list[str]] = []
    monkeypatch.setattr(operation_send, "subprocess", SimpleNamespace(DEVNULL=None, run=lambda argv, **_: ran.append(argv) or SimpleNamespace(returncode=0)))
    id = world.asks(LAP, PC, "build")
    world[PC].ends_job("build")
    with world[LAP].here():
        base_harness.save(base_harness.by_context(SESSION) | {"start": ["hv", "start"]})
    with world[PC].here():
        mailbox.deposit(SESSION, msg("7-l", about="", sender="k7m4 (board)", body="merged", wake=False) | {"letter": True})
        mailbox.deposit(SESSION, msg("7-w", about="", sender="k7m4 (board)", body="needs you"))
        assert world[LAP].mail() == []
    world.talks(LAP, PC)
    assert {(m["id"], m["from"], m.get("letter", False)) for m in world[LAP].mail()} >= {("7-l", "k7m4 (board)", True), ("7-w", "k7m4 (board)", False)}
    asked = {message for at, session, message, *_ in world.woken if (at, session) == (LAP, SESSION)}
    assert asked == {"7-w", id}, "the letter wakes nobody"
    with world[LAP].here():
        link.main(["wake", SESSION, id])
        assert ran == []
        link.main(["wake", SESSION, "7-w"])
        assert ran == [["hv", "start"]]
        assert job_mail.wake_waiting_mailboxes() == 1, "as `job mail start` does, for what came while deliveries were stopped"


def test_job_mail_names_the_links_held_and_why_one_waits(world: World, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    id = world.asks(LAP, PC, "build")
    world[PC].ends_job("build")
    with world[PC].here():
        mailbox.sweep_jobs()
        assert job_mail.main(["--plain"]) == 0
        assert "link to" not in capsys.readouterr().out
        link.Hold(LAP).says("waiting", "No route to host")
        link.Hold(CI).says("linked")
        crossing.link_file("max@gone").write_text(json.dumps({"pid": DEAD_PID, "began": "1", "state": "linked", "since": 0, "why": ""}))
        assert job_mail.main(["--json"]) == 0
        said = json.loads(capsys.readouterr().out)
        assert [(item["id"], item["where"], item["why"]) for item in said["waiting"]] == [(id, "out", f"the session is on {LAP}")]
        assert [(each["machine"], each["state"], each["why"]) for each in said["links"]] == [(CI, "linked", ""), (LAP, "waiting", "No route to host")]
        for styled in (False, True):
            monkeypatch.setattr(job_mail, "use_color", lambda _, styled=styled: styled)
            job_mail.main([])
            assert f"link to {LAP}" in (out := capsys.readouterr().out) and "No route to host" in out
        mailbox.remove_message(SESSION, id)
        job_mail.main([])
        assert capsys.readouterr().out.startswith(f"no mail waiting\nlink to {CI}  linked since ")


def test_a_link_that_breaks_is_named_with_what_broke_it_for_as_long_as_something_is_owed(
        world: World, clock: Clock, dials: Callable, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    world.asks(LAP, PC, "build")
    dials(lambda: There(world, PC, LAP))
    out, _ = os.pipe()
    monkeypatch.setattr(link.sys, "stdin", SimpleNamespace(fileno=lambda: out))
    monkeypatch.setattr(link.sys, "stdout", io.StringIO())
    with monkeypatch.context() as broken:
        broken.setattr(link, "talk", lambda *_: 1 / 0)
        for at, words in ((LAP, ["keep", PC]), (PC, ["serve", LAP])):
            with world[at].here():
                with pytest.raises(ZeroDivisionError):
                    link.main(words)
                monkeypatch.setattr(crossing, "began", lambda _: "")  # its process is gone
                assert [(each["machine"], each["state"], each["why"]) for each in crossing.links()] == [(words[1], "broken", "ZeroDivisionError: division by zero")]
    with world[LAP].here():
        for claim in base_harness.claims():
            base_harness.claim_heard(claim.session, PC, claim.moves)
        for entry in crossing.awaited():
            crossing.drop(entry["id"])
        assert crossing.links() == []


def test_mail_again_for_a_session_elsewhere_and_a_message_for_one_start_a_link(world: World) -> None:
    id = world.asks(LAP, PC, "build")
    world[PC].ends_job("build")
    world.talks(LAP, PC)
    assert world[LAP].reads() == [id]
    world.cut(LAP, PC)
    world.woken.clear()
    with world[PC].here():
        assert job_mail.main(["again", "build"]) == 0
        assert world.woken == [(PC, "keep", LAP)]
        code, said = operation_send.deliver("lunch", json.dumps({"base": "claude", "session": SESSION}))
        assert (code, f"kept here until {LAP}" in said, world.woken[1:]) == (0, True, [(PC, "keep", LAP)])
    world.talks(LAP, PC)
    assert len(world[LAP].reads()) == 2


def test_a_hook_wakes_a_session_mx_has_no_record_of(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    agent = {"base": "claude", "pid": os.getpid(), "started": base_harness.began(os.getpid()), "session": "no-record", "pane": "%7"}
    mailbox.deposit("no-record", msg("j-1", about="job:j-1"))
    woken: list[str] = []
    monkeypatch.setattr(base_harness.ADAPTERS["claude"], "wake", lambda text, addr, mid="", **_: (woken.append(mid) or True, "%7"))
    monkeypatch.setattr(crossing, "started", lambda *args: link.main(list(args)))
    record_hook.wake_other("no-record", agent, msg("j-1", about="job:j-1"))
    assert woken == ["j-1"]


def test_a_link_that_waits_is_dialled_again_but_not_by_what_starts_only_links_nobody_holds(world: World) -> None:
    world.asks(LAP, PC, "build")
    with world[LAP].here():
        world.woken.clear()
        crossing.start_links(unheld=True)
        assert world.woken == [(LAP, "keep", PC)]
        link.Hold(PC).says("waiting", "No route to host")
        crossing.start_links(unheld=True)
        assert len(world.woken) == 1
        crossing.start_links()
        assert len(world.woken) == 2


def test_nothing_starts_while_deliveries_are_stopped_and_a_link_is_a_process_of_its_own(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    ran = []
    monkeypatch.setattr(crossing.subprocess, "Popen", lambda command, **how: ran.append((command[-2:], how["start_new_session"])))
    started = crossing.started
    world.asks(LAP, PC, "build")
    with world[LAP].here():
        mailbox.stop_deliveries()
        crossing.start_links()
        mailbox.start_deliveries()
        monkeypatch.setattr(crossing, "started", started)
        crossing.start_links({CI})
        crossing.start_links()
        link.wake("s", "m")
    assert ran == [(["keep", PC], True), (["s", "m"], True)]


def test_what_it_does_is_said_and_what_it_does_not_know_refused(capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    for args, code in ((["--help"], 0), (["dance"], 64), (["asks", PC, "--now"], 64)):
        monkeypatch.setattr(sys, "argv", ["link.py", *args])
        with pytest.raises(SystemExit) as ended:
            runpy.run_path(link.__file__, run_name="__main__")
        assert ended.value.code == code
        assert "keep MACHINE" in (capsys.readouterr().out if code == 0 else capsys.readouterr().err)
