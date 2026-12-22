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

A group's verdicts are printed, and written to its `verdicts.txt` as `mutate` prints them, beside the last
{log} KiB of each run's output. A group with a `verdicts.txt` is not run again. No group is started once the run
directory's groups have run for {budget} minutes, all calls together; those left are named. A `killed` whose log
says `No space left on device` or `File too large` met the sandbox's limits, and is no evidence.

Each group runs in a sandbox of its own:

- What it writes is gone when it ends, but for the group's directory. The rest of the file system is read-only,
  with a /tmp of {tmp} GiB in memory, a /dev/shm of 1 GiB, and an overlay over uv's cache. No file grows past 2 GiB.
- It has no network, and sees none of the host's processes.
- The Claude Code profiles, the repo's agent repo, the host's /tmp with its tmux sockets, and /run/user with the
  user's systemd and D-Bus sockets are hidden.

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
SPENT = "seconds-spent"  # beside the groups: how long each group that ran took, a line each
BUDGET = 60 * 60  # seconds; the lens pass has retro_run.STAGE_TIMEOUT for all its code lenses
RUN_TIMEOUT = 600  # seconds one patch's tests may take
TMP_GIB = 8
FILE_LIMIT = 2 << 30  # bytes; a repo's own target may set this limit again, and is refused a higher one
LOG_KIB = 256
# Runs in the sandbox, `$0` the group's directory: the runs write under /tmp, and what the host keeps of them is cut short.
RECORD = f"""mkdir /tmp/group && cp "$0"/*.patch /tmp/group && "$@" > /tmp/verdicts 2>&1
for log in /tmp/group/*.log; do [ ! -e "$log" ] || tail -c {LOG_KIB}K "$log" > "$0/${{log##*/}}"; done
sed "s|/tmp/group/||g" /tmp/verdicts | tee "$0"/{VERDICTS}"""


def probe(run: Path, home: Path, budget: float = BUDGET) -> int:
    code = {name: Path(path) for name, path in json.loads((run / "run.json").read_text())["code"].items()}
    spent, left = run / PROBES / SPENT, 0
    for group in sorted(p for p in (run / PROBES).glob("*/*") if p.is_dir() and not (p / VERDICTS).is_file()):
        print(f"## {group.relative_to(run / PROBES)}", flush=True)
        if group.parent.name not in code:
            why = f"{group.parent.name} is none of {', '.join(code)}"
        elif spent.is_file() and sum(map(float, spent.read_text().split())) >= budget:
            why = f"the {budget / 60:.0f} minutes were up"
        else:
            began = time.monotonic()
            why = run_group(code[group.parent.name], group, home)
            with spent.open("a") as f:
                f.write(f"{time.monotonic() - began:.1f}\n")
        if why:
            left += 1
            print(f"not run: {why}", flush=True)
    return 1 if left else 0


def run_group(repo: Path, group: Path, home: Path) -> str:
    """Put a group's patches to its tests; why it has no verdicts, or nothing."""
    patches = sorted(p.name for p in group.glob("*.patch"))
    tests = (group / "tests").read_text().split() if (group / "tests").is_file() else []
    if not patches or not tests:
        return "it holds no *.patch" if not patches else "its `tests` names no test file"
    # half the cores: a run's tests start processes of their own
    jobs = max(1, (os.cpu_count() or 2) // 2)
    done = subprocess.run([*sandbox(repo, group, home), "bash", "-c", RECORD, str(group),
                           "/tmp/mutate", "--jobs", str(jobs), "--timeout", str(RUN_TIMEOUT),
                           *(f"/tmp/group/{p}" for p in patches), "--",
                           "make", "-s", "test-contained", "JOBS=1", f"TESTS={' '.join(tests)}"])
    return "" if (group / VERDICTS).is_file() else f"its sandbox exited {done.returncode}"


def sandbox(repo: Path, group: Path, home: Path) -> list[str]:
    """The command line a group's runs go under, which starts them at the repo's root."""
    cache = Path(os.environ.get("UV_CACHE_DIR") or Path(os.environ.get("XDG_CACHE_HOME") or home / ".cache") / "uv")
    hidden = [p.resolve() for p in (*home.glob(".claude*"), repo / "agent", Path("/run/user")) if p.exists()]
    return ["prlimit", f"--fsize={FILE_LIMIT}", "bwrap", "--unshare-pid", "--unshare-net", "--die-with-parent",
            "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
            "--size", str(1 << 30), "--tmpfs", "/dev/shm",
            "--size", str(TMP_GIB << 30), "--tmpfs", "/tmp",
            "--ro-bind", str(repo), str(repo),
            *(arg for p in hidden for arg in (("--size", str(1 << 20), "--tmpfs", str(p)) if p.is_dir()
                                              else ("--ro-bind", "/dev/null", str(p)))),
            *(("--overlay-src", str(cache), "--tmp-overlay", str(cache)) if cache.is_dir() else ()),
            "--bind", str(group), str(group),
            # an installed mx lies in a Claude Code profile, which is hidden
            "--ro-bind", str(MUTATE), "/tmp/mutate",
            "--setenv", "TMPDIR", "/tmp", "--setenv", "UV_OFFLINE", "1",
            *(arg for name in ("TMUX", "TMUX_TMPDIR", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS") for arg in ("--unsetenv", name)),
            "--chdir", str(repo)]


@dataclass
class Args:
    run: tyro.conf.Positional[Path]
    """The retro's run directory."""


if __name__ == "__main__":
    args = tyro.cli(Args, description=__doc__.format(budget=BUDGET // 60, tmp=TMP_GIB, log=LOG_KIB))
    sys.exit(probe(args.run.resolve(), Path.home()))
