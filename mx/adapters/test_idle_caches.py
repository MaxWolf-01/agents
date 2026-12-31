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
        self.typed: list[tuple[int, str]] = []  # what was typed into a session's pane and sent: the minute, the text
        self.panes: dict[str, tuple[Harness, str]] = {}  # each pane's session, and what stands in its input box
        self.asked_for = lambda session: self.turn(session)  # what a session does with what was typed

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
        lines(session.transcript(), {"type": "user", "timestamp": datetime.fromtimestamp(self.now - 20, UTC).isoformat(), "message": {"content": "go on"}})
        used = self.call(session.context)
        said = {"id": f"msg-{self.now}", "model": "claude-opus-5-6", "usage": used, "content": []}
        lines(session.transcript(), *(self.entry(said, ago) for ago in (9, 0)), self.entry(said | {"id": "msg-side", "usage": self.usage(9, 9)}, isSidechain=True),
              self.entry(said | {"id": "msg-own", "model": "<synthetic>"}))
        session.ends_turn()

    def entry(self, message: dict, ago: float = 0, **more: object) -> dict:
        return {"type": "assistant", "timestamp": datetime.fromtimestamp(self.now - ago, UTC).isoformat(), "message": message} | more

    def prompt(self, content: str, ago: float = 0, **more: object) -> dict:
        return self.entry({"content": content}, ago) | {"type": "user"} | more

    def call(self, context: str) -> dict:
        warm = self.now - self.read_at.get(context, 0) < self.lives
        self.read_at[context] = self.now
        return self.usage(self.size, 300) if warm else self.usage(20_000, self.size - 19_700)

    def answer(self, session: Harness) -> dict:
        return self.entry({"id": f"msg-{self.now}-more", "model": "claude-opus-5-6", "usage": self.call(session.context), "content": []})

    def usage(self, read: int, wrote: int) -> dict:
        kind = {3600: "ephemeral_1h_input_tokens", 300: "ephemeral_5m_input_tokens"}[self.lives]
        return {"input_tokens": 2, "cache_read_input_tokens": read, "cache_creation_input_tokens": wrote, "cache_creation": {kind: wrote}, "output_tokens": 1000}

    def ran(self, command: list[str], input: str, env: dict[str, str], cwd: object, **_: object) -> subprocess.CompletedProcess:
        self.asked.append((round((self.now - self.began) / MINUTE), command, env, str(cwd)))
        if self.fails:
            return subprocess.CompletedProcess(command, 1, "", self.fails)
        used = self.usage(self.size, 300) if input in self.left else self.call(command[command.index("--fork") + 1])
        self.left.add(input)
        return subprocess.CompletedProcess(command, 0, json.dumps({"result": "ok", "usage": used, "cost_usd": 0.1}), "")

    def in_tmux(self, session: Harness, box: str = "") -> Harness:
        environ = session.proc / "environ"
        environ.write_text(environ.read_text() + f"TMUX=/tmp/tmux\0TMUX_PANE={session.pane}\0")
        self.panes[session.pane] = session, box
        return session

    def tmux(self, command: str, *args: str, given: str | None = None) -> subprocess.CompletedProcess:
        """Claude Code's input box in each pane, as tmux shows it and types into it."""
        if command == "load-buffer":
            self.buffer, said = given, ""
        elif (pane := args[args.index("-t") + 1]) not in self.panes:
            return subprocess.CompletedProcess(args, 1, "", "no such pane")
        else:
            session, box = self.panes[pane]
            said = {"#{pane_pid}": f"{session.pid}", "#{pane_in_mode}": "0"}.get(args[-1], f"done\n{'─' * 9}\n❯{box and ' '}{box}\n{'─' * 9}\n")
            if command == "paste-buffer":
                self.panes[pane] = session, box + self.buffer
            elif command == "send-keys":
                self.panes[pane] = session, ""
                self.typed.append((round((self.now - self.began) / MINUTE), box))
                name, given = box.split(" ", 1)
                lines(session.transcript(), self.prompt(f"<command-name>{name}</command-name>\n<command-args>{given}</command-args>"))
                self.asked_for(session)
        return subprocess.CompletedProcess(args, 0, said, "")

    def hands_off(self, session: Harness) -> None:
        """It writes the handoff, and the container hub clears its context and has the fresh one, of 100,000 tokens, pick it up."""
        self.turn(session)
        wrote = session.context
        session.clear()
        session.say()
        session.picks_up(wrote)
        self.size = 100_000
        self.turn(session)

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
    monkeypatch.setattr(caches, "subprocess", SimpleNamespace(run=world.ran, SubprocessError=subprocess.SubprocessError))
    monkeypatch.setattr(caches, "agent_repo_at", lambda cwd: cwd / "agent")
    monkeypatch.setattr(base_harness, "hub_runs", lambda: True)
    monkeypatch.setattr(base_harness, "own_tmux", world.tmux)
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


def test_a_large_session_idle_through_its_last_renewal_hands_off_while_its_cache_is_warm(world: World) -> None:
    """The dollars are worked out by hand from Opus 5.6's list prices: 4 in, 8 written to the cache, 0.20 read from it
    and 20 out, per million tokens."""
    session = world.in_tmux(world.session())
    before = session.context
    world.asked_for = world.hands_off
    world.until(240)
    assert world.typed == []
    world.until(255)
    [(minute, text)] = world.typed
    assert minute == 250 and text.startswith("/mx:handoff ") and "away for 4h 10m" in text and "`goes-on: here`" in text
    [pause] = world.shown()["ended"]
    assert (pause["context"], pause["how"], pause["found"]["cold"]) == (before, "asked to hand off", False)
    assert pause["came_of"] == {"context": session.context, "back": None, "spent_usd": pytest.approx(0.122408 + 0.666408), "saved_usd": None}
    assert "handed off for $0.79, and its user has not come back" in world.drawn()
    assert "1 asked to hand off, for $0.79: 0 whose user came back saved $0.00, and $0.79 was for nothing so far" in world.drawn()
    assert "0 sessions went on" in world.drawn()
    world.until(900)
    assert len(world.typed) == 1, "the fresh context is small"
    world.turn(session)
    [came] = [pause["came_of"] for pause in world.shown()["ended"] if pause["came_of"]]
    assert came["back"] == world.now - 20
    assert (came["spent_usd"], came["saved_usd"]) == (pytest.approx(0.788816), pytest.approx(500_302 * 8e-6 + 0.02 - 0.788816 - 0.666408))
    assert "its user came back after 14h 59m, which saved $2.57" in world.drawn()
    assert "1 whose user came back saved $2.57, and $0.00 was for nothing so far" in world.drawn()


def test_a_user_who_comes_back_while_the_old_cache_would_have_lived_makes_a_hand_off_a_loss(world: World) -> None:
    session = world.in_tmux(world.session())
    world.asked_for = world.hands_off
    world.until(255)
    world.turn(session)
    [pause] = world.shown()["ended"]
    assert pause["came_of"]["saved_usd"] == pytest.approx(500_302 * 0.2e-6 + 0.02 - 0.788816 - (100_000 * 0.2 + 300 * 8 + 2 * 4 + 1000 * 20) / 1e6)
    assert "which saved -$0.71" in world.drawn()


RELOADS = "<command-name>/reload-plugins</command-name>"


@pytest.mark.parametrize("wrote", [
    [{"content": "Job build ended with exit 0."}], [{"content": "a skill's body", "isMeta": True}],
    [{"content": "<task-notification>done</task-notification>", "origin": {"kind": "task-notification"}}],
    [{"content": RELOADS, "uuid": "reload"}, {"type": "system", "subtype": "local_command", "parentUuid": "reload"}]],
    ids=["a job", "a skill", "a task", "a command that reaches no model"])
def test_what_nobody_typed_in_the_fresh_context_is_not_its_user_coming_back(world: World, wrote: list[dict]) -> None:
    session = world.in_tmux(world.session())
    world.asked_for = world.hands_off
    world.until(255)
    world.now += 5 * MINUTE
    lines(session.transcript(), *(world.prompt(entry.get("content", ""), 30) | entry for entry in wrote), world.answer(session))
    [came] = [pause["came_of"] for pause in world.shown()["ended"]]
    assert (came["back"], came["saved_usd"]) == (None, None)


def test_a_user_who_writes_while_the_handoff_is_picked_up_is_back(world: World) -> None:
    session = world.in_tmux(world.session())
    world.asked_for = world.hands_off
    world.until(255)
    queued = {"type": "attachment", "attachment": {"type": "queued_command", "commandMode": "prompt", "prompt": "and the board"}}
    lines(session.transcript(), world.prompt("", 60) | queued, world.answer(session))
    assert world.shown()["ended"][0]["came_of"]["back"] == world.now - 60


def test_a_context_that_was_kept_is_asked_once_and_counts_as_spent_for_nothing(world: World) -> None:
    session = world.in_tmux(world.session())
    world.until(600)
    assert len(world.typed) == 1
    [pause] = world.shown()["ended"]
    assert pause["came_of"] == {"context": "", "back": None, "spent_usd": pytest.approx(0.122408), "saved_usd": None}
    assert "wrote a handoff for $0.12, and has kept its context" in world.drawn() and "$0.12 was for nothing so far" in world.drawn()
    assert "asked before" in world.shown()["open"][0]["handoff"]["failed"]


@pytest.mark.parametrize("cleared_later", [False, True])
def test_a_context_that_its_user_works_on_in_counts_the_handoff_alone(world: World, cleared_later: bool) -> None:
    session = world.in_tmux(world.session())
    world.until(255)
    for _ in range(3):
        world.now += MINUTE
        world.turn(session)
    if cleared_later:
        session.clear()
        world.turn(session)
    assert world.shown()["ended"][0]["came_of"] == {"context": "", "back": None, "spent_usd": pytest.approx(0.122408), "saved_usd": None}


def test_calls_at_fast_speed_have_no_known_price(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    usage = world.usage
    monkeypatch.setattr(world, "usage", lambda *given: usage(*given) | {"speed": "fast"})
    world.in_tmux(world.session())
    world.until(255)
    assert world.shown()["ended"][0]["came_of"]["spent_usd"] is None


def test_a_session_whose_shell_still_runs_in_the_background_hands_off(world: World) -> None:
    session = world.in_tmux(world.session())
    session.registers("shell")
    world.until(255)
    assert [minute for minute, _ in world.typed] == [250]


def test_a_model_without_a_known_price_hands_off_and_says_so(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delitem(base_harness.ADAPTERS["claude"].PRICES, "claude-opus-5-6")
    session = world.in_tmux(world.session())
    world.asked_for = world.hands_off
    world.until(255)
    world.turn(session)
    [pause] = world.shown()["ended"]
    assert pause["came_of"]["back"] and (pause["came_of"]["spent_usd"], pause["came_of"]["saved_usd"]) == (None, None)
    assert "handed off at an unknown price; its user came back after" in world.drawn()


def draft(world: World, session: Harness) -> None:
    world.panes[session.pane] = session, "and then the"


def said_done(world: World, session: Harness) -> None:
    turns = session.pages() / "session-pages" / session.context / "turns"
    turns.mkdir(parents=True)
    for number, headline in ((9, "The board is fixed"), (10, "Closable: the board, fixed")):
        (turns / f"{number:02d}.md").write_text(f"---\nturn: {number}\n---\n\n# {headline}\n")


def waits(world: World, session: Harness) -> None:
    session.registers("waiting")


def outside_tmux(world: World, session: Harness) -> None:
    del world.panes[session.pane]


def no_hub(world: World, session: Harness) -> None:
    base_harness.hub_runs = lambda: False


def no_agent_repo(world: World, session: Harness) -> None:
    caches.agent_repo_at = lambda cwd: None


def tmux_hangs(world: World, session: Harness) -> None:
    def hangs(*_: object, **__: object) -> None:
        raise subprocess.TimeoutExpired("tmux", 10)
    base_harness.own_tmux = hangs


def goes_to_work(world: World, session: Harness) -> None:
    """A turn begins after the pass has looked at every session."""
    caches.agent_repo_at = lambda cwd: session.registers("busy") or cwd


@pytest.mark.parametrize("kept_from_it, why", [
    (draft, "holds something"), (said_done, "it said it is done"), (waits, "waits for its user's word"), (outside_tmux, "no tmux pane holds it"),
    (no_hub, "no container hub"), (no_agent_repo, "no project with an agent repo"), (tmux_hangs, "timed out"), (goes_to_work, "it is at work")])
def test_a_session_that_is_not_to_hand_off_is_left_as_it_is_and_show_says_why(world: World, kept_from_it: Callable[[World, Harness], None], why: str) -> None:
    session = world.in_tmux(world.session())
    world.until(249)
    kept_from_it(world, session)
    world.now = world.began + 250 * MINUTE
    assert "not handed off" in world.passes()
    [pause] = world.shown()["open"]
    assert (world.typed, len(pause["renewals"]), why in pause["handoff"]["failed"]) == ([], 4, True), pause["handoff"]
    assert f"not handed off: {pause['handoff']['failed']}" in world.drawn()
    world.turn(session)
    world.now += 5 * MINUTE
    world.passes()
    assert world.shown()["ended"][0]["how"] == "went on"


def test_a_draft_that_is_sent_off_in_time_leaves_the_session_free_to_hand_off(world: World) -> None:
    world.size = 300_000 - 302  # the least that hands off
    session = world.in_tmux(world.session(), box="and then the")
    world.until(250)
    world.panes[session.pane] = session, ""
    world.until(255)
    assert [minute for minute, _ in world.typed] == [255]


def under_its_size(world: World) -> None:
    world.size = 299_000


def cache_gone(world: World) -> None:
    world.read_at.clear()


@pytest.mark.parametrize("spared", [under_its_size, cache_gone])
def test_a_smaller_session_and_one_whose_cache_is_gone_do_not_hand_off(world: World, spared: Callable[[World], None]) -> None:
    if spared is under_its_size:
        spared(world)
    world.in_tmux(world.session())
    world.until(195)
    spared(world)
    world.until(400)
    assert (world.typed, world.shown()["open"][0]["handoff"]) == ([], None)


def test_a_machine_that_slept_past_the_end_of_the_cache_hands_nothing_off(world: World) -> None:
    world.in_tmux(world.session())
    world.until(205)
    world.until(300, awake=False)
    world.passes()
    assert world.typed == []
