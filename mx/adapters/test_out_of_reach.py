"""What a pickup says of the machine its session was last on (`out_of_reach.py`): the first criterion of the ticket
a-pickup-says-what-may-be-missing, with the machines of `record_checks.py`, whose copies `session-copies` would make.

That the background link tells it, and when, is in `test_link.py`. Run: make test TESTS=mx/adapters/test_out_of_reach.py
"""

import json
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import pytest

import base_harness
import crossing
import mailbox
import out_of_reach
import pickup
from mailbox_checks import make_meta, msg
from record_checks import Claude, Machine

MADE = 1_798_500_000.0  # when the copy was made


@pytest.fixture
def lamp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Machine:
    """A machine whose session has written a handoff, with nothing open."""
    for variable in ("CLAUDE_CONFIG_DIR", "CLAUDE_ACCOUNT", "JOB_STATE_DIR"):
        monkeypatch.delenv(variable, raising=False)
    lamp = Machine("lamp", tmp_path / "lamp" / "max", monkeypatch)
    lamp.wrote = lamp.start(Claude)
    lamp.wrote.turn()
    notes = mailbox.jobs_root() / ".open"
    notes.mkdir(parents=True)
    (notes / ".boot").write_text("a boot")
    return lamp


@pytest.fixture(autouse=True)
def started(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """The links and wakes begun, each of which is a process of its own."""
    begun: list[tuple[str, ...]] = []
    monkeypatch.setattr(crossing, "started", lambda *args: begun.append(args))
    return begun


@pytest.fixture
def desk(lamp: Machine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Machine:
    return Machine("desk", tmp_path / "desk" / "max", monkeypatch)


def leaves_jobs(lamp: Machine) -> None:
    """One of each kind a session can have, and beside them what is not its own or was read."""
    lamp.sits()
    jobs, context, session = mailbox.jobs_root(), lamp.wrote.context, base_harness.by_context(lamp.wrote.context)["id"]
    make_meta(jobs / "build", job_id="j1", session=context, cmd="make build")
    for name, id, marks in (("tests", "j2", ["mailed"]), ("lint", "j3", ["mailed"]), ("bench", "j4", []), ("types", "j5", ["told"])):
        make_meta(jobs / name, job_id=id, session=session)
        (jobs / name / "status").write_text("exit=3 ended=2026-12-29T17:04:00+01:00 secs=9\n")
        for mark in marks:
            (jobs / name / mark).touch()
    make_meta(jobs / "build" / "prev", job_id="j8", session=context)
    (jobs / "build" / "prev" / "status").write_text("exit=0 ended=2026-12-26T09:00:00+01:00 secs=2\n")
    make_meta(jobs / "strangers", job_id="j6", session="another-session")
    make_meta(jobs / "workers", job_id="j7", session=context, agent={"session": context, "unattended": True})
    for id, name in (("j3", "lint"), ("j2", "tests"), ("j1:remind:600", "build")):
        mailbox.deposit(session, msg(id, about=f"job:{id[:2]}", sender=f"job {name}", subject=f"Job {name} said {id}"))
        if id == "j3":
            assert "j3" in mailbox.for_tool_hook(session, context, None, None, holder=(7, "1"))
            mailbox.handed_over()
    mailbox.deposit("another-session", msg("j6", about="job:j6", sender="job strangers"))
    for id, on, state in (("e1", "agent@crew", "waits"), ("e2", "agent@crew", "told"), ("e3", base_harness.machine().replace("lamp", "desk"), "waits")):
        crossing.keep({"id": id, "job": f"far-{id}", "machine": on, "session": session, "state": state, "silent": False, "status": "", "at": 1.0})


def picks_up(desk: Machine, lamp: Machine, at: float | None) -> str:
    """What the pickup on desk prints before the handoff, where lamp's copy was made then."""
    desk.pulls(lamp, at=at)
    reader = desk.start(Claude)
    reader.turn()
    return printed(reader, lamp.wrote.context)


def printed(reader: Claude, wrote: str) -> str:
    """What `pickup.py` prints before the handoff that the context `wrote` left."""
    said: list[str] = []
    reader.calls(lambda: said.append(pickup.recorded(handoff_of(wrote))[1]))
    return said[0]


def handoff_of(context: str) -> str:
    return f"---\nsession: {context}\n---\n\n# Next\n"


@pytest.mark.full_path
@pytest.mark.starts_process
def test_the_command_prints_it_before_the_handoff(lamp: Machine, desk: Machine, monkeypatch: pytest.MonkeyPatch) -> None:
    leaves_jobs(lamp)
    desk.pulls(lamp, at=MADE)
    text, agent = handoff_of(lamp.wrote.context), desk.cwd / "agent"
    (agent / "handoffs").mkdir(parents=True)
    (agent / "handoffs" / "next.md").write_text(text)
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "t")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@t")
    for step in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "hand off"]):
        subprocess.run(["git", "-C", str(agent), *step], check=True)
    said = desk.start(Claude).calls(lambda: pickup.pick_up(agent / "handoffs" / "next.md", lambda *_: None, lambda *_: ""))
    length, _, rest = said.partition("\n\n")
    assert length.startswith("Read all ") and rest.startswith("# max@lamp does not answer\n") and said.endswith(f"\n\n{text}")


def test_a_pickup_behind_an_old_copy_names_the_machine_the_time_and_each_open_job_at_once(lamp: Machine, desk: Machine) -> None:
    leaves_jobs(lamp)
    said = picks_up(desk, lamp, MADE)
    code = base_harness.anywhere(lamp.wrote.context)["code"]
    assert said.startswith("# max@lamp does not answer\n") and f"the copy of {mailbox.iso(MADE)}" in said
    assert [line for line in said.splitlines() if line.startswith("- ")] == [
        "- job `far-e1` on agent@crew, its end not heard yet",
        "- job `bench` ended, not told yet: exit=3 ended=2026-12-29T17:04:00+01:00 secs=9",
        "- job `build` ended, not told yet: exit=0 ended=2026-12-26T09:00:00+01:00 secs=2",
        "- job `build` since 2026-12-27T10:00:00+00:00: `make build`",
        "- job `tests`, its end unread: Job tests said j2"]
    assert f"reaches session {code} and not this one" in said
    assert base_harness.claims() == []


def test_a_pickup_behind_a_new_copy_prints_nothing_of_it_and_leaves_the_link_what_to_tell(
        lamp: Machine, desk: Machine, started: list[tuple[str, ...]]) -> None:
    leaves_jobs(lamp)
    made = time.time() - 60
    assert picks_up(desk, lamp, made) == ""
    assert started == [("keep", "max@lamp")]
    woken: list[tuple[str, str]] = []
    crossing.tell_unanswered("max@lamp", lambda *args: woken.append(args))
    session = base_harness.by_context(lamp.wrote.context)["id"]
    [(_, told)] = mailbox.list_messages([mailbox.mail_dir(session)])
    assert (woken, told["wake"]) == ([(session, told["id"])], True)
    assert told["subject"] == "max@lamp does not answer"
    assert mailbox.iso(made) in told["body"] and all(f"job `{name}`" in told["body"] for name in ("far-e1", "bench", "build", "tests"))
    assert "`types`" not in told["body"] and "`lint`" not in told["body"]


def test_a_session_with_nothing_open_there_is_said_to_have_had_nothing(lamp: Machine, desk: Machine) -> None:
    assert "no job of it ran and no end was unread" in picks_up(desk, lamp, MADE)


def test_a_copy_without_the_jobs_is_not_taken_for_one_with_none(lamp: Machine, desk: Machine) -> None:
    """As one of a machine with an older mx, or pulled by one."""
    lamp.sits()
    (mailbox.jobs_root() / ".open" / ".boot").unlink()
    assert "not known" in picks_up(desk, lamp, MADE)


def test_a_session_that_went_on_there_is_no_reason_to_say_that_its_machine_does_not_answer(lamp: Machine, desk: Machine) -> None:
    lamp.wrote.clear()
    lamp.wrote.turn()
    context = lamp.wrote.context
    lamp.wrote.context = next(c["id"] for c in base_harness.by_context(context)["contexts"])
    assert picks_up(desk, lamp, None) == ""
    assert base_harness.claims() == []


def test_a_pickup_on_the_machine_the_session_was_on_says_nothing(lamp: Machine) -> None:
    leaves_jobs(lamp)
    reader = lamp.start(Claude)
    reader.turn()
    assert printed(reader, lamp.wrote.context) == ""


@pytest.mark.parametrize("at", [MADE, None])
def test_a_machine_known_to_have_the_session_since_its_last_copy_is_named_only_where_that_is_old(lamp: Machine, desk: Machine, at: float | None) -> None:
    """The session was on desk, and moved to lamp after the copy desk has of it."""
    desk.pulls(lamp, at=at)
    here = desk.start(Claude)
    here.turn()
    session = base_harness.by_context(here.context)["id"]
    assert base_harness.let_go_to(session, "max@lamp")
    reader = desk.start(Claude)
    reader.turn()
    said = printed(reader, here.context)
    assert said.startswith("# max@lamp does not answer\n") and "not known" in said if at else said == ""


def test_a_damaged_file_in_the_copy_keeps_no_machine_from_being_named(lamp: Machine, desk: Machine) -> None:
    leaves_jobs(lamp)
    (lamp.home / ".local/state/mx/links/jobs/e1.json").write_text(json.dumps({"id": "e1"}))
    said = picks_up(desk, lamp, MADE)
    assert said.startswith("# max@lamp does not answer\n") and "not known" in said


def test_a_copy_that_takes_too_long_to_read_keeps_no_handoff_from_being_picked_up(
        lamp: Machine, desk: Machine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    def slow(*_: object) -> str:
        raise base_harness.TookTooLong("it took longer than 4 s")

    monkeypatch.setattr(out_of_reach, "listed", slow)
    assert picks_up(desk, lamp, None) == ""
    assert "what may be missing: not known: TookTooLong" in capsys.readouterr().err
    assert base_harness.is_here(base_harness.by_context(lamp.wrote.context)["id"])
