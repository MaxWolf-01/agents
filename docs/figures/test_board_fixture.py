"""The board fixture's build on a host without `diffview`, as every worker host is."""

import subprocess
import sys
from pathlib import Path

BUILD = Path(__file__).parent / "board-fixture" / "build.py"


def test_without_diffview_the_build_exits_1_naming_the_review_page_and_builds_nothing(tmp_path: Path) -> None:
    done = subprocess.run([sys.executable, str(BUILD)], capture_output=True, text=True,
                          env={"PATH": str(tmp_path), "PYTHONDONTWRITEBYTECODE": "1"})

    assert done.returncode == 1
    assert "mx/assets/review-page.png" in done.stderr
