"""A message for an agy session, sent through agy's own `agentapi`: which conversation it goes to, and what is said
where there is none. A stand-in for agy holds its conversation's lock as agy 1.6.2 does and starts the commands; what
the real one does with a message is in agent/research/25-agy-takes-messages-measured.md. Run: make test, or pytest on
this file."""

import json
import os
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

import base_harness
import agy_send
import forked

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
    assert json.loads(address) == {"base": "agy", "pid": agy.process.pid, "started": base_harness.began(agy.process.pid), "session": FIRST, "alone": True}
    agy.opens(SECOND, 8)
    assert json.loads(agy.runs(f"{MESSAGE} address")[1])["alone"] is False
    assert agy.send(address) == (0, FIRST)
    agy.runs("exec 9>&-")
    assert agy.send(address) == (0, SECOND), "what a /clear put in its place"
    assert agy.received.read_text() == "".join(f"agentapi|send-message|{to}|Job build ended.|" for to in (FIRST, SECOND))


ALONE = {"pid": 7, "started": "100", "session": FIRST, "alone": True}
# Each is an address, when the process there started, the conversations it has open, and where a message to it goes, or why nowhere.
REACHED = {
    "the session's own": (ALONE, "100", [SECOND, FIRST], FIRST, ""),
    "the one a /clear put in its place": (ALONE, "100", [SECOND], SECOND, ""),
    "another session of a process that serves several": (ALONE | {"alone": False}, "100", [SECOND], "", f"agy process 7 no longer has session {FIRST} open, and has 1 others"),
    "one of two that may have taken its place": (ALONE, "100", [SECOND, SUBAGENT], "", f"agy process 7 no longer has session {FIRST} open, and has 2 others"),
    "none open": (ALONE, "100", [], "", f"agy process 7 no longer has session {FIRST} open, and has 0 others"),
    "another process, given the pid": (ALONE, "200", [FIRST], "", f"agy process 7 has ended, and only a command it ran could reach session {FIRST}"),
    "a process that has ended": (ALONE, None, [], "", f"agy process 7 has ended, and only a command it ran could reach session {FIRST}"),
    "no agy above the command": (ALONE | {"pid": 0, "started": None}, None, [], "", f"no agy process was found that runs session {FIRST}"),
}


@pytest.mark.parametrize("address, started, held, to, why", REACHED.values(), ids=REACHED)
def test_a_message_goes_nowhere_unless_one_conversation_is_the_sessions(address: dict, started: str | None, held: list, to: str, why: str) -> None:
    """agy would take it, and answer it where nobody looks."""
    assert agy_send.reached(address, started, held) == (to, why)


@pytest.fixture
def holding(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """The address of the session, whose lock the check's own process has open."""
    presence = own_home / ".gemini" / "antigravity-cli" / "presence"
    presence.mkdir(parents=True)
    monkeypatch.setenv("ANTIGRAVITY_AGENTAPI_EXE", str(own_home / "agy-exe"))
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
