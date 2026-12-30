"""The browsers a check of the house style's scripts drives: Chromium and Firefox as nix builds them, as
tests/container-hub/tabs.test takes them, with the Playwright of the same version."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

import nix_browsers

SHOW = Path(__file__).resolve().parent
MX = SHOW.parents[1]


@pytest.fixture(scope="session")
def playwright() -> tuple[list[str], dict[str, str]]:
    """The command that runs a script with nix's Playwright, and its environment."""
    if not shutil.which("nix"):
        pytest.skip("no nix, which builds the browsers")
    python, env = nix_browsers.playwright()
    return [*python, "-"], env


@pytest.fixture
def board(tmp_path: Path) -> str:
    """The demo tracker's board, by its address."""
    subprocess.run([str(SHOW.parent / "tracker/demo_tracker.py"), str(tmp_path / "demo")], check=True, capture_output=True, timeout=120)
    tickets = tmp_path / "demo/agent/tickets"
    bin_dir = tmp_path / "bin"  # no model writes this board's briefing, and GitHub is not asked
    bin_dir.mkdir()
    for tool in ("claude", "gh"):
        (bin_dir / tool).write_text("#!/bin/sh\nexit 1\n")
        (bin_dir / tool).chmod(0o755)
    subprocess.run([str(MX / "bin/board"), str(tickets), "--no-watch", "--no-open"], check=True, capture_output=True, timeout=120,
                   env=os.environ | {"PATH": f"{bin_dir}:{os.environ['PATH']}"})
    return (tickets.parent / "board.html").as_uri()
