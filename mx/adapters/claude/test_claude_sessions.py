"""Checks for Claude Code's sessions as the interface gives them: which run and what each is doing, which are recorded,
and the command that resumes one. Run: make test, or pytest on this file.

The registry entries are in the shape Claude Code 2.1.354 writes them.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

import base_harness

RUNNING = "3ee16d82-d5b5-4b53-8601-7cc46fc4966f"
ENDED = "a1f3c9e2-4b7d-4e21-9c35-7d2e8f1b6a04"


@pytest.fixture
def profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The profile this process runs under, one of the check's own home."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    for variable in ("CLAUDE_CONFIG_DIR", "ANTIGRAVITY_CONVERSATION_ID"):
        monkeypatch.delenv(variable, raising=False)
    (tmp_path / ".claude" / "sessions").mkdir(parents=True)
    return tmp_path / ".claude"


def started(pid: int) -> str:
    return subprocess.run(["cut", "-d ", "-f22", f"/proc/{pid}/stat"], capture_output=True, text=True, check=True).stdout.strip()


def register(profile: Path, pid: int, session: str, **fields: object) -> None:
    (profile / "sessions" / f"{pid}.json").write_text(json.dumps(
        {"pid": pid, "sessionId": session, "name": "agents-46", "status": "busy", "updatedAt": 1797885870238} | fields))


def transcript(profile: Path, project: str, session: str) -> Path:
    path = profile / "projects" / project / f"{session}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"type": "user", "cwd": "/srv/ledger"}\n')
    return path


def test_a_session_runs_while_the_process_that_registered_it_does(profile: Path) -> None:
    """An entry left by a process that died names none, nor one whose pid another process has taken since, nor one half
    written."""
    written = transcript(profile, "-srv-ledger", RUNNING)
    register(profile, os.getpid(), RUNNING, procStart=started(os.getpid()))
    register(profile, os.getppid(), ENDED, procStart="1")
    gone = subprocess.Popen(["true"])
    gone.wait()
    register(profile, gone.pid, ENDED)
    (profile / "sessions" / "7.json").write_text('{"pid": 7, "sess')

    (live,) = base_harness.live_sessions()

    assert (live.id, live.name, live.state, live.transcript, live.home) == (RUNNING, "agents-46", "busy", written, profile)
    assert live.resume == f"claude --resume {RUNNING}"


@pytest.mark.parametrize("status, state", [("busy", "busy"), ("shell", "background"), ("waiting", "waiting"), ("idle", "idle")])
def test_a_running_session_says_what_it_is_doing(profile: Path, status: str, state: str) -> None:
    register(profile, os.getpid(), RUNNING, status=status)
    assert [s.state for s in base_harness.live_sessions()] == [state]


def test_every_profile_that_holds_a_session_is_read_and_its_registry_watched(profile: Path, tmp_path: Path) -> None:
    work = tmp_path / ".claude-work"
    here, there = transcript(profile, "-srv-ledger", RUNNING), transcript(work, "-srv-ledger", ENDED)
    (tmp_path / ".claude-unused").mkdir()
    transcript(tmp_path / ".config" / "claude", "-srv-ledger", ENDED)
    (tmp_path / ".claude.json").write_text("{}")

    homes = base_harness.recording_homes()

    assert sorted(homes) == [profile, work]
    assert {(s.id, s.home, s.transcript) for home in homes for s in base_harness.recorded_sessions(home)} == {
        (RUNNING, profile, here), (ENDED, work, there)}
    assert base_harness.own_homes() == [profile]
    assert {profile / "sessions", work / "sessions"} <= set(base_harness.registries())


def test_a_session_resumed_in_another_directory_is_read_from_its_newest_transcript(profile: Path) -> None:
    old, new = transcript(profile, "-srv-zebra", RUNNING), transcript(profile, "-srv-ledger", RUNNING)
    os.utime(old, (1, 1))
    assert base_harness.transcript_of(profile, RUNNING) == new
    os.utime(new, (0, 0))
    assert base_harness.transcript_of(profile, RUNNING) == old


def test_a_home_of_a_base_harness_that_says_nothing_of_permissions_has_none(profile: Path, tmp_path: Path) -> None:
    """mx's own state directory, where an Antigravity session's pages are, is no profile to ask Claude Code about."""
    assert base_harness.permissions(tmp_path / "state" / "mx", cwd=tmp_path) == {}
