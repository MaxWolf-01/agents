"""A message for an agy session, sent through agy's own `agentapi`: which conversation it goes to, and what is said
where there is none. A stand-in for agy holds its conversation's lock as agy 1.6.2 does and starts the commands; what
the real one does with a message is in agent/research/38-agy-queues-a-message-it-accepted.md. Run: make test, or pytest on
this file."""

import contextlib
import json
import os
import select
import subprocess
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest

import base_harness
import agy_send
import forked
from agy import LOG
from base_harness import NO_WAY, NOT_TAKEN, SENT
from typed_message import Place

MESSAGE = Path(__file__).resolve().parents[2] / "bin" / "session-message"
SCRIPT = Path(__file__).resolve().parents[1] / "session-message"  # which MESSAGE runs
FIRST, SECOND, SUBAGENT = "0ca5144a-6f3f-4da8-9e83-3f1b8315f066", "0fd436d6-d7ee-4a64-859a-902f4293631d", "5b0e"
# Runs each command line it is given and says how it ended, under the name agy.
AGY = 'exec -a agy bash -c \'while IFS= read -r line; do eval "$line"; echo "over $?"; done\' agy'


class Agy:
    def __init__(self, home: Path, *names: str):
        self.presence = home / ".gemini" / "antigravity-cli" / "presence"
        self.presence.mkdir(parents=True, exist_ok=True)
        self.received = home / "received"
        api = home / "agy-exe"
        logs = self.presence.parent / "brain/$3" / LOG.parent
        api.write_text(f"""#!/bin/sh
printf "%s|" "$@" >> {self.received}
mkdir -p "{logs}"
printf '{{"step_index":0,"type":"SYSTEM_MESSAGE","content":"[Message] content=%s"}}\\n' "$4" >> "{logs}/{LOG.name}"
""")
        api.chmod(0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY"))} | {
            "HOME": str(home), "ANTIGRAVITY_CONVERSATION_ID": SUBAGENT, "ANTIGRAVITY_AGENTAPI_EXE": str(api),
            "ANTIGRAVITY_SOURCE_METADATA": json.dumps({"rootConversationId": FIRST})}
        self.process = subprocess.Popen(["bash", "-c", AGY], env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.opens(FIRST)

    def runs(self, line: str) -> list[str]:
        self.process.stdin.write(f"{line}\n")
        self.process.stdin.flush()
        said = []
        while not (row := self.process.stdout.readline()).startswith("over "):
            assert row
            said.append(row.removesuffix("\n"))
        return said

    def opens(self, conversation: str, fd: int = 9) -> None:
        self.runs(f"exec {fd}>{self.presence / conversation}.lock")

    def ends(self) -> None:
        self.process.kill()
        self.process.communicate()

    def send(self, address: str) -> tuple[int, str]:
        """As a job's runner does: in the environment of the command that asked, under another process."""
        run = forked.run([SCRIPT, "send", "Job build ended.", "--to", address, "--deadline", "5"],
                         env=self.env)
        return run.returncode, (run.stdout + run.stderr).strip()


@pytest.fixture
def agy(own_home: Path) -> Iterator[Agy]:
    started = Agy(own_home)
    yield started
    started.ends()


@pytest.mark.starts_process
def test_a_message_goes_to_the_session_a_subagents_command_was_started_in(agy: Agy) -> None:
    session, address = agy.runs(f"{MESSAGE} address")
    assert session == FIRST
    assert json.loads(address) == {"base": "agy", "unattended": False, "pid": agy.process.pid, "started": base_harness.began(agy.process.pid), "session": FIRST, "alone": True}
    agy.opens(SECOND, 8)
    assert json.loads(agy.runs(f"{MESSAGE} address")[1])["alone"] is False
    assert agy.send(address) == (0, FIRST)
    agy.runs("exec 9>&-")
    assert agy.send(address) == (0, SECOND), "what a /clear put in its place"
    assert agy.received.read_text() == "".join(f"agentapi|send-message|{to}|Job build ended.|" for to in (FIRST, SECOND))


ALONE = {"pid": 7, "started": "100", "session": FIRST, "alone": True}
# Each is an address, the conversations its process has open, and where a message to it goes, or why nowhere.
REACHED = {
    "the session's own": (ALONE, [SECOND, FIRST], FIRST, ""),
    "the one a /clear put in its place": (ALONE, [SECOND], SECOND, ""),
    "another session of a process that serves several": (ALONE | {"alone": False}, [SECOND], "", f"agy process 7 no longer has session {FIRST} open, and has 1 others"),
    "one of two that may have taken its place": (ALONE, [SECOND, SUBAGENT], "", f"agy process 7 no longer has session {FIRST} open, and has 2 others"),
    "none open": (ALONE, [], "", f"agy process 7 no longer has session {FIRST} open, and has 0 others"),
}


@pytest.mark.parametrize("address, held, to, why", REACHED.values(), ids=REACHED)
def test_a_message_goes_nowhere_unless_one_conversation_is_the_sessions(address: dict, held: list, to: str, why: str) -> None:
    """agy would take it, and answer it where nobody looks."""
    assert agy_send.reached(address, held) == (to, why)


CLOSED = {"pid": 2**22 + 1, "started": "1", "session": FIRST, "alone": True}  # past the highest pid Linux gives
GONE = f"agy process {2**22 + 1} has ended, and no tmux pane holds session {FIRST}"


def test_a_session_whose_process_was_closing_is_waited_for_too(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """agy lets go of the conversation before its process ends."""
    monkeypatch.setattr(agy_send, "ends", lambda pid, by: pid == os.getpid() and by <= time.monotonic())
    closing = CLOSED | {"pid": os.getpid(), "started": base_harness.began(os.getpid())}
    assert agy_send.deliver("Job build ended.", closing, 0, pane_of(1))[1].endswith("waited 0s for it to come back")
    monkeypatch.setattr(agy_send, "ends", lambda pid, by: False)
    assert agy_send.deliver("Job build ended.", closing, 0, pane_of(1)) == (
        NO_WAY, f"agy process {os.getpid()} no longer has session {FIRST} open, and has 0 others")


@pytest.fixture
def running(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Registers a session as running in the check's own process, in the pane %7."""
    [registry] = [r for r in base_harness.registries() if r.is_relative_to(base_harness.state())]
    registry.mkdir(parents=True)
    monkeypatch.setattr(agy_send, "placed", lambda session: replace(session, pane="%7"))

    def runs(session: str = FIRST, state: str = "idle", interactive: bool = True, began: str = base_harness.began(os.getpid())) -> None:
        (registry / f"{os.getpid()}.json").write_text(json.dumps(
            {"session": session, "began": began, "state": state, "interactive": interactive, "changed": 1, "updated": 1}))
    return runs


def pane_of(pid: int) -> base_harness.Tmux:
    return lambda *_args, **_given: subprocess.CompletedProcess([], 0, f"{pid}\n", "")


# Each is what runs now, and whether that is the closed session, in a pane, and whether it takes typed words.
RESUMED = {
    "resumed": ({}, True, True),
    "resumed, with a permission open": ({"state": "waiting"}, True, False),
    "another session": ({"session": SECOND}, False, True),
    "in print mode": ({"interactive": False}, False, True),
    "what a process that ended left in the registry": ({"began": "1"}, False, True),
}


@pytest.mark.parametrize("runs, found, takes", RESUMED.values(), ids=RESUMED)
def test_a_closed_session_is_the_running_one_with_its_id(running: Callable[..., None], runs: dict, found: bool, takes: bool) -> None:
    running(**runs)
    expected = Place("%7", takes=takes) if found else Place("", GONE, closed=True)
    assert agy_send.place(CLOSED, pane_of(os.getpid())) == expected
    assert not agy_send.place(CLOSED, pane_of(1)).pane, "the pane is another's by now"


@pytest.mark.parametrize("address", [CLOSED, CLOSED | {"pid": os.getpid()}], ids=["ended", "its pid given to another process"])
def test_a_closed_session_is_waited_for_whatever_runs_under_its_pid(own_home: Path, address: dict) -> None:
    assert agy_send.deliver("Job build ended.", address, 0, pane_of(1)) == (
        NO_WAY, GONE.replace(str(CLOSED["pid"]), str(address["pid"])) + "; waited 0s for it to come back")


def test_a_closed_session_that_ran_unattended_is_not_waited_for(own_home: Path) -> None:
    assert agy_send.deliver("Job build ended.", CLOSED, 0, pane_of(1), returns=False) == (NO_WAY, GONE)


@pytest.fixture
def holding(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """The address of the session, whose lock the check's own process has open."""
    presence = own_home / ".gemini" / "antigravity-cli" / "presence"
    presence.mkdir(parents=True)
    monkeypatch.setenv("ANTIGRAVITY_AGENTAPI_EXE", str(own_home / "agy-exe"))
    with (presence / f"{FIRST}.lock").open("w"):
        yield json.dumps({"base": "agy", "pid": os.getpid(), "started": base_harness.began(os.getpid()), "session": FIRST, "alone": True})


class Taking:
    """agy as it takes a message into its queue: the conversation FIRST, in the check's own process."""

    def __init__(self, own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        generated = own_home / ".gemini/antigravity-cli/brain" / FIRST / LOG.parts[0]
        self.messages, self.queue, self.transcript = generated / "messages", generated / "messages/undelivered", generated / Path(*LOG.parts[1:])
        self.queue.mkdir(parents=True)
        self.lives, self.ended = os.pipe()  # the first reads as ended once the second is closed, as a pidfd does once its process has
        monkeypatch.setattr(os, "pidfd_open", lambda pid: os.dup(self.lives))
        monkeypatch.setattr(agy_send, "refused", lambda text, to, deadline: self.takes(text))
        wait = select.select

        def then(reads: list, writes: list, others: list, seconds: float) -> tuple:
            happens, self.next = self.next, None
            if not happens:
                return wait(reads, writes, others, seconds)
            happens()
            woken = wait(reads, writes, others, 0)
            assert woken[0], "nothing woke the sender"
            return woken
        monkeypatch.setattr(select, "select", then)

    next: Callable[[], None] | None = None  # what happens once the sender waits

    def takes(self, text: str) -> str:
        name = str(len(list(self.messages.glob("*.json"))))
        (self.messages / f"{name}.json").write_text(json.dumps({"id": name, "content": text}))
        (self.queue / name).touch()
        return ""

    def step(self, kind: str, content: str) -> None:
        self.transcript.parent.mkdir(exist_ok=True)
        with self.transcript.open("a") as steps:
            steps.write(json.dumps({"step_index": len(self.transcript.read_text().splitlines()), "type": kind, "content": content}) + "\n")

    def reads(self) -> None:
        for queued in self.queue.iterdir():
            queued.unlink()
            self.step("SYSTEM_MESSAGE", f"[Message] content={json.loads((self.messages / f'{queued.name}.json').read_text())['content']}")

    def ends(self) -> None:
        os.close(self.ended)

    def queued(self) -> list[str]:
        return [json.loads((self.messages / f"{path.name}.json").read_text())["content"] for path in self.queue.iterdir()]


@pytest.fixture
def taking(own_home: Path, holding: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[Taking]:
    agy = Taking(own_home, monkeypatch)
    yield agy
    os.close(agy.lives)
    with contextlib.suppress(OSError):  # closed as it ended
        os.close(agy.ended)


END = "Job build ended."


def stopped(_: Taking) -> None:
    raise SystemExit


def read_and_stopped(agy: Taking) -> None:
    agy.reads()
    raise SystemExit


def gone(_: int) -> int:
    raise ProcessLookupError


def quoted(agy: Taking) -> None:
    agy.step("GENERIC", f"a command printed [Message] content={END}")
    agy.step("SYSTEM_MESSAGE", f"injected by a PostInvocation hook: {END}")


@pytest.mark.parametrize("before", [[], [END]], ids=["its first step", "after one that says the same"])
def test_a_message_is_sent_once_the_conversation_holds_it(taking: Taking, holding: str, before: list[str]) -> None:
    for said in before:
        taking.step("SYSTEM_MESSAGE", f"[Message] content={said}")
    taking.next = taking.reads
    assert base_harness.deliver(END, holding, 20) == (SENT, FIRST)
    assert taking.transcript.read_text().count(END) == len(before) + 1


QUEUED = f"agy process {os.getpid()} has it queued for the next step of conversation {FIRST}"


@pytest.mark.parametrize("next, deadline", [(quoted, 0), (stopped, 20)], ids=["the deadline passes", "the sender is stopped"])
def test_a_message_agy_has_not_read_stays_queued_while_it_runs(taking: Taking, holding: str, next: Callable[[Taking], None], deadline: float) -> None:
    taking.next = lambda: next(taking)
    assert base_harness.deliver(END, holding, deadline) == (NOT_TAKEN, QUEUED)
    assert taking.queued() == [END]


def test_a_message_that_can_be_taken_back_is_not_agys_until_the_turn_ends(
        taking: Taking, holding: str, running: Callable[..., None]) -> None:
    running(state="busy")

    def turn_ends() -> None:
        assert taking.queued() == []
        running(state="idle")
        taking.next = taking.reads
    taking.next = turn_ends
    assert base_harness.deliver(END, holding, 20, hold=20) == (SENT, FIRST)


def ends_first(agy: Taking, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "pidfd_open", gone)


def ends_later(agy: Taking, monkeypatch: pytest.MonkeyPatch) -> None:
    agy.next = agy.ends


def refuses_and_ends(agy: Taking, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agy_send, "refused", lambda text, to, deadline: "agentapi: connection reset")
    monkeypatch.setattr(agy_send, "ends", lambda pid, by: True)


def takes_and_ends(agy: Taking, monkeypatch: pytest.MonkeyPatch) -> None:
    refuses_and_ends(agy, monkeypatch)
    monkeypatch.setattr(agy_send, "refused", lambda text, to, deadline: agy.takes(text) or "agentapi: connection reset")


CLOSES = {"as the sender waits": ends_later, "before it does": ends_first, "refusing the message": refuses_and_ends, "its answer cut off": takes_and_ends}


@pytest.fixture
def pasted(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """What is typed, into a box that is empty."""
    said: list[tuple[str, str]] = []
    monkeypatch.setattr(agy_send.Terminal, "holds_nothing", lambda self, pane: True)
    monkeypatch.setattr(agy_send.Terminal, "paste", lambda self, pane, text: said.append((pane, text)) or "")
    return said


def own_address(session: str = FIRST) -> dict:
    return {"pid": os.getpid(), "started": base_harness.began(os.getpid()), "session": session, "alone": True}


@pytest.mark.parametrize("session", [FIRST, SECOND], ids=["the session's own", "after a /clear"])
@pytest.mark.parametrize("closes", CLOSES.values(), ids=CLOSES)
def test_a_message_agy_closed_on_is_typed_into_the_resumed_session_alone(
        taking: Taking, running: Callable[..., None], pasted: list, monkeypatch: pytest.MonkeyPatch, closes: Callable, session: str) -> None:
    """agy gives a resumed session what it still has queued, beside what is typed there."""
    taking.takes("another job's")
    closes(taking, monkeypatch)
    running()
    assert agy_send.deliver(END, own_address(session), 20, pane_of(os.getpid())) == (SENT, "%7")
    assert (pasted, taking.queued()) == ([("%7", END)], ["another job's"])


def test_a_message_the_resumed_sessions_first_turn_brought_is_not_typed(
        taking: Taking, running: Callable[..., None], pasted: list, monkeypatch: pytest.MonkeyPatch) -> None:
    taking.next = taking.ends
    running()
    monkeypatch.setattr(agy_send.Terminal, "holds_nothing", lambda self, pane: taking.reads() or True)
    assert agy_send.deliver(END, own_address(), 20, pane_of(os.getpid())) == (SENT, "%7")
    assert pasted == []


@pytest.mark.parametrize("returns", [True, False], ids=["not resumed by the deadline", "ran unattended"])
def test_a_message_no_resumed_session_was_there_for_stays_queued(taking: Taking, returns: bool) -> None:
    taking.next = taking.ends
    assert agy_send.deliver(END, own_address(), 0, pane_of(1), returns=returns)[0] == NO_WAY
    assert taking.queued() == [END]


@pytest.mark.parametrize("next", [lambda agy: (agy.reads(), agy.ends()), read_and_stopped], ids=["agy ends", "the sender is stopped"])
def test_a_message_read_just_before_the_wait_is_cut_short_is_sent(taking: Taking, holding: str, next: Callable[[Taking], None]) -> None:
    taking.next = lambda: next(taking)
    assert base_harness.deliver(END, holding, 20) == (SENT, FIRST)


@pytest.mark.starts_process
def test_what_agy_refuses_is_said(own_home: Path, holding: str) -> None:
    code, why = base_harness.deliver("Job build ended.", holding, 0)
    assert code == 3 and why.startswith("agentapi: ") and str(own_home / "agy-exe") in why
    (own_home / "agy-exe").write_text("#!/bin/sh\necho '{\"error\":' '\"connection refused\"}'; exit 1\n")
    (own_home / "agy-exe").chmod(0o755)
    assert base_harness.deliver("Job build ended.", holding, 0) == (3, 'agentapi: {"error": "connection refused"}')


def test_agentapi_has_as_long_as_the_message(monkeypatch: pytest.MonkeyPatch) -> None:
    def takes_two_minutes(command: list[str], timeout: float, **_: object) -> subprocess.CompletedProcess:
        if timeout < 120:
            raise subprocess.TimeoutExpired(command, timeout)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", takes_two_minutes)
    assert agy_send.refused(END, FIRST, 3600) == ""
    assert "timed out after 60 seconds" in agy_send.refused(END, FIRST, 60)


def test_a_command_with_no_agy_above_it_has_a_session_no_message_reaches(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTIGRAVITY_CONVERSATION_ID", FIRST)
    assert base_harness.deliver("Job build ended.", base_harness.address(), 5) == (3, f"no agy process was found that runs session {FIRST}")


@pytest.mark.starts_process
def test_outside_a_session_there_is_no_address(own_home: Path) -> None:
    done = forked.run([SCRIPT, "address"])
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
