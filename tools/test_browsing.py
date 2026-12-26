"""A script run in the browsing process ends and speaks as the same script started by its path, for which `subprocess.run`
is the oracle, and finds nothing the script before it left."""

import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

import browsing

pytestmark = pytest.mark.full_path

SCRIPT = """#!/usr/bin/env -S uv run --script --quiet
# /// script
# dependencies = ["playwright"]
# ///
import os, shutil, sys, tempfile
from playwright.sync_api import sync_playwright

if __name__ == "__main__":
    print(sys.argv[1:], os.getcwd(), os.environ.get("LAMP"), "HOME" in os.environ, tempfile.gettempdir(), flush=True)
    print("aside", file=sys.stderr)
    os.system("echo a child")
    with sync_playwright() as pw, pw.chromium.launch(executable_path=shutil.which("chromium")) as browser:
        page = browser.new_page()
        page.set_content("<h1>a lamp</h1>")
        print(page.text_content("h1"), len(browser.contexts))
        ENDS = {"runs off its end": lambda: None, "a status": lambda: sys.exit(3), "a sentence": lambda: sys.exit("no lamp"),
                "an error": lambda: 1 / 0}
        ENDS[sys.argv[1]]()
"""


@pytest.fixture
def lamp(tmp_path: Path) -> Path:
    if not shutil.which("chromium"):
        pytest.skip("no chromium to launch")
    script = tmp_path / "lamp.py"
    script.write_text(SCRIPT)
    script.chmod(0o755)
    return script


@pytest.mark.starts_process
@pytest.mark.parametrize("end", ["runs off its end", "a status", "a sentence", "an error"])
def test_a_script_there_says_and_exits_as_one_started_by_its_path(lamp: Path, awaited: Callable[..., None], end: str) -> None:
    env = os.environ | {"LAMP": "warm"}
    ran = [browsing.run([lamp, end], cwd=lamp.parent, env=env) for _ in range(2)]
    started = subprocess.run([str(lamp), end], cwd=lamp.parent, env=env, capture_output=True, text=True)
    awaited("crashpad")  # Chromium's crash handlers end a moment after it
    assert [(one.returncode, one.stdout) for one in ran] == [(started.returncode, started.stdout)] * 2, started.stderr
    assert [one.stderr.splitlines()[-1] for one in ran] == [started.stderr.splitlines()[-1]] * 2


@pytest.mark.starts_process
def test_what_a_script_leaves_running_or_changes_is_gone_for_the_next(tmp_path: Path) -> None:
    (tmp_path / "hangs.py").write_text("import time\ntime.sleep(600)\n")
    leaves = ("import forked, os, subprocess, sys, check\ncheck.failures = 7\nsys.path.append('/left')\n"
              "if not os.fork():\n    print(subprocess.Popen(['sleep', '600'], start_new_session=True).pid, flush=True)\n    os._exit(0)\nos.wait()\n"
              "print(forked.Started([sys.argv[1]], os.environ, 2).pid)\n")
    left = browsing.run(["leaves", tmp_path / "hangs.py"], code=leaves, env=os.environ | {"PYTHONPATH": str(Path(__file__).parents[1] / "tests"), "LAMP": "on"})
    assert left.returncode == 0, left.stderr
    sleeps, forks = map(int, left.stdout.split())
    assert sorted(browsing.LEFT) == sorted([sleeps, forks]) and browsing.LEFT[sleeps] == "sleep 600", "the leak check fails a test for these"
    browsing.LEFT.clear()
    finds = "import os, sys, check\nprint(check.failures, '/left' in sys.path, 'LAMP' in os.environ, any(os.path.exists(f'/proc/{pid}') for pid in sys.argv[1:]))"
    found = browsing.run(["finds", *left.stdout.split()], code=finds, env=os.environ | {"PYTHONPATH": str(Path(__file__).parents[1] / "tests")})
    assert found.stdout.split() == ["0", "False", "False", "False"], found.stderr


@pytest.mark.starts_process
def test_one_past_its_timeout_is_stopped_and_the_next_runs() -> None:
    browsing.run(["first"], code="")  # the time a browsing process takes to start is not the script's
    with pytest.raises(subprocess.TimeoutExpired) as late:
        browsing.run(["hangs"], code="import time\nprint('begun')\ntime.sleep(600)", timeout=5)
    assert "begun" in late.value.stdout
    assert browsing.run(["next"], code="print('lit')").stdout == "lit\n"
