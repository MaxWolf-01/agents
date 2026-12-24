"""Collects each `*.test` file under tests/ as one test. A file is a script of its own, bash or Python, that also runs
directly; check.sh and check.py hold what they share.

A line near its top names its tier, `# tier: fast` or `# tier: full-path (<what it drives>)`.
It exits 0 when every check passed, and 77 to skip, after a line `skip: <why>`; one that skips some of its cases prints
`skip <what>: <why>` for each and passes, and each becomes a warning.
Each file runs in a PID namespace of its own, so nothing it started outlives it, with a TMPDIR of its own whose path is
short enough for a unix socket. A full-path one that drives what refuses to run in a namespace says so on a line
`# runs outside the namespace: <why>` among its first five, and is marked `user_systemd`.
"""

import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

SKIPPED = 77
FAST_SECONDS, FULL_PATH_SECONDS = 180, 1800
KILL_AFTER = 10
# With the user bus in reach, tmux asks systemd to move a pane's process by its number in the namespace, which systemd reads
# as one of the host's; so the runtime directory is empty here too, for a run the Makefile did not start.
RUNTIME_DIR = Path(f"/run/user/{os.getuid()}")
CONTAINED = ["bwrap", "--unshare-pid", "--die-with-parent", "--dev-bind", "/", "/", "--proc", "/proc",
             *(["--perms", "0700", "--tmpfs", str(RUNTIME_DIR)] if RUNTIME_DIR.is_dir() else []),
             "--setenv", "DBUS_SESSION_BUS_ADDRESS", "unix:path=/dev/null"]


def pytest_collect_file(file_path: Path, parent: pytest.Collector) -> pytest.Collector | None:
    return ScriptFile.from_parent(parent, path=file_path) if file_path.suffix == ".test" else None


class ScriptFile(pytest.File):
    def collect(self) -> Iterator[pytest.Item]:
        text = self.path.read_text()
        tier = re.search(r"^# tier: (?:(fast)|full-path(?: .*)?)$", text, re.M)
        if not tier:
            raise self.CollectError(f"{self.path} names no tier")
        item = Script.from_parent(self, name=self.path.stem, full_path=not tier[1], dependencies="\n# /// script" in text,
                                  outside=any(line.startswith("# runs outside the namespace: ") for line in text.split("\n", 5)[:5]))
        if item.full_path:
            item.add_marker("full_path")
        if item.outside:
            item.add_marker("user_systemd")
        yield item


class Script(pytest.Item):
    def __init__(self, *, full_path: bool, dependencies: bool, outside: bool, **kwargs) -> None:
        super().__init__(**kwargs)
        self.full_path, self.dependencies, self.outside = full_path, dependencies, outside

    def runtest(self) -> None:
        if self.dependencies:  # before the clock starts, so a cold cache does not read as a hang
            subprocess.run(["uv", "sync", "--quiet", "--script", str(self.path)], check=True)
        seconds = FULL_PATH_SECONDS if self.full_path else FAST_SECONDS
        scratch = tempfile.mkdtemp(prefix="t.", dir="/tmp")
        try:
            ran = subprocess.run(
                [*([] if self.outside else CONTAINED), "env", f"TMPDIR={scratch}", "timeout", "-k", str(KILL_AFTER), str(seconds), str(self.path)],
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
        if ran.returncode in (124, 137):
            pytest.fail(f"stopped after {seconds} s", pytrace=False)
        if ran.returncode:
            wrong = [line.removeprefix("FAIL ") for line in lines if line.startswith("FAIL ")]
            pytest.fail("; ".join(wrong) or f"exited {ran.returncode}: {lines[-1] if lines else 'no output'}", pytrace=False)

    def reportinfo(self) -> tuple[Path, int, str]:
        return self.path, 0, self.name
