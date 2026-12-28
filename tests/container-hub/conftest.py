"""What the Python tests of the container hub share."""

from collections.abc import Iterator
from pathlib import Path

import pytest

import fakes


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[fakes.InProcess]:
    """A world whose hub starts no process."""
    monkeypatch.delenv("RUN_LOG_DIR", raising=False)  # the hub reads the world's ~/logs/runs, never this host's
    with fakes.process_kept():
        world = fakes.InProcess(tmp_path)
        monkeypatch.chdir(world.home)  # where the hub finds a session of this process running, whose registry file names no directory
        yield world
