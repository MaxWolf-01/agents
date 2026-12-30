"""What the session page's checks share: a session someone is sitting at whose narrator is
stubbed, and the worked example the seams read. The stubs sit at `model_call.answer` and
`earlier.ask`, the two calls that reach a model, and where a hook starts a process that makes one."""

import errno
import json
import os
import shutil
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

import earlier
import reading_store
import live_hook
import model_call
import session_log
from session_checks import ACCOUNT_VARIABLE, BEFORE_IT, SESSION, SPOKEN_AFTER, UNATTENDED, unreachable
from session_page import AGENT_REPO, pages_directory

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def attended(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Every check is a turn of a session someone is sitting at, and one that
    reaches a model without a stand-in of its own fails: no check spends a model call. The
    log is the check's own, and handed back."""
    for marker in UNATTENDED:
        monkeypatch.delenv(marker, raising=False)
    monkeypatch.setattr(model_call, "answer", unreachable)
    monkeypatch.setattr(earlier, "ask", unreachable)
    monkeypatch.setattr(earlier, "LOGS", tmp_path / "earlier-sessions")
    monkeypatch.setattr(live_hook, "ask_now_line", lambda *_: None)
    monkeypatch.setenv("MX_QUESTION_FINDER", "off")  # for a hook a check starts as a process
    monkeypatch.setattr(session_log, "LOG", tmp_path / "session-page.jsonl")
    monkeypatch.setattr(reading_store, "STORE", tmp_path / "kept" / "kept.sqlite")
    return session_log.LOG


@pytest.fixture(autouse=True)
def registry(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Claude Code's session registry, the check's own and empty until it writes an entry, so no
    page reads a name from the sessions running on this machine, nor an account from what started
    it. Handed back."""
    config = tmp_path / "claude-config"
    (config / "sessions").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))  # where the sessions of other base harnesses are kept
    monkeypatch.delenv(ACCOUNT_VARIABLE, raising=False)
    return config / "sessions"


@pytest.fixture
def clock_in() -> Iterator[Callable[[str], None]]:
    """Sets the local clock to a timezone until the check ends."""
    with pytest.MonkeyPatch.context() as patch:
        def set_to(zone: str) -> None:
            patch.setenv("TZ", zone)
            time.tzset()

        yield set_to
    time.tzset()


@pytest.fixture
def worked_example(tmp_path: Path, registry: Path) -> Path:
    """The prototype's four turns as the session directory they describe, copied so that a check
    can corrupt or perturb a record.

    It belongs to a project of its own (`tmp_path`, whose agent repo holds a tracker, and which its
    `agent-repo` names), and sits where the hooks derive it from a session id, under the check's own
    account, so the two seams read the same fixture. The records are
    stamped a second apart in their own order, so the last turn's is the newest by its modification
    time as well as by its write call.
    """
    directory = pages_directory(registry.parent, SESSION)
    shutil.copytree(FIXTURES / "session", directory)
    (tmp_path / "agent" / "tickets").mkdir(parents=True)
    (directory / AGENT_REPO).write_text(f"{tmp_path / 'agent'}\n")
    written = time.time()
    for number, record in enumerate(sorted((directory / "turns").glob("[0-9][0-9].md"))):
        os.utime(record, (written + number, written + number))
    return directory


@pytest.fixture(scope="session")
def transcript() -> Path:
    """The worked example's transcript: that session's own, trimmed to what a page is rendered
    from (`fixtures/README.md`)."""
    return FIXTURES / "transcript.jsonl"


@pytest.fixture(scope="session")
def stale_page() -> str:
    """A page in the session's directory from the turn before, which a render replaces and a turn
    the hook sends back leaves standing."""
    return "<html>the page the turn before rendered</html>"


@pytest.fixture
def unrecorded(worked_example: Path, transcript: Path, tmp_path: Path) -> Path:
    """The worked example's transcript with a prompt after its newest record, which this turn
    answered without writing one."""
    for record in (worked_example / "turns").iterdir():
        os.utime(record, (BEFORE_IT, BEFORE_IT))
    spoken = tmp_path / "spoken.jsonl"
    spoken.write_text(transcript.read_text() + json.dumps(SPOKEN_AFTER) + "\n")
    return spoken


@pytest.fixture
def full_disk(monkeypatch: pytest.MonkeyPatch) -> Callable[[], None]:
    """Fills the disk: from the call on, a file written as text gets half of it, and the write raises."""
    whole = Path.write_text

    def fills_up(path: Path, text: str, *args: object, **rest: object) -> int:
        whole(path, text[: len(text) // 2], *args, **rest)
        raise OSError(errno.ENOSPC, "No space left on device")

    return lambda: monkeypatch.setattr(Path, "write_text", fills_up)
