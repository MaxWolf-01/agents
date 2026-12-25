"""What a test marked with a need does in a pytest that loads the plugin, the machine's offers given: a pytest run in this
process on a scratch project."""

import json

import pytest

from one_machine import one_machine

TESTS = """
import pytest

@pytest.mark.needs("gpu", "mem=4G")
def test_forward(): pass

@pytest.mark.needs("sh")
def test_shell(): pass

@pytest.mark.needs("gpu")
@pytest.mark.slow
def test_slow(): pass

def test_plain(): pass

def test_own(): pytest.skip("no sign-in")

@pytest.mark.xfail
def test_known(): assert False
"""
TESTS_BY_HAND = """
import pytest

@pytest.mark.needs("camera")
def test_photo(): pass

@pytest.mark.needs("mem=1G")
def test_small(): pass
"""


@pytest.fixture
def ran(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch):
    """pytest on TESTS on a machine with those offers; its result and the lines of its report."""
    pytester.makepyfile(test_t=TESTS)
    pytester.makeini("[pytest]\nmarkers = slow\nstrict_markers = true\n")
    report = pytester.path / "report"
    monkeypatch.setenv("CHECK_REPORT", str(report))
    monkeypatch.delenv("CHECK_ONLY", raising=False)

    def run(offers: str | None, *args: str, only: str = "") -> tuple[pytest.RunResult, list[dict]]:
        report.write_text("")
        monkeypatch.delenv("CHECK_OFFERS", raising=False)
        if offers is not None:
            monkeypatch.setenv("CHECK_OFFERS", offers)
        monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)  # which would make the pytest under test one that a test started
        if only:
            (pytester.path / "only").write_text(only)
            monkeypatch.setenv("CHECK_ONLY", str(pytester.path / "only"))
        done = pytester.runpytest_inprocess("-p", "check_needs", "-p", "no:cacheprovider", "-rs", *args)
        return done, [json.loads(line) for line in report.read_text().splitlines()]
    return run


def test_a_test_runs_where_its_needs_are_met_and_is_reported_left_where_one_is_not(ran) -> None:
    done, report = ran("gpu mem=3G", "-m", "not slow")
    done.assert_outcomes(passed=2, skipped=2, xfailed=1, deselected=1)
    done.stdout.fnmatch_lines(["*this machine does not offer mem=4G"])
    assert report == [dict(test="test_t.py::test_forward", needs=["gpu", "mem=4G"], here=False), dict(test="test_t.py::test_shell", needs=["sh"], here=True),
                      dict(test="test_t.py::test_own", skipped="no sign-in")], "one -m leaves out is no part of the run"
    done, report = ran("gpu mem=22G")
    done.assert_outcomes(passed=4, skipped=1, xfailed=1)


def test_a_need_selects_its_tests_as_a_mark_of_its_name_does(ran) -> None:
    ran("gpu mem=22G", "-m", "gpu")[0].assert_outcomes(passed=2, deselected=4)


def test_a_run_for_the_tests_another_machine_left_runs_those_alone_and_passes_where_it_has_none(ran) -> None:
    done, report = ran("gpu mem=22G", only="test_t.py::test_forward\n")
    done.assert_outcomes(passed=1, deselected=5)
    assert report[-1] == dict(test="test_t.py::test_forward", ran=True)
    done, _ = ran("", only="elsewhere.py::test\n")
    assert done.ret == 0


def test_a_list_of_the_tests_reports_none(ran) -> None:
    assert ran("", "--collect-only")[1] == []


def test_a_file_that_skips_itself_as_it_is_imported_is_reported(ran, pytester: pytest.Pytester) -> None:
    pytester.makepyfile(test_f="import pytest; pytest.importorskip('no_such_module')")
    _, report = ran("", "test_f.py")
    assert [line["test"] for line in report] == ["test_f.py"] and "no_such_module" in report[0]["skipped"]


@pytest.mark.starts_process
@pytest.mark.full_path
def test_run_by_hand_a_test_asks_this_machine_what_it_offers(ran, pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in one_machine(pytester.path / "home").items():
        monkeypatch.setenv(name, value)
    pytester.makepyfile(test_h=TESTS_BY_HAND)
    done, _ = ran(None, "test_h.py")
    done.assert_outcomes(passed=1, skipped=1)
    done.stdout.fnmatch_lines(["*this machine does not offer camera"])
