"""What `make packages` asks the network for before a test run: what uv's cache lacks, and nothing else.
The uv here is a stand-in that notes how it was called and has every package offline but the one `LACKED` names."""

import json
import os
import shutil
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
    named = subprocess.run(["git", "grep", "-h", "^# dependencies = .*playwright", "--", ":!:**/test_*"], cwd=ROOT, capture_output=True, text=True,
                           check=True).stdout.splitlines()
    assert set(named) <= set(online.splitlines()), "every set of packages that names it"
    assert online.count("playwright") == online.count("# /// script"), "and no other"


def test_a_network_that_does_not_give_what_the_cache_lacks_fails_naming_it(cache_packages) -> None:
    done, _ = cache_packages("lamp", down="1")
    assert done.returncode == 1
    assert "uv run --with lamp true" in done.stderr and "no route to the index" in done.stderr


def test_a_script_whose_packages_cannot_be_had_is_named_and_stops_no_run(cache_packages) -> None:
    done, _ = cache_packages("playwright", down="1")
    assert done.returncode == 0
    assert "playwright" in done.stderr and "no route to the index" in done.stderr


def test_a_make_target_fetches_first_and_runs_offline_on_the_cache_it_filled(tmp_path: Path) -> None:
    """The uv here notes UV_OFFLINE as it was called with, and is the real one otherwise."""
    (tmp_path / "test_handed.py").write_text(f"import json, os\n\ndef test_handed(): json.dump(dict(os.environ), open({str(tmp_path / 'handed')!r}, 'w'))\n")
    (tmp_path / "uv").write_text(f'#!/bin/sh\necho "${{UV_OFFLINE:-unset}} $*" >> {tmp_path}/calls\nexec {shutil.which("uv")} "$@"\n')
    (tmp_path / "uv").chmod(0o755)
    env = {name: value for name, value in os.environ.items() if name != "UV_OFFLINE"}  # an outer make's
    kept = {name: subprocess.run(["uv", what, "dir"], capture_output=True, text=True, check=True).stdout.strip()
            for name, what in (("UV_CACHE_DIR", "cache"), ("UV_PYTHON_INSTALL_DIR", "python"))}

    done = subprocess.run(["make", "-s", "test", "JOBS=0", f"TEST_LOG={tmp_path / 'log'}", f"TESTS={tmp_path / 'test_handed.py'}"], cwd=ROOT,
                          capture_output=True, text=True, timeout=120, env={**env, "PATH": f"{tmp_path}:{env['PATH']}"})

    assert done.returncode == 0, done.stdout + done.stderr
    calls = [call.split(" ", 1) for call in (tmp_path / "calls").read_text().splitlines()]
    fetched = [n for n, (_, asked) in enumerate(calls) if "cache_packages.py" in asked]
    assert [calls[n][0] for n in fetched] == ["unset"], "it may go online"
    assert {offline for offline, _ in calls[fetched[0] + 1:]} == {"1"}, calls
    handed = json.loads((tmp_path / "handed").read_text())
    assert {"UV_OFFLINE": "1", **kept}.items() <= handed.items()
