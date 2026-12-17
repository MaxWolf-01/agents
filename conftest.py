"""What every check shares: the machine's own tools, for a check that puts them on a PATH of its own."""

import os
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest


@pytest.fixture
def machine_tool() -> Callable[[str], str | None]:
    """Where `tool` is on the machine's PATH, past what Claude Code puts first on it for its own shell.
    Its rm guard is a stand-in that hands on to the next rm on PATH, so linked into a PATH cut down
    to a few tools it finds none, and every rm there fails with "rm: command not found"."""
    claude = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
    machine = os.pathsep.join(d for d in os.environ["PATH"].split(os.pathsep) if not Path(d).is_relative_to(claude))
    return lambda tool: shutil.which(tool, path=machine)
