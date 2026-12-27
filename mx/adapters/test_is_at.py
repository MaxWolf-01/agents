"""Whether a command runs in the session at an address, and whether what it prints reaches that session. Run: make test, or
pytest on this file."""

import json
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

import base_harness
import operation_send

HERE = {"base": "claude", "pid": 7, "started": "100", "session": "s"}
# Each is the address of the session the command runs in, the one asked about, and whether they are one session.
ASKED = {
    "the same": (HERE, HERE, True),
    "cleared since": (HERE | {"session": "after"}, HERE, True),
    "resumed since": (HERE | {"pid": 8, "started": "200"}, HERE, True),
    "another": (HERE | {"pid": 8, "session": "other"}, HERE, False),
    "another given its pid": (HERE | {"started": "200", "session": "other"}, HERE, False),
    "of another base harness": (HERE | {"base": "pi"}, HERE, False),
    "another of a process that has several open": (HERE | {"session": "other", "alone": False}, HERE | {"alone": True}, False),
    "another, left alone in a process that had several open": (HERE | {"session": "other", "alone": True}, HERE | {"alone": False}, False),
    "one whose process is not known": (HERE | {"pid": 0, "started": None, "session": "other"}, HERE | {"pid": 0, "started": None}, False),
    "none": (None, HERE, False),
}


@pytest.mark.parametrize("mine, asked, same", ASKED.values(), ids=ASKED)
def test_a_session_is_the_one_at_its_address_cleared_or_resumed(monkeypatch: pytest.MonkeyPatch, mine: dict | None, asked: dict, same: bool) -> None:
    monkeypatch.setattr(operation_send, "address", lambda: json.dumps(mine) if mine else "")
    assert base_harness.is_at(json.dumps(asked)) is same


@pytest.fixture
def fds(tmp_path: Path) -> Iterator[dict[str, int]]:
    """What a command can have for its stdout, this process standing for the session's."""
    (ours, terminal), (read, pipe) = os.openpty(), os.pipe()
    given = {"terminal": terminal, "pipe": pipe, "file": os.open(tmp_path / "output", os.O_CREAT | os.O_WRONLY), "nowhere": os.open(os.devnull, os.O_WRONLY)}
    yield given
    for fd in (ours, read, *given.values()):
        os.close(fd)


def test_a_session_is_given_what_goes_to_a_file_a_pipe_or_a_terminal_its_process_has_open(monkeypatch: pytest.MonkeyPatch, fds: dict[str, int]) -> None:
    def read_by(pid: int) -> set[str]:
        monkeypatch.setattr(operation_send, "address", lambda: json.dumps(HERE | {"pid": pid}))
        return {name for name, fd in fds.items() if base_harness.reads(fd)}
    assert read_by(os.getpid()) == {"terminal", "pipe", "file"}
    assert read_by(os.getppid()) == set()
