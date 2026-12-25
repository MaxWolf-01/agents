#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.12"
# dependencies = ["tyro"]
# ///
"""The `.test` files, each a script that a full-path check runs whole (tests/conftest.py): the set of them only shrinks.

Example:

    tools/script_tests.py check
"""

import os
import sys
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

import tyro

from process_starts import ROOT, git


def check() -> int:
    """Name each `.test` file that the base does not hold, and exit 1 when there is any.

    The base is the merge-base with $BASE (default master).
    A file may move to another directory; under a new name it is a new one.
    """
    return checked(ROOT, os.environ.get("BASE", "master"))


def added(base: Iterable[str], tree: Iterable[str]) -> list[str]:
    held, new = Counter(Path(path).name for path in base), []
    for path in sorted(tree, key=lambda path: (path not in base, path)):
        name = Path(path).name
        held[name] -= 1
        if held[name] < 0:
            new.append(path)
    return new


def checked(repo: Path, branch: str) -> int:
    fork = git(repo, "merge-base", "HEAD", branch).strip()
    if not git(repo, "ls-tree", "--name-only", fork, "--", str(Path(__file__).relative_to(ROOT))):
        print(f"script tests: nothing compared, since {branch} was without this rule where this branch left it")
        return 0
    at_fork = named(git(repo, "ls-tree", "-r", "-z", "--name-only", fork))
    now = [path for path in named(git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard")) if (repo / path).is_file()]
    new = added(at_fork, now)
    for path in new:
        print(f"{path}: a new .test file, and the set of them only shrinks: write the script's decisions so that calls test them, "
              "and hold that its parts are joined in one full-path check, marked full_path and starts_process")
    return 1 if new else 0


def named(listed: str) -> list[str]:
    return [path for path in listed.split("\0") if path.endswith(".test")]


if __name__ == "__main__":
    sys.exit(tyro.extras.subcommand_cli_from_dict({"check": check}, description=__doc__))
