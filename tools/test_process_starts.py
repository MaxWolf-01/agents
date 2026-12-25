"""A test starts no process unless it is marked `starts_process` (the root conftest.py), and no fast test gains
the mark (tools/process_starts.py)."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import process_starts

ROOT = Path(__file__).resolve().parent.parent

STAND_INS = """
import os, subprocess
import pytest

marked = pytest.mark.starts_process


@pytest.mark.full_path
def test_unmarked_full_path_check_that_starts_one():
    subprocess.run(["true"])


def test_unmarked_that_starts_one():
    subprocess.run(["true"])


def test_unmarked_that_catches_what_its_start_raises():
    try:
        subprocess.run(["no-such-program"])
    except OSError:
        pass


def test_unmarked_that_forks():
    if not os.fork():
        os._exit(0)
    os.wait()


def test_unmarked_that_starts_none():
    pass


@marked
def test_marked_that_starts_one():
    subprocess.run(["true"])


@marked
def test_marked_that_starts_none():
    pass


@marked
def test_marked_that_is_skipped_before_it_starts_one():
    pytest.skip("not on this host")


@pytest.mark.starts_process(cases=["marked and starts", "marked and starts none"])
@pytest.mark.parametrize("starts", [True, False, True, False], ids=["marked and starts", "marked and starts none", "starts", "starts none"])
def test_some_cases(starts):
    if starts:
        subprocess.run(["true"])


@pytest.fixture(scope="module")
def shared():
    subprocess.run(["true"])


@marked
def test_marked_first_on_a_shared_fixture(shared):
    pass


@marked
def test_marked_second_on_a_shared_fixture(shared):
    pass


def test_unmarked_on_a_shared_fixture(shared):
    pass


@pytest.mark.parametrize("time", [1, 2])
@marked
def test_marked_that_asks_for_a_shared_fixture_as_it_runs(request, time):
    request.getfixturevalue("shared_and_asked_for")


@pytest.fixture(scope="module")
def shared_and_asked_for():
    subprocess.run(["true"])


class TestOverriding:
    @pytest.fixture
    def shared(self):
        pass

    def test_unmarked_whose_own_fixture_replaces_a_shared_one(self, shared):
        pass
"""
A_FILE_MARKED_WHOLE = """
import subprocess
import pytest

pytestmark = pytest.mark.starts_process


def test_in_a_file_marked_whole():
    subprocess.run(["true"])
"""


@pytest.fixture(scope="module")
def report(tmp_path_factory: pytest.TempPathFactory) -> str:
    d = tmp_path_factory.mktemp("starts")
    (d / "conftest.py").write_text((ROOT / "conftest.py").read_text())
    (d / "test_stand_ins.py").write_text(STAND_INS)
    (d / "test_whole.py").write_text(A_FILE_MARKED_WHOLE)
    return subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-vv", "-rA", "--rootdir", d, d],
                          cwd=d, env={k: v for k, v in os.environ.items() if k != "PROCESS_STARTS"} | {"PYTHONPATH": str(ROOT / "tools")}, capture_output=True, text=True, timeout=120).stdout


UNMARKED, STALE = "hold that a command's parts are joined in one full-path check", "starts no process any more"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_start_and_the_mark_go_together(report: str) -> None:
    summary = report[report.index("short test summary"):].splitlines()
    failed = {line.split("::")[1].split(" - ")[0]: line for line in summary if line.startswith("ERROR ")}
    wrong = {"test_unmarked_full_path_check_that_starts_one": "a full-path check may, so mark it",
             "test_some_cases[starts]": UNMARKED, "test_some_cases[marked and starts none]": STALE,
             "test_unmarked_that_starts_one": UNMARKED, "test_unmarked_that_catches_what_its_start_raises": UNMARKED,
             "test_unmarked_that_forks": UNMARKED, "test_unmarked_on_a_shared_fixture": UNMARKED,
             "test_in_a_file_marked_whole": UNMARKED, "test_marked_that_starts_none": STALE}
    assert failed.keys() == wrong.keys(), report
    assert all(says in failed[test] for test, says in wrong.items()), report


@pytest.mark.starts_process
@pytest.mark.full_path
def test_an_unmarked_start_is_named_by_its_command_and_its_line(report: str) -> None:
    line = STAND_INS.splitlines().index('    subprocess.run(["true"])') + 1
    assert f"subprocess.Popen ['true'] at test_stand_ins.py:{line};" in report, report


MARKED = "import pytest\n\n@pytest.mark.starts_process\ndef test_{}():\n    pass\n"
IN_CASES = "@pytest.mark.starts_process(cases={})\n@pytest.mark.parametrize('n', 'xyz')\ndef test_a(n):\n    pass\n"
FULL = "@pytest.mark.full_path\n@pytest.mark.starts_process\ndef test_a():\n    pass\n"


@pytest.mark.parametrize(("base", "tree", "gained"), [
    ([MARKED.format("a"), MARKED.format("b")], [MARKED.format("a")], []),
    ([MARKED.format("a")], ["x = 1\n", MARKED.format("a")], []),
    ([MARKED.format("a")], [MARKED.format("a"), MARKED.format("b")], ["test_b"]),
    ([MARKED.format("a")], [MARKED.format("a"), MARKED.format("a")], ["test_a"]),
    ([MARKED.format("a")], [MARKED.format("b")], ["test_b"]),
    ([], ["pytestmark = pytest.mark.starts_process\n"], ["pytestmark"]),
    ([], [FULL], []),
    ([], ["pytestmark = [pytest.mark.full_path, needs_tmux]\n" + MARKED.format("a")], []),
    ([FULL], [MARKED.format("a")], ["test_a"]),
    ([IN_CASES.format("['x']")], [IN_CASES.format("['x', 'y']")], ["test_a[y]"]),
    ([MARKED.format("a")], [IN_CASES.format("['x', 'y']")], []),
    ([IN_CASES.format("['x', 'y']")], [MARKED.format("a")], ["test_a"]),
], ids=["one gone", "moved to another file", "one more", "a second of the name", "renamed", "a whole file", "a full-path check",
        "in a full-path file", "a full-path check made a fast test", "one more case", "every case, now some", "some cases, now every"])
def test_a_mark_a_fast_test_gained_is_named(base: list[str], tree: list[str], gained: list[str]) -> None:
    assert process_starts.gained(base, tree) == gained


@pytest.mark.parametrize(("mark", "cases", "now"), [
    ("", {None: True}, "@pytest.mark.starts_process\n"),
    ("@pytest.mark.starts_process\n", {None: True}, "@pytest.mark.starts_process\n"),
    ("@pytest.mark.starts_process\n", {None: False}, ""),
    ("@pytest.mark.starts_process\n", {None: None}, "@pytest.mark.starts_process\n"),
    ("", {None: None}, ""),
    ("", {"x": True, "y": True}, "@pytest.mark.starts_process\n"),
    ("@pytest.mark.starts_process\n", {"y": True, "x": False, 'a "z"': True}, '@pytest.mark.starts_process(cases=["a \\"z\\"", "y"])\n'),
    ('@pytest.mark.starts_process(cases=["x",\n                                   "y"])\n', {"x": False, "y": False}, ""),
    ("", {"x": True, "y": False, "z": None}, '@pytest.mark.starts_process(cases=["x", "z"])\n'),
    ('@pytest.mark.starts_process(cases=["x"])\n', {"x": None, "y": False}, '@pytest.mark.starts_process(cases=["x"])\n'),
], ids=["starts one", "starts one still", "starts none any more", "not told and marked", "not told", "every case", "some cases",
        "no case any more", "a case not told", "no case told to start"])
def test_a_test_is_marked_by_what_the_run_saw(mark: str, cases: dict[str | None, bool | None], now: str) -> None:
    source = "import pytest\n\n\n{}@pytest.mark.parametrize('n', 'xy')\ndef test_a(n):\n    pass\n\n\n@pytest.mark.starts_process\ndef test_b():\n    pass\n"
    assert process_starts.remarked(source.format(mark), {"test_a": cases}) == source.format(now)


def test_a_file_whose_first_test_is_marked_imports_pytest() -> None:
    source = "import subprocess\n{}\n\n{}def test_a():\n    pass\n"
    marked = source.format("\nimport pytest\n", "@pytest.mark.starts_process\n")
    assert process_starts.remarked(source.format("", ""), {"test_a": {None: True}}) == marked


@pytest.mark.parametrize(("told", "seen"), [
    ([(False, True), (True, True)], True),
    ([(True, False)], True),
    ([(True, True), (False, False)], True),
    ([(False, False), (False, True)], False),
    ([(False, True), (False, False)], False),
    ([(False, False)], None),
], ids=["started in one run", "started, then failed", "started, then failed before it did", "failed, then started none",
        "started none, then failed", "skipped"])
def test_what_several_runs_saw_is_one_answer(told: list[tuple[bool, bool]], seen: bool | None) -> None:
    here = [json.dumps({"file": str(ROOT / "test_x.py"), "test": "test_a", "case": None, "started": started, "passed": passed}) for started, passed in told]
    elsewhere = json.dumps({"file": "/tmp/test_y.py", "test": "test_a", "case": None, "started": True, "passed": True})
    assert process_starts.read([*here, elsewhere]) == {"test_x.py": {"test_a": {None: seen}}}


@pytest.mark.starts_process
@pytest.mark.full_path
def test_the_check_compares_the_tree_with_where_its_branch_left_the_base(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def git(*args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=tmp_path, capture_output=True, check=True)

    def write(name: str, text: str) -> None:
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)

    def commit() -> None:
        git("add", ".")
        git("commit", "-qm", "x")

    def checked() -> tuple[int, list[str]]:
        return process_starts.checked(tmp_path, "trunk"), [line.split(":")[0] for line in capsys.readouterr().out.splitlines()]

    git("init", "-qb", "trunk")
    write("test_a.py", "")
    commit()
    git("checkout", "-qb", "work")
    write("test_a.py", MARKED.format("a"))
    write("tools/process_starts.py", "")
    commit()
    assert checked() == (0, ["process starts"]), "the base is without the rule"
    git("branch", "-f", "trunk", "work")
    assert checked() == (0, [])
    write("test_b.py", MARKED.format("b"))
    assert checked() == (1, ["test_b"]), "not in git yet"
    commit()
    assert checked() == (1, ["test_b"])


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_run_over_a_file_sets_its_marks(tmp_path: Path) -> None:
    """In a checkout of its own, so that the marks it sets are no change to this one."""
    checkout = tmp_path / "checkout"
    subprocess.run(["git", "worktree", "add", "-q", "--detach", checkout], cwd=ROOT, check=True)
    try:
        for name in ("conftest.py", "tools/browsing.py", "tools/process_starts.py", "pytest.ini", "Makefile"):
            shutil.copy(ROOT / name, checkout / name)
        given = "import subprocess\n\nimport pytest\n\n\n{}def test_a():\n    subprocess.run(['true'])\n\n\n{}def test_b():\n    pass\n"
        test = checkout / "tools" / "test_scratch.py"
        test.write_text(given.format("", "@pytest.mark.starts_process\n"))
        said = subprocess.run([checkout / "tools" / "process_starts.py", "mark", "tools/test_scratch.py"], capture_output=True, text=True,
                              env=os.environ | {"JOBS": "1"}).stdout
        assert test.read_text() == given.format("@pytest.mark.starts_process\n", "")
        assert "tools/test_scratch.py: 1 fast and 0 full-path tests marked" in said, said
    finally:
        subprocess.run(["git", "worktree", "remove", "--force", checkout], cwd=ROOT, check=True)
