"""What `make packages` asks the network for before a test run: what uv's cache lacks, and nothing else.
The uv here is a stand-in that notes how it was called and has every package offline but the one `LACKED` names."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

UV = """#!/bin/sh
asked="$* $(cat)"
[ "$UV_OFFLINE" = 1 ] || { echo "$asked" >> "$ONLINE"; [ -z "$DOWN" ] || { echo "no route to the index" >&2; exit 2; }; exit 0; }
case "$asked" in *$LACKED*) exit 1;; esac
"""


@pytest.fixture
def cache_packages(tmp_path: Path):
    """Runs it over one command, `uv run --with lamp true`, the cache lacking what `lacked` names; hands back the run and what was asked online."""
    (tmp_path / "uv").write_text(UV)
    (tmp_path / "uv").chmod(0o755)

    def run(lacked: str, down: str = "") -> tuple[subprocess.CompletedProcess, str]:
        online = tmp_path / "online"
        online.write_text("")
        done = subprocess.run([sys.executable, ROOT / "tools/cache_packages.py", "uv run --with lamp true"], capture_output=True, text=True, timeout=60,
                              env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "ONLINE": str(online), "LACKED": lacked, "DOWN": down})
        return done, online.read_text()

    return run


def test_a_cache_that_holds_everything_asks_the_network_nothing(cache_packages) -> None:
    done, online = cache_packages("nothing-lacked")
    assert (done.returncode, online) == (0, ""), done.stderr


def test_only_what_the_cache_lacks_is_asked_for(cache_packages) -> None:
    """A command's packages, and a script's: playwright is what the scripts that render ask for."""
    assert cache_packages("lamp")[1].split() == "run --with lamp true".split()
    done, online = cache_packages("playwright")
    assert done.returncode == 0, done.stderr
    assert online and online.count("playwright") == online.count("# /// script")


def test_a_network_that_does_not_give_what_the_cache_lacks_fails_naming_it(cache_packages) -> None:
    done, _ = cache_packages("lamp", down="1")
    assert done.returncode == 1
    assert "uv run --with lamp true" in done.stderr and "no route to the index" in done.stderr
