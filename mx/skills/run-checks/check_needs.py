"""A pytest plugin: a test names what it needs of the machine it runs on, `@pytest.mark.needs("gpu")`, in the words
`hosts place` takes (`hosts place --help`), and `-m gpu` selects it by one. Where the machine lacks one, the test is skipped,
the reason naming it.

`run-checks` loads this into every pytest its command starts and sets:

- CHECK_OFFERS: the capabilities the machine offers this run, separated by spaces; without it, `hosts offers` is asked.
  A command on PATH is offered by its name either way.
- CHECK_REPORT: a file that gets a JSON line for each test with a need, `{"test", "needs", "here": whether it runs here}`,
  for each one, or each file, skipped for a reason of its own, `{"test", "skipped": the reason}`, and for each of CHECK_ONLY that ran,
  `{"test", "ran": true}`. Another test runner's tests take part by writing the same lines.
- CHECK_ONLY: a file of test ids, one a line, which are the only ones to run; a pytest that has none of them passes.

A pytest that a test starts is no part of the run: it reports nothing and runs all it was given.

A project whose tests are to say what they lack when run by hand names it in its conftest: `pytest_plugins = ["check_needs"]`."""

import functools
import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

LACKS = "this machine does not offer "
MARK = "needs(*capabilities): what the machine has to offer, in `hosts place`'s words: gpu, kvm, mem=8G, a command on PATH"


def met(need: str, offers: Callable[[], set[str]]) -> bool:
    if memory := re.fullmatch(r"mem=(\d+)G", need):
        return any(int(offered[1]) >= int(memory[1]) for word in offers() if (offered := re.fullmatch(r"mem=(\d+)G", word)))
    return shutil.which(need) is not None or need in offers()


def needs_of(item: pytest.Item) -> list[str]:
    return sorted({word for mark in item.iter_markers("needs") for word in mark.args})


def offered() -> set[str]:
    if (said := os.environ.get("CHECK_OFFERS")) is not None:
        return set(said.split())
    own = Path(__file__).resolve().parents[2] / "bin" / "hosts"
    if not (hosts := str(own) if own.is_file() else shutil.which("hosts")):
        return set()
    return set(subprocess.run([hosts, "offers"], stdout=subprocess.PIPE, text=True).stdout.split())


def only() -> set[str] | None:
    return set(Path(at).read_text().splitlines()) if (at := os.environ.get("CHECK_ONLY")) else None


def tell(**said: object) -> None:
    if at := os.environ.get("CHECK_REPORT"):
        with open(at, "a") as report:
            report.write(json.dumps(said) + "\n")


def reason_of(report: pytest.TestReport | pytest.CollectReport) -> str:
    return str(report.longrepr[2] if isinstance(report.longrepr, tuple) else report.longrepr).removeprefix("Skipped: ")


class Needs:
    def __init__(self, config: pytest.Config) -> None:
        self.config, self.only = config, only()
        self.worker = getattr(config, "workerinput", {}).get("workerid")  # pytest-xdist's, None in the process it reports to

    @pytest.hookimpl(tryfirst=True)  # before -m selects
    def pytest_collection_modifyitems(self, items: list[pytest.Item]) -> None:
        for item in items:
            for word in filter(str.isidentifier, needs_of(item)):
                self.config.addinivalue_line("markers", f"{word}: needs it")
                item.add_marker(word)
        if self.only is not None:
            self.config.hook.pytest_deselected(items=[item for item in items if item.nodeid not in self.only])
            items[:] = [item for item in items if item.nodeid in self.only]

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        needing = [(item, needs) for item in session.items if (needs := needs_of(item))]
        if not needing or self.config.option.collectonly:
            return
        offers = functools.cache(offered)  # asked only for what PATH lacks, since `hosts` takes a second
        for item, needs in needing:
            lacking = [need for need in needs if not met(need, offers)]
            if lacking:
                item.add_marker(pytest.mark.skip(reason=LACKS + ", ".join(lacking)))
            if self.worker in (None, "gw0"):  # each worker collects them all
                tell(test=item.nodeid, needs=needs, here=not lacking)

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        if report.skipped and self.worker in (None, "gw0"):
            tell(test=report.nodeid, skipped=reason_of(report))

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if self.worker:
            return
        if report.skipped and not hasattr(report, "wasxfail"):
            reason = reason_of(report)
            if not reason.startswith(LACKS):
                tell(test=report.nodeid, skipped=reason)
        elif report.when == "call" and report.nodeid in (self.only or ()):
            tell(test=report.nodeid, ran=True)

    def pytest_sessionfinish(self, session: pytest.Session) -> None:
        if self.only is not None and session.exitstatus == pytest.ExitCode.NO_TESTS_COLLECTED:
            session.exitstatus = pytest.ExitCode.OK


def pytest_configure(config: pytest.Config) -> None:
    if "PYTEST_CURRENT_TEST" in os.environ:
        for name in ("CHECK_REPORT", "CHECK_ONLY"):
            os.environ.pop(name, None)
    config.addinivalue_line("markers", MARK)
    config.pluginmanager.register(Needs(config))
