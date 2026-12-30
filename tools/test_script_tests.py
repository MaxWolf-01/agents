"""What tests/conftest.py makes of a `.test` file, its verdict and the reason given for it, and that the set of them does
not grow (tools/script_tests.py)."""

import os
import random
import re
import subprocess
import sys
from pathlib import Path

import pytest

import script_tests
from base_harness import LOCK

ROOT = Path(__file__).resolve().parent.parent
TAG = random.randrange(10**9)
STAND_INS = {
    "passes": "echo 'ok   it holds'",
    "skips": "echo 'skip: no such tool'\nexit 77",
    "skips-a-case": "echo 'skip the page: no browser'",
    "needs-in-bash": "needs sh no-such-tool\necho 'FAIL it ran'\nexit 1",
    "needs-in-python": "needs(\"no-such-tool\")\necho 'FAIL it ran'\nexit 1",
    "fails": "echo 'FAIL it holds'\nexit 1",
    "dies": "echo 'a last word'\nexit 3",
    "scenarios": "each=(\n@scenario\ndef one_that_holds\n@scenario\ndef one_that_does_not\n)\n"
                 "echo \"FAIL $1\"\n[ \"$1\" = one-that-holds ]",
    "types-under-a-lock-of-its-own": '[ "$(stat -c %i "$LOCK")" != "$HOSTS_INODE" ]',
    "leaves-a-process-in-its-namespace": f"setsid sleep 600.{TAG}1 >/dev/null 2>&1 &",
    "leaves-a-process-outside-one": f"# runs outside the namespace: a stand-in\nsetsid sleep 600.{TAG}2 >/dev/null 2>&1 &",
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
    LOCK.touch()
    done = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-rA", "--rootdir", at, "tests"],
                          cwd=at, env={**os.environ, "COLUMNS": "200", "LOCK": str(LOCK), "HOSTS_INODE": str(LOCK.stat().st_ino), "PYTHONPATH": os.pathsep.join(map(str, (ROOT / "tools", ROOT / "mx/adapters", ROOT / "mx/skills/run-checks", ROOT / "mx/skills/model-runs")))}, capture_output=True, text=True, timeout=120)
    return done.stdout


@pytest.fixture(scope="module")
def report(tmp_path_factory: pytest.TempPathFactory) -> str:
    return run(tmp_path_factory.mktemp("scripts"), STAND_INS)


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize(("line", "why"), [
    (r"PASSED tests/passes\.test", "a file that exits 0 passes"),
    (r"SKIPPED .*no such tool", "one that exits 77 is skipped, for the reason it printed"),
    (r"SKIPPED .*needs-in-bash\.test: this machine does not offer no-such-tool", "one whose needs line names a tool that is not here does not run"),
    (r"SKIPPED .*needs-in-python\.test: this machine does not offer no-such-tool", "...as in Python"),
    (r"PASSED tests/skips-a-case\.test", "one that skips a case passes"),
    (r".*Warning: skip the page: no browser", "...and the case it skipped is a warning"),
    (r"FAILED tests/fails\.test.* - .*it holds", "one with a failed check fails, naming the check"),
    (r"FAILED tests/dies\.test.* - .*exited 3: a last word", "one that dies fails, with its exit and its last line"),
    (r"PASSED tests/scenarios\.test::one-that-holds", "a scenario is run by its name"),
    (r"FAILED tests/scenarios\.test::one-that-does-not - .*one-that-does-not", "...and a red one is named by it"),
    (r"PASSED tests/types-under-a-lock-of-its-own\.test", "one types under a lock no other script or session waits on"),
    (r"PASSED tests/leaves-a-process-in-its-namespace\.test", "what one leaves running ends with its namespace"),
    (r"FAILED tests/leaves-a-process-outside-one\.test.* - .*left running", "one with no namespace that leaves a process fails"),
])
def test_a_files_exit_and_output_decide_its_verdict(report: str, line: str, why: str) -> None:
    assert re.search(f"^{line}", report, re.M), f"{why}\n{report}"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_nothing_a_file_started_outlives_it(report: str) -> None:
    assert subprocess.run(["pgrep", "-f", f"^sleep 600\\.{TAG}"]).returncode == 1


@pytest.mark.starts_process
@pytest.mark.full_path
def test_every_file_is_a_full_path_check_and_every_scenario_one_of_its_own() -> None:
    held, fast = [re.findall(r"^(tests/.*\.test)::(.*)$", subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", "--co", "-m", which, "tests"],
        cwd=ROOT, capture_output=True, text=True, timeout=120).stdout, re.M) for which in ("full_path", "not full_path")]
    assert ({file for file, _ in held}, fast) == ({str(file.relative_to(ROOT)) for file in (ROOT / "tests").rglob("*.test")}, [])
    split = {file for file, _ in held if "\n@scenario" in (ROOT / file).read_text()}
    helps = {file: subprocess.Popen([ROOT / file, "--help"], stdout=subprocess.PIPE, text=True, env=os.environ | {"COLUMNS": "100000"}) for file in split}
    said = {file: told.communicate(timeout=120)[0] for file, told in helps.items()}
    offered = {file: re.search(r"none is named: ([a-z][^\n]*)|\{([^}]*)\}", text) for file, text in said.items()}
    offered = {file: re.split(", ?", found[1] or found[2]) for file, found in offered.items()}
    assert offered == {file: [name for of, name in held if of == file] for file in split} != {}


@pytest.mark.parametrize(("base", "tree", "added"), [
    (["tests/a.test", "tests/b.test"], ["tests/a.test"], []),
    (["tests/a.test"], ["tests/job/a.test"], []),
    (["tests/a.test"], ["tests/a.test", "tests/b.test"], ["tests/b.test"]),
    (["tests/a.test"], ["tests/b.test"], ["tests/b.test"]),
    (["tests/a.test"], ["tests/a.test", "tests/job/a.test"], ["tests/job/a.test"]),
], ids=["one gone", "moved to another directory", "one more", "renamed", "a second of the name"])
def test_an_added_file_is_named(base: list[str], tree: list[str], added: list[str]) -> None:
    assert script_tests.added(base, tree) == added


@pytest.mark.starts_process
@pytest.mark.full_path
def test_the_check_compares_the_tree_with_where_its_branch_left_the_base(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def git(*args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=tmp_path, capture_output=True, check=True)

    def write(name: str) -> None:
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("")

    def commit() -> None:
        git("add", ".")
        git("commit", "-qm", "x")

    def checked() -> tuple[int, list[str]]:
        return script_tests.checked(tmp_path, "trunk"), [line.split(":")[0] for line in capsys.readouterr().out.splitlines()]

    git("init", "-qb", "trunk")
    write("tests/a.test")
    commit()
    git("checkout", "-qb", "work")
    write("tests/b.test")
    write("tools/script_tests.py")
    commit()
    assert checked() == (0, ["script tests"]), "the base is without the rule"
    git("branch", "-f", "trunk", "work")
    assert checked() == (0, [])
    write("tests/c.test")
    assert checked() == (1, ["tests/c.test"]), "not in git yet"
    commit()
    assert checked() == (1, ["tests/c.test"])
