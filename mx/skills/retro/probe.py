#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro"]
# ///
"""Run the probes in a retro's run directory: patches that mutate a repo's code or add a test to it, each
applied to a copy of the repo's HEAD of its own, by `mutate` beside this script, and put to the repo's tests.

A group of probes is a directory, `lens-pass/probes/<repo>/<group>/`, `<repo>` a name under `code` in the run
directory's `run.json`. It holds the patches, `*.patch`, in the form `mutate --help` describes, and `tests`, the
test files they are put to, by path from the repo's root. Each patch's copy runs

    make -s test-contained JOBS=1 TESTS="<those files>"

`test-contained` being the repo's own target for tests that touch nothing outside the checkout. In a repo without
one the group's baseline fails, and says so.

A group's verdicts are printed, and written to its `verdicts.txt` as `mutate` prints them, beside each run's
whole output. A group with a `verdicts.txt` is not run again. No group is started once {budget} minutes have
passed since the script began; those left are named.

The runs are sandboxed: the file system is read-only but for the group's directory and a /tmp of {tmp} GiB
in memory, which is new for each group, as is an overlay on uv's cache; there is no network; and the Claude Code profiles, the
repo's agent repo and /run/user (the user's systemd and D-Bus sockets) are hidden, as is the host's /tmp, with
its tmux sockets.

Exits 1 when a group was left without verdicts, 0 otherwise.

Examples:

    probe.py ~/.local/share/retro/agents/runs/2026-10-21T031500Z
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import tyro

MUTATE = Path(__file__).resolve().parent / "mutate"
PROBES = Path("lens-pass/probes")
VERDICTS = "verdicts.txt"
BUDGET = 60 * 60  # seconds; the lens pass has retro_run.STAGE_TIMEOUT for all its code lenses
RUN_TIMEOUT = 600  # seconds one patch's tests may take
TMP_GIB = 8
# Written from inside the sandbox, where a link a probe left in its place leads nowhere it could not write itself.
RECORD = f'out=$("$@" 2>&1); printf "%s\\n" "$out" | tee {VERDICTS}'


def sandbox(repo: Path, group: Path, home: Path) -> list[str]:
    """The `bwrap` command line a group's runs go under."""
    cache = Path(os.environ.get("UV_CACHE_DIR") or Path(os.environ.get("XDG_CACHE_HOME") or home / ".cache") / "uv")
    hidden = [p.resolve() for p in (*home.glob(".claude*"), repo / "agent", Path("/run/user")) if p.exists()]
    return ["bwrap", "--unshare-pid", "--unshare-net", "--die-with-parent",
            "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
            "--size", str(TMP_GIB << 30), "--tmpfs", "/tmp",
            "--ro-bind", str(repo), str(repo),
            *(arg for p in hidden for arg in (("--tmpfs", str(p)) if p.is_dir() else ("--ro-bind", "/dev/null", str(p)))),
            *(("--overlay-src", str(cache), "--tmp-overlay", str(cache)) if cache.is_dir() else ()),
            "--bind", str(group), str(group),
            # an installed mx lies in a Claude Code profile, which is hidden
            "--ro-bind", str(MUTATE), "/tmp/mutate",
            "--setenv", "TMPDIR", "/tmp", "--setenv", "UV_OFFLINE", "1",
            *(arg for name in ("TMUX", "TMUX_TMPDIR", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS") for arg in ("--unsetenv", name)),
            "--chdir", str(group)]


def run_group(repo: Path, group: Path, home: Path) -> str:
    """Put a group's patches to its tests; why it has no verdicts, or nothing."""
    patches = sorted(p.name for p in group.glob("*.patch"))
    tests = (group / "tests").read_text().split() if (group / "tests").is_file() else []
    if not patches or not tests:
        return "it holds no *.patch" if not patches else "its `tests` names no test file"
    # half the cores: a run's tests start processes of their own
    jobs = max(1, (os.cpu_count() or 2) // 2)
    done = subprocess.run([*sandbox(repo, group, home), "bash", "-c", RECORD, "record",
                           "bash", "-c", 'cd "$1" && shift && exec "$@"', "at", str(repo),
                           "/tmp/mutate", "--jobs", str(jobs), "--timeout", str(RUN_TIMEOUT),
                           *(str(group / p) for p in patches), "--",
                           "make", "-s", "test-contained", "JOBS=1", f"TESTS={' '.join(tests)}"])
    return "" if (group / VERDICTS).is_file() else f"its sandbox exited {done.returncode}"


def probe(run: Path, home: Path, budget: float = BUDGET) -> int:
    code = {name: Path(path) for name, path in json.loads((run / "run.json").read_text())["code"].items()}
    end, left = time.monotonic() + budget, 0
    for group in sorted(p for p in (run / PROBES).glob("*/*") if p.is_dir() and not (p / VERDICTS).is_file()):
        name = group.relative_to(run / PROBES)
        print(f"## {name}", flush=True)
        if group.parent.name not in code:
            why = f"{group.parent.name} is none of {', '.join(code)}"
        elif time.monotonic() >= end:
            why = f"the {budget / 60:.0f} minutes were up"
        else:
            why = run_group(code[group.parent.name], group, home)
        if why:
            left += 1
            print(f"not run: {why}", flush=True)
    return 1 if left else 0


@dataclass
class Args:
    run: tyro.conf.Positional[Path]
    """The retro's run directory."""


if __name__ == "__main__":
    args = tyro.cli(Args, description=__doc__.format(budget=BUDGET // 60, tmp=TMP_GIB))
    sys.exit(probe(args.run.resolve(), Path.home()))
