"""Checks for `idle-caches`, which keeps the prompt cache of idle sessions alive. Run: make test, or pytest on this file.

The sessions are the stand-ins of `record_checks.py`, and the model's API is one that keeps a prompt for an hour after its last
read, by which each expectation is made. `test_record_full_path.py` renews a session of the real Claude Code.
"""

import json
import runpy
import subprocess
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest

import base_harness
from record_checks import Agy, Claude, Harness, Machine, Pi, lines, script

caches = script("idle-caches")
MINUTE = 60


class World:
    """One machine, its clock, a timer that runs a pass every 5 minutes while the machine is awake, and the API's cache."""

    def __init__(self, machine: Machine, run: Callable[..., subprocess.CompletedProcess]) -> None:
        self.machine, self.run, self.now, self.began = machine, run, 1.8e9, 1.8e9
        self.read_at: dict[str, float] = {}  # when each session's prompt was last read or written
        self.left: set[str] = set()  # what renewals asked, each of which leaves an entry of its own that ends with its question
        self.lives, self.size = 3600, 500_000
        self.asked: list[tuple[int, list[str], dict[str, str], str]] = []  # each renewal: the minute, its command, environment and directory
        self.fails = ""

    def session(self, kind: type[Harness] = Claude, turns: bool = True, context: str = "") -> Harness:
        session = self.machine.start(kind, context)
        (session.proc / "environ").write_text(f"HOME={self.machine.home}\0CLAUDE_CONFIG_DIR={session.pages()}\0PATH=/its/own=path\0")
        if turns:
            self.turn(session)
        return session

    def turn(self, session: Harness) -> None:
        """A prompt and its answer: written down as Claude Code does, a line for each block of it, beside a subagent's
        call and a line of its own that is none."""
        session.say()
        used = self.call(session.context)
        said = {"id": f"msg-{self.now}", "model": "claude-opus-5-6", "usage": used, "content": []}
        lines(session.transcript(), *(self.entry(said, ago) for ago in (9, 0)), self.entry(said | {"id": "msg-side", "usage": self.usage(9, 9)}, isSidechain=True),
              self.entry(said | {"id": "msg-own", "model": "<synthetic>"}))
        session.ends_turn()

    def entry(self, message: dict, ago: float = 0, **more: object) -> dict:
        return {"type": "assistant", "timestamp": datetime.fromtimestamp(self.now - ago, UTC).isoformat(), "message": message} | more

    def call(self, context: str) -> dict:
        warm = self.now - self.read_at.get(context, 0) < self.lives
        self.read_at[context] = self.now
        return self.usage(self.size, 300) if warm else self.usage(20_000, self.size - 19_700)

    def usage(self, read: int, wrote: int) -> dict:
        kind = {3600: "ephemeral_1h_input_tokens", 300: "ephemeral_5m_input_tokens"}[self.lives]
        return {"input_tokens": 2, "cache_read_input_tokens": read, "cache_creation_input_tokens": wrote, "cache_creation": {kind: wrote}}

    def ran(self, command: list[str], input: str, env: dict[str, str], cwd: object, **_: object) -> subprocess.CompletedProcess:
        self.asked.append((round((self.now - self.began) / MINUTE), command, env, str(cwd)))
        if self.fails:
            return subprocess.CompletedProcess(command, 1, "", self.fails)
        used = self.usage(self.size, 300) if input in self.left else self.call(command[command.index("--fork") + 1])
        self.left.add(input)
        return subprocess.CompletedProcess(command, 0, json.dumps({"result": "ok", "usage": used, "cost_usd": 0.1}), "")

    def until(self, minute: float, awake: bool = True, **given: float) -> None:
        """The clock goes on to that minute."""
        while (step := self.now + 5 * MINUTE) <= self.began + minute * MINUTE:
            self.now = step
            if awake:
                self.passes(**given)
        self.now = self.began + minute * MINUTE

    def passes(self, **given: float) -> str:
        return self.run(lambda: caches.renew(**given)).stdout

    def shown(self, *given: str) -> dict:
        return json.loads(self.run(caches.main, "show", "--json", *given).stdout)

    def drawn(self, *given: str) -> str:
        return self.run(caches.main, "show", *given).stdout

    @property
    def renewed_at(self) -> list[int]:
        return [minute for minute, *_ in self.asked]


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, in_process: Callable[..., subprocess.CompletedProcess]) -> World:
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setattr(tempfile, "tempdir", None)
    for variable in ("CLAUDE_CONFIG_DIR", "CLAUDE_ACCOUNT", "NO_COLOR"):
        monkeypatch.delenv(variable, raising=False)
    machine = Machine("lamp", tmp_path / "lamp" / "max", monkeypatch)
    machine.sits()
    world = World(machine, in_process)
    monkeypatch.setattr(caches, "time", SimpleNamespace(time=lambda: world.now, strftime=time.strftime, localtime=time.localtime))
    monkeypatch.setattr(caches, "subprocess", SimpleNamespace(run=world.ran))
    return world


@pytest.mark.parametrize("back, renewed_at, cold", [
    (54, [50], False), (109, [50, 100], False), (255, [50, 100, 150, 200], False), (265, [50, 100, 150, 200], True)])
def test_a_session_that_goes_on_within_an_hour_of_the_last_of_four_renewals_finds_its_cache(world: World, back: int, renewed_at: list[int], cold: bool) -> None:
    session = world.session()
    world.until(back)
    world.turn(session)
    world.until(back + 5)
    [pause] = world.shown()["ended"]
    assert world.renewed_at == renewed_at
    assert (pause["ended"] - pause["since"], pause["how"], pause["found"]["cold"]) == (back * MINUTE, "went on", cold)
    assert [(one["at"] - pause["since"], one["read"], one["wrote"], one["cold"], one["cost_usd"]) for one in pause["renewals"]] == [
        (at * MINUTE, 500_000, 300, False, 0.1) for at in renewed_at]
    record = base_harness.by_context(session.context)
    assert (pause["session"], pause["code"], pause["context"], pause["size"]) == (record["id"], record["code"], session.context, 500_302)


def test_the_number_and_the_time_of_the_renewals_are_a_setting(world: World) -> None:
    world.session()
    world.until(20, times=6, every=30)
    world.now += 10 * MINUTE
    assert world.run(caches.main, "renew", "--times", "6", "--every", "30").returncode == 0
    world.until(400, times=6, every=30)
    assert world.renewed_at == [30, 60, 90, 120, 150, 180]
    refused = world.run(caches.main, "renew", "--every", "60")
    assert (refused.returncode, "below 60" in refused.stderr) == (1, True)


def test_a_pause_shorter_than_the_first_renewal_is_not_written_down(world: World) -> None:
    session = world.session()
    world.until(45)
    world.turn(session)
    world.until(90)
    assert (world.asked, world.shown()["ended"]) == ([], [])


def test_a_renewal_that_finds_the_cache_gone_is_the_last_of_its_pause_and_not_of_the_next(world: World) -> None:
    session = world.session()
    world.until(40)
    world.read_at.clear()
    world.until(300)
    assert world.renewed_at == [50]
    assert [one["cold"] for one in world.shown()["open"][0]["renewals"]] == [True]
    world.turn(session)
    world.until(355)
    assert world.renewed_at == [50, 350]


def test_a_machine_that_slept_past_the_hour_renews_nothing_and_writes_the_pause_down(world: World) -> None:
    session = world.session()
    world.until(20)
    world.until(480, awake=False)
    world.passes()
    assert world.asked == []
    world.turn(session)
    world.now += MINUTE
    world.turn(session)  # which finds what the first wrote
    world.passes()
    [pause] = world.shown()["ended"]
    assert (pause["renewals"], pause["ended"] - pause["since"], pause["found"]["cold"]) == ([], 480 * MINUTE, True)


def test_a_pause_that_nobody_ended_is_written_down_and_read_back(world: World) -> None:
    session = world.session()
    world.until(600)
    shown = world.shown()
    [pause] = shown["open"]
    assert (len(pause["renewals"]), pause["ended"], pause["warm_until"]) == (4, None, world.began + 260 * MINUTE)
    session.killed()
    world.passes()
    shown = world.shown()
    assert (shown["open"], [(p["how"], p["ended"] - p["since"], p["found"], len(p["renewals"])) for p in shown["ended"]]) == ([], [("closed", 600 * MINUTE, None, 4)])
    world.now += 2 * 86400
    assert (world.shown()["ended"], len(world.shown("--days", "3")["ended"])) == ([], 1)


def test_a_session_closed_and_resumed_without_a_word_goes_on_with_its_pause(world: World) -> None:
    session = world.session()
    world.until(55)
    session.killed()
    world.until(65)
    world.session(turns=False, context=session.context).resume(session.context)
    world.until(120)
    assert world.renewed_at == [50, 100]
    assert ([len(pause["renewals"]) for pause in world.shown()["open"]], world.shown()["ended"]) == ([2], [])


def small(world: World) -> None:
    world.size = 59_000
    world.session()


def short_lived(world: World) -> None:
    world.lives = 300
    world.session()


def closed(world: World) -> None:
    world.session().killed()


def cleared(world: World) -> None:
    world.session().clear()


def compacted(world: World) -> None:
    compacts(world.session())


def at_work(world: World) -> None:
    world.session().say()


def unrecorded(world: World) -> None:
    world.session()
    for record in base_harness.records().glob("*.json"):
        record.unlink()


def in_print_mode(world: World) -> None:
    session = world.session()
    entry = session.pages() / "sessions" / f"{session.pid}.json"
    entry.write_text(json.dumps(json.loads(entry.read_text()) | {"entrypoint": "sdk-cli"}))


def held_by_another(world: World) -> None:
    """A second window that has the session open too, and never went on with it."""
    session = world.session()
    world.machine.start(Claude, session.context)
    session.killed()


def of(kind: type[Harness], world: World) -> None:
    world.session(kind, turns=False).turn()


@pytest.mark.parametrize("left_alone", [small, short_lived, closed, cleared, compacted, at_work, unrecorded, in_print_mode, held_by_another, partial(of, Agy), partial(of, Pi)],
                         ids=lambda case: case.args[0].name if isinstance(case, partial) else case.__name__)
def test_what_has_no_cache_worth_keeping_is_left_alone(world: World, left_alone: Callable[[World], None]) -> None:
    left_alone(world)
    world.until(300)
    assert (world.asked, world.shown()["open"], world.shown()["ended"]) == ([], [], [])


def compacts(session: Harness) -> None:
    lines(session.transcript(), {"type": "system", "subtype": "compact_boundary"})


@pytest.mark.parametrize("ends, goes_on, how", [(Claude.clear, False, "closed"), (compacts, False, "compacted"), (compacts, True, "compacted")],
                         ids=["cleared", "compacted", "compacted and gone on with before the next pass"])
def test_a_context_that_is_cleared_or_compacted_ends_its_pause(world: World, ends: Callable[[Claude], object], goes_on: bool, how: str) -> None:
    session = world.session()
    world.until(60)
    ends(session)
    if goes_on:
        world.read_at.clear()  # whose prompt is a new one
        world.turn(session)
    world.until(100)
    assert (world.renewed_at, [(pause["how"], pause["found"]) for pause in world.shown()["ended"]]) == ([50], [(how, None)])


def test_a_session_that_waits_for_its_users_word_is_renewed(world: World) -> None:
    session = world.session()
    session.registers("waiting")
    world.until(60)
    assert world.renewed_at == [50]


def test_a_renewal_that_failed_is_tried_again_while_the_cache_lives(world: World) -> None:
    world.session()
    world.fails = "the network is away"
    world.until(50)
    world.fails = ""
    world.until(300)
    assert world.renewed_at == [50, 55, 105, 155, 205]
    assert world.shown()["open"][0]["renewals"][0] == {"at": world.began + 50 * MINUTE, "failed": "the network is away"}


def test_a_session_whose_process_is_gone_as_it_is_renewed_is_not(world: World) -> None:
    (world.session().proc / "environ").unlink()
    world.until(50)
    [failed] = world.shown()["open"][0]["renewals"]
    assert "environ" in failed["failed"]


def test_a_renewal_runs_as_its_session_does_and_leaves_nothing(world: World, tmp_path: Path) -> None:
    session = world.session()
    world.until(50)
    [(_, command, environment, cwd)] = world.asked
    assert (environment, cwd) == ({"HOME": str(world.machine.home), "CLAUDE_CONFIG_DIR": str(session.pages()), "PATH": "/its/own=path"}, str(world.machine.cwd))
    assert command[command.index("--site") + 1] == "idle-cache"
    assert command[command.index("--about") + 1] == str(session.transcript())
    needs, takes_none = [], {"--no-hooks", "--unsaved", "--apart"}
    words = iter(command[command.index("--model"):])
    needs = [(word[2:], "" if word in takes_none else next(words)) for word in words]
    argv = base_harness.launch(base_harness.Ask(tuple(needs), "idle-cache", tmp_path)).argv
    assert argv[argv.index("--model") + 1] == "claude-opus-5-6"
    assert argv[argv.index("--resume"):][:3] == ["--resume", session.context, "--fork-session"]
    assert '{"disableAllHooks": true}' in argv and "--no-session-persistence" in argv


def test_renew_env_sets_variables_over_the_sessions_own_and_refuses_bad_ones(world: World) -> None:
    session = world.session()
    world.now += 50 * MINUTE
    for bad, hidden in (("NO_EQUALS", "NO_EQUALS"), ("=secret-value", "secret-value")):
        refused = world.run(caches.main, "renew", "--env", bad)
        assert (refused.returncode, world.asked) == (1, [])
        assert "NAME=VALUE" in refused.stderr and hidden not in refused.stderr
    passed = world.run(caches.main, "renew", "--env", "EXTRA=first", "--env", "PATH=/over=ridden", "--env", "EMPTY=", "--env", "EXTRA=second")
    assert passed.returncode == 0
    assert "/over=ridden" not in passed.stdout + passed.stderr and "second" not in passed.stdout + passed.stderr
    [(_, _, environment, _)] = world.asked
    assert environment == {"HOME": str(world.machine.home), "CLAUDE_CONFIG_DIR": str(session.pages()), "PATH": "/over=ridden", "EXTRA": "second", "EMPTY": ""}


def test_stop_stops_every_pass_until_start(world: World) -> None:
    world.session()
    world.run(lambda: runpy.run_path(caches.__file__, run_name="__main__"), "stop")
    world.until(55)
    assert (world.asked, "stopped" in world.passes(), "Stopped" in world.drawn()) == ([], True, True)
    world.run(caches.main, "start")
    world.passes()
    assert world.renewed_at == [55]


def test_a_pass_beside_one_that_still_runs_does_nothing(world: World) -> None:
    world.session()
    world.until(49)
    world.now += 5 * MINUTE
    with caches.alone():
        assert "another pass" in world.passes()
    assert world.asked == []


def test_what_is_shown_tells_what_was_renewed_what_it_cost_and_whether_anything_runs(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    assert "No pass has run here" in world.drawn()
    session, other = world.session(), world.session()
    session.named("Fix the board")
    session.ends_turn()
    world.until(60)
    world.turn(session)
    world.fails = "no network"
    world.until(100)
    shown = world.drawn()
    code, others = (base_harness.by_context(s.context)["code"] for s in (session, other))
    assert "last looked 0m ago" in shown and "\033" not in shown
    assert [line for line in shown.splitlines() if code in line and "Fix the board" in line and "1h 00m" in line and "went on, from the cache" in line]
    assert [line for line in shown.splitlines() if others in line and "1h 40m" in line and "warm until" in line]
    assert "2 renewals for $0.20, 0 of them found the cache gone; 1 failed" in shown and "not renewed: no network" in shown
    assert "1 sessions went on, 1 of them from the cache" in shown
    world.now += 60 * MINUTE
    assert "No pass has run for 1h 00m" in world.drawn() and "cold since" in world.drawn()
    monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)
    assert "\033[" in world.drawn() and "\033" not in world.drawn("--plain")
