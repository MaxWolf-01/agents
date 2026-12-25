"""A message for an agy session, sent through agy's own `agentapi`: which conversation it goes to, and what is said
where there is none. A stand-in for agy holds its conversation's lock as agy 1.6.2 does and starts the commands; what
the real one does with a message is in agent/research/25-agy-takes-messages-measured.md. Run: make test, or pytest on
this file."""

import json
import os
import subprocess
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest

import base_harness
import agy_send
import forked
import typed_message
from base_harness import NO_WAY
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
        api.write_text(f'#!/bin/sh\nprintf "%s|" "$@" >> {self.received}\n')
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
    monkeypatch.setattr(agy_send, "ends", lambda pid: pid == os.getpid())
    closing = CLOSED | {"pid": os.getpid(), "started": base_harness.began(os.getpid())}
    assert agy_send.deliver("Job build ended.", closing, 0, pane_of(1))[1].endswith("waited 0s for it to come back")
    monkeypatch.setattr(agy_send, "ends", lambda pid: False)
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
def test_a_message_to_a_closed_session_is_typed_not_sent_to_the_process(own_home: Path, address: dict) -> None:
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
    monkeypatch.setattr(typed_message, "CLOSING", 0)
    with (presence / f"{FIRST}.lock").open("w"):
        yield json.dumps({"base": "agy", "pid": os.getpid(), "started": base_harness.began(os.getpid()), "session": FIRST, "alone": True})


@pytest.mark.starts_process
def test_what_agy_refuses_is_said(own_home: Path, holding: str) -> None:
    code, why = base_harness.deliver("Job build ended.", holding, 5)
    assert code == 3 and why.startswith("agentapi: ") and str(own_home / "agy-exe") in why
    (own_home / "agy-exe").write_text("#!/bin/sh\necho '{\"error\":' '\"connection refused\"}'; exit 1\n")
    (own_home / "agy-exe").chmod(0o755)
    assert base_harness.deliver("Job build ended.", holding, 5) == (3, 'agentapi: {"error": "connection refused"}')


def test_a_command_with_no_agy_above_it_has_a_session_no_message_reaches(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTIGRAVITY_CONVERSATION_ID", FIRST)
    assert base_harness.deliver("Job build ended.", base_harness.address(), 5) == (3, f"no agy process was found that runs session {FIRST}")


@pytest.mark.starts_process
def test_outside_a_session_there_is_no_address(own_home: Path) -> None:
    done = forked.run([SCRIPT, "address"])
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
