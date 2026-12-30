"""What `make packages` asks the network for before a test run: what uv's cache lacks, and nothing else."""

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

import cache_packages

ROOT = Path(__file__).resolve().parent.parent

SCRIPT = """#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [{0}]
# ///
print("{0}")
"""
LAMP = "uv run --with lamp true"


@pytest.fixture
def packages(in_process: Callable, monkeypatch: pytest.MonkeyPatch) -> Callable[..., tuple[subprocess.CompletedProcess, list[str]]]:
    """Runs it over LAMP in a repo whose scripts name shade, bulb and bulb again, with a cache that lacks the package `lacked`.
    Hands back the run and the first package named by each thing asked of the network."""

    def run(lacked: str = "", down: bool = False) -> tuple[subprocess.CompletedProcess, list[str]]:
        asked = []

        def uv(command: str, script: str, offline: bool) -> subprocess.CompletedProcess:
            named = next(package for package in ("lamp", "shade", "bulb") if package in command + script)
            if not offline:
                asked.append(named)
            failed = named == lacked if offline else down
            return subprocess.CompletedProcess(command, int(failed), "", "no route to the index" if failed else "")

        monkeypatch.setattr(cache_packages, "uv", uv)
        monkeypatch.setattr(cache_packages, "scripts", lambda: [SCRIPT.format(name) for name in ("shade", "bulb", "bulb")])
        return in_process(cache_packages.main, LAMP), asked

    return run


def test_a_cache_that_holds_everything_asks_the_network_nothing(packages) -> None:
    done, asked = packages()
    assert (done.returncode, done.stderr, asked) == (0, "", [])


@pytest.mark.parametrize("lacked", ["lamp", "shade", "bulb"])
def test_only_what_the_cache_lacks_is_asked_for_and_once(packages, lacked: str) -> None:
    done, asked = packages(lacked)
    assert (done.returncode, asked) == (0, [lacked]), done.stderr


@pytest.mark.parametrize(("lacked", "stops"), [("lamp", True), ("bulb", False)])
def test_a_network_that_does_not_give_what_the_cache_lacks_is_told_and_stops_the_run_for_a_command_alone(packages, lacked: str, stops: bool) -> None:
    done, _ = packages(lacked, down=True)
    assert bool(done.returncode) == stops
    assert lacked in done.stderr and "no route to the index" in done.stderr


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_make_target_fetches_first_and_runs_offline_on_the_cache_it_filled(tmp_path: Path) -> None:
    """The uv here notes UV_OFFLINE as it was called with, and is the real one otherwise."""
    (tmp_path / "test_handed.py").write_text("import json, os\n\ndef test_handed():\n"
                                              "    archives = os.path.realpath(os.environ['UV_CACHE_DIR'] + '/archive-v0')\n"
                                              f"    json.dump({{**os.environ, 'archives': archives}}, open({str(tmp_path / 'handed')!r}, 'w'))\n")
    (tmp_path / "uv").write_text(f'#!/bin/sh\necho "${{UV_OFFLINE:-unset}} $*" >> {tmp_path}/calls\nexec {shutil.which("uv")} "$@"\n')
    (tmp_path / "uv").chmod(0o755)
    env = {name: value for name, value in os.environ.items() if name != "UV_OFFLINE"}  # an outer make's
    cache, pythons = (subprocess.run(["uv", what, "dir"], capture_output=True, text=True, check=True).stdout.strip() for what in ("cache", "python"))

    done = subprocess.run(["make", "-s", "test", "JOBS=0", f"TEST_LOG={tmp_path / 'log'}", f"TESTS={tmp_path / 'test_handed.py'}"], cwd=ROOT,
                          capture_output=True, text=True, timeout=120, env={**env, "PATH": f"{tmp_path}:{env['PATH']}"})

    assert done.returncode == 0, done.stdout + done.stderr
    calls = [call.split(" ", 1) for call in (tmp_path / "calls").read_text().splitlines()]
    fetched = [n for n, (_, asked) in enumerate(calls) if asked.startswith("run ") and "cache_packages.py" in asked]
    assert [calls[n][0] for n in fetched] == ["unset"], "it may go online"
    assert ["1", "run --quiet -"] in calls, "the repo's scripts are looked at too"
    # The fetch asks with 0 for what the cache lacks; a call left to its default could go online unasked.
    assert "unset" not in {offline for offline, _ in calls[fetched[0] + 1:]}, calls
    handed = json.loads((tmp_path / "handed").read_text())
    assert {"UV_OFFLINE": "1", "UV_PYTHON_INSTALL_DIR": pythons, "archives": os.path.realpath(f"{cache}/archive-v0")}.items() <= handed.items()
