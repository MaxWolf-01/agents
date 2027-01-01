"""Waking an idle agy session through `agentapi` or its tmux pane, and storing mail for one that is closed or busy.

Run: make test, or pytest on this file."""

import json
import os
import socket
import subprocess
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest

import agy_send
import base_harness
import forked
import mailbox
from agy import LOG
from base_harness import NO_WAY, SENT
from transcripts import MAIL_CAME

MESSAGE = Path(__file__).resolve().parents[2] / "bin" / "session-message"
SCRIPT = Path(__file__).resolve().parents[1] / "session-message"
FIRST, SECOND, SUBAGENT = "0ca5144a-6f3f-4da8-9e83-3f1b8315f066", "0fd436d6-d7ee-4a64-859a-902f4293631d", "5b0e"
AGY = 'exec -a agy bash -c \'while IFS= read -r line; do eval "$line"; echo "over $?"; done\' agy'
CLOSED = {"pid": 2**22 + 1, "started": "1", "session": FIRST, "alone": True}
END = "Job build ended."


class Agy:
    def __init__(self, home: Path):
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
            "HOME": str(home), "XDG_STATE_HOME": str(home / "state"),
            "ANTIGRAVITY_CONVERSATION_ID": SUBAGENT, "ANTIGRAVITY_AGENTAPI_EXE": str(api),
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

    def send(self, address: str, msg_id: str) -> tuple[int, str]:
        run = forked.run([SCRIPT, "send", END, "--to", address, "--id", msg_id, "--sender", "job build"], env=self.env)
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
    assert agy.send(address, "m1") == (SENT, f"the mailbox of session {FIRST}")
    agy.runs("exec 9>&-")
    assert agy.send(address, "m2") == (SENT, f"the mailbox of session {FIRST}")
    assert agy.received.read_text() == (
        f"agentapi|send-message|{FIRST}|{MAIL_CAME}|"
        f"agentapi|send-message|{SECOND}|{MAIL_CAME}|"
    )


ALONE = {"pid": 7, "started": "100", "session": FIRST, "alone": True}
REACHED = {
    "the session's own": (ALONE, [SECOND, FIRST], FIRST, ""),
    "the one a /clear put in its place": (ALONE, [SECOND], SECOND, ""),
    "another session of a process that serves several": (ALONE | {"alone": False}, [SECOND], "", f"agy process 7 no longer has session {FIRST} open, and has 1 others"),
    "one of two that may have taken its place": (ALONE, [SECOND, SUBAGENT], "", f"agy process 7 no longer has session {FIRST} open, and has 2 others"),
    "none open": (ALONE, [], "", f"agy process 7 no longer has session {FIRST} open, and has 0 others"),
}


@pytest.mark.parametrize("address, held, to, why", REACHED.values(), ids=REACHED)
def test_a_message_goes_nowhere_unless_one_conversation_is_the_sessions(address: dict, held: list, to: str, why: str) -> None:
    assert agy_send.reached(address, held) == (to, why)


@pytest.fixture
def running(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    [registry] = [r for r in base_harness.registries() if r.name == "agy-running"]
    registry.mkdir(parents=True)
    monkeypatch.setattr(agy_send, "placed", lambda session: replace(session, pane="%7"))

    def runs(session: str = FIRST, state: str = "idle", interactive: bool = True, began: str = base_harness.began(os.getpid())) -> None:
        (registry / f"{os.getpid()}.json").write_text(json.dumps(
            {"session": session, "began": began, "state": state, "interactive": interactive, "changed": 1, "updated": 1}))
    return runs


def pane_of(pid: int) -> base_harness.Tmux:
    return lambda *_args, **_given: subprocess.CompletedProcess([], 0, f"{pid}\n", "")


@pytest.fixture
def holding(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict]:
    presence = own_home / ".gemini" / "antigravity-cli" / "presence"
    presence.mkdir(parents=True)
    monkeypatch.setenv("ANTIGRAVITY_AGENTAPI_EXE", str(own_home / "agy-exe"))
    with (presence / f"{FIRST}.lock").open("w"):
        yield {"pid": os.getpid(), "started": base_harness.began(os.getpid()), "session": FIRST, "alone": True}


def test_wake_skips_busy_or_waiting_process_and_wakes_idle_via_agentapi_or_pane(
    own_home: Path, holding: dict, running: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    running(state="busy")
    assert agy_send.wake(END, holding, "m1") == (False, f"agy process {os.getpid()} is busy")

    # Idle with working agentapi wakes via agentapi.
    running(state="idle")
    monkeypatch.setattr(agy_send, "refused", lambda text, to, deadline: "")
    assert agy_send.wake(END, holding, "m1") == (True, FIRST)

    # When agentapi fails, falls back to idle tmux pane with empty box.
    monkeypatch.setattr(agy_send, "refused", lambda text, to, deadline: "agentapi: down")
    pasted: list[tuple[str, str]] = []
    monkeypatch.setattr(agy_send.Terminal, "holds_nothing", lambda self, pane: True)
    monkeypatch.setattr(agy_send.Terminal, "paste", lambda self, pane, text: pasted.append((pane, text)) or "")
    assert agy_send.wake(END, holding, "m1", tmux=pane_of(os.getpid())) == (True, "%7")
    assert pasted == [("%7", END)]

    # Draft in box skips waking immediately.
    monkeypatch.setattr(agy_send.Terminal, "holds_nothing", lambda self, pane: False)
    assert agy_send.wake(END, holding, "m1", tmux=pane_of(os.getpid())) == (False, "the input box in tmux pane %7 holds something")

    # Process running with other open conversations stops early without pasting; empty presence locks (`--no-server`)
    # fall through to the idle tmux pane and paste once.
    pasted.clear()
    monkeypatch.setattr(agy_send.Terminal, "holds_nothing", lambda self, pane: True)
    monkeypatch.setattr(agy_send, "open_in", lambda pid: [SECOND, SUBAGENT])
    assert agy_send.wake(END, holding, "m1", tmux=pane_of(os.getpid()))[0] is False
    assert pasted == []
    monkeypatch.setattr(agy_send, "open_in", lambda pid: [])
    assert agy_send.wake(END, holding, "m1", tmux=pane_of(os.getpid())) == (True, "%7")
    assert pasted == [("%7", END)]


def test_a_wake_from_a_command_of_another_agy_goes_to_the_pane_and_one_from_its_own_through_agentapi(
    holding: dict, running: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    running(state="idle")
    monkeypatch.setattr(agy_send, "refused", lambda text, to, deadline: "")
    monkeypatch.setattr(agy_send.Terminal, "holds_nothing", lambda self, pane: True)
    monkeypatch.setattr(agy_send.Terminal, "paste", lambda self, pane, text: "")
    with socket.create_server(("127.0.0.1", 0)) as own:
        monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", f"127.0.0.1:{own.getsockname()[1]}")
        assert agy_send.wake(END, holding, "m1", tmux=pane_of(os.getpid())) == (True, FIRST)
    assert agy_send.wake(END, holding, "m1", tmux=pane_of(os.getpid())) == (True, "%7"), "this process no longer listens there"


def test_wake_resumed_session_in_pane_or_returns_false_when_closed(
    own_home: Path, running: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert agy_send.wake(END, CLOSED, "m1", tmux=pane_of(1)) == (False, f"no idle agy pane holds session {FIRST}")
    running(session=SECOND, state="idle")
    assert agy_send.wake(END, CLOSED, "m1", tmux=pane_of(os.getpid())) == (False, f"no idle agy pane holds session {FIRST}")
    running(state="idle")
    assert agy_send.wake(END, CLOSED, "m1", tmux=pane_of(1)) == (False, f"no idle agy pane holds session {FIRST}")
    monkeypatch.setattr(agy_send.Terminal, "holds_nothing", lambda self, pane: True)
    pasted: list[str] = []
    monkeypatch.setattr(agy_send.Terminal, "paste", lambda self, pane, text: pasted.append(text) or "")
    assert agy_send.wake(END, CLOSED, "m1", tmux=pane_of(os.getpid())) == (True, "%7")
    agy_send.wake("merged", CLOSED, "m1", tmux=pane_of(os.getpid()), sender="k7m4 (board)")
    assert pasted == [END, MAIL_CAME]
    monkeypatch.setattr(agy_send.Terminal, "paste", lambda self, pane, text: "tmux failed")
    assert agy_send.wake(END, CLOSED, "m1", tmux=pane_of(os.getpid())) == (False, "tmux failed")


@pytest.mark.starts_process
def test_what_agy_refuses_is_said(own_home: Path, holding: dict) -> None:
    why = agy_send.refused(END, FIRST, 0)
    assert why.startswith("agentapi: ") and str(own_home / "agy-exe") in why
    (own_home / "agy-exe").write_text('#!/bin/sh\necho \'{"error": "connection refused"}\'; exit 1\n')
    (own_home / "agy-exe").chmod(0o755)
    assert agy_send.refused(END, FIRST, 0) == 'agentapi: {"error": "connection refused"}'


def test_agentapi_respects_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def takes_too_long(command: list[str], timeout: float, **_: object) -> subprocess.CompletedProcess:
        if timeout < 120:
            raise subprocess.TimeoutExpired(command, timeout)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", takes_too_long)
    assert agy_send.refused(END, FIRST, 3600) == ""
    assert "timed out after 60 seconds" in agy_send.refused(END, FIRST, 60)


def test_deliver_for_closed_or_unattended_agy_session(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTIGRAVITY_CONVERSATION_ID", FIRST)
    addr = base_harness.address()
    assert base_harness.deliver(END, addr) == (SENT, f"the mailbox of session {FIRST}")
    assert len(mailbox.list_messages([mailbox.mail_dir(FIRST)])) == 1
    unattended = json.dumps({"base": "agy", "unattended": True, **CLOSED})
    assert base_harness.deliver(END, unattended)[0] == NO_WAY


@pytest.mark.starts_process
def test_outside_a_session_there_is_no_address(own_home: Path) -> None:
    done = forked.run([SCRIPT, "address"])
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
