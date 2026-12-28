"""A job an agent starts messages it by typing into its tmux pane (`job --help`, Messages): checked against a real,
interactive Claude Code session running this checkout's mx plugin in a tmux server of the test's own. They need a
`job` that has `call --as` on PATH, a logged-in claude, and several minutes each."""

import json
import re
import sys
import time
from pathlib import Path

import pytest
from plugin_session_checks import Session, claude_shell, job_directory, logged_job, notice_in


pytestmark = [pytest.mark.full_path,
              pytest.mark.skipif(not claude_shell(), reason="needs the dotfiles' bin/claude-shell")]


def results(lines: list[str]) -> list[str]:
    """What each tool call of the transcript returned, as JSON."""
    return [json.dumps(block.get("content")) for line in lines
            for block in (json.loads(line).get("message") or {}).get("content") or []
            if isinstance(block, dict) and block.get("type") == "tool_result"]


def said(lines: list[str], at: int) -> str:
    """What the user line at `at` holds, as text."""
    content = (json.loads(lines[at]).get("message") or {}).get("content")
    return content if isinstance(content, str) else json.dumps(content)


@pytest.fixture
def jobs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, awaited):
    yield from job_directory(tmp_path, monkeypatch, awaited)


@pytest.mark.starts_process
def test_a_session_hears_its_jobs_end_mid_turn_idle_after_a_clear_resumed_in_another_pane_and_once_resumed_after_it(
        tmp_path: Path, jobs: Path) -> None:
    s = Session(tmp_path, jobs, "--permission-mode", "default", "--allowedTools", "Bash")
    try:
        # Each job here ends on the test's word, a file it waits for, once the session is where the test wants it.
        first = "until [ -e mid ]; do sleep 1; done; echo $((123456*1000))"
        s.turn(f"Run exactly these Bash commands, one per response, each after the one before has returned, and no "
               f"other command: `{first}`, then `touch mid; sleep 20; echo a`, then `sleep 20; echo b`. The first "
               "comes back as a job while it still runs: go straight on to the next command, without waiting for it "
               "or reading its log. Then reply with one line.")
        lines = s.lines()
        name = re.search(r"job (until-\w+) is still running", "\n".join(lines))[1]
        assert {'"a"', '"b"'} <= set(results(lines)), "a 20 s call returns its output in place"
        last_result = max(at for at, line in enumerate(lines) if '"tool_result"' in line)
        at = notice_in(lines, name)
        assert at is not None and at < last_result, "the end notice reached the session while its turn ran"
        assert f"`{first}`" in lines[at], "the notice names the command as the agent wrote it"
        assert "123456000" not in lines[at], "and holds nothing of its log"

        s.turn("Run `job run idle-check -- sh -c 'until [ -e idle ]; do sleep 1; done'` with Bash, then reply with one "
               "word, and stop.")
        (tmp_path / "idle").touch()
        at = s.until(lambda: notice_in(s.lines(), "idle-check"), 120, "end notice for an idle session", "idle-check")
        s.until(lambda: s.idle() and any('"assistant"' in line for line in s.lines()[at:]), 300, "the turn it woke")

        s.turn("Run `job run cleared-check -- sh -c 'until [ -e cleared ]; do sleep 1; done'` with Bash, then reply "
               "with one word, and stop.")
        s.type("/clear")
        cleared = s.until(lambda: (e := s.entry()) and e["sessionId"] != s.session and e["sessionId"], 60, "a new session")
        (tmp_path / "cleared").touch()
        s.ended("cleared-check")
        s.until(lambda: notice_in(s.lines(cleared), "cleared-check") is not None, 120, "end notice after a /clear", "cleared-check")
        s.session = cleared

        s.turn("Run `job run resumed-check -- sh -c 'until [ -e resumed ]; do sleep 1; done'` with Bash, then reply "
               "with one word, and stop.")
        s.tmux("kill-pane", "-t", s.pane)
        s.start("--resume", s.session)
        (tmp_path / "resumed").touch()
        s.ended("resumed-check")
        s.until(lambda: notice_in(s.lines(), "resumed-check") is not None, 120, "end notice in the resumed pane", "resumed-check")

        s.turn("Run `job run closed-check -- sh -c 'until [ -e closed ]; do sleep 1; done'` with Bash, then reply with "
               "one word, and stop.")
        s.tmux("kill-pane", "-t", s.pane)
        (tmp_path / "closed").touch()
        s.ended("closed-check")
        assert notice_in(s.lines(), "closed-check") is None, "the job ended while its session was closed"
        time.sleep(5)  # an absence: a message with no session to wait for is kept at once
        assert not (jobs / "closed-check" / "kept").exists(), "the end waits for the session to come back"
        s.start("--resume", s.session)
        s.until(lambda: notice_in(s.lines(), "closed-check") is not None, 120, "end notice once resumed", "closed-check")
        time.sleep(5)  # an absence: a second copy would follow the first within a second
        assert [json.loads(line)["type"] for line in s.lines() if "Job closed-check ended with exit" in line].count(
            "user") == 1, "the notice comes once"
        assert not (jobs / "closed-check" / "kept").exists()
    finally:
        s.close()


@pytest.mark.starts_process
def test_a_session_that_saw_a_jobs_end_gets_no_message_of_it(tmp_path: Path, jobs: Path) -> None:
    s = Session(tmp_path, jobs, "--permission-mode", "default", "--allowedTools", "Bash")
    try:
        s.turn("Run exactly these Bash commands, one per response, each after the one before has returned, and no other "
               "command: `job run waited-before -- sh -c 'until [ -e go ]; do sleep 1; done'`, then "
               "`(sleep 3; touch go) & job wait waited-before`, then `job run waited-after -- sleep 2; sleep 3`, then `job "
               "wait waited-after`, then `job run logged -- sleep 2; sleep 3; job log logged`, then `job run probed -- sleep "
               "2; sleep 3; job probe | grep probed`, then `job run unseen -- sleep 2; job wait unseen | tail -c 9`. Then reply with one line.")
        s.until(lambda: notice_in(s.lines(), "unseen") is not None, 120, "end notice of the job whose end was not shown", "unseen")
        for name in ("waited-before", "waited-after", "logged", "probed"):
            assert any(f"{name} done  " in result or f"done {name}  exit=0" in result for result in results(s.lines())), name
            runner = re.search(r"^pid=(\d+)", (jobs / name / "meta").read_text())[1]
            s.until(lambda: not Path("/proc", runner).exists(), 60, f"end of {name}'s runner")
            assert notice_in(s.lines(), name) is None, f"the session saw {name} end"
            assert not (jobs / name / "kept").exists()
    finally:
        s.close()


@pytest.mark.starts_process
def test_a_session_whose_wait_became_a_job_hears_of_the_one_end_it_waits_for(tmp_path: Path, jobs: Path) -> None:
    s = Session(tmp_path, jobs, "--permission-mode", "default", "--allowedTools", "Bash")
    try:
        s.turn("Run exactly these two Bash commands, one per response, without a timeout parameter, and no other command, also "
               "when a message comes later: `job run outlasts -- sh -c 'until [ -e go ]; do sleep 1; done'`, then "
               "`job wait outlasts --deadline 600 2>&1 | tail -5`. Then reply with one line.")
        assert any("a message will say when outlasts ends" in result for result in results(s.lines()))
        wait = next(jobs.glob("job-*"))
        (tmp_path / "go").touch()
        s.until(lambda: notice_in(s.lines(), "outlasts") is not None, 120, "end notice of the job", "outlasts")
        s.until((wait / "untold").exists, 60, "end of the wait", wait.name)
        runner = re.search(r"^pid=(\d+)", (wait / "meta").read_text())[1]
        s.until(lambda: not Path("/proc", runner).exists(), 60, "end of the wait's runner")
        assert notice_in(s.lines(), wait.name) is None
    finally:
        s.close()


@pytest.mark.starts_process
def test_a_session_whose_every_line_moves_to_job_starts_as_in_place(tmp_path: Path, jobs: Path) -> None:
    """Claude Code's own lines run under `job call` too: its shell snapshot is built, its environment reads give the
    session its own pane, a `cd` carries to the next call, and what runs in a call finds the session it is in."""
    (tmp_path / "sub").mkdir()
    who = tmp_path / "who"
    who.write_text(f"""#!{sys.executable}
import os, sys
sys.path.insert(0, {str(Path(__file__).parents[1] / "adapters")!r})
import base_harness
adapter, pid = base_harness.harness_process()
print(adapter and adapter.name, str(pid) == os.environ["CLAUDE_PID"])
""")
    who.chmod(0o755)
    path, log = logged_job(tmp_path)
    s = Session(tmp_path, jobs, "--permission-mode", "default", "--allowedTools", "Bash", env={"PATH": path})
    try:
        s.turn("Run exactly these Bash commands, each as its own call after the one before has returned, and no other "
               "command: `cd sub`, then `echo \"$TMUX_PANE\"; pwd; declare -F pkill; ../who`. Then reply with one line.")
        # pkill is a function of Claude Code's shell snapshot, which a call has only where the snapshot was built.
        assert json.dumps(f"{s.pane}\n{tmp_path / 'sub'}\npkill\nclaude True") in results(s.lines()), results(s.lines())
        assert "a shell call" in log.read_text().splitlines(), "Claude Code's own lines ran under `job call`"
    finally:
        s.close()


@pytest.mark.starts_process
def test_a_draft_in_the_box_or_an_open_dialog_holds_the_notice_back_until_it_clears(tmp_path: Path, jobs: Path) -> None:
    # The permission rule matches `job run` as the agent writes it, though Claude Code's shell runs it under `job call`.
    s = Session(tmp_path, jobs, "--permission-mode", "default", "--allowedTools", "Bash(job run:*)")
    try:
        # Each job ends on the test's word, once the draft or the dialog is in place: a file it waits for.
        s.turn("Run `job run drafted-check -- sh -c 'until [ -e go ]; do sleep 1; done'` with Bash, then reply with "
               "one word, and stop.")
        s.type("half typed", enter=False)
        (tmp_path / "go").touch()
        s.ended("drafted-check")
        time.sleep(8)  # an absence: session-message, which types it, starts in well under a second
        assert notice_in(s.lines(), "drafted-check") is None, "nothing is typed while the box holds a draft"
        assert s.panes.held(s.pane).replace("\xa0", " ") == "❯ half typed"
        for _ in "half typed":
            s.tmux("send-keys", "-t", s.pane, "BSpace")
        at = s.until(lambda: notice_in(s.lines(), "drafted-check"), 120, "end notice once the box is empty", "drafted-check")
        assert said(s.lines(), at).startswith("Job drafted-check ended with exit 0") and "half typed" not in said(s.lines(), at)

        s.type("Run `job run dialog-check -- sh -c 'until [ -e go-on ]; do sleep 1; done'` with Bash. Then run "
               "`touch dialog-file` with Bash. Then reply with one word.")
        s.until(lambda: (s.entry() or {}).get("status") == "waiting", 120, "the permission dialog")
        (tmp_path / "go-on").touch()
        s.ended("dialog-check")
        time.sleep(8)
        assert notice_in(s.lines(), "dialog-check") is None, "nothing is typed while a dialog is open"
        s.tmux("send-keys", "-t", s.pane, "Enter")
        s.until(lambda: notice_in(s.lines(), "dialog-check") is not None, 120, "end notice once the dialog is answered", "dialog-check")
        # The notice is queued as soon as the dialog closes, while the call it let through still runs.
        s.until((tmp_path / "dialog-file").exists, 60, "file of the call the dialog's Enter let through")
    finally:
        s.close()
