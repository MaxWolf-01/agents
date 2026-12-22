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

MESSAGE = Path(__file__).resolve().parents[2] / "bin" / "session-message"
FIRST, SECOND, SUBAGENT = "0ca5144a-6f3f-4da8-9e83-3f1b8315f066", "0fd436d6-d7ee-4a64-859a-902f4293631d", "5b0e"
# Runs each command line it is given and says how it ended, under the name agy.
AGY = 'exec -a agy bash -c \'while IFS= read -r line; do eval "$line"; echo "over $?"; done\' agy'


class Agy:
    def __init__(self, home: Path, *names: str):
        self.presence = home / ".gemini" / "antigravity-cli" / "presence"
        self.presence.mkdir(parents=True, exist_ok=True)
        self.received = home / "received"
        api = home / "agy-exe"
        api.write_text(f'#!/bin/sh\n[ -z "$REFUSES" ] || {{ echo "{{\\"error\\": \\"$REFUSES\\"}}"; exit 1; }}\nprintf "%s|" "$@" >> {self.received}\n')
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

    def send(self, address: str, **env: str) -> tuple[int, str]:
        """As a job's runner does: in the environment of the command that asked, under another process."""
        run = subprocess.run([MESSAGE, "send", "Job build ended.", "--to", address, "--deadline", "5"],
                             env=self.env | env, capture_output=True, text=True)
        return run.returncode, (run.stdout + run.stderr).strip()


@pytest.fixture
def agy(tmp_path: Path) -> Iterator[Agy]:
    # uv keeps its cache and its Pythons, or it installs session-message anew for the moved home
    with pytest.MonkeyPatch.context() as patch:
        for variable, where in (("UV_CACHE_DIR", ["cache", "dir"]), ("UV_PYTHON_INSTALL_DIR", ["python", "dir"])):
            patch.setenv(variable, subprocess.run(["uv", *where], capture_output=True, text=True, check=True).stdout.strip())
        started = Agy(tmp_path)
        yield started
        started.ends()


def test_a_message_goes_to_the_session_a_subagents_command_was_started_in(agy: Agy) -> None:
    session, address = agy.runs(f"{MESSAGE} address")
    assert session == FIRST
    agy.opens(SECOND, 8)
    assert agy.send(address) == (0, FIRST)
    assert agy.received.read_text() == f"agentapi|send-message|{FIRST}|Job build ended.|"


def test_a_message_follows_a_clear_to_the_conversation_the_process_has_open(agy: Agy) -> None:
    _, address = agy.runs(f"{MESSAGE} address")
    agy.opens(SECOND)
    assert agy.send(address) == (0, SECOND)


def test_a_message_takes_no_other_session_of_a_process_that_serves_several(agy: Agy) -> None:
    agy.opens(SECOND, 8)
    _, address = agy.runs(f"{MESSAGE} address")
    agy.runs("exec 9>&-")
    assert agy.send(address)[0] == 3 and not agy.received.exists()


def test_a_message_goes_nowhere_unless_one_conversation_is_the_sessions(agy: Agy) -> None:
    """agy would take it, and answer it where nobody looks."""
    _, address = agy.runs(f"{MESSAGE} address")
    agy.opens(SECOND)
    agy.opens(SUBAGENT, 8)
    code, why = agy.send(address)
    assert (code, why) == (3, f"agy process {agy.process.pid} no longer has session {FIRST} open, and has 2 others")
    agy.runs("exec 8>&- 9>&-")
    assert agy.send(address)[1].endswith("and has 0 others")
    assert " has ended" in agy.send(json.dumps(json.loads(address) | {"started": "1"}))[1], "another process, given the pid"
    agy.ends()
    code, why = agy.send(address)
    assert code == 3 and why.startswith(f"agy process {agy.process.pid} has ended")
    assert not agy.received.exists()


def test_what_agy_refuses_is_said(agy: Agy) -> None:
    _, address = agy.runs(f"{MESSAGE} address")
    assert agy.send(address, REFUSES="connection refused") == (3, 'agentapi: {"error": "connection refused"}')
    code, why = agy.send(address, ANTIGRAVITY_AGENTAPI_EXE="/gone/agy")
    assert code == 3 and why.startswith("agentapi: ") and "/gone/agy" in why


def test_a_command_with_no_agy_above_it_has_a_session_no_message_reaches(agy: Agy) -> None:
    run = subprocess.run([MESSAGE, "address"], env=agy.env, capture_output=True, text=True, check=True)
    session, address = run.stdout.splitlines()
    assert session == FIRST
    assert agy.send(address) == (3, f"no agy process was found that runs session {FIRST}")


def test_outside_a_session_there_is_no_address(agy: Agy) -> None:
    outside = {k: v for k, v in agy.env.items() if not k.startswith("ANTIGRAVITY")}
    assert subprocess.run([MESSAGE, "address"], env=outside, capture_output=True, text=True, check=True).stdout == ""
