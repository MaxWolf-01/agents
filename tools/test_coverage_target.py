"""`make coverage` given TESTS, as a loop on one test file runs it: the files TESTS names alone, and a
report that holds no threshold, since a part of the suite runs a part of the code.
It leaves alone the data of another run in the same tree."""

import re
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.starts_process
def test_coverage_of_the_named_test_files_reports_short_of_the_threshold_and_passes() -> None:
    with NamedTemporaryFile(prefix=".coverage.another-run.", dir=ROOT) as another_runs:
        done = subprocess.run(["make", "coverage", "TESTS=mx/skills/mq/test_mq.py"], cwd=ROOT,
                              capture_output=True, text=True, timeout=300)
        assert Path(another_runs.name).exists(), "the run deleted another's data"
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    total = re.search(r"^TOTAL\s.*\s(\d+)%$", done.stdout, re.M)
    assert total and int(total.group(1)) < 100, done.stdout[-2000:]
    mq = re.search(r"^mx/skills/mq/mq\.py\s.*\s(\d+)%", done.stdout, re.M)  # a file covered whole has no row
    assert not mq or int(mq.group(1)) > 90, "mq.py's lines run on forks and in processes of their own alike"
    assert "skipped due to complete coverage" in done.stdout, "mx/hub/__init__.py, which holds no code"
    assert int(re.search(r"^(\d+) passed", done.stdout, re.M).group(1)) < 100, "the named file alone ran, not the suite"
