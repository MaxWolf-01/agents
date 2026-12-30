"""mx as it was at an earlier commit, for a check that has two versions of it work together."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def told_by_git(*args: str) -> str:
    return subprocess.run(["git", "-C", ROOT, *args], capture_output=True, text=True, check=True).stdout


def the_one_before(file: str) -> str:
    """The newest commit on master's own line that has another version of the file, given from the root of the repo."""
    line = told_by_git("log", "--first-parent", "--format=%H", told_by_git("merge-base", "HEAD", "master").strip(), "--", file).split()
    return next(one for one in line if told_by_git("show", f"{one}:{file}") != (ROOT / file).read_text())


def of_version(commit: str, at: Path) -> Path:
    """The `mx` directory of a commit, put in <at>."""
    at.mkdir()
    packed = subprocess.run(["git", "-C", ROOT, "archive", commit, "mx"], capture_output=True, check=True)
    subprocess.run(["tar", "-x", "-C", at], input=packed.stdout, check=True)
    return at / "mx"
