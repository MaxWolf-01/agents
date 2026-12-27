"""`make coverage` given TESTS, as a loop on one test file runs it: the files TESTS names alone, and a
report that holds no threshold, since a part of the suite runs a part of the code."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.starts_process
def test_coverage_of_the_named_test_files_reports_short_of_the_threshold_and_passes() -> None:
    done = subprocess.run(["make", "coverage", "TESTS=mx/skills/mq/test_mq.py"], cwd=ROOT,
                          capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    total = re.search(r"^TOTAL\s.*\s(\d+)%$", done.stdout, re.M)
    assert total and int(total.group(1)) < 100, done.stdout[-2000:]
    assert "2 files skipped due to complete coverage" in done.stdout, "mx/hub/__init__.py, which holds no code, and mq.py, whose lines run on forks and in processes of their own alike"
    assert int(re.search(r"^(\d+) passed", done.stdout, re.M).group(1)) < 100, "the named file alone ran, not the suite"
