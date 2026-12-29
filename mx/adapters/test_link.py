"""The process that holds a link: its clocks, its lock, and what it makes of each way a line ends, with the machine at the other end
in this process and ssh and time stood in for.

Run: make test TESTS=mx/adapters/test_link.py
"""

import io
import json
import os
import signal
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

import base_harness
import crossing
import job_mail
import link
import mailbox
from crossing_checks import CI, LAP, PC, World, silent, world_of
from mailbox_checks import CONTEXT, DEAD_PID, SESSION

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

    def __init__(self, world: World, at: str, to: str, first: bytes = b"Welcome\njob answers\n{\"hello\": {}}\n", quiet: bool = False):
        self.world, self.at, self.quiet = world, at, quiet
        self.side = crossing.Side(to, lambda session, message: world.woken.append((at, session, message)))
        self.out, self.feed = os.pipe()
        os.write(self.feed, first)
        self.stdin, self.stdout = self, SimpleNamespace(fileno=lambda: self.out)
        self.stderr, self.returncode = io.BytesIO(b"motd\njob answers\n"), 0
        self.last = b""
        self.heard: list[dict] = []

    def write(self, text: bytes) -> None:
        for raw in text.splitlines():
            line = json.loads(raw)
            self.heard.append(line)
            if self.quiet:
                continue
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
    return SimpleNamespace(stdin=io.BytesIO(), stdout=SimpleNamespace(fileno=lambda: out), stderr=io.BytesIO(said), returncode=code, wait=lambda _=0: code, kill=lambda: None)


NO_ROUTE = b"ssh: connect to host pc port 22: No route to host\n"


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    with world_of(tmp_path, LAP, PC, CI) as made:
        yield made


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(link, "time", SimpleNamespace(monotonic=clock.monotonic, time=time.time))
    monkeypatch.setattr(link, "slept", lambda: clock.slept)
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

        def popen(command: list[str], **_: object) -> object:
            asked.append(command)
            line = left.pop(0) if len(left) > 1 else left[0]
            return line() if callable(line) else line

        monkeypatch.setattr(link.subprocess, "Popen", popen)
        return asked

    return of


def state_of(peer: str) -> dict:
    return json.loads(link.state_file(peer).read_text())


# ---- the end that dials ------------------------------------------------------------


def test_a_link_brings_the_end_and_is_gone_once_nothing_is_owed(world: World, clock: Clock, dials: Callable) -> None:
    id = world.asks(LAP, PC, "build")
    world[PC].ends_job("build")
    asked = dials(lambda: There(world, PC, LAP))
    with world[LAP].here():
        link.keep(PC)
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
        link.keep(PC)
    assert clock.pauses[:8] == [1, 2, 4, 8, 15, 30, 60, 60]
    assert told_at[0] - 300 == 600  # looked at as the pause after it is over
    assert clock.pauses[-3:] == [300, 300, 300]
    assert [w for w in world.woken if "silent" in w[-1]] == [(LAP, "wake", SESSION, f"{id}:remind:silent")]
    assert world[LAP].reads() == [id]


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
        link.keep(PC)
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
        link.keep(PC)
    assert states[0] == ("old", "its mx knows no link yet", 300)
    assert states[1] == ("waiting", "it is dialling this machine itself", 2)
    assert not world[LAP].mail()


def test_a_line_that_says_nothing_is_lost_and_one_that_stands_is_kept_awake(world: World, clock: Clock, dials: Callable) -> None:
    world.asks(LAP, PC, "build")
    line = There(world, PC, LAP)
    dials(line)
    clock.during = lambda: mailbox.stop_deliveries()
    with world[LAP].here():
        link.keep(PC)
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
        link.keep(PC)
    assert clock.pauses == [1, 2]


def test_a_second_keeper_has_the_first_try_again_at_once(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    signs = []
    monkeypatch.setattr(link.os, "kill", lambda pid, sign: signs.append((pid, sign)))
    with world[LAP].here():
        first = link.Hold(PC)
        assert first.taken()
        link.keep(PC)
        assert signs == []  # it has not said yet who it is
        first.says("waiting")
        link.keep(PC)
    assert signs == [(os.getpid(), signal.SIGUSR1)]


def test_what_was_written_down_as_a_keeper_ended_is_taken_up(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    rounds = []
    monkeypatch.setattr(link.signal, "signal", lambda *_: None)
    monkeypatch.setattr(link.signal, "pthread_sigmask", lambda *_: None)

    def dials(hold: link.Hold, peer: str) -> None:
        rounds.append(peer)
        if len(rounds) == 2:
            mailbox.stop_deliveries()

    monkeypatch.setattr(link, "dials", dials)
    with world[LAP].here():
        base_harness.claim(SESSION, PC, 0)
        link.keep(PC)
        assert rounds == [PC, PC]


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
        link.serve(peer)
    return [json.loads(line) for line in said.getvalue().splitlines()]


def test_the_end_that_is_dialled_says_what_it_owes_and_goes_with_the_other(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    id = world.asks(LAP, PC, "build")
    said = serves(world, monkeypatch, PC, LAP, {"owes": False}, {"bye": {}})
    assert [next(iter(line)) for line in said] == ["hello", "expect", "owes", "owes"]  # it still owes, so it does not say bye
    assert ("agent@pc", "keep", LAP) in world.woken  # the line was lost, so this end dials
    with world[PC].here():
        assert state_of(LAP)["state"] == "waiting"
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
    monkeypatch.setattr(link.base_harness, "wake_session", lambda *args: woken.append(args))
    id = world.asks(LAP, PC, "build")
    world.talks(LAP, PC)
    silent(world, LAP, PC)
    with world[LAP].here():
        link.main(["wake", SESSION, f"{id}:remind:silent"])
        link.main(["wake", SESSION, "gone"])
    assert [(session, message) for session, _, _, message in woken] == [(SESSION, f"{id}:remind:silent")]


def test_job_mail_names_the_links_held_and_why_one_waits(world: World, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    id = world.asks(LAP, PC, "build")
    world[PC].ends_job("build")
    with world[PC].here():
        mailbox.sweep_jobs()
        assert job_mail.main(["--plain"]) == 0
        assert "link to" not in capsys.readouterr().out
        link.Hold(LAP).says("waiting", "No route to host")
        link.Hold(CI).says("linked")
        link.state_file("max@gone").write_text(json.dumps({"pid": DEAD_PID, "began": "1", "state": "linked", "since": 0, "why": ""}))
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


def test_what_it_does_is_said_and_what_it_does_not_know_refused(capsys: pytest.CaptureFixture) -> None:
    for args, code in ((["--help"], 0), (["dance"], 64), (["asks", PC, "--now"], 64)):
        with pytest.raises(SystemExit) as ended:
            link.main(args)
        assert ended.value.code == code
        assert "keep MACHINE" in (capsys.readouterr().out if code == 0 else capsys.readouterr().err)


def test_the_words_of_a_link_reach_its_two_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    ran = []
    for name in ("keep", "serve"):
        monkeypatch.setattr(link, name, lambda peer, name=name: ran.append((name, peer)))
        link.main([name, PC])
    assert ran == [("keep", PC), ("serve", PC)]


def test_time_suspended_is_what_the_clock_that_stops_meanwhile_lacks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(link.time, "clock_gettime", {time.CLOCK_BOOTTIME: 5000.0, time.CLOCK_MONOTONIC: 1400.0}.get)
    assert link.slept() == 3600
