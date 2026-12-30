#!/usr/bin/env python3
"""Put into the nix store the Chromium and Firefox the checks of many hub tabs and of the house style's scripts drive, and
into uv's cache the Playwright that drives them.

A host that holds them asks no network. Prints nothing once it has them.

    tools/nix_browsers.py
"""

import os
import subprocess
import sys

NIXPKGS = "github:NixOS/nixpkgs/23bf3288d87fd6d46b0f2ef6e7050b770839f5d6"
"""One commit, since a channel that moved had a check fetch 523 MB of other browsers in the middle of a release."""


def playwright() -> tuple[list[str], dict[str, str]]:
    """The command that runs Python with the Playwright of the browsers' version, and its environment."""
    browsers = nix("build", "--no-link", "--print-out-paths", f"{NIXPKGS}#playwright-driver.browsers")
    version = nix("eval", "--raw", f"{NIXPKGS}#playwright-driver.version")
    python = ["uv", "run", "--quiet", "--no-project", "--with", f"playwright=={version}", "python"]
    if subprocess.run([*python, "-c", ""], capture_output=True, env={**os.environ, "UV_OFFLINE": "1"}).returncode:
        subprocess.run([*python, "-c", ""], check=True, env={**os.environ, "UV_OFFLINE": "0"})
    return python, {**os.environ, "UV_OFFLINE": "1", "PLAYWRIGHT_BROWSERS_PATH": browsers}


def nix(*args: str) -> str:
    """What nix prints, from what this host already holds; only where that fails, with the network."""
    held = subprocess.run(["nix", "--offline", *args, "--max-jobs", "0"], capture_output=True, text=True)
    return (held if held.returncode == 0 else subprocess.run(["nix", *args], stdout=subprocess.PIPE, text=True, check=True)).stdout.strip()


if __name__ == "__main__":
    if sys.argv[1:]:
        print(__doc__)
        sys.exit(0 if sys.argv[1] in ("-h", "--help") else 2)
    playwright()
