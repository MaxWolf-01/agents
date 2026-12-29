"""A job's end and a session's mail between machines: several stand-ins for one in this process, each with a home of its own, and lines
between them that break anywhere.

Run: make test TESTS=mx/adapters/test_crossing.py
"""

import contextlib
import itertools
import json
import os
import shutil
import tempfile
import time
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import base_harness
import crossing
import mailbox
import operation_record
from operation_record import IN_A_HOME, gone_to, is_here, let_go_to, machine
from test_mailbox import CONTEXT, DEAD_PID, SESSION, make_meta, make_record, msg

STATUS = "exit=3 ended=2026-12-29T17:04:00+01:00 secs=9"


class Machine:
    def __init__(self, world: "World", name: str):
        self.world, self.name, self.home = world, name, world.root / name
        self.home.mkdir()
        self.boot = 0
        self.runs = itertools.count(1)
        with self.here():
            mailbox.jobs_root().mkdir(parents=True)

    @contextlib.contextmanager
    def here(self) -> Iterator[None]:
        with pytest.MonkeyPatch.context() as mp:
            for name, value in {"HOME": self.home, "XDG_STATE_HOME": self.home / ".local/state", "MX_MACHINE": self.name}.items():
                mp.setenv(name, str(value))
            mp.delenv("JOB_STATE_DIR", raising=False)
            mp.setattr(os, "fsync", lambda _: None)
            mp.setattr(mailbox, "boot_id", lambda: f"boot-{self.name}-{self.boot}")
            mp.setattr(operation_record, "host", lambda: self.name.partition("@")[2])
            mp.setattr(crossing, "started", lambda *args: self.world.woken.append((self.name, *args)))
            yield

    def runs_job(self, job: str, session: str = SESSION, **meta: object) -> str:
        """A job whose runner lives, as this process does."""
        id = f"{job}-{next(self.runs)}"
        with self.here():
            born = f"{mailbox.boot_id()} {base_harness.began(os.getpid())}"
            make_meta(mailbox.jobs_root() / job, pid=os.getpid(), born=born, job_id=id, session=session, **meta)
        return id

    def ends_job(self, job: str, status: str = STATUS) -> None:
        with self.here():
            path = mailbox.jobs_root() / job
            if status:
                (path / "status").write_text(status + "\n")
            meta = path / "meta"
            meta.write_text(meta.read_text().replace(f"pid={os.getpid()}\n", f"pid={DEAD_PID}\n"))

    def loses_power(self) -> None:
        self.boot += 1
        self.world.cut_all(self.name)

    def mail(self) -> list[dict]:
        with self.here():
            return [m for _, m in mailbox.list_messages(mailbox.mailboxes_for(SESSION))]

    def reads(self) -> list[str]:
        """The session's next word, which takes up what its mailbox holds. Its transcript moves with it, so what it read
        elsewhere it does not read again (`mailbox.clear_delivered`); that it read here must keep it from coming again."""
        read = []
        with self.here():
            if is_here(SESSION):
                moves = operation_record.record_in(operation_record.records(), SESSION)["machine"]["moves"]
                for m in self.mail():
                    if self.world.transcript.setdefault(m["id"], moves) == moves:
                        read.append(m["id"])
                    mailbox.remove_message(SESSION, m["id"])
        return read


class World:
    """Machines, and a line between any two, of which each end's next line may be delivered or lost with the connection."""

    def __init__(self, root: Path, *names: str):
        self.root = root
        self.transcript: dict[str, int] = {}  # the ids read, each as of which of the session's moves
        self.woken: list[tuple[str, ...]] = []
        self.machines = {name: Machine(self, name) for name in names}
        self.lines: dict[tuple[str, str], tuple[crossing.Side, crossing.Side, list, list]] = {}

    def __getitem__(self, name: str) -> Machine:
        return self.machines[name]

    def pairs(self) -> list[tuple[str, str]]:
        return list(itertools.combinations(self.machines, 2))

    def cut(self, a: str, b: str) -> None:
        self.lines.pop((a, b), None)

    def cut_all(self, name: str) -> None:
        for pair in self.pairs():
            if name in pair:
                self.cut(*pair)

    def step(self, a: str, b: str, end: int) -> bool:
        """One end of the line looks, and hears one line of the other; whether anything was said."""
        if (a, b) not in self.lines:
            def side(of: str, peer: str) -> crossing.Side:
                return crossing.Side(peer, lambda session, message: self.woken.append((of, session, message)))
            self.lines[a, b] = (side(a, b), side(b, a), [], [])
        sides, queues = self.lines[a, b][:2], self.lines[a, b][2:]
        side, inbox, outbox = sides[end], queues[end], queues[1 - end]
        with self[(a, b)[end]].here():
            said = side.look()
            heard = bool(inbox)
            if heard:
                said += side.hear(json.loads(inbox.pop(0)))
        outbox += [json.dumps(line) for line in said]
        return heard or bool(said)

    def talks(self, *names: str) -> None:
        """Every line among these machines, by default all, until nobody has anything to say."""
        pairs = [pair for pair in self.pairs() if not names or set(pair) <= set(names)]
        for _ in range(400):
            if not any([self.step(*pair, end) for pair in pairs for end in (0, 1)]):
                return
        raise AssertionError("the machines never stop talking")

    def gives(self, a: str, b: str) -> None:
        """A lets go of the session for B, as before the hub's release is written."""
        with self[a].here():
            assert let_go_to(SESSION, b)

    def takes(self, b: str, a: str) -> None:
        """B takes the session released to it, from its copy of A's records."""
        user, _, host = a.partition("@")
        copy = self[b].home / "copies" / host / user
        shutil.rmtree(copy, ignore_errors=True)
        shutil.copytree(self[a].home / IN_A_HOME, copy / IN_A_HOME)
        with self[b].here():
            assert base_harness.arrived(SESSION, copy / IN_A_HOME)

    def holders(self) -> list[str]:
        found = []
        for name, m in self.machines.items():
            with m.here():
                found += [name] if is_here(SESSION) else []
        return found

    def marked(self, status: str) -> bool:
        """Whether a machine still has to pass on that the session was shown that end."""
        for m in self.machines.values():
            with m.here():
                if any(end["status"] == status for there in crossing.owed().values() for end in there.shown):
                    return True
        return False

    def owed(self) -> dict[str, dict]:
        found = {}
        for name, m in self.machines.items():
            with m.here():
                found |= {name: owed} if (owed := crossing.owed()) else {}
        return found

    def asks(self, session_at: str, job_at: str, job: str) -> str:
        """The session starts a job on another machine, as `job run --on` does: both have it on disk before the job is there."""
        with self[session_at].here():
            moves = operation_record.record_in(operation_record.records(), SESSION)["machine"]["moves"]
            operation_record.claim(SESSION, job_at, moves)
        with self[job_at].here():
            let_go_to(SESSION, session_at, moves)
        return self[job_at].runs_job(job)


PC, LAP, CI = "agent@pc", "max@lap", "agent@ci"


@contextlib.contextmanager
def world_of(root: Path, *names: str) -> Iterator[World]:
    world = World(root, *names)
    with world[names[0]].here():
        make_record(SESSION, CONTEXT)
    yield world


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


def silent(world: World, at: str, peer: str) -> None:
    with world[at].here():
        crossing.tell_silent(peer, lambda session, message: world.woken.append((at, session, message)))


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
        for path in (crossing.awaited_root() / "a.json", operation_record.records() / "claims/b.json", operation_record.records() / "away/c.json"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{")
        assert crossing.owed() == {} and gone_to("c") is None
