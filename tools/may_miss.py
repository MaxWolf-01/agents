#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.12"
# dependencies = ["tyro"]
# ///
"""The files that may miss lines and branches in `make coverage`, each with how many (tools/may_miss.toml): the sum only falls, and every other file misses none.

A file's number is what the coverage table shows of it, `Miss` and `BrPart` added.

Examples:

    tools/may_miss.py check
    tools/may_miss.py measured coverage.json
"""

import configparser
import json
import os
import re
import sys
import tomllib
from collections.abc import Iterable
from fnmatch import fnmatch
from pathlib import Path

import tyro

from process_starts import ROOT, git

LIST = "tools/may_miss.toml"
PYTHON = re.compile(rb"#!.*(python|uv run)")


def check() -> int:
    """Name each entry of the list that may not stand, and exit 1 when there is any: one that names no file or no check, and, against the base, a higher number and a higher sum.

    The base is the merge-base with $BASE (default master).
    A file new on the list takes its number from the others', which fall by as much.
    """
    return checked(ROOT, os.environ.get("BASE", "master"))


def measured(report: tyro.conf.Positional[Path]) -> int:
    """Hold coverage's JSON report of the whole fast suite to the list: name each file that misses more than it may, or that nothing measured, and exit 1 when there is any.

    A number that could be lower is said, and fails nothing.
    """
    return held(ROOT, json.loads(report.read_text()))


# ---- the rule --------------------------------------------------------------------


def numbers(listed: str) -> dict[str, int]:
    return {file: entry["misses"] for file, entry in tomllib.loads(listed).items()}


def raised(base: dict[str, int], tree: dict[str, int]) -> list[str]:
    """What the list may not gain on the base's."""
    said = [f"{file}: may miss {tree[file]}, up from {base[file]}" for file in sorted(base.keys() & tree.keys()) if tree[file] > base[file]]
    if (now := sum(tree.values())) > (was := sum(base.values())):
        new = ", ".join(sorted(tree.keys() - base.keys()))
        said.append(f"the list's sum: {now}, up from {was}{f', with {new} new on it' if new else ''}")
    return said


def missed(report: dict) -> dict[str, int]:
    return {file: of["summary"]["missing_lines"] + of["summary"]["num_partial_branches"] for file, of in report["files"].items()}


def over(may: dict[str, int], misses: dict[str, int]) -> list[str]:
    return [f"{file}: misses {n} lines and branches, and may miss {may.get(file, 0)}" for file, n in sorted(misses.items()) if n > may.get(file, 0)]


def lower(may: dict[str, int], misses: dict[str, int]) -> list[str]:
    return [f"{file}: misses {misses[file]} and may miss {n}: " + (f"write {misses[file]} in {LIST}" if misses[file] else f"take it off {LIST}")
            for file, n in sorted(may.items()) if misses.get(file, n) < n]


def unmeasured(scripts: Iterable[str], misses: dict[str, int], omit: Iterable[str]) -> set[str]:
    """Those of `scripts` that coverage's report lacks: it finds a file nothing ran by its `.py` alone."""
    return {file for file in scripts if file not in misses and not any(fnmatch(file, pattern) for pattern in omit)}


# ---- the repo --------------------------------------------------------------------


def checked(repo: Path, branch: str) -> int:
    listed = (repo / LIST).read_text()
    wrong = [f"{file}: {why}" for file, entry in tomllib.loads(listed).items() for why in unfounded(repo, file, entry)]
    fork = git(repo, "merge-base", "HEAD", branch).strip()
    if git(repo, "ls-tree", "--name-only", fork, "--", LIST):
        wrong += raised(numbers(git(repo, "show", f"{fork}:{LIST}")), numbers(listed))
    else:
        print(f"may miss: nothing compared, since {branch} was without the list where this branch left it")
    for line in wrong:
        print(f"{LIST}: {line}")
    if wrong:
        print("run the lines a change adds in a fast test (/mx:testing, Coverage); a file that is split up hands its number on, and its own falls by as much")
    return 1 if wrong else 0


def held(repo: Path, report: dict) -> int:
    may, misses = numbers((repo / LIST).read_text()), missed(report)
    config = configparser.ConfigParser()
    config.read(repo / ".coveragerc")
    source, omit = (config[section][key].split() for section, key in (("run", "source"), ("report", "omit")))
    unseen = unmeasured(scripts(repo, source), misses, omit)
    wrong = [*over(may, misses), *(f"{file}: no fast test runs it, so nothing measured it" for file in sorted({*unseen, *may} - {*misses}))]
    for line in [*wrong, *lower(may, misses)]:
        print(line)
    if not wrong:
        print(f"{len(may)} files miss no more than the {sum(may.values())} lines and branches they may ({LIST}), and every other file misses none")
    return 1 if wrong else 0


def unfounded(repo: Path, file: str, entry: dict) -> list[str]:
    held_by = entry.get("held_by", [])
    return [*([] if (repo / file).is_file() else ["no such file"]),
            *([] if held_by else ["held_by names no check that holds what it misses"]),
            *(f"held_by names {check}, which is no file" for check in held_by if not any(repo.glob(check)))]


def scripts(repo: Path, source: Iterable[str]) -> list[str]:
    """The Python scripts under `source` that no `.py` marks as such."""
    files = git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *source).split("\0")
    return [file for file in files if file and not Path(file).suffix and (repo / file).is_file() and PYTHON.match((repo / file).read_bytes())]


if __name__ == "__main__":
    sys.exit(tyro.extras.subcommand_cli_from_dict({"check": check, "measured": measured}, description=__doc__))
