"""What a test stage prints, run as `make test` runs it: a few lines on a pass, and on a failure one
greppable `ERROR <test> - <reason>` line per failing test, each stage's sed script and flags read from
the Makefile."""

import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
STAGE = ROOT / "tools" / "run_stage"
REPORTER = ROOT / "tools" / "node_test_reporter.mjs"

FAILING = '''
import pytest

def test_passes():
    pass

def test_compares():
    assert {"a": 1} == {"a": 2}, "a reason long enough that a terminal eighty columns wide would have cut it off before its end"

@pytest.fixture
def broken():
    raise RuntimeError("the fixture broke\\non two lines")

def test_needs_the_fixture(broken):
    pass
'''


@pytest.mark.starts_process
def test_a_failing_pytest_stage_ends_with_one_error_line_per_failure_carrying_its_whole_reason(tmp_path: Path) -> None:
    (tmp_path / "test_scratch.py").write_text(FAILING)

    run = stage(tmp_path, "pytest", make_var("PYTEST_ERRORS"), *pytest(), "test_scratch.py")

    assert run.returncode == 1
    assert run.stdout.splitlines()[1:] == [
        "ERROR test_scratch.py::test_compares - AssertionError: a reason long enough that a terminal eighty columns"
        " wide would have cut it off before its end",
        "ERROR test_scratch.py::test_needs_the_fixture - RuntimeError: the fixture broke",
    ]
    assert "on two lines" in (tmp_path / "log").read_text(), "the whole output stays in the log"


@pytest.mark.starts_process
def test_a_passing_stage_prints_one_line_with_its_counts(tmp_path: Path) -> None:
    (tmp_path / "test_scratch.py").write_text("def test_passes():\n    pass\n")

    run = stage(tmp_path, "pytest", make_var("PYTEST_ERRORS"), *pytest(), "test_scratch.py")

    assert (run.returncode, run.stdout.splitlines()) == (0, [run.stdout.strip()])
    assert run.stdout.startswith("pytest: 1 passed in ")


@pytest.mark.starts_process
def test_a_failure_that_names_no_test_ends_with_an_error_line_and_reads_only_its_own_output(tmp_path: Path) -> None:
    (tmp_path / "log").write_text("an earlier stage's output\nERROR earlier - stale\n")

    run = stage(tmp_path, "build", "/^ERROR /p", "sh", "-c", "echo compiler crashed; exit 3")

    assert run.returncode == 3
    assert run.stdout.splitlines() == [
        "build failed with exit 3, its output from line 3 of log:",
        "ERROR build - exited 3 without naming a failing test; the end of log says why",
    ]


@pytest.mark.starts_process
def test_stages_running_at_once_each_keep_their_output_whole_in_the_log_they_share(tmp_path: Path) -> None:
    """Each stage waits for the other to have started, so neither could end before the other began."""
    for name in ("one", "two"):
        os.mkfifo(tmp_path / name)
    meet = "echo {0} opens; {1}; echo {0} breaks; echo ERROR {0} - broke; exit 1"
    runs = [subprocess.Popen([str(STAGE), name, "log", "/^ERROR /p", "sh", "-c", meet.format(name, how)], cwd=tmp_path,
                             stdout=subprocess.PIPE, text=True)
            for name, how in (("one", ": > one; cat two"), ("two", "cat one; : > two"))]
    said = {name: run.communicate(timeout=60)[0].splitlines() for name, run in zip(("one", "two"), runs)}

    log = (tmp_path / "log").read_text().splitlines()
    assert sorted((log[:3], log[3:])) == [[f"{name} opens", f"{name} breaks", f"ERROR {name} - broke"] for name in ("one", "two")]
    for name, lines in said.items():
        start = int(re.search(r"from line (\d+) of log:", lines[0]).group(1))
        assert log[start - 1] == f"{name} opens"
        assert lines[1:] == [f"ERROR {name} - broke"]


@pytest.mark.starts_process
def test_an_exit_status_named_passing_passes(tmp_path: Path) -> None:
    run = stage(tmp_path, "pytest", "/^ERROR /p", "sh", "-c", "echo no tests ran; exit 5", flags=("--passing", "5"))

    assert (run.returncode, run.stdout) == (0, "pytest: no tests ran\n")


@pytest.mark.starts_process
def test_a_failing_typecheck_names_each_error_by_file_and_position(tmp_path: Path) -> None:
    tsc = "echo \"src/a.ts(3,5): error TS2322: Type 'string' is not assignable to type 'number'.\"; exit 2"

    run = stage(tmp_path, "typecheck", make_var("TSC_ERRORS"), "sh", "-c", tsc)

    assert run.stdout.splitlines()[1:] == ["ERROR src/a.ts(3,5) - TS2322: Type 'string' is not assignable to type 'number'."]


@pytest.mark.starts_process
def test_a_failing_node_stage_names_each_failure_where_it_happened(tmp_path: Path) -> None:
    (tmp_path / "scratch.test.mjs").write_text(
        'import { test, describe, it, before } from "node:test";\nimport assert from "node:assert/strict";\n'
        'test("passes", () => {});\n'
        'test("compares", () => assert.equal(1, 2));\n'
        'test("holds", async (t) => { await t.test("throws", () => { throw new Error("broke\\nthere"); }); });\n'
        'describe("group", () => { before(() => { throw new Error("hook broke"); }); it("cancelled", () => {}); });\n')
    (tmp_path / "dies.test.mjs").write_text('console.error("printed before dying");\nthrow new SyntaxError("bad import");\n')

    run = stage(tmp_path, "node", make_var("NODE_ERRORS"), *node(), "scratch.test.mjs", "dies.test.mjs")

    assert run.returncode == 1
    assert sorted(run.stdout.splitlines()[1:]) == [
        "ERROR dies.test.mjs:1 dies.test.mjs - SyntaxError: bad import",
        "ERROR scratch.test.mjs:4 compares - Expected values to be strictly equal: 1 !== 2",
        "ERROR scratch.test.mjs:5 throws - broke there",
        "ERROR scratch.test.mjs:6 group - hook broke",
    ]
    log = (tmp_path / "log").read_text()
    assert "actual: 1" in log and "printed before dying" in log, "the whole error and what the files printed stay in the log"
    assert log.splitlines()[-1].startswith("4 failed, 1 passed in ")


@pytest.mark.starts_process
def test_a_failing_bun_stage_names_each_failure_with_its_reason(tmp_path: Path) -> None:
    (tmp_path / "scratch.test.ts").write_text(
        'import { describe, expect, test } from "bun:test";\n'
        'test("passes", () => {});\n'
        'test("compares [a]", () => { expect(1).toBe(2); });\n'
        'describe("group", () => { test("hangs", () => new Promise(() => {}), 50); });\n'
        'test("throws", () => { throw new Error("broke\\nthere"); });\n')
    (tmp_path / "dies.test.ts").write_text('import "./missing.ts";\n')

    run = stage(tmp_path, "bun", make_var("BUN_ERRORS"), make_var("BUN"), "test")

    assert run.returncode == 1
    assert sorted(run.stdout.splitlines()[1:]) == [
        "ERROR compares [a] - expect(received).toBe(expected)",
        "ERROR group > hangs - failed without a message",
        "ERROR throws - broke",
        f"ERROR unhandled error between tests - Cannot find module './missing.ts' from '{tmp_path}/dies.test.ts'",
    ]


@pytest.mark.full_path
@pytest.mark.starts_process
def test_every_bun_test_file_of_a_run_is_held_to_the_makefiles_deadline(tmp_path: Path) -> None:
    for name in ("one", "two"):
        (tmp_path / f"{name}.test.ts").write_text('import { test } from "bun:test";\ntest("hangs", () => new Promise(() => {}));\n')
    files = " ".join(os.path.relpath(tmp_path / f"{name}.test.ts", ROOT) for name in ("one", "two"))
    subprocess.run(["make", "-s", "test", "BUN_TIMEOUT=50", f"TEST_LOG={tmp_path / 'log'}", f"TESTS={files}"], cwd=ROOT,
                   capture_output=True, timeout=60)
    assert (tmp_path / "log").read_text().count("timed out after 50ms") == 2


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_long_output_is_read_in_a_nix_dev_shell_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """2026-12-30: the dev shell exports the variable the script kept the output in, and no program takes that much environment."""
    monkeypatch.setenv("out", "/nix/store/outputs")
    run = stage(tmp_path, "build", "s/^FAILED /ERROR /p", sys.executable, "-c", "print('x' * 3_000_000); print('FAILED one'); raise SystemExit(3)")
    assert (run.returncode, run.stdout.splitlines()[1:], run.stderr) == (3, ["ERROR one"], "")


def stage(cwd: Path, name: str, errors: str, *command: str, flags: tuple[str, ...] = ()) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(STAGE), *flags, name, "log", errors, *command], cwd=cwd, capture_output=True, text=True)


def pytest() -> list[str]:
    return [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *shlex.split(make_var("PYTEST_REPORT"))]


def node() -> list[str]:
    return ["node", "--test", f"--test-reporter={REPORTER}"]


def make_var(name: str) -> str:
    value = subprocess.run(["make", "-s", "--no-print-directory", "-C", str(ROOT), f"--eval=show-var: ; @: $(info $({name}))", "show-var"],
                           capture_output=True, text=True, check=True).stdout.splitlines()[0]
    return " ".join(shlex.split(value)) if value.startswith("'") else value
