"""The browsers a check of the house style's scripts drives: Chromium and Firefox as nix builds them, as
tests/container-hub/tabs.test takes them, with the Playwright of the same version."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SHOW = Path(__file__).resolve().parent
MX = SHOW.parents[1]


@pytest.fixture(scope="session")
def playwright() -> tuple[list[str], dict[str, str]]:
    """The command that runs a script with nix's Playwright, and its environment."""
    if not shutil.which("nix"):
        pytest.skip("no nix, which builds the browsers")
    browsers = nix("build", "--no-link", "--print-out-paths", "nixpkgs#playwright-driver.browsers")
    version = nix("eval", "--raw", "nixpkgs#playwright-driver.version")
    command = ["uv", "run", "--quiet", "--no-project", "--with", f"playwright=={version}", "python", "-"]
    if subprocess.run(command, input="", text=True, capture_output=True, env={**os.environ, "UV_OFFLINE": "1"}).returncode:
        subprocess.run(command, input="", text=True, check=True, env={**os.environ, "UV_OFFLINE": "0"})
    return command, {**os.environ, "UV_OFFLINE": "1", "PLAYWRIGHT_BROWSERS_PATH": browsers}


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


def nix(*args: str) -> str:
    """What nix prints, from what this host already holds; only where that fails, with the network."""
    held = subprocess.run(["nix", "--offline", *args, "--max-jobs", "0"], capture_output=True, text=True)
    return (held if held.returncode == 0 else subprocess.run(["nix", *args], stdout=subprocess.PIPE, text=True, check=True)).stdout.strip()
