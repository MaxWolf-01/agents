"""The test files a change can reach: `make test-affected` runs their fast tests and names those that hold full-path checks.

A change is every file that differs between the working tree and its merge-base with $BASE
(default master), committed or not, untracked included. A test file reaches every file it names,
and every file those name in turn: a Python import of a module beside the importer, or a quoted
string or a word ending in a file extension that is some file's name under mx/. A name several
files share resolves to the one beside the naming file when there is one, else to all of them, so
an ambiguous name runs more tests, never fewer. A change to what runs the tests or wraps what they
test reaches every test (`reaches_every_test` says which files those are). The hypervisor's
extension is a TypeScript package that `hypervisor/hv` starts: a change anywhere under
`hypervisor/` reaches all of the extension's tests, and one under `mx/cli/` all of the bun tests.
A test under `tests/`, a `.test` file or a Python one, is of a whole script, so it is reached by a change to itself and by
one to any code under `mx/` or `bin/` or to what the tests there share.

Prints one test path per line, nothing when no test is reached.
"""

import ast
import os
import re
import subprocess
from collections import defaultdict
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MX = ROOT / "mx"
HYPERVISOR = ROOT / "hypervisor"
CLI = MX / "cli"
SCRIPT_TESTS = ROOT / "tests"
BUN_PACKAGE = [ROOT / name for name in ("package.json", "package-lock.json", "tsconfig.json")]
# A path joined in Python (`SKILL / "dispatch"`) or written in a path (`$skill/../tracker/`), and a
# word with a file suffix: the forms a file names another file in, and not the forms a plain word
# ("review", a status) takes.
JOINED = re.compile(r"""/\s*["']([\w.-]+)["']|/([\w.-]+)""")
WITH_SUFFIX = re.compile(r"\b[\w-]+\.(?:py|sh|md|json|css|html|txt)\b")


def git(*args: str) -> list[str]:
    done = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=True)
    return [line for line in done.stdout.splitlines() if line]


def changed(base: str) -> set[Path]:
    fork = git("merge-base", "HEAD", base)[0]
    names = git("diff", "--name-only", fork) + git("ls-files", "--others", "--exclude-standard")
    return {ROOT / name for name in names}


@cache
def named_in(path: Path) -> set[str]:
    """The names a file uses for other files: path segments, words with a file suffix, and for
    Python the modules it imports."""
    text = path.read_text(errors="replace")
    names = {a or b for a, b in JOINED.findall(text)} | set(WITH_SUFFIX.findall(text))
    if path.suffix == ".py":
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return names
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names |= {alias.name.split(".")[0] + ".py" for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.add(node.module.split(".")[0] + ".py")
    return names


def reach(test: Path, by_name: dict[str, list[Path]]) -> set[Path]:
    """The test file, its directory's conftest, and every file they name, followed through code but
    not through prose: a skill's markdown names half the tree without depending on any of it. Other
    test files are never reached; each is its own start."""
    seen, todo = {test}, [test]
    conftest = test.parent / "conftest.py"
    if conftest.exists():
        seen.add(conftest)
        todo.append(conftest)
    while todo:
        at = todo.pop()
        for name in named_in(at):
            found = [f for f in by_name.get(name, []) if not f.name.startswith("test_")]
            beside = [f for f in found if f.parent == at.parent]
            for f in beside or found:
                if f not in seen:
                    seen.add(f)
                    if f.suffix != ".md":
                        todo.append(f)
    return seen


def reaches_every_test(path: Path) -> bool:
    """What runs the tests or wraps what they test: the Makefile, pytest.ini, the bun package's files, tools/, and mx/
    outside its skills and the CLI library: the bin wrappers, the hooks, the plugin manifest, and the adapters, which the
    interface loads by a name no file spells out."""
    return (path in (ROOT / "Makefile", ROOT / "pytest.ini", *BUN_PACKAGE) or path.is_relative_to(ROOT / "tools")
            or (path.is_relative_to(MX) and not path.is_relative_to(MX / "skills") and not path.is_relative_to(CLI)))


def main() -> None:
    changes = changed(os.environ.get("BASE", "master"))
    tests = sorted(MX.rglob("test_*.py"))
    extension_tests = sorted(HYPERVISOR.glob("extension/tests/**/*.test.ts"))
    bun_tests = sorted([*CLI.glob("*.test.ts"), *MX.glob("job/*.test.ts"), *MX.glob("adapters/pi/*.test.ts"), *MX.glob("hub/page/*.test.ts"), *MX.glob("diffview/page/*.test.ts"), *ROOT.glob("tools/*.test.ts")])
    script_tests = sorted([*SCRIPT_TESTS.rglob("*.test"), *SCRIPT_TESTS.rglob("test_*.py")])
    if any(reaches_every_test(c) for c in changes):
        hit = tests + script_tests + extension_tests + bun_tests
    else:
        by_name: dict[str, list[Path]] = defaultdict(list)
        for f in MX.rglob("*"):
            if f.is_file() and "__pycache__" not in f.parts:
                by_name[f.name].append(f)
        hit = [t for t in tests if reach(t, by_name) & changes]
        shared = any(c.suffix != ".md" and (c.is_relative_to(MX) or c.is_relative_to(ROOT / "bin"))
                     or c.is_relative_to(SCRIPT_TESTS) and c not in script_tests for c in changes)
        hit += [t for t in script_tests if shared or t in changes]
        if any(c.is_relative_to(HYPERVISOR) and "node_modules" not in c.parts for c in changes):
            hit += extension_tests
        if any(c.is_relative_to(CLI) for c in changes):
            hit += bun_tests
    for t in hit:
        print(t.relative_to(ROOT))


if __name__ == "__main__":
    main()
