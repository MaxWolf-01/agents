#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.12"
# dependencies = ["tyro"]
# ///
"""The mark `starts_process`, which a test carries that starts a process (the root conftest.py): no fast test gains it, and a full-path check may.

Examples:

    tools/process_starts.py check
    tools/process_starts.py mark
    JOBS=6 tools/process_starts.py mark mx/skills/tracker mx/skills/retro
"""

import ast
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from pathlib import Path

import tyro

ROOT = Path(__file__).resolve().parent.parent
MARK = "starts_process"
FUNCTION = ast.FunctionDef | ast.AsyncFunctionDef

Case = str | None  # None for a test with no cases, and for a mark on every case
Seen = dict[str, dict[Case, bool | None]]  # by test and case, whether it started a process; None where no run could tell


def check() -> int:
    """Name each mark on a fast test that the base does not hold, and exit 1 when there is any.

    The base is the merge-base with $BASE (default master).
    A marked test may move between files; under a new name it is a new one.
    A case added to a test marked in every case goes unseen.
    """
    return checked(ROOT, os.environ.get("BASE", "master"))


def mark(paths: tyro.conf.Positional[tuple[str, ...]] = ("mx/", "tests/", "tools/", "docs/")) -> int:
    """Run the fast and the full-path tests in paths, then mark each test that started a process, and take the mark off each that started none.

    A test this host skips, or that failed before it started one, keeps what it has and is named.
    """
    with tempfile.TemporaryDirectory() as records:
        for target in ("test", "test-full-path"):
            subprocess.run(["make", "-s", target, f"TESTS={' '.join(paths)}"], cwd=ROOT, env=os.environ | {"PROCESS_STARTS": records})
        seen = read(line for record in Path(records).iterdir() for line in record.read_text().splitlines())
    if not seen:
        sys.exit("no test ran")
    for name, tests in sorted(seen.items()):
        file = ROOT / name
        source = file.read_text()
        if (now := remarked(source, tests)) != source:
            file.write_text(now)
        left = Counter("full-path" if full else "fast" for _, _, full in marks(now))
        print(f"{name}: {left['fast']} fast and {left['full-path']} full-path tests marked")
        for test, cases in tests.items():
            if untold := [case for case, started in cases.items() if started is None]:
                print(f"  not told by this run: {test}{'' if untold == [None] else f' {untold}'}")
    return 0


# ---- the rule --------------------------------------------------------------------


def marks(source: str) -> Iterator[tuple[str, Case, bool]]:
    """The test, the case and whether it is a full-path check, of each mark in a file. A mark written anywhere but on
    a function is one of the statement it stands in."""
    body = ast.parse(source).body
    whole = any(names(statement, "full_path") for statement in body if name_of(statement) == "pytestmark")
    for statement in body:
        if isinstance(statement, FUNCTION):
            full = whole or any(names(decorator, "full_path") for decorator in statement.decorator_list)
            for decorator in filter(is_mark, statement.decorator_list):
                yield from ((statement.name, case, full) for case in cases_of(decorator))
        elif names(statement, MARK):
            yield name_of(statement), None, False


def gained(base: Iterable[str], tree: Iterable[str]) -> list[str]:
    """The fast tests whose mark, or whose marked case, no file of the base holds."""
    held, holds = (Counter((test, case) for source in sources for test, case, full in marks(source) if not full) for sources in (base, tree))
    return sorted(test if case is None else f"{test}[{case}]" for test, case in holds - held if case is None or not held[test, None])


def remarked(source: str, tests: Seen) -> str:
    lines, body = source.splitlines(keepends=True), ast.parse(source).body
    for statement in reversed(body):
        if not isinstance(statement, FUNCTION) or statement.name not in tests:
            continue
        cases = tests[statement.name]
        if True not in cases.values() and None in cases.values():
            continue
        for decorator in reversed(statement.decorator_list):
            if is_mark(decorator):
                del lines[decorator.lineno - 1:decorator.end_lineno]
        if True in cases.values():
            some = sorted(case for case, started in cases.items() if started is not False) if False in cases.values() else None
            top = min(node.lineno for node in (statement, *statement.decorator_list))
            lines.insert(top - 1, f"@pytest.mark.{MARK}{f'(cases={json.dumps(some, ensure_ascii=False)})' if some else ''}\n")
    imports = [statement for statement in body if isinstance(statement, ast.Import | ast.ImportFrom)]
    if "".join(lines) != source and not any(name.name == "pytest" for statement in imports for name in statement.names):
        lines.insert(imports[-1].end_lineno if imports else 0, "\nimport pytest\n")
    return "".join(lines)


def read(records: Iterable[str]) -> dict[str, Seen]:
    """By the file's path in the repo. A case several runs saw started one if any of them saw it start."""
    seen: dict[str, Seen] = defaultdict(lambda: defaultdict(dict))
    for record in map(json.loads, records):
        file = Path(record["file"])
        if file.is_relative_to(ROOT):
            cases = seen[str(file.relative_to(ROOT))][record["test"]]
            before = cases.get(record["case"])
            cases[record["case"]] = before or record["started"] or (False if record["passed"] or before is False else None)
    return seen


def names(node: ast.AST, mark: str) -> bool:
    return any(isinstance(inner, ast.Attribute) and inner.attr == mark for inner in ast.walk(node))


def is_mark(decorator: ast.expr) -> bool:
    return names(decorator.func if isinstance(decorator, ast.Call) else decorator, MARK)


def cases_of(decorator: ast.expr) -> list[Case]:
    given = decorator.keywords if isinstance(decorator, ast.Call) else []
    return next((ast.literal_eval(keyword.value) for keyword in given if keyword.arg == "cases"), [None])


def name_of(statement: ast.stmt) -> str:
    return getattr(statement, "name", None) or ast.unparse(statement).split("=")[0].strip()


# ---- git -------------------------------------------------------------------------


def checked(repo: Path, branch: str) -> int:
    fork = git(repo, "merge-base", "HEAD", branch).strip()
    if not git(repo, "ls-tree", "--name-only", fork, "--", str(Path(__file__).relative_to(ROOT))):
        print(f"process starts: nothing compared, since {branch} was without this rule where this branch left it")
        return 0
    new = gained(at(repo, fork), now(repo))
    for test in new:
        print(f"{test}: newly marked {MARK}, and no fast test gains that mark: write a decision so that a call tests it, "
              "and hold that a command's parts are joined in one full-path check, marked full_path too")
    return 1 if new else 0


def now(repo: Path) -> list[str]:
    files = git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "*.py").split("\0")
    return [text for name in files if name and (repo / name).is_file() and MARK in (text := (repo / name).read_text())]


def at(repo: Path, commit: str) -> list[str]:
    files = git(repo, "grep", "-lz", MARK, commit, "--", "*.py").split("\0")
    return [git(repo, "show", name) for name in files if name]


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if done.returncode and done.stderr:  # `git grep` exits 1 and says nothing where it finds nothing
        sys.exit(f"git {' '.join(args)}: {done.stderr}")
    return done.stdout


if __name__ == "__main__":
    sys.exit(tyro.extras.subcommand_cli_from_dict({"check": check, "mark": mark}, description=__doc__))
