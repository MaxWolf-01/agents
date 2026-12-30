"""Several machines in one process, each with a home of its own, and lines between them that break anywhere."""

import contextlib
import itertools
import json
import os
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

import base_harness
import crossing
import mailbox
import operation_record
from mailbox_checks import CONTEXT, DEAD_PID, SESSION, make_meta, make_record
from operation_record import IN_A_HOME, is_here, let_go_to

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
            if is_here(SESSION) and not mailbox.is_stopped():
                crossing.settle_shown()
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
        for _ in range(5000):  # what is said grows with the square of the jobs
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
        """The session starts a job on another machine, as `job run --on` does: both have it on disk before the job is there,
        and the session's machine which job it is once it runs."""
        with self[session_at].here():
            moves = operation_record.record_in(operation_record.records(), SESSION)["machine"]["moves"]
            operation_record.claim(SESSION, job_at, moves)
        with self[job_at].here():
            let_go_to(SESSION, session_at, moves)
        id = self[job_at].runs_job(job)
        with self[session_at].here():
            crossing.asked_for(SESSION, job_at, job)
        return id


PC, LAP, CI = "agent@pc", "max@lap", "agent@ci"


@contextlib.contextmanager
def world_of(root: Path, *names: str) -> Iterator[World]:
    world = World(root, *names)
    with world[names[0]].here():
        make_record(SESSION, CONTEXT)
    yield world


def silent(world: World, at: str, peer: str) -> None:
    with world[at].here():
        crossing.tell_silent(peer, lambda session, message: world.woken.append((at, session, message)))
