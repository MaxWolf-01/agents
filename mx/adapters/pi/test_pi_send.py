"""What a message to a pi session leaves in its inbox, and what a call of the session is told by its environment. Who then
has the message is `inbox.test.ts`'s, and `job.full.ts` has the real pi. Run: make test, or pytest on this file."""

import json
import os
import time
from dataclasses import replace
from pathlib import Path

import pytest

import base_harness
import pi_send
import typed_message
from base_harness import NO_WAY, SENT

ENDED = 2**22 + 1  # past the highest pid Linux gives
MESSAGE = "Job build ended with exit 0 after 41 s."


def to(pid: int, unattended: bool = False, terminal: bool = True, started: str = "") -> str:
    return json.dumps({"base": "pi", "unattended": unattended, "pid": pid, "started": started or base_harness.began(pid) or "7", "session": "s", "terminal": terminal})


@pytest.mark.parametrize("pid, unattended", [(os.getpid(), False), (os.getpid(), True), (ENDED, False)], ids=["open", "open and unattended", "closed"])
def test_a_message_is_left_whole_under_the_name_that_says_who_has_it(own_home: Path, pid: int, unattended: bool) -> None:
    said = base_harness.deliver(MESSAGE, to(pid, unattended), 0, "job build", "Job build ended with exit 0")
    assert said == (SENT, "the inbox of pi session s")
    [file] = (base_harness.state() / "pi-inbox").iterdir()
    message = json.loads(file.read_text())
    assert file.name == f"s@{pid}@{base_harness.began(pid) or '7'}@{message.pop('id')}.json"
    assert message == {"from": "job build", "to": ["s"], "subject": "Job build ended with exit 0", "body": MESSAGE}


def test_a_message_taken_back_leaves_the_inbox_whoever_has_it_by_then(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    inbox = base_harness.state() / "pi-inbox"

    def another_session_takes_it_and_a_stop_comes(*_: object) -> tuple:
        [file] = inbox.iterdir()
        file.rename(inbox / file.name.replace("s@", "after-a-clear@", 1))
        raise SystemExit
    monkeypatch.setattr(typed_message.select, "select", another_session_takes_it_and_a_stop_comes)
    with pytest.raises(SystemExit):
        base_harness.deliver(MESSAGE, to(os.getpid()), 60, hold=20)
    assert list(inbox.iterdir()) == []


def test_a_message_can_be_taken_back_until_the_session_has_it_or_its_time_is_over(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert base_harness.deliver(MESSAGE, to(os.getpid()), 60, hold=0.05)[0] == SENT
    inbox, wait = base_harness.state() / "pi-inbox", typed_message.select.select

    def taken(*waits: object) -> tuple:
        for file in inbox.iterdir():
            file.unlink()
        return wait(*waits)
    monkeypatch.setattr(typed_message.select, "select", taken)
    began = time.monotonic()
    assert base_harness.deliver(MESSAGE, to(os.getpid()), 60, hold=20)[0] == SENT
    assert time.monotonic() - began < 20


@pytest.mark.parametrize("address, why", [
    (to(ENDED, unattended=True), "nobody resumes"), (to(os.getpid(), unattended=True, started="7"), "nobody resumes"), (to(os.getpid(), terminal=False), "without a terminal"),
], ids=["an unattended session that ended", "one whose pid is another process's now", "a pi without a terminal"])
def test_a_message_nobody_would_read_is_left_nowhere(own_home: Path, address: str, why: str) -> None:
    code, said = base_harness.deliver(MESSAGE, address, 60)
    assert code == NO_WAY and why in said
    assert not (base_harness.state() / "pi-inbox").exists()


# ---- what a call of the session is told by its environment -------------------


PI = {"MX_PI_PID": str(os.getppid()), "MX_PI_MODE": "tui", "MX_PI_PANE": "/tmp/tmux-1/default,1,0 %3", "PI_SESSION_ID": "s-pi",
      "TMUX": "/tmp/tmux-1/default,1,0", "TMUX_PANE": "%3"}
CLAUDE = {"CLAUDE_PID": str(2**22 + 1), "CLAUDE_CODE_SESSION_ID": "s-claude"}
AGY = {"ANTIGRAVITY_CONVERSATION_ID": "s-agy"}
"""What a base harness puts in the environment of its calls. Neither of the last two's processes is above this one, as in a
job, whose command runs in its caller's environment under a tmux server."""
OTHER_PANE = {"TMUX_PANE": "%9"}


@pytest.fixture
def call(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for variable, value in PI.items():
        monkeypatch.setenv(variable, value)
    return monkeypatch


def test_a_call_names_its_pi(call: pytest.MonkeyPatch) -> None:
    assert json.loads(base_harness.address()) == {
        "base": "pi", "unattended": False, "pid": os.getppid(), "started": base_harness.began(os.getppid()), "session": "s-pi", "terminal": True}
    assert base_harness.resume_command("s-pi") == "pi --session s-pi"


@pytest.mark.parametrize("more, base, session", [
    (CLAUDE | {"CLAUDE_PID": str(os.getppid()), "MX_PI_PID": "1"}, "claude", "s-claude"),
    (CLAUDE | {"MX_PI_PID": "1"}, "claude", "s-claude"),
    (AGY | {"MX_PI_PID": "1"}, "agy", "s-agy"),
    ({"MX_PI_PID": "1"}, "pi", "s-pi"),
    ({"TMUX": "", "TMUX_PANE": ""}, "pi", "s-pi"),
    (OTHER_PANE, None, ""),
    (OTHER_PANE | {"TMUX_PANE": "%3", "TMUX": "/tmp/tmux-1/other,2,0"}, None, ""),
    (OTHER_PANE | AGY, "agy", "s-agy"),
], ids=["claude started from a pi call", "a job of such a claude's", "a job of an agy's started from a pi call", "a job of pi's own",
        "a call that left tmux", "a shell in a tmux server a pi call started", "the same pane of another server", "agy started in such a server"])
def test_a_message_is_for_the_innermost_session(call: pytest.MonkeyPatch, more: dict, base: str | None, session: str) -> None:
    for variable, value in more.items():
        call.setenv(variable, value)
    assert (json.loads(base_harness.address() or "{}").get("base"), base_harness.session_id()) == (base, session)


@pytest.mark.parametrize("variable, value, terminal", [("MX_PI_MODE", "print", False), ("MX_SPAWNED", "1", True)])
def test_a_pi_that_ends_with_its_turn_is_unattended(call: pytest.MonkeyPatch, variable: str, value: str, terminal: bool) -> None:
    call.setenv(variable, value)
    said = json.loads(base_harness.address())
    assert (said["unattended"], said["terminal"]) == (True, terminal)


def test_a_run_apart_from_a_pi_session_is_none_of_its_calls(tmp_path: Path) -> None:
    env = base_harness.launch(base_harness.Ask((("model", "opus"), ("inherit", "nothing"), ("apart", "")), "check", tmp_path)).env
    assert {name: env.get(name, "carried on") for name in PI if name not in OTHER_PANE and name != "TMUX"} == {
        "MX_PI_PID": None, "MX_PI_MODE": None, "MX_PI_PANE": None, "PI_SESSION_ID": None}


def test_a_pi_session_keeps_its_pages_with_mxs_own_files_and_is_not_on_the_hub(call: pytest.MonkeyPatch) -> None:
    assert base_harness.home() == base_harness.state() / "pi"
    assert (base_harness.on_the_hub(), base_harness.named_account()) == (False, "")


def test_another_sessions_message_is_left_in_the_inbox_unless_the_pi_runs_without_a_terminal(own_home: Path) -> None:
    pi = base_harness.LiveSession("s", own_home, "", pid=os.getpid(), name="", state="idle", updated=0)
    assert base_harness.send(replace(pi, home=base_harness.state() / "pi"), "merged\nall of it", "hypervisor")
    [file] = (base_harness.state() / "pi-inbox").iterdir()
    assert file.name.startswith(f"s@{os.getpid()}@{base_harness.began(os.getpid())}@")
    assert {key: json.loads(file.read_text())[key] for key in ("from", "subject", "body")} == {"from": "hypervisor", "subject": "merged", "body": "merged\nall of it"}
    with pytest.raises(base_harness.Unreachable, match="without a terminal"):
        pi_send.send(replace(pi, interactive=False), "merged", "hypervisor", True)


def test_a_message_that_wakes_nobody_waits_until_the_session_opens_it(call: pytest.MonkeyPatch) -> None:
    pi = base_harness.LiveSession("s-pi", base_harness.state() / "pi", "", pid=os.getppid(), name="", state="idle", updated=0)
    assert not base_harness.send(pi, "merged\nall of it", "k7m4 (board)", wake=False)
    base_harness.send(pi, "needs you", "k7m4 (board)")
    base_harness.send(replace(pi, id="another", pid=os.getpid()), "not yours", "k7m4 (board)", wake=False)
    [letter] = base_harness.letters()
    assert (letter.sender, letter.subject, letter.body) == ("k7m4 (board)", "merged", "merged\nall of it") and time.time() - letter.at < 60
    letter.open()
    assert base_harness.letters() == []
    assert (base_harness.state() / "pi-inbox" / "read" / letter.file.name).is_file()


def test_nothing_waits_for_a_shell_that_is_in_no_session(call: pytest.MonkeyPatch) -> None:
    pi = base_harness.LiveSession("s-pi", base_harness.state() / "pi", "", pid=os.getppid(), name="", state="idle", updated=0)
    base_harness.send(pi, "merged", "k7m4 (board)", wake=False)
    assert len(base_harness.letters()) == 1
    for variable in PI:
        call.delenv(variable)
    assert base_harness.letters() == []
