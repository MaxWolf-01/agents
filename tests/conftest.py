"""Collects each `*.test` file under tests/ as one full-path check, and one with scenarios as a check for each of them.
A file is a script of its own, bash or Python, that also runs directly; check.sh and check.py hold what they share.
A scenario is a function under `@scenario`, takes no state from another, and is run by its name, with - for _, as the
file's argument. Where the file drives a browser through Playwright, its scenarios share the one browsing holds.

It exits 0 when every check passed, and 77 to skip, after a line `skip: <why>`; one that skips some of its cases prints
`skip <what>: <why>` for each and passes, and each becomes a warning.
Each file runs in a PID namespace of its own, so nothing it started outlives it, with a TMPDIR of its own whose path is
short enough for a unix socket. One that drives what refuses to run in a namespace says so on a line
`# runs outside the namespace: <why>` among its first five, and is marked `user_systemd`.
What its `needs` line names is its `needs` mark (mx/skills/run-checks/check_needs.py).
"""

import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

import browsing
import check_needs

SKIPPED = 77
SECONDS = int(os.environ.get("CHECK_LIMIT", "1200")) * 9 // 10
"""Seconds a script has, less than the check that runs it (Makefile, CHECK_LIMIT), whose end leaves nothing of what the script said."""
SCENARIO = re.compile(r"^@scenario\ndef (\w+)", re.M)
NEEDS = re.compile(r"^needs[ (](.+)", re.M)
KILL_AFTER = 10
# With the user bus in reach, tmux asks systemd to move a pane's process by its number in the namespace, which systemd reads
# as one of the host's; so the runtime directory is empty here too, for a run the Makefile did not start.
RUNTIME_DIR = Path(f"/run/user/{os.getuid()}")
CONTAINED = ["bwrap", "--unshare-pid", "--die-with-parent", "--dev-bind", "/", "/", "--proc", "/proc",
             *(["--perms", "0700", "--tmpfs", str(RUNTIME_DIR)] if RUNTIME_DIR.is_dir() else []),
             "--setenv", "DBUS_SESSION_BUS_ADDRESS", "unix:path=/dev/null"]
OWN_LOCK = tempfile.NamedTemporaryFile(prefix="mx-type-")


def contained() -> list[str]:
    """CONTAINED, with a typing lock of this test process's own in place of the host's.
    The host's is one file for everything a user runs, so a script typing into a pane would wait on every other script's typing, and on the host's own hub's.
    A script run outside the namespace takes the host's, since only a namespace can put another in its place."""
    from base_harness import LOCK  # imported here, so that a run that starts no script does not load the adapters

    LOCK.touch()  # bwrap would make a missing one, read-only
    return [*CONTAINED, "--bind", OWN_LOCK.name, str(LOCK)]


def pytest_collect_file(file_path: Path, parent: pytest.Collector) -> pytest.Collector | None:
    return ScriptFile.from_parent(parent, path=file_path) if file_path.suffix == ".test" else None


class ScriptFile(pytest.File):
    def collect(self) -> Iterator[pytest.Item]:
        text = self.path.read_text()
        outside = any(line.startswith("# runs outside the namespace: ") for line in text.split("\n", 5)[:5])
        needs = [word for line in NEEDS.findall(text) for word in re.findall(r"[\w-]+", line)]
        for scenario in [name.replace("_", "-") for name in SCENARIO.findall(text)] or [None]:
            item = Script.from_parent(self, name=scenario or self.path.stem, scenario=scenario, outside=outside,
                                      dependencies="\n# /// script" in text, browses=scenario is not None and "\"playwright\"" in text)
            item.add_marker("full_path")
            if needs:
                item.add_marker(pytest.mark.needs(*needs))
            if outside:
                item.add_marker("user_systemd")
            yield item


class Script(pytest.Item):
    def __init__(self, *, scenario: str | None, dependencies: bool, outside: bool, browses: bool, **kwargs) -> None:
        super().__init__(**kwargs)
        self.command = [str(self.path), *([scenario] if scenario else [])]
        self.dependencies, self.outside, self.browses = dependencies, outside, browses

    def runtest(self) -> None:
        if self.dependencies and not self.browses:  # before the clock starts, so a cold cache does not read as a hang
            subprocess.run(["uv", "sync", "--quiet", "--script", str(self.path)], check=True)
        scratch = tempfile.mkdtemp(prefix="t.", dir="/tmp")
        try:
            ran = self.browsed(scratch) if self.browses else subprocess.run(
                [*([] if self.outside else contained()), "env", f"TMPDIR={scratch}", "timeout", "-k", str(KILL_AFTER), str(SECONDS), *self.command],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        self.add_report_section("call", "output", ran.stdout)
        lines = ran.stdout.splitlines()
        if ran.returncode == SKIPPED:
            pytest.skip(next((line.removeprefix("skip: ") for line in reversed(lines) if line.startswith("skip: ")), "no reason given"))
        for line in lines:
            if line.startswith("skip "):
                self.warn(pytest.PytestWarning(line))
                what, _, why = line.removeprefix("skip ").partition(": ")
                check_needs.tell(test=f"{self.nodeid}, {what}", skipped=why)
        if ran.returncode in (124, 137):
            pytest.fail(f"stopped after {SECONDS} s", pytrace=False)
        if ran.returncode:
            wrong = [line.removeprefix("FAIL ") for line in lines if line.startswith("FAIL ")]
            pytest.fail("; ".join(wrong) or f"exited {ran.returncode}: {lines[-1] if lines else 'no output'}", pytrace=False)

    def browsed(self, scratch: str) -> subprocess.CompletedProcess[str]:
        try:
            ran = browsing.run(self.command, env=os.environ | {"TMPDIR": scratch, "DBUS_SESSION_BUS_ADDRESS": "unix:path=/dev/null"},
                               timeout=SECONDS, within=contained())
        except subprocess.TimeoutExpired as late:
            ran = subprocess.CompletedProcess(self.command, 124, late.stdout, late.stderr)
        return subprocess.CompletedProcess(self.command, ran.returncode, ran.stdout + ran.stderr)

    def reportinfo(self) -> tuple[Path, int, str]:
        return self.path, 0, self.name
