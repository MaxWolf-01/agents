"""What tests/conftest.py makes of a `.test` file: its tier, its verdict and the reason given for it."""

import os
import random
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TAG = random.randrange(10**9)
STAND_INS = {
    "passes": "# tier: fast\necho 'ok   it holds'",
    "skips": "# tier: fast\necho 'skip: no such tool'\nexit 77",
    "skips-a-case": "# tier: fast\necho 'skip the page: no browser'",
    "fails": "# tier: fast\necho 'FAIL it holds'\nexit 1",
    "dies": "# tier: fast\necho 'a last word'\nexit 3",
    "leaves-a-process-in-its-namespace": f"# tier: fast\nsetsid sleep 600.{TAG}1 >/dev/null 2>&1 &",
    "leaves-a-process-outside-one": f"# tier: fast\n# runs outside the namespace: a stand-in\nsetsid sleep 600.{TAG}2 >/dev/null 2>&1 &",
    "drives-the-real-thing": "# tier: full-path (a browser)\nexit 1",
}


def run(at: Path, files: dict[str, str]) -> str:
    (at / "tests").mkdir()
    for conftest in ("conftest.py", "tests/conftest.py"):
        (at / conftest).write_text((ROOT / conftest).read_text())
    (at / "pytest.ini").write_text((ROOT / "pytest.ini").read_text())
    for name, body in files.items():
        script = at / "tests" / f"{name}.test"
        script.write_text(f"#!/usr/bin/env bash\n{body}\n")
        script.chmod(0o755)
    done = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-rA", "-m", "not full_path", "--rootdir", at, "tests"],
                          cwd=at, env={**os.environ, "COLUMNS": "200"}, capture_output=True, text=True, timeout=120)
    return done.stdout


@pytest.fixture(scope="module")
def report(tmp_path_factory: pytest.TempPathFactory) -> str:
    return run(tmp_path_factory.mktemp("scripts"), STAND_INS)


@pytest.mark.parametrize(("line", "why"), [
    (r"PASSED tests/passes\.test", "a file that exits 0 passes"),
    (r"SKIPPED .*no such tool", "one that exits 77 is skipped, for the reason it printed"),
    (r"PASSED tests/skips-a-case\.test", "one that skips a case passes"),
    (r".*Warning: skip the page: no browser", "...and the case it skipped is a warning"),
    (r"FAILED tests/fails\.test.* - .*it holds", "one with a failed check fails, naming the check"),
    (r"FAILED tests/dies\.test.* - .*exited 3: a last word", "one that dies fails, with its exit and its last line"),
    (r"PASSED tests/leaves-a-process-in-its-namespace\.test", "what one leaves running ends with its namespace"),
    (r"FAILED tests/leaves-a-process-outside-one\.test.* - .*left running", "one with no namespace that leaves a process fails"),
])
def test_a_files_exit_and_output_decide_its_verdict(report: str, line: str, why: str) -> None:
    assert re.search(f"^{line}", report, re.M), f"{why}\n{report}"


def test_nothing_a_file_started_outlives_it(report: str) -> None:
    assert subprocess.run(["pgrep", "-f", f"^sleep 600\\.{TAG}"]).returncode == 1


def test_a_full_path_file_is_left_out_of_the_fast_run(report: str) -> None:
    assert "drives-the-real-thing" not in report and "1 deselected" in report


def test_a_file_that_names_no_tier_is_refused(tmp_path: Path) -> None:
    assert "untiered.test names no tier" in run(tmp_path, {"untiered": "exit 0"})
