"""What a message to a pi session leaves in its mailbox (`mail/<session id>/`), and what a call of the session is told by
its environment. Who then has the message is `inbox.test.ts`'s, and `job.full.ts` has the real pi. Run: make test, or
pytest on this file."""

import json
import os
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

import base_harness
import mailbox
import operation_send
import pi_send
from base_harness import NO_WAY, SENT
from mailbox_checks import DEAD_PID

ENDED = 2**22 + 1  # past the highest pid Linux gives
MESSAGE = "Job build ended with exit 0 after 41 s."


def to(pid: int, unattended: bool = False, terminal: bool = True, started: str = "") -> str:
    return json.dumps({"base": "pi", "unattended": unattended, "pid": pid, "started": started or base_harness.began(pid) or "7", "session": "s", "terminal": terminal})


@pytest.mark.parametrize("pid, unattended", [(os.getpid(), False), (os.getpid(), True), (ENDED, False)], ids=["open", "open and unattended", "closed"])
def test_a_message_is_left_whole_in_the_sessions_mailbox(own_home: Path, pid: int, unattended: bool) -> None:
    said = base_harness.deliver(MESSAGE, to(pid, unattended), "job build", "Job build ended with exit 0")
    assert said == (SENT, "the mailbox of session s")
    [(path, message)] = mailbox.list_messages([mailbox.mail_dir("s")])
    assert path.name == f"about-job%3A{message['id']}.json"
    assert {k: message[k] for k in ("about", "from", "subject", "body", "wake")} == {
        "about": f"job:{message['id']}", "from": "job build", "subject": "Job build ended with exit 0", "body": MESSAGE, "wake": True,
    }


@pytest.mark.parametrize("address, why", [
    (to(ENDED, unattended=True), "nobody resumes"), (to(os.getpid(), unattended=True, started="7"), "nobody resumes"), (to(os.getpid(), terminal=False), "without a terminal"),
], ids=["an unattended session that ended", "one whose pid is another process's now", "a pi without a terminal"])
def test_a_message_nobody_would_read_is_left_nowhere(own_home: Path, address: str, why: str) -> None:
    code, said = base_harness.deliver(MESSAGE, address)
    assert code == NO_WAY and why in said
    assert not mailbox.mail_dir("s").exists()


# ---- what a call of the session is told by its environment -------------------


PI = {"MX_PI_PID": str(os.getppid()), "MX_PI_MODE": "tui", "MX_PI_PANE": "/tmp/tmux-1/default,1,0 %3", "PI_SESSION_ID": "s-pi",
      "TMUX": "/tmp/tmux-1/default,1,0", "TMUX_PANE": "%3"}
CLAUDE = {"CLAUDE_PID": str(2**22 + 1), "CLAUDE_CODE_SESSION_ID": "s-claude"}
AGY = {"ANTIGRAVITY_CONVERSATION_ID": "s-agy"}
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


def tell(to: base_harness.LiveSession, text: str, sender: str, wake: bool) -> list[str]:
    return base_harness.tell([base_harness.Recipient(None, to)], text, sender, wake)


def registers(pid: int, **entry: object) -> None:
    """What the pi's registry says of it from now on."""
    mailbox.write_atomic(base_harness.state() / "pi" / "running" / f"{pid}.json", json.dumps(
        {"session": "s", "cwd": "/", "mode": "tui", "began": base_harness.began(pid) or "gone", "state": "idle", "changed": 100.0} | entry))


@pytest.mark.parametrize("was, now, said", [
    ("idle", {"state": "busy", "changed": 101.0}, "woke board"),
    ("idle", {"changed": 101.0}, "woke board"),
    ("background", {"changed": 101.0}, "did not wake board, which has it at its next step or prompt: it began no turn within 0 s"),
    ("idle", {}, "did not wake board, which has it at its next step or prompt: it began no turn within 0 s"),
    ("idle", {"state": "waiting", "changed": 101.0}, "did not wake board, which has it at its next step or prompt: it waits for its user, who may have to let the message through"),
], ids=["it works on it", "it did, and is idle again", "a command it had running ended", "nothing happened", "it is held for its user"])
def test_a_session_woke_where_it_began_a_turn(own_home: Path, monkeypatch: pytest.MonkeyPatch, was: str, now: dict, said: str) -> None:
    monkeypatch.setattr(operation_send, "BEGINS_WITHIN", 0)
    registers(os.getpid(), **now)
    pi = base_harness.LiveSession("s", base_harness.state() / "pi", "", pid=os.getpid(), name="board", state=was, updated=0, changed=100.0)
    assert tell(pi, "needs you", "hypervisor", True) == [said]


def test_a_session_that_takes_a_moment_to_begin_its_turn_woke(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    registers(os.getpid())
    monkeypatch.setattr(operation_send, "select", SimpleNamespace(select=lambda fds, *_: registers(os.getpid(), state="busy") or (fds, [], [])))
    pi = base_harness.LiveSession("s", base_harness.state() / "pi", "", pid=os.getpid(), name="board", state="idle", updated=0, changed=100.0)
    assert tell(pi, "needs you", "hypervisor", True) == ["woke board"]


def test_a_session_whose_process_ended_as_it_was_woken_did_not_wake(own_home: Path) -> None:
    pi = base_harness.LiveSession("s", base_harness.state() / "pi", "", pid=DEAD_PID, name="board", state="idle", updated=0, changed=100.0, began="1")
    assert operation_send.kept_from(pi) == "it ended"


def test_another_sessions_message_is_left_in_the_mailbox_unless_the_pi_runs_without_a_terminal(own_home: Path) -> None:
    pi = base_harness.LiveSession("s", base_harness.state() / "pi", "", pid=os.getpid(), name="board", state="idle", updated=0)
    registers(os.getpid(), state="busy")
    assert tell(pi, "merged\nall of it", "hypervisor", True) == ["woke board"]
    assert tell(replace(pi, id="t", state="busy"), "merged", "hypervisor", True) == ["board was awake, and has it at its next step"]
    [(_, stored)] = mailbox.list_messages([mailbox.mail_dir("s")])
    assert {key: stored[key] for key in ("from", "subject", "body", "wake")} == {"from": "hypervisor", "subject": "merged", "body": "merged\nall of it", "wake": True}
    with pytest.raises(base_harness.Unreachable, match="^board cannot be messaged: .*without a terminal"):
        tell(replace(pi, interactive=False), "merged", "hypervisor", True)


def test_a_message_that_wakes_nobody_waits_until_the_session_opens_it_and_is_kept(call: pytest.MonkeyPatch) -> None:
    pi = base_harness.LiveSession("s-pi", base_harness.state() / "pi", "", pid=os.getppid(), name="", state="idle", updated=0)
    assert "is told of it at its next turn" in tell(pi, "merged\nall of it", "k7m4 (board)", False)[0]
    registers(os.getppid(), session="s-pi", state="busy")
    tell(pi, "needs you", "k7m4 (board)", True)
    tell(replace(pi, id="another", pid=os.getpid()), "not yours", "k7m4 (board)", False)
    [(path, letter)] = base_harness.letters()
    assert (letter["from"], letter["subject"], letter["body"]) == ("k7m4 (board)", "merged", "merged\nall of it")
    mailbox.expire_mail(now=letter["at"] + 2 * mailbox.MAIL_TTL)
    mailbox.open_letter(path, letter)
    assert base_harness.letters() == []
    [kept] = mailbox.read_dir("s-pi").iterdir()
    assert json.loads(kept.read_text())["body"] == "merged\nall of it"
    assert [m["body"] for _, m in mailbox.list_messages([mailbox.mail_dir("s-pi")])] == ["needs you"]


def test_a_pi_reads_of_another_sessions_message_in_the_same_words_as_every_base_harness() -> None:
    source = Path(pi_send.__file__).with_name("inbox.ts").read_text()
    assert [json.dumps(words) in source for words in (mailbox.NOT_TYPED, mailbox.TOLD_OF)] == [True, True]


def test_nothing_waits_for_a_shell_that_is_in_no_session(call: pytest.MonkeyPatch) -> None:
    pi = base_harness.LiveSession("s-pi", base_harness.state() / "pi", "", pid=os.getppid(), name="", state="idle", updated=0)
    tell(pi, "merged", "k7m4 (board)", False)
    assert len(base_harness.letters()) == 1
    for variable in PI:
        call.delenv(variable)
    assert base_harness.letters() == []
